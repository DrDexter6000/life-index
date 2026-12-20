"""Day-digest stored form: placement, rendering, reading and self-checks.

The rules implemented here are stated once in ``docs/ARCHITECTURE.md``
(*Digest stored form*): a day digest lives at
``Journals/<YYYY>/<MM>/digest_<YYYY-MM-DD>.md`` in the digest's **own** month,
is UTF-8 without BOM, LF only, with exactly one trailing newline, and carries a
closed front-matter key set. Every read goes through
:func:`read_digest_file` and every write through :func:`render_digest` followed
by :func:`verify_rendered_digest`, so a written digest is always one this
module can read back as a day digest.

This module also owns the digest command envelope helpers, so the four commands
share one response shape. The same-directory staging primitive is
``tools/lib/staging.py`` (one implementation for every journal-tree writer).
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from ..lib.errors import LifeIndexError
from ..lib.frontmatter import (
    format_frontmatter,
    frontmatter_is_unreadable,
    parse_frontmatter,
    rewrite_form,
    same_value,
)
from ..lib.journal_files import digest_date_from_filename
from ..lib.journal_rewrite import (
    normalize_lf,
    render_frontmatter_block,
    replace_with_retry,
    split_journal_bytes,
)
from ..lib.path_contract import build_journal_path_fields
from ..lib.paths import get_journals_dir, get_user_data_dir
from ..lib.schema import (
    DIGEST_FIELDS,
    SCHEMA_VERSION,
    digest_descriptive_fields,
    validate_digest_metadata,
)
from ..lib.workflow_signals import SideEffectExecutionStatus
from . import DIGEST_SCHEMA_VERSION

DIGEST_KIND = "digest"
DIGEST_LEVEL = "day"

# Digest keys written in this order; the serializer keeps this order for keys it
# does not already own (``schema_version`` first, then ``date``, then these).
_DIGEST_KEY_ORDER = (
    "kind",
    "level",
    "id",
    "revision",
    "day_boundary",
    "inputs",
    "written_by",
    "written_at",
)

# What a first write reports for the previous-revision side effect.
NO_PREVIOUS_REVISION = "first write has no previous revision"

_SEARCH_EXCLUSION_REASON = (
    "a digest is never indexed in search, metadata cache, or entity candidates"
)


class DigestFileReadError(OSError):
    """An existing digest file's bytes could not be read (reported as E0200)."""


class InvalidDigestInput(ValueError):
    """One invalid digest command input field; ``details`` names it.

    A digest command reports it as ``E0001``; nothing is read or written on
    this path.
    """

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


_CALENDAR_DAY_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def parse_calendar_day(value: Any, field: str = "date") -> str:
    """``value`` as a calendar-checked ``YYYY-MM-DD`` day.

    Raises :class:`InvalidDigestInput` when it is missing, not that shape, or
    not a real calendar date.
    """
    if not isinstance(value, str) or not _CALENDAR_DAY_RE.match(value):
        raise InvalidDigestInput(
            f"{field} must be a calendar date in YYYY-MM-DD form",
            {"field": field, "value": value},
        )
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidDigestInput(
            f"{field} is not a calendar date: {value}", {"field": field, "value": value}
        ) from exc
    return value


@dataclass(frozen=True)
class DigestFile:
    """One existing day-digest file, read once.

    ``problems`` is empty exactly when the file is a well-formed day digest;
    anything else is reported, never silently repaired. ``descriptive`` is the
    optional day-level descriptive metadata the file carries
    (:func:`tools.lib.schema.digest_descriptive_fields`), exactly as stored.
    ``related_entries`` is the structural relation list, read as stored and
    empty when the file carries no such key (the stored form omits an empty
    relation list entirely).
    """

    path: Path
    rel_path: str
    raw: bytes
    file_sha256: str
    metadata: dict[str, Any]
    body: str
    id: Any
    revision: Any
    date: Any
    day_boundary: Any
    inputs: tuple[dict[str, Any], ...]
    written_by: Any
    written_at: Any
    problems: tuple[dict[str, Any], ...]
    related_entries: tuple[str, ...] = ()

    @property
    def descriptive(self) -> dict[str, Any]:
        """The present optional descriptive fields, exactly as stored."""
        return digest_descriptive_fields(self.metadata)

    @property
    def text(self) -> str:
        """The file's bytes decoded as UTF-8 (unreadable bytes decode empty)."""
        try:
            return self.raw.decode("utf-8")
        except UnicodeDecodeError:
            return ""


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def digest_day(day: str) -> date:
    """The calendar date a validated ``YYYY-MM-DD`` day names."""
    return date.fromisoformat(day)


def digest_month_parts(day: str) -> tuple[str, str]:
    """``(YYYY, MM)`` of the digest's own attributed day."""
    parsed = digest_day(day)
    return (f"{parsed.year:04d}", f"{parsed.month:02d}")


def digest_month_dir(day: str, *, journals_dir: Path | None = None) -> Path:
    """The month folder a day digest of ``day`` lives in."""
    year, month = digest_month_parts(day)
    root = get_journals_dir() if journals_dir is None else journals_dir
    return root / year / month


def digest_filename(day: str) -> str:
    """``digest_<YYYY-MM-DD>.md``."""
    return f"digest_{day}.md"


def digest_path(day: str, *, journals_dir: Path | None = None) -> Path:
    """The absolute path of one day digest."""
    return digest_month_dir(day, journals_dir=journals_dir) / digest_filename(day)


def rel_path_of(path: Path) -> str:
    """The data-directory-relative, ``/``-separated path of one file."""
    return build_journal_path_fields(
        path, journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
    )["rel_path"]


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def digest_problems(
    metadata: Mapping[str, Any], *, filename_date: str | None = None
) -> list[dict[str, Any]]:
    """Structural problems of one digest front-matter mapping (empty = valid).

    The field rule lives in :func:`tools.lib.schema.validate_digest_metadata`;
    this function only groups its issues into the problem shapes a caller
    reports. Problem kinds: ``missing_fields``, ``unexpected_fields``,
    ``kind_mismatch``, ``level_mismatch``, ``date_mismatch``, ``bad_id``,
    ``bad_revision``, ``bad_field``.
    """
    grouped: dict[str, list[str]] = {}
    for issue in validate_digest_metadata(dict(metadata), filename_date=filename_date):
        kind = str(issue["kind"])
        grouped.setdefault(kind, []).append(str(issue["field"]))
    problems: list[dict[str, Any]] = []
    for kind in (
        "kind_mismatch",
        "level_mismatch",
        "date_mismatch",
        "bad_id",
        "bad_revision",
        "missing_fields",
        "unexpected_fields",
        "bad_field",
    ):
        if kind in grouped:
            problems.append({"kind": kind, "fields": grouped[kind]})
    return problems


def read_digest_file(path: Path, *, rel_path: str | None = None) -> DigestFile:
    """Read one existing digest file once and report what it is.

    Raises :class:`DigestFileReadError` when the bytes cannot be read at all;
    every other defect is returned as a problem instead of an exception.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise DigestFileReadError(str(exc)) from exc
    return read_digest_bytes(raw, path, rel_path=rel_path)


def read_digest_bytes(raw: bytes, path: Path, *, rel_path: str | None = None) -> DigestFile:
    """Report what one digest file's already-read bytes are (no I/O).

    A caller that already holds the bytes — a revision file read once by
    :func:`tools.lib.revisions.read_digest_revisions`, say — parses them here
    instead of opening the file a second time.
    """
    rel = rel_path_of(path) if rel_path is None else rel_path
    file_sha256 = hashlib.sha256(raw).hexdigest()

    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _unreadable_digest(path, rel, raw, file_sha256, "unreadable_file")

    if frontmatter_is_unreadable(content):
        return _unreadable_digest(path, rel, raw, file_sha256, "unreadable_frontmatter")

    metadata, body = parse_frontmatter(content)
    problems = digest_problems(metadata, filename_date=digest_date_from_filename(path))
    inputs = metadata.get("inputs")
    related_entries = metadata.get("related_entries")
    return DigestFile(
        path=path,
        rel_path=rel,
        raw=raw,
        file_sha256=file_sha256,
        metadata=metadata,
        body=body,
        id=metadata.get("id"),
        revision=metadata.get("revision"),
        date=metadata.get("date"),
        day_boundary=metadata.get("day_boundary"),
        inputs=(
            tuple(item for item in inputs if isinstance(item, dict))
            if isinstance(inputs, list)
            else ()
        ),
        written_by=metadata.get("written_by"),
        written_at=metadata.get("written_at"),
        problems=tuple(problems),
        related_entries=(
            tuple(item for item in related_entries if isinstance(item, str))
            if isinstance(related_entries, list)
            else ()
        ),
    )


def _unreadable_digest(
    path: Path, rel_path: str, raw: bytes, file_sha256: str, kind: str
) -> DigestFile:
    """A digest file whose bytes or front-matter block cannot be read."""
    return DigestFile(
        path=path,
        rel_path=rel_path,
        raw=raw,
        file_sha256=file_sha256,
        metadata={},
        body="",
        id=None,
        revision=None,
        date=None,
        day_boundary=None,
        inputs=(),
        written_by=None,
        written_at=None,
        problems=({"kind": kind},),
    )


# ---------------------------------------------------------------------------
# Rendering and self-checks
# ---------------------------------------------------------------------------


def digest_metadata(
    *,
    day: str,
    digest_id: str,
    revision: int,
    day_boundary: str,
    inputs: list[dict[str, str]],
    written_by: dict[str, str] | None,
    written_at: str,
    descriptive: Mapping[str, Any] | None = None,
    related_entries: Sequence[str] | None = None,
) -> dict[str, Any]:
    """The exact front-matter mapping of one digest revision.

    Written in a deterministic order: ``schema_version`` and ``date`` are the
    serializer's own fields; the optional descriptive fields (only the keys
    the caller supplied, flat top-level, exactly as normalized) follow, where
    the shared serializer places them in its ``FIELD_ORDER``; the rest follow
    :data:`_DIGEST_KEY_ORDER`. ``written_by`` is omitted entirely when the
    caller supplied none. ``related_entries`` is omitted entirely when the
    caller supplied none or an empty list — an empty relation list is stored
    by omission, never as a key. With no descriptive fields and no relations
    the layout of the 10-field digest is unchanged.
    """
    values: dict[str, Any] = {
        "kind": DIGEST_KIND,
        "level": DIGEST_LEVEL,
        "id": digest_id,
        "revision": revision,
        "day_boundary": day_boundary,
        "inputs": [
            {"id": item["id"], "path": item["path"], "sha256": item["sha256"]} for item in inputs
        ],
    }
    if written_by is not None:
        values["written_by"] = dict(written_by)
    values["written_at"] = written_at
    metadata: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "date": day}
    if descriptive:
        for key, value in descriptive.items():
            metadata[key] = value
    if related_entries:
        metadata["related_entries"] = list(related_entries)
    for key in _DIGEST_KEY_ORDER:
        if key in values:
            metadata[key] = values[key]
    return metadata


def render_digest(metadata: Mapping[str, Any], body: str) -> bytes:
    """The exact bytes of one digest file: block, blank line, body, newline."""
    normalised_body = normalize_lf(body).strip()
    return (format_frontmatter(dict(metadata)) + "\n\n" + normalised_body + "\n").encode("utf-8")


def verify_rendered_digest(new_bytes: bytes, metadata: Mapping[str, Any], body: str) -> str | None:
    """Read the outgoing bytes back; ``None`` when they are the intended digest.

    Otherwise a reason for ``E0202``: the block must split, be byte-identical
    to the block rendered from ``metadata``, read back type-sensitively as
    exactly that mapping, and present the intended body.
    """
    split = split_journal_bytes(new_bytes)
    if split is None:
        return "no_frontmatter_block"
    if split.frontmatter_block != render_frontmatter_block(metadata):
        return "not_round_trippable"
    try:
        decoded = new_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return "not_round_trippable"
    parsed_metadata, parsed_body = parse_frontmatter(decoded)
    if not same_value(parsed_metadata, rewrite_form(dict(metadata))):
        return "not_round_trippable"
    if parsed_body != normalize_lf(body).strip():
        return "not_round_trippable"
    return None


def closed_key_violations(metadata: Mapping[str, Any]) -> list[str]:
    """Front-matter keys a day digest must not carry."""
    return sorted(str(key) for key in metadata if key not in DIGEST_FIELDS)


# ---------------------------------------------------------------------------
# Envelopes
# ---------------------------------------------------------------------------


def success_envelope(payload: Mapping[str, Any]) -> dict[str, Any]:
    """One success envelope: tool fields, ``error: null``, one version string."""
    envelope: dict[str, Any] = {"success": True, "schema_version": DIGEST_SCHEMA_VERSION}
    envelope.update(payload)
    envelope["error"] = None
    return envelope


def error_envelope(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    suggestion: str | None = None,
) -> dict[str, Any]:
    """One error envelope carrying the shared schema version."""
    error = LifeIndexError(code, message, details, suggestion).to_json()
    return {
        "success": False,
        "schema_version": DIGEST_SCHEMA_VERSION,
        "error": error["error"],
    }


def side_effect(
    name: str,
    *,
    phase: str,
    status: SideEffectExecutionStatus,
    blocking: bool,
    reason: str | None = None,
) -> dict[str, Any]:
    """One machine-readable execution fact of a digest write."""
    record: dict[str, Any] = {
        "name": name,
        "phase": phase,
        "status": status,
        "blocking": blocking,
    }
    if reason is not None:
        record["reason"] = reason
    return record


def search_exclusion_side_effect() -> dict[str, Any]:
    """The one ``search_index`` record every digest write reports."""
    return side_effect(
        "search_index",
        phase="post_commit",
        status=SideEffectExecutionStatus.SKIPPED,
        blocking=False,
        reason=_SEARCH_EXCLUSION_REASON,
    )


# Recovery for a failed relation projection: the digest is committed, so the
# relations are rebuildable derived state.
RELATION_SYNC_RECOVERY_STRATEGY = "life-index index --rebuild"


def sync_digest_relations_side_effect(
    rel_path: str, related_entries: Sequence[str]
) -> dict[str, Any]:
    """One ``metadata_relations`` ``post_commit`` record of a committed digest.

    Runs outside the journals lock: opens the metadata cache and atomically
    replaces this digest's outgoing relation rows (``replace_entry_relations``).
    A failure is recorded, never raised — the digest itself is already
    committed, and the recovery strategy is ``life-index index --rebuild``.
    """
    from ..lib.metadata_cache import init_metadata_cache, replace_entry_relations

    try:
        conn = init_metadata_cache()
        try:
            replace_entry_relations(conn, rel_path, list(related_entries))
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - the projection must never raise past this point
        record = side_effect(
            "metadata_relations",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
        )
        record["error"] = str(exc)
        record["recovery_strategy"] = RELATION_SYNC_RECOVERY_STRATEGY
        return record
    return side_effect(
        "metadata_relations",
        phase="post_commit",
        status=SideEffectExecutionStatus.COMPLETE,
        blocking=False,
    )


def publish_create_only(temp_path: Path, final_path: Path) -> None:
    """Publish staged bytes via a hard link; fail if the name already exists."""
    os.link(temp_path, final_path)


def publish_replace(temp_path: Path, final_path: Path) -> None:
    """Atomically replace an existing digest with the staged bytes."""
    replace_with_retry(temp_path, final_path)


__all__ = [
    "DIGEST_KIND",
    "DIGEST_LEVEL",
    "DigestFile",
    "DigestFileReadError",
    "InvalidDigestInput",
    "NO_PREVIOUS_REVISION",
    "RELATION_SYNC_RECOVERY_STRATEGY",
    "closed_key_violations",
    "digest_day",
    "digest_filename",
    "digest_metadata",
    "digest_month_dir",
    "digest_month_parts",
    "digest_path",
    "digest_problems",
    "error_envelope",
    "publish_create_only",
    "publish_replace",
    "parse_calendar_day",
    "read_digest_bytes",
    "read_digest_file",
    "rel_path_of",
    "render_digest",
    "search_exclusion_side_effect",
    "side_effect",
    "success_envelope",
    "sync_digest_relations_side_effect",
    "verify_rendered_digest",
]
