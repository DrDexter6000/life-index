"""``digest candidates``: related-entry candidates over the unified cross-kind pool.

Slice 2 of the day-digest logical bidirectional link upgrade (CHARTER v1.21.0
C1/C3). Everything in this module is **strictly read-only**: no lock, no
writes, no directory creation, no SQLite creation. The metadata cache is only
ever opened ``mode=ro`` by URI when the file already exists, and a missing
cache degrades to a read-only ``Journals/`` scan instead of being built.

The unified pool (:func:`build_related_candidate_pool`) folds the two entry
kinds into one candidate list:

- every structured ``write`` journal is always kept — including one written
  on the same day as a digest;
- a raw fragment is folded (omitted) only when an admitted live digest
  strictly covers it right now (path + id together, re-attributed under that
  digest's own stored ``day_boundary``, inside its folder window — the same
  rule ``digest pending`` applies), so newly added, modified or uncovered
  fragments stay discoverable;
- every admitted live digest is added with its stored descriptive fields and
  ``entry_kind: "digest"``.

Three CLI modes (exactly one required), all served by this module and wired
in ``tools.digest.__main__``:

- ``--date D``: candidates for one stored day digest (excludes itself, its
  stored ``related_entries`` and its own covered raw fragments);
- ``--data`` / ``--data-file``: pre-write candidate lookup from a draft's
  metadata (the payload loader is the same ``@file`` / ``-`` reader
  ``digest write`` uses);
- ``--all-missing``: one compact item per admitted digest that has no
  ``related_entries`` yet — historical backfill prep with no body bytes and
  no ``inputs`` in the response.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Mapping

from ..lib.config import DEFAULT_DAY_BOUNDARY
from ..lib.errors import ErrorCode
from ..lib.frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
    parse_frontmatter,
)
from ..lib.journal_files import (
    JournalFileKind,
    classify_entry_kind,
    display_label,
    iter_journal_files_of_kind,
)
from ..lib.paths import get_journals_dir, get_metadata_db_path, get_user_data_dir
from ..lib.path_contract import normalize_candidate_rel_path
from ..lib.related_candidates import suggest_related_entries
from .admission import AdmittedDigest, DigestAdmissionScan, scan_digest_admission
from .files import (
    InvalidDigestInput,
    digest_filename,
    digest_path,
    error_envelope,
    parse_calendar_day,
    rel_path_of,
    success_envelope,
)
from .pending import (
    covered_fragment_paths_for_digest,
    digest_covered_fragment_paths,
    fragment_records_by_key,
)
from .prepare import ArchiveScan, day_records_for_boundary, scan_archive

# Read-only open timeout (seconds) for the metadata cache: a reader waits out
# a busy writer briefly instead of failing, but never long.
_CACHE_QUERY_TIMEOUT_SECONDS = 5.0

# ``--limit`` bounds (all three modes share them).
CANDIDATES_DEFAULT_LIMIT = 8
CANDIDATES_LIMIT_MIN = 1
CANDIDATES_LIMIT_MAX = 50

# The descriptive fields that count as scoring evidence for a digest.
_EVIDENCE_FIELDS = ("title", "abstract", "people", "project", "topic", "tags")


def _as_str_list(value: Any) -> list[str]:
    """A tolerant non-empty string list (digests store validated lists)."""
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


# ---------------------------------------------------------------------------
# Journal candidate records: caller-supplied, read-only cache, or file scan
# ---------------------------------------------------------------------------


def _read_cache_entries_readonly() -> list[dict[str, Any]] | None:
    """Metadata-cache rows strictly read-only, or ``None`` when unusable.

    A missing database answers ``None`` (the caller falls back to the file
    scan); so does an unreadable one (corruption, lock, missing table). The
    connection is opened ``mode=ro`` by URI, so SQLite itself refuses any
    write, DDL included — no cache file or directory is ever created here.
    """
    db_path = get_metadata_db_path()
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(
            f"file:{db_path.as_posix()}?mode=ro",
            uri=True,
            timeout=_CACHE_QUERY_TIMEOUT_SECONDS,
        )
    except sqlite3.Error:
        return None
    try:
        conn.row_factory = sqlite3.Row
        from ..lib.metadata_cache import get_all_cached_metadata

        return get_all_cached_metadata(conn)
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _journal_entries_from_files() -> list[dict[str, Any]]:
    """Read every live fragment-kind file once and shape its pool entry.

    The fallback when the caller supplies no metadata rows and the cache does
    not exist. Raw fragments and structured ``write`` journals both enter the
    pool here (folding happens on the pool, not the file list); a file that
    cannot be read is skipped — the cache is already a degraded source.
    """
    journals_dir = get_journals_dir()
    walk_unreadable: list[Path] = []
    entries: list[dict[str, Any]] = []
    for path in iter_journal_files_of_kind(
        journals_dir, (JournalFileKind.FRAGMENT,), walk_unreadable
    ):
        try:
            raw = path.read_bytes()
            content = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        metadata, body = parse_frontmatter(content)
        indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
        title = indexable["title"]
        entries.append(
            {
                "rel_path": rel_path_of(path),
                "date": indexable_date(indexable, path),
                "title": title,
                "display_label": display_label(title, body, path),
                "entry_kind": classify_entry_kind(path, metadata),
                "topic": indexable["topic"],
                "project": indexable["project"],
                "tags": indexable["tags"],
                "people": indexable["people"],
                "abstract": indexable["abstract"],
                "related_entries": indexable["related_entries"],
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Pool assembly
# ---------------------------------------------------------------------------


def _digest_pool_entry(admitted: AdmittedDigest) -> dict[str, Any]:
    """One admitted digest as a pool entry (``entry_kind: "digest"``)."""
    descriptive = admitted.file.descriptive
    title = str(descriptive.get("title") or "").strip()
    return {
        "rel_path": admitted.rel_path,
        "date": admitted.date,
        "title": title or admitted.display_label,
        "display_label": admitted.display_label,
        "abstract": str(descriptive.get("abstract") or ""),
        "topic": _as_str_list(descriptive.get("topic")),
        "people": _as_str_list(descriptive.get("people")),
        "project": str(descriptive.get("project") or "").strip(),
        "tags": _as_str_list(descriptive.get("tags")),
        "related_entries": list(admitted.file.related_entries),
        "entry_kind": "digest",
    }


def _build_pool(
    admission: DigestAdmissionScan,
    archive: ArchiveScan,
    metadata_entries: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Assemble the unified pool from one admission scan and one archive scan.

    Folding rule: ``journal`` entries are always kept; a ``fragment`` entry is
    folded only when an admitted live digest strictly covers it; every
    admitted digest is added with ``entry_kind: "digest"``.

    Exit contract: every pool entry carries a normalized data-relative POSIX
    ``rel_path`` (``Journals/...``). Absolute paths are normalized only when
    proved under the active ``user_data_dir`` (including ``resolve()`` and
    Windows drive-case normalization); foreign-root rows fail closed and are
    dropped rather than guessed by slicing ``/Journals/`` or leaked.
    """
    user_data_dir = get_user_data_dir()
    covered = digest_covered_fragment_paths(admission.admitted, archive)
    if metadata_entries is not None:
        journal_entries = list(metadata_entries)
    else:
        cached = _read_cache_entries_readonly()
        journal_entries = cached if cached is not None else _journal_entries_from_files()

    pool: list[dict[str, Any]] = []
    counts = {"journals": 0, "fragments": 0, "digests": 0, "folded_fragments": 0}
    for entry in journal_entries:
        raw_rel = str(entry.get("rel_path") or entry.get("path") or "").strip()
        rel_path = normalize_candidate_rel_path(raw_rel, base_dir=user_data_dir)
        if not rel_path:
            continue
        if rel_path != raw_rel or "rel_path" not in entry:
            entry = {**entry, "rel_path": rel_path}
        kind = str(entry.get("entry_kind") or "journal")
        if kind == "fragment":
            if rel_path in covered:
                counts["folded_fragments"] += 1
                continue
            counts["fragments"] += 1
        else:
            counts["journals"] += 1
        pool.append(entry)
    for admitted in admission.admitted:
        digest_entry = _digest_pool_entry(admitted)
        digest_entry["rel_path"] = normalize_candidate_rel_path(
            digest_entry["rel_path"], base_dir=user_data_dir
        )
        if not digest_entry["rel_path"]:
            continue
        pool.append(digest_entry)
        counts["digests"] += 1

    diagnostics = {
        "digest_scan_complete": admission.complete,
        "digest_skipped": [dict(record) for record in admission.skipped],
        "digest_unreadable_paths": list(admission.unreadable_paths),
        "pool_counts": counts,
    }
    return pool, diagnostics


def build_related_candidate_pool(
    *,
    metadata_entries: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The unified cross-kind candidate pool plus its assembly diagnostics.

    Strictly read-only: journal records come from ``metadata_entries`` when
    the caller already read the cache, otherwise from a read-only SQLite
    query against the existing cache, otherwise from a read-only scan of the
    ``Journals/`` files. A missing cache is never created.
    """
    admission = scan_digest_admission()
    archive = scan_archive(DEFAULT_DAY_BOUNDARY)
    return _build_pool(admission, archive, metadata_entries)


def _scan_report(admission: DigestAdmissionScan, archive: ArchiveScan) -> dict[str, Any]:
    """The ``scan`` object every candidates envelope carries.

    ``complete`` is the AND of the digest admission walk and the fragment
    archive walk — either one failing to list the archive makes the answer
    partial, and ``unreadable_paths`` names what could not be seen.
    """
    unreadable = sorted(
        {*admission.unreadable_paths, *archive.unreadable_paths},
    )
    return {
        "complete": admission.complete and archive.complete,
        "unreadable_paths": unreadable,
    }


# ---------------------------------------------------------------------------
# Scoring inputs shared by the three modes
# ---------------------------------------------------------------------------


def _evidence_status(descriptive: Mapping[str, Any]) -> str:
    """``"ok"`` when the digest carries any scoring evidence, else ``"insufficient_metadata"``."""
    for field in _EVIDENCE_FIELDS:
        value = descriptive.get(field)
        if isinstance(value, (list, tuple)):
            if _as_str_list(value):
                return "ok"
        elif isinstance(value, str) and value.strip():
            return "ok"
    return "insufficient_metadata"


def _candidates_or_insufficient(
    current_entry: dict[str, Any],
    descriptive: Mapping[str, Any],
    pool: list[dict[str, Any]],
    *,
    excluded: set[str],
    limit: int,
) -> tuple[list[dict[str, Any]], str]:
    """Score the pool unless the entry carries no evidence at all.

    A digest without any of the six descriptive fields has no thematic
    signal: its ``insufficient_metadata`` status is reported and the
    candidate list stays empty (time-only candidates are excluded by the
    scorer's anti-crowding rule anyway).
    """
    status = _evidence_status(descriptive)
    if status == "insufficient_metadata":
        return [], status
    candidates = suggest_related_entries(
        current_entry,
        pool,
        max_candidates=limit,
        excluded_rel_paths=excluded,
    )
    return candidates, status


def _limit_error(limit: Any) -> dict[str, Any] | None:
    """The ``E0001`` envelope for an out-of-range ``--limit``, or ``None``."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            "limit must be an integer between 1 and 50",
            {"field": "limit", "value": limit},
            f"pass --limit as an integer in [{CANDIDATES_LIMIT_MIN}, {CANDIDATES_LIMIT_MAX}]",
        )
    if not (CANDIDATES_LIMIT_MIN <= limit <= CANDIDATES_LIMIT_MAX):
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            "limit must be an integer between 1 and 50",
            {"field": "limit", "value": limit},
            f"pass --limit as an integer in [{CANDIDATES_LIMIT_MIN}, {CANDIDATES_LIMIT_MAX}]",
        )
    return None


# ---------------------------------------------------------------------------
# Mode 1: candidates for one stored day digest
# ---------------------------------------------------------------------------


def candidates_for_date(date_text: Any, *, limit: int = CANDIDATES_DEFAULT_LIMIT) -> dict[str, Any]:
    """``digest candidates --date``: candidates for one stored digest.

    Excludes the digest itself, its stored ``related_entries`` and its own
    covered raw fragments. ``E0906`` when no digest exists for the day;
    ``E0905`` when the day's digest file exists but is not one current valid
    day digest (unreadable, invalid, misplaced, or duplicated).
    """
    limit_error = _limit_error(limit)
    if limit_error is not None:
        return limit_error
    try:
        day = parse_calendar_day(date_text)
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "pass --date as a calendar date in YYYY-MM-DD form",
        )

    admission = scan_digest_admission()
    admitted = next((item for item in admission.admitted if item.date == day), None)
    if admitted is None:
        day_skips = [
            record
            for record in admission.skipped
            if Path(record["path"]).name == digest_filename(day)
        ]
        if day_skips:
            return error_envelope(
                ErrorCode.DIGEST_FILE_INVALID,
                "the day has no current valid day digest to serve candidates for",
                {
                    "date": day,
                    "skipped": [dict(record) for record in day_skips],
                },
                "Report the digest file(s) and their problems; do not retry or repair"
                " them automatically",
            )
        return error_envelope(
            ErrorCode.DIGEST_NOT_FOUND,
            "no day digest exists for this day",
            {"date": day, "rel_path": rel_path_of(digest_path(day))},
            "Build it with `digest prepare --date` and `digest write`, or check the date",
        )

    archive = scan_archive(DEFAULT_DAY_BOUNDARY)
    pool, diagnostics = _build_pool(admission, archive, None)
    descriptive = dict(admitted.file.descriptive)
    existing_related = list(admitted.file.related_entries)
    excluded = {admitted.rel_path, *existing_related}
    excluded |= covered_fragment_paths_for_digest(admitted, fragment_records_by_key(archive))

    current_entry = {
        "rel_path": admitted.rel_path,
        "date": admitted.date,
        "title": str(descriptive.get("title") or ""),
        "abstract": str(descriptive.get("abstract") or ""),
        "topic": _as_str_list(descriptive.get("topic")),
        "people": _as_str_list(descriptive.get("people")),
        "project": str(descriptive.get("project") or "").strip(),
        "tags": _as_str_list(descriptive.get("tags")),
        "related_entries": existing_related,
        "entry_kind": "digest",
    }
    candidates, status = _candidates_or_insufficient(
        current_entry, descriptive, pool, excluded=excluded, limit=limit
    )
    return success_envelope(
        {
            "mode": "date",
            "date": day,
            "id": admitted.id,
            "revision": admitted.revision,
            "file_sha256": admitted.file.file_sha256,
            "rel_path": admitted.rel_path,
            "title": str(descriptive.get("title") or ""),
            "existing_related_entries": existing_related,
            "evidence_status": status,
            "candidates": candidates,
            "scan": _scan_report(admission, archive),
            "pool_counts": diagnostics["pool_counts"],
        }
    )


# ---------------------------------------------------------------------------
# Mode 2: pre-write draft lookup
# ---------------------------------------------------------------------------


def candidates_for_draft(payload: Any, *, limit: int = CANDIDATES_DEFAULT_LIMIT) -> dict[str, Any]:
    """``digest candidates --data``: candidates for a digest draft's metadata.

    ``date`` is required; the optional descriptive fields mirror what a
    ``digest write`` payload carries. Excludes the draft's own future
    ``digest_<date>.md`` path, the supplied ``related_entries``, and every
    raw fragment currently attributed to ``date`` (they will be covered once
    the digest is written).
    """
    limit_error = _limit_error(limit)
    if limit_error is not None:
        return limit_error
    if not isinstance(payload, Mapping):
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            "the payload must be one JSON object",
            {"field": "data"},
            "send one JSON object with at least a calendar date field",
        )
    try:
        day = parse_calendar_day(payload.get("date"), field="date")
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "the draft payload needs a calendar date in YYYY-MM-DD form",
        )

    admission = scan_digest_admission()
    archive = scan_archive(DEFAULT_DAY_BOUNDARY)
    pool, diagnostics = _build_pool(admission, archive, None)

    title = str(payload.get("title") or "").strip()
    abstract = str(payload.get("abstract") or "").strip()
    topic = _as_str_list(payload.get("topic"))
    people = _as_str_list(payload.get("people"))
    project = str(payload.get("project") or "").strip()
    tags = _as_str_list(payload.get("tags"))
    related_entries = _as_str_list(payload.get("related_entries"))

    excluded = {rel_path_of(digest_path(day)), *related_entries}
    for record in day_records_for_boundary(archive, day, DEFAULT_DAY_BOUNDARY):
        if classify_entry_kind(record.path, record.metadata) == "fragment":
            excluded.add(record.rel_path)

    descriptive = {
        "title": title,
        "abstract": abstract,
        "topic": topic,
        "people": people,
        "project": project,
        "tags": tags,
    }
    current_entry = {
        "rel_path": rel_path_of(digest_path(day)),
        "date": day,
        "title": title,
        "abstract": abstract,
        "topic": topic,
        "people": people,
        "project": project,
        "tags": tags,
        "related_entries": related_entries,
        "entry_kind": "digest",
    }
    candidates, status = _candidates_or_insufficient(
        current_entry, descriptive, pool, excluded=excluded, limit=limit
    )
    return success_envelope(
        {
            "mode": "draft",
            "date": day,
            "evidence_status": status,
            "candidates": candidates,
            "scan": _scan_report(admission, archive),
            "pool_counts": diagnostics["pool_counts"],
        }
    )


# ---------------------------------------------------------------------------
# Mode 3: every admitted digest still missing related_entries
# ---------------------------------------------------------------------------


def candidates_all_missing(*, limit: int = CANDIDATES_DEFAULT_LIMIT) -> dict[str, Any]:
    """``digest candidates --all-missing``: historical backfill prep.

    The admission scan and the unified pool are built once; every admitted
    digest with empty ``related_entries`` (in chronological day order) gets
    one compact item — identity fields, descriptive evidence and candidates,
    never body bytes and never the full ``inputs`` list.
    """
    limit_error = _limit_error(limit)
    if limit_error is not None:
        return limit_error

    admission = scan_digest_admission()
    archive = scan_archive(DEFAULT_DAY_BOUNDARY)
    pool, diagnostics = _build_pool(admission, archive, None)
    records_by_key = fragment_records_by_key(archive)

    items: list[dict[str, Any]] = []
    for admitted in sorted(admission.admitted, key=lambda item: (item.date, item.rel_path)):
        if admitted.file.related_entries:
            continue
        descriptive = dict(admitted.file.descriptive)
        excluded = {admitted.rel_path} | covered_fragment_paths_for_digest(admitted, records_by_key)
        current_entry = {
            "rel_path": admitted.rel_path,
            "date": admitted.date,
            "title": str(descriptive.get("title") or ""),
            "abstract": str(descriptive.get("abstract") or ""),
            "topic": _as_str_list(descriptive.get("topic")),
            "people": _as_str_list(descriptive.get("people")),
            "project": str(descriptive.get("project") or "").strip(),
            "tags": _as_str_list(descriptive.get("tags")),
            "related_entries": [],
            "entry_kind": "digest",
        }
        candidates, status = _candidates_or_insufficient(
            current_entry, descriptive, pool, excluded=excluded, limit=limit
        )
        items.append(
            {
                "date": admitted.date,
                "rel_path": admitted.rel_path,
                "id": admitted.id,
                "revision": admitted.revision,
                "file_sha256": admitted.file.file_sha256,
                "title": str(descriptive.get("title") or ""),
                "abstract": str(descriptive.get("abstract") or ""),
                "existing_related_entries": [],
                "evidence_status": status,
                "candidates": candidates,
            }
        )

    return success_envelope(
        {
            "mode": "all_missing",
            "items": items,
            "missing_count": len(items),
            "total_admitted_digests": len(admission.admitted),
            "skipped": [dict(record) for record in admission.skipped],
            "scan": _scan_report(admission, archive),
            "pool_counts": diagnostics["pool_counts"],
        }
    )


__all__ = [
    "CANDIDATES_DEFAULT_LIMIT",
    "CANDIDATES_LIMIT_MAX",
    "CANDIDATES_LIMIT_MIN",
    "build_related_candidate_pool",
    "candidates_all_missing",
    "candidates_for_date",
    "candidates_for_draft",
]
