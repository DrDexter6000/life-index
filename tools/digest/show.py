"""``digest show``: serve one stored day digest, as read-only as a reader can be.

No lock, no writes, no directories. Two selectors are accepted — a day
(``--date``) or the digest's own ``id`` (``--id``) — and ``--revision`` picks a
stored earlier revision instead of the live file.

The response is the stored digest (its header fields, body and fingerprint,
including its structural ``related_entries``), the list of stored earlier
revisions, the claimed-quote report of the body, and two things computed now:

- **staleness**: the day is re-scanned with the served revision's own stored
  ``day_boundary`` (for the live file, the one it recorded at write time) and
  compared with the revision's stored ``inputs``;
  the difference kinds are the ones ``digest write`` refuses with (``E0901``).
  It is reported for the live file only — an old revision is history, not a
  claim about today.
- **replies**: fragments whose ``reply_to`` names this digest's id, each with
  the ``version`` it answered. A reply to an older revision is reported with
  that number, never hidden.

The ``backlinked_by`` projection is consulted strictly read-only
(``relation_index_status`` says ``ok`` / ``missing`` / ``unavailable``); a
missing or unavailable index reports ``null``, never a fake empty list.
``backlinked_by_items`` describes the same sources, in the same order.

A digest file that is not a readable day digest is refused with ``E0905``; a
missing one is ``E0906``. Nothing here repairs, re-points or deletes anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..lib.config import DEFAULT_DAY_BOUNDARY, DayBoundaryConfigError, canonical_day_boundary
from ..lib.deleted_entries import is_deleted
from ..lib.entry_id import is_valid_entry_id
from ..lib.errors import ErrorCode
from ..lib.fragment_notes import split_fragment_notes
from ..lib.journal_files import DIGEST_FILENAME_RE, JournalFileKind, iter_journal_files_of_kind
from ..lib.metadata_cache import query_backlinked_by_items_readonly
from ..lib.paths import get_journals_dir, get_user_data_dir
from ..lib.quote_check import quote_in_original
from ..lib.revisions import StoredDigestRevision, read_digest_revisions
from .files import (
    DigestFile,
    DigestFileReadError,
    InvalidDigestInput,
    digest_path,
    error_envelope,
    parse_calendar_day,
    read_digest_bytes,
    read_digest_file,
    rel_path_of,
    success_envelope,
)
from .prepare import (
    UNATTRIBUTABLE,
    ArchiveScan,
    FragmentInput,
    day_differences,
    day_folder_problems,
    day_records_for_boundary,
    digest_revisions_available,
    fragment_problems,
    scan_archive,
    snapshot_from_records,
)
from .quotes import QuoteParse, parse_quotes, resolve_marker


@dataclass(frozen=True)
class _Served:
    """The file actually served and whether it is an old revision."""

    digest: DigestFile
    day: str
    historical: bool


@dataclass(frozen=True)
class RevisionReport:
    """The stored earlier revisions of one digest, computed once.

    ``entries`` is the response's ``revisions`` list, ``files`` maps a revision
    number to the file it was read from (so ``--revision`` never re-opens a file
    by name), and ``duplicates`` maps a revision number that more than one
    stored file claims to the problem that reports both paths.
    """

    entries: tuple[dict[str, Any], ...]
    files: dict[int, DigestFile]
    duplicates: dict[int, dict[str, Any]]


# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------


def _parse_revision(value: Any) -> int | None:
    """``--revision`` as an integer >= 1; ``None`` when omitted."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise InvalidDigestInput(
            "revision must be an integer >= 1", {"field": "revision", "value": value}
        )
    text = str(value).strip()
    if not text.isdigit():
        raise InvalidDigestInput(
            "revision must be an integer >= 1", {"field": "revision", "value": value}
        )
    revision = int(text)
    if revision < 1:
        raise InvalidDigestInput(
            "revision must be an integer >= 1", {"field": "revision", "value": value}
        )
    return revision


def _select_arguments(date_text: Any, id_text: Any) -> tuple[str | None, str | None]:
    """Enforce "exactly one of --date / --id" and validate the selector's shape."""
    if (date_text is None) == (id_text is None):
        raise InvalidDigestInput(
            "exactly one of --date or --id is required",
            {"field": "date", "value": date_text},
        )
    if date_text is not None:
        return parse_calendar_day(date_text), None
    if not is_valid_entry_id(id_text):
        raise InvalidDigestInput(
            "id must be 32 lowercase hexadecimal characters",
            {"field": "id", "value": id_text},
        )
    return None, str(id_text)


def _find_by_id(digest_id: str) -> DigestFile | dict[str, Any]:
    """Resolve one digest id over the whole archive, or return an error envelope."""
    unreadable: list[str] = []
    walk_unreadable: list[Path] = []
    matches: list[DigestFile] = []
    for path in iter_journal_files_of_kind(
        get_journals_dir(), (JournalFileKind.DIGEST,), walk_unreadable
    ):
        if DIGEST_FILENAME_RE.match(path.name) is None:
            continue
        try:
            digest = read_digest_file(path)
        except DigestFileReadError:
            unreadable.append(rel_path_of(path))
            continue
        if digest.problems:
            unreadable.append(digest.rel_path)
            continue
        if digest.id == digest_id:
            matches.append(digest)
    unreadable.extend(rel_path_of(path) for path in walk_unreadable)
    unreadable = list(dict.fromkeys(unreadable))

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        return error_envelope(
            ErrorCode.DIGEST_ID_AMBIGUOUS,
            "more than one day digest carries this id; nothing was guessed",
            {"id": digest_id, "rel_paths": [match.rel_path for match in matches]},
            "Report the duplicate digest files to the user; nothing was changed",
        )
    if unreadable:
        return error_envelope(
            ErrorCode.DIGEST_LOOKUP_INCOMPLETE,
            "no day digest carrying this id could be read, but the archive scan"
            " could not read every digest file, so the answer is incomplete",
            {"id": digest_id, "unread_paths": len(unreadable), "unreadable_paths": unreadable},
            "Read or repair the named digest file(s) and retry",
        )
    return error_envelope(
        ErrorCode.DIGEST_NOT_FOUND,
        "no day digest carries this id",
        {"id": digest_id},
        "Check the id with `digest pending` or a `digest prepare` result",
    )


def _resolved_day_digest(date_text: Any, id_text: Any) -> tuple[str, DigestFile] | dict[str, Any]:
    """The live digest file for one selector, or an error envelope."""
    if date_text is not None:
        path = digest_path(date_text)
        if not path.is_file():
            return error_envelope(
                ErrorCode.DIGEST_NOT_FOUND,
                "no day digest exists for this day",
                {"date": date_text, "rel_path": rel_path_of(path)},
                "Build it with `digest prepare --date` and `digest write`, or check the date",
            )
        try:
            digest = read_digest_file(path)
        except DigestFileReadError as exc:
            return error_envelope(
                ErrorCode.DIGEST_FILE_INVALID,
                "the digest file could not be read",
                {
                    "path": rel_path_of(path),
                    "problems": [{"kind": "unreadable_file", "detail": str(exc)}],
                },
                "Report the unreadable file to the user; do not retry automatically",
            )
        if digest.problems:
            return _invalid_digest_envelope(digest)
        return (date_text, digest)

    assert id_text is not None
    found = _find_by_id(id_text)
    if isinstance(found, dict):
        return found
    try:
        day = parse_calendar_day(
            found.rel_path.rsplit("/", 1)[-1][len("digest_") : -len(".md")], field="date"
        )
    except InvalidDigestInput:
        # Defensive: every matched digest passed the filename shape, but show
        # must never raise on any digest filename — refuse instead.
        return _invalid_digest_envelope(found)
    return (day, found)


def _invalid_digest_envelope(digest: DigestFile) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.DIGEST_FILE_INVALID,
        "the digest file is not a readable day digest",
        {"path": digest.rel_path, "problems": [dict(problem) for problem in digest.problems]},
        "Report the file and its problems to the user; do not retry or repair it" " automatically",
    )


# ---------------------------------------------------------------------------
# Stored revisions
# ---------------------------------------------------------------------------


def _stored_revision_report(target: Path) -> RevisionReport:
    """Read every stored revision of one digest once and report them.

    A revision number claimed by more than one stored file is reported as a
    ``duplicate_revision`` problem naming both paths — never resolved by picking
    one. The parsed files are kept so serving ``--revision N`` costs no read.
    """
    stored: list[StoredDigestRevision] = read_digest_revisions(target)
    by_revision: dict[int, list[tuple[StoredDigestRevision, DigestFile]]] = {}
    for item in stored:
        digest = read_digest_bytes(item.raw, item.path)
        by_revision.setdefault(item.revision, []).append((item, digest))

    entries: list[dict[str, Any]] = []
    files: dict[int, DigestFile] = {}
    duplicates: dict[int, dict[str, Any]] = {}
    for revision in sorted(by_revision):
        group = by_revision[revision]
        if len(group) == 1:
            item, digest = group[0]
            files[revision] = digest
            entries.append(
                {
                    "revision": revision,
                    "rel_path": digest.rel_path,
                    "file_sha256": digest.file_sha256,
                    "problems": [dict(problem) for problem in digest.problems],
                }
            )
            continue
        rel_paths = sorted(digest.rel_path for _item, digest in group)
        problem = {"kind": "duplicate_revision", "revision": revision, "rel_paths": rel_paths}
        duplicates[revision] = problem
        for _item, digest in group:
            entries.append(
                {
                    "revision": revision,
                    "rel_path": digest.rel_path,
                    "file_sha256": digest.file_sha256,
                    "problems": [problem, *[dict(item) for item in digest.problems]],
                }
            )
    return RevisionReport(entries=tuple(entries), files=files, duplicates=duplicates)


def _select_served(
    day: str,
    current: DigestFile,
    revision: int | None,
    selector: dict[str, Any],
    revisions: RevisionReport,
) -> _Served | dict[str, Any]:
    """Pick the live file or one stored earlier revision, or refuse."""
    available = digest_revisions_available(
        current.revision, [entry["revision"] for entry in revisions.entries]
    )
    if revision is None or revision == current.revision:
        return _Served(digest=current, day=day, historical=False)
    if revision in revisions.duplicates:
        return error_envelope(
            ErrorCode.DIGEST_FILE_INVALID,
            "more than one stored file claims this revision; refusing to pick one",
            {
                "path": rel_path_of(current.path),
                "problems": [dict(revisions.duplicates[revision])],
            },
            "Report both stored revision files to the user; nothing was changed",
        )
    if revision not in revisions.files:
        return error_envelope(
            ErrorCode.DIGEST_REVISION_NOT_STORED,
            "the requested revision is not stored",
            {**selector, "revision": revision, "revisions_available": available},
            "Ask for one of the revisions listed in revisions_available",
        )
    return _Served(digest=revisions.files[revision], day=day, historical=True)


# ---------------------------------------------------------------------------
# Quote and reply reports
# ---------------------------------------------------------------------------


def quote_report(
    parse: QuoteParse, stored_inputs: Sequence[Mapping[str, Any]], day_inputs: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """What the body claims and whether each claim still holds.

    ``verified`` is ``true``/``false`` for a resolved claim, ``"source_unknown"``
    when no input id starts with the marker, ``"source_ambiguous"`` when several
    do, and ``"source_missing"`` when the cited fragment is no longer readable
    as part of this day. Unclaimed blockquotes are not listed here (``digest
    write`` reports them in ``unchecked_blockquotes``).
    """
    input_ids = [str(item.get("id")) for item in stored_inputs]
    by_id = {str(item.get("id")): item for item in stored_inputs}
    report: list[dict[str, Any]] = []
    for block in parse.quotes:
        marker = block.marker
        if marker is None:  # pragma: no cover - quotes only carries claims
            continue
        matches = resolve_marker(marker, input_ids)
        entry: dict[str, Any] = {
            "body_line": block.body_line,
            "claimed": True,
            "marker": marker,
            "id": None,
            "path": None,
            "text": block.quote,
            "verified": None,
        }
        if not matches:
            entry["verified"] = "source_unknown"
        elif len(matches) > 1:
            entry["verified"] = "source_ambiguous"
        else:
            source = by_id[matches[0]]
            entry["id"] = source.get("id")
            entry["path"] = source.get("path")
            current = day_inputs.get(str(source.get("path")))
            if current is None:
                entry["verified"] = "source_missing"
            else:
                entry["verified"] = bool(
                    quote_in_original(block.quote, current.metadata, current.body)
                )
        report.append(entry)
    return report


def _reply_entries(
    digest_id: str, current_revision: Any, archive: ArchiveScan
) -> list[dict[str, Any]]:
    """Every fragment whose ``reply_to`` names this digest, with the version."""
    replies: list[dict[str, Any]] = []
    for record in archive.records:
        item = _reply_item(record, digest_id)
        if item is None:
            continue
        version, version_state, responds_to = _reply_version(item.get("version"), current_revision)
        notes = split_fragment_notes(record.metadata, record.body)
        replies.append(
            {
                "id": record.digest_id,
                "path": record.rel_path,
                "sha256": record.sha256,
                "version": version,
                "version_state": version_state,
                "responds_to_revision": responds_to,
                "addressed_to_current_revision": (
                    version_state == "revision" and responds_to == current_revision
                ),
                "quote": item.get("quote"),
                "text": notes.original_text,
                "expressed_at": record.metadata.get("expressed_at"),
                "path_date": record.attribution.file_date,
            }
        )
    replies.sort(key=lambda entry: (str(entry["path_date"]), str(entry["path"])))
    return replies


def _reply_item(record: FragmentInput, digest_id: str) -> dict[str, Any] | None:
    """The ``reply_to`` entry naming this digest, or ``None``.

    ``{"prompt", "by"}`` entries are conversation context and never count.
    """
    reply_to = record.metadata.get("reply_to")
    if not isinstance(reply_to, list):
        return None
    for item in reply_to:
        if isinstance(item, dict) and str(item.get("id")) == digest_id:
            return item
    return None


def _reply_version(value: Any, current_revision: Any) -> tuple[Any, str, int | None]:
    """``(raw version, version_state, responds_to_revision)`` of one reply."""
    if value is None:
        return None, "version_unknown", None
    if type(value) is int and type(current_revision) is int and 1 <= value <= current_revision:
        return value, "revision", value
    return value, "version_unrecognized", None


# ---------------------------------------------------------------------------
# Command entry
# ---------------------------------------------------------------------------


def show_digest(
    *, date_text: Any = None, id_text: Any = None, revision_text: Any = None
) -> dict[str, Any]:
    """``digest show``: serve one stored day digest (never a write)."""
    try:
        revision = _parse_revision(revision_text)
        day_text, digest_id = _select_arguments(date_text, id_text)
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "pass exactly one of --date / --id (and an integer --revision >= 1)",
        )

    resolved = _resolved_day_digest(day_text, digest_id)
    if isinstance(resolved, dict):
        return resolved
    day, current = resolved
    # The stored revisions are read once here and carried through: the report,
    # the `--revision` choice and the served bytes all come from these reads.
    revisions = _stored_revision_report(current.path)
    served = _select_served(
        day,
        current,
        revision,
        {"date": day} if day_text is not None else {"id": digest_id},
        revisions,
    )
    if isinstance(served, dict):
        return served

    # The served revision decides the day: quotes and inputs are checked
    # against the fragments that revision's own stored ``day_boundary`` sees
    # (the live file for the default selector, that revision's stored value
    # for ``--revision N``). An invalid stored boundary is a structural
    # problem, reported instead of guessed around.
    try:
        served_boundary = canonical_day_boundary(served.digest.day_boundary)
    except DayBoundaryConfigError:
        return _invalid_digest_envelope(served.digest)

    parse = parse_quotes(served.digest.body)
    # One archive pass under the natural-day boundary: the day's own inputs
    # (re-attributed to the served boundary, same folder rule as `scan_day`)
    # and the reply list both come from it, so no fragment is read twice.
    archive = scan_archive(DEFAULT_DAY_BOUNDARY)
    day_records = day_records_for_boundary(archive, day, served_boundary)
    folder_problems = day_folder_problems(
        day,
        day_boundary=served_boundary,
        unreadable=archive.unreadable,
        unattributable=archive.unattributable,
        unreadable_directories=archive.unreadable_directories,
    )
    unreadable_paths = [
        str(problem["path"]) for problem in folder_problems if problem["kind"] != UNATTRIBUTABLE
    ]
    unattributable_problems = [
        dict(problem) for problem in folder_problems if problem["kind"] == UNATTRIBUTABLE
    ]
    day_scan = snapshot_from_records(
        day,
        served_boundary,
        day_records,
        problems=[*fragment_problems(day_records), *folder_problems],
        unreadable_paths=unreadable_paths,
    )
    day_inputs = {item.rel_path: item for item in day_scan.inputs}
    replies = _reply_entries(str(current.id), current.revision, archive)

    stale_reasons: list[dict[str, Any]] = []
    stale: bool | None = None
    if not served.historical:
        stale_reasons = day_differences(
            current.inputs,
            day_scan,
            recorded_day_boundary=current.day_boundary,
            current_day_boundary=served_boundary,
        )
        stale = bool(stale_reasons)

    # The backlink projection is consulted strictly read-only: no directory,
    # no database file, no schema is ever created here. A missing or
    # unavailable index reports ``backlinked_by: null`` — never a fake empty
    # list — alongside the machine-readable ``relation_index_status``.
    # ``backlinked_by`` is read off the items, so the two can never disagree.
    described, relation_index_status = query_backlinked_by_items_readonly([served.digest.rel_path])
    backlink_items = described.get(served.digest.rel_path) if described else None

    return success_envelope(
        {
            "displayed_revision": served.digest.revision,
            "digest": {
                "id": served.digest.id,
                "date": served.digest.date,
                "level": served.digest.metadata.get("level"),
                "revision": served.digest.revision,
                "revisions_available": digest_revisions_available(
                    current.revision, [entry["revision"] for entry in revisions.entries]
                ),
                "rel_path": served.digest.rel_path,
                "path": str(served.digest.path),
                "file_sha256": served.digest.file_sha256,
                "day_boundary": served.digest.day_boundary,
                "inputs": [dict(item) for item in served.digest.inputs],
                "related_entries": list(served.digest.related_entries),
                "deleted_related_entries": [
                    target
                    for target in served.digest.related_entries
                    if is_deleted(target, get_user_data_dir())
                ],
                "written_at": served.digest.written_at,
                "written_by": served.digest.written_by,
                "descriptive": dict(served.digest.descriptive),
                "body": served.digest.body,
                "parsed": True,
                "problems": [],
                "quotes": quote_report(parse, served.digest.inputs, day_inputs),
                "unchecked_markers": parse.unchecked_markers_report(),
            },
            "backlinked_by": (
                None if backlink_items is None else [item["rel_path"] for item in backlink_items]
            ),
            "backlinked_by_items": backlink_items,
            "backlinked_by_scope": "current_live_sources",
            "relation_index_status": relation_index_status,
            "revisions": list(revisions.entries),
            "stale": stale,
            "stale_reasons": stale_reasons,
            "replies": replies,
            "replies_total": len(replies),
            "scan": {
                "sources": {
                    "complete": not (unreadable_paths or unattributable_problems),
                    "unreadable_paths": unreadable_paths,
                    "problems": unattributable_problems,
                },
                "replies": {
                    "complete": archive.complete,
                    "unreadable_paths": list(archive.unreadable_paths),
                    "problems": [dict(problem) for problem in archive.unattributable],
                },
            },
        }
    )


__all__ = [
    "quote_report",
    "show_digest",
]
