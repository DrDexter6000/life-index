"""``digest write``: publish one day digest, atomically and only from today's view.

Everything that reads the existing digest or the day happens **inside** the
journals lock, in this order: parse and shape-validate the payload, take the
lock, read the existing digest file once, replay test, preconditions against
that file, re-read the day and compare it with the snapshot the caller echoed
back, check the claimed quotes, render and self-check the outgoing bytes,
publish. The day is read under the natural-day boundary ``00:00`` for a first
write and under the existing digest's own stored ``day_boundary`` for a
rewrite or a replay. A check made outside the lock proves nothing about
what is replaced inside it, and a replay therefore takes the lock too (it is
cheap).

The stored form and the validation rules are owned by ``docs/ARCHITECTURE.md``;
this module owns the transaction. Two promises shape it:

- a digest is never written from a day the tool cannot see completely
  (``E0900``) or that no longer matches the snapshot (``E0901``);
- a claimed quote must exist verbatim in the cited fragment's own words
  (``E0904``); a blockquote that is not a claim is ordinary Markdown and is
  reported in ``unchecked_blockquotes`` instead.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ..lib.config import (
    DEFAULT_DAY_BOUNDARY,
    DayBoundaryConfigError,
    canonical_day_boundary,
)
from ..lib.entry_id import is_valid_entry_id, new_entry_id
from ..lib.errors import ErrorCode
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from ..lib.frontmatter import frontmatter_rewrite_blocker
from ..lib.help_fields import FieldHelp
from ..lib.journal_files import classify_entry_kind
from ..lib.journal_rewrite import normalize_lf
from ..lib.quote_check import quote_in_original
from ..lib.revisions import (
    DigestRevisionConflict,
    digest_revision_path,
    publish_digest_revision,
)
from ..lib.schema import (
    DIGEST_INPUT_PATH_RE,
    DIGEST_LIST_DESCRIPTIVE_FIELDS,
    DIGEST_RELATED_ENTRIES_MAX,
    DIGEST_SCALAR_DESCRIPTIVE_FIELDS,
    VALID_TOPICS,
    digest_self_relation_path,
    validate_canonical_relation_target,
)
from ..lib.search_config import FILE_LOCK_TIMEOUT_DEFAULT
from ..lib.staging import fsync_directory, stage_bytes, unlink_quietly
from ..lib.timing import Timer
from ..lib.workflow_signals import (
    SideEffectExecutionStatus,
    derive_write_statuses,
)
from .files import (
    NO_PREVIOUS_REVISION,
    DigestFile,
    DigestFileReadError,
    InvalidDigestInput,
    closed_key_violations,
    digest_metadata,
    digest_month_dir,
    digest_month_parts,
    digest_path,
    error_envelope,
    parse_calendar_day,
    publish_create_only,
    publish_replace,
    read_digest_file,
    rel_path_of,
    render_digest,
    search_exclusion_side_effect,
    side_effect,
    success_envelope,
    sync_digest_relations_side_effect,
    verify_rendered_digest,
)
from .prepare import (
    DaySnapshot,
    FragmentInput,
    day_differences,
    scan_day,
    scan_day_digest_conflicts,
)
from .quotes import QuoteParse, parse_quotes, resolve_marker

# The payload's own keys and the `digest write --help` field table share one
# source (tools/lib/help_fields.py): the accepted key sets are derived from the
# table and the help renders the same table, so a field changed in one place
# moves the other. Everything else is refused by name.
_WRITTEN_BY_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp("persona", "string", "1-3 together", "one non-blank line"),
    FieldHelp("harness", "string", "1-3 together", "one non-blank line"),
    FieldHelp("model", "string", "1-3 together", "one non-blank line"),
)
_WRITTEN_BY_KEYS = frozenset(field.name for field in _WRITTEN_BY_FIELDS)
_SNAPSHOT_INPUT_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp("id", "string", "required", "32 lowercase hex: the fragment's id"),
    FieldHelp("path", "string", "required", "the fragment's rel_path"),
    FieldHelp("sha256", "string", "required", "64 lowercase hex: that read's fingerprint"),
)
_SNAPSHOT_INPUT_KEYS = frozenset(field.name for field in _SNAPSHOT_INPUT_FIELDS)
_SNAPSHOT_EXISTING_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp("id", "string", "required", "the existing digest's id"),
    FieldHelp("revision", "integer", "required", ">= 1"),
    FieldHelp("file_sha256", "string", "required", "64 lowercase hex"),
)
_SNAPSHOT_EXISTING_KEYS = frozenset(field.name for field in _SNAPSHOT_EXISTING_FIELDS)
_SNAPSHOT_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp(
        "complete",
        "boolean",
        "required",
        "must be true; false sends the caller back to digest prepare",
    ),
    FieldHelp("day_boundary", "string", "required", "HH:MM exactly as prepare reported it"),
    FieldHelp(
        "inputs",
        "array",
        "required, non-empty",
        "one entry per fragment of the day, from prepare",
        _SNAPSHOT_INPUT_FIELDS,
    ),
    FieldHelp(
        "existing",
        "object or null",
        "required",
        "the day's digest at prepare time; null exactly for a first write",
        _SNAPSHOT_EXISTING_FIELDS,
    ),
)
_SNAPSHOT_KEYS = frozenset(field.name for field in _SNAPSHOT_FIELDS)

# The optional day-level descriptive fields (CHARTER v1.19.0 Revision 19):
# flat top-level payload keys, stored verbatim as flat front-matter keys. A
# request carrying any of them must also carry written_by. Omitting one on a
# rewrite removes it: the payload always describes the whole new revision.
_DESCRIPTIVE_TOPIC_RULE = (
    "one valid topic or a non-empty list of them" f" ({'/'.join(sorted(VALID_TOPICS))})"
)
_DESCRIPTIVE_SCALAR_FIELDS: tuple[FieldHelp, ...] = tuple(
    FieldHelp(name, "string", "optional", "one non-empty single-line string")
    for name in DIGEST_SCALAR_DESCRIPTIVE_FIELDS
)
_DESCRIPTIVE_LIST_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp("topic", "string or array", "optional", _DESCRIPTIVE_TOPIC_RULE),
    FieldHelp("mood", "array", "optional", "non-empty list of non-empty single-line strings"),
    FieldHelp("tags", "array", "optional", "non-empty list of non-empty single-line strings"),
    FieldHelp("people", "array", "optional", "non-empty list of non-empty single-line strings"),
)

_RELATED_ENTRIES_RULE = (
    "canonical live paths to link"
    " (Journals/YYYY/MM/life-index_YYYY-MM-DD_N.md or digest_YYYY-MM-DD.md,"
    f" max {DIGEST_RELATED_ENTRIES_MAX}); omit the key on a rewrite to keep"
    " the stored links, send [] to clear them"
)

DIGEST_WRITE_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp("date", "string", "required", "the digest's day, YYYY-MM-DD"),
    FieldHelp(
        "body", "string", "required", "the Markdown narrative; LF endings, trimmed non-empty"
    ),
    *_DESCRIPTIVE_SCALAR_FIELDS,
    *_DESCRIPTIVE_LIST_FIELDS,
    FieldHelp("related_entries", "array", "optional", _RELATED_ENTRIES_RULE),
    FieldHelp(
        "written_by",
        "object",
        "optional; required with any descriptive field",
        "who wrote it; the field is omitted entirely when absent",
        _WRITTEN_BY_FIELDS,
    ),
    FieldHelp(
        "snapshot",
        "object",
        "required",
        "the digest prepare snapshot echoed back unchanged",
        _SNAPSHOT_FIELDS,
    ),
)
_ALLOWED_TOP_LEVEL = frozenset(field.name for field in DIGEST_WRITE_FIELDS)
# Keys the tool writes; a caller that sends one is refused, never silently obeyed.
_RESERVED_KEYS = frozenset(
    {"id", "revision", "kind", "level", "schema_version", "inputs", "written_at"}
)
_RESERVED_WRITTEN_BY_KEYS = frozenset({"note"})

_WRITTEN_BY_THE_TOOL = "written by the tool: a caller never supplies it in a digest write payload"


@dataclass(frozen=True)
class WriteRequest:
    """One shape-validated ``digest write`` request.

    ``descriptive`` is the normalized mapping of the optional descriptive
    fields the caller supplied (absent keys omitted, ``topic`` normalized to
    ``list[str]``, scalars trimmed): the exact shape serialized to the stored
    frontmatter, replay-compared, and never re-derived.

    ``related_entries`` is the three-state structural relation list:
    ``None`` (key omitted) preserves the existing digest's stored links on a
    rewrite, an explicit list replaces them, and an empty tuple clears them
    (stored by omission).
    """

    day: str
    body: str
    written_by: dict[str, str] | None
    descriptive: dict[str, Any]
    related_entries: tuple[str, ...] | None
    snapshot_day_boundary: str
    snapshot_inputs: tuple[dict[str, str], ...]
    snapshot_existing: dict[str, Any] | None


@dataclass(frozen=True)
class QuoteCheck:
    """The claimed-quote verdict of one body against one day's inputs."""

    quoted_ids: list[str]
    fragments_not_quoted: list[dict[str, Any]]
    refusal: dict[str, Any] | None


@dataclass(frozen=True)
class WriteOutcome:
    """The rendered bytes and the identity of the revision about to be written."""

    digest_id: str
    revision: int
    written_at: str
    metadata: dict[str, Any]
    new_bytes: bytes
    revision_rel_path: str | None


# ---------------------------------------------------------------------------
# Payload validation (shapes only, no filesystem access)
# ---------------------------------------------------------------------------


def _invalid(message: str, details: dict[str, Any]) -> InvalidDigestInput:
    return InvalidDigestInput(message, details)


def _validate_body(value: Any) -> str:
    if not isinstance(value, str):
        raise _invalid("body must be a string", {"field": "body", "value": value})
    body = normalize_lf(value).strip()
    if not body:
        raise _invalid(
            "body is empty after trimming; a digest carries the day's narrative",
            {"field": "body", "value": value},
        )
    return body


def _validate_written_by(value: Any) -> dict[str, str] | None:
    """1-3 keys of persona/harness/model, each one non-blank line."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _invalid("written_by must be a JSON object", {"field": "written_by", "value": value})
    reserved = sorted(str(key) for key in value if str(key) in _RESERVED_WRITTEN_BY_KEYS)
    if reserved:
        raise _invalid(
            _WRITTEN_BY_THE_TOOL, {"field": f"written_by.{reserved[0]}", "reason": "reserved"}
        )
    unknown = sorted(str(key) for key in value if str(key) not in _WRITTEN_BY_KEYS)
    if unknown:
        raise _invalid(
            f"unknown written_by key(s): {', '.join(unknown)}",
            {"field": f"written_by.{unknown[0]}", "unknown_keys": unknown},
        )
    if not 1 <= len(value) <= 3:
        raise _invalid(
            "written_by must carry between 1 and 3 keys",
            {"field": "written_by", "value": sorted(str(key) for key in value)},
        )
    written_by: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(item, str):
            raise _invalid(
                f"written_by.{key} must be a string",
                {"field": f"written_by.{key}", "value": item},
            )
        text = normalize_lf(item).strip()
        if not text or "\n" in text:
            raise _invalid(
                f"written_by.{key} must be one non-blank line of text",
                {"field": f"written_by.{key}", "value": item},
            )
        written_by[str(key)] = text
    return written_by


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(char in "0123456789abcdef" for char in value)


# ---------------------------------------------------------------------------
# Optional descriptive fields (flat payload keys, CHARTER v1.19.0 Revision 19)
# ---------------------------------------------------------------------------


def _validate_descriptive_scalar(field: str, value: Any) -> str:
    """One non-empty single-line string, trimmed; otherwise ``E0001``."""
    if not isinstance(value, str):
        raise _invalid(f"{field} must be a string", {"field": field, "value": value})
    text = normalize_lf(value).strip()
    if not text:
        raise _invalid(
            f"{field} is empty after trimming; omit the field instead",
            {"field": field, "value": value},
        )
    if "\n" in text:
        raise _invalid(
            f"{field} must be one non-empty single line of text",
            {"field": field, "value": value},
        )
    return text


def _validate_descriptive_list(field: str, value: Any) -> list[str]:
    """A non-empty ``list[str]`` of non-empty single-line items, trimmed.

    A bare string is refused (never accepted as a one-item list): the shared
    serializer would split a stored string on commas when rewriting, so
    accepting it here could turn one retry into a replay drift.
    """
    if not isinstance(value, list):
        raise _invalid(
            f"{field} must be a list of strings; a bare string is refused",
            {"field": field, "value": value},
        )
    if not value:
        raise _invalid(
            f"{field} must be a non-empty list; omit the field instead",
            {"field": field, "reason": "empty_list"},
        )
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise _invalid(
                f"{field}[{index}] must be a string",
                {"field": f"{field}[{index}]", "value": item},
            )
        text = normalize_lf(item).strip()
        if not text:
            raise _invalid(
                f"{field}[{index}] is empty after trimming; omit the field instead",
                {"field": f"{field}[{index}]", "value": item},
            )
        if "\n" in text:
            raise _invalid(
                f"{field}[{index}] must be one non-empty single line of text",
                {"field": f"{field}[{index}]", "value": item},
            )
        items.append(text)
    return items


def _validate_topic(value: Any) -> list[str]:
    """A valid topic (string or non-empty list), normalized to ``list[str]``.

    Order is preserved and every item must belong to ``VALID_TOPICS``; the
    normalized list is what the request stores, replay-compares and serializes,
    so the three shapes can never disagree.
    """
    if isinstance(value, str):
        items = [_validate_descriptive_scalar("topic", value)]
    elif isinstance(value, list):
        items = _validate_descriptive_list("topic", value)
    else:
        raise _invalid(
            "topic must be one valid topic string or a non-empty list of them",
            {"field": "topic", "value": value},
        )
    for index, item in enumerate(items):
        if item not in VALID_TOPICS:
            raise _invalid(
                f"topic[{index}] is not a valid topic: {item}",
                {
                    "field": f"topic[{index}]",
                    "value": item,
                    "valid_topics": sorted(VALID_TOPICS),
                },
            )
    return items


def _validate_descriptive(data: dict[str, Any]) -> dict[str, Any]:
    """The normalized descriptive fields one payload supplies (present keys only)."""
    descriptive: dict[str, Any] = {}
    for field in DIGEST_SCALAR_DESCRIPTIVE_FIELDS:
        if field in data:
            descriptive[field] = _validate_descriptive_scalar(field, data[field])
    if "topic" in data:
        descriptive["topic"] = _validate_topic(data["topic"])
    for field in DIGEST_LIST_DESCRIPTIVE_FIELDS:
        if field != "topic" and field in data:
            descriptive[field] = _validate_descriptive_list(field, data[field])
    return descriptive


def _validate_related_entries(value: Any, day: str) -> tuple[str, ...] | None:
    """The three-state ``related_entries`` payload field.

    Absent (``None``) preserves the existing digest's stored links on a
    rewrite; an explicit list replaces it, and every item must be a canonical
    live relation target (:func:`validate_canonical_relation_target`) — at
    most :data:`DIGEST_RELATED_ENTRIES_MAX`, no duplicates, and never the
    digest's own canonical path. An empty list clears the links (stored by
    omission). This is a structural field, not a descriptive one: it never
    requires ``written_by``.
    """
    if value is None:
        return None
    if not isinstance(value, list):
        raise _invalid(
            "related_entries must be a list of canonical relation target paths;"
            " omit the key to keep the stored links on a rewrite",
            {"field": "related_entries", "value": value},
        )
    items: list[str] = []
    seen: set[str] = set()
    self_path = digest_self_relation_path(day)
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise _invalid(
                f"related_entries[{index}] must be a string",
                {"field": f"related_entries[{index}]", "value": item},
            )
        problem = validate_canonical_relation_target(item)
        if problem is not None:
            raise _invalid(
                f"related_entries[{index}] {problem}",
                {"field": f"related_entries[{index}]", "value": item},
            )
        if item == self_path:
            raise _invalid(
                f"related_entries[{index}] is this digest's own path;"
                " a digest must not link to itself",
                {"field": f"related_entries[{index}]", "value": item},
            )
        if item in seen:
            raise _invalid(
                f"related_entries[{index}] is listed twice: {item}",
                {"field": "related_entries", "reason": "duplicate_path", "path": item},
            )
        seen.add(item)
        items.append(item)
    if len(items) > DIGEST_RELATED_ENTRIES_MAX:
        raise _invalid(
            f"related_entries allows at most {DIGEST_RELATED_ENTRIES_MAX} items",
            {"field": "related_entries", "reason": "too_many", "count": len(items)},
        )
    return tuple(items)


def _validate_snapshot_inputs(value: Any) -> tuple[dict[str, str], ...]:
    if not isinstance(value, list):
        raise _invalid(
            "snapshot.inputs must be a list", {"field": "snapshot.inputs", "value": value}
        )
    if not value:
        raise _invalid(
            "snapshot.inputs is empty; a day digest requires at least one fragment",
            {"field": "snapshot.inputs", "reason": "empty_inputs"},
        )
    inputs: list[dict[str, str]] = []
    seen_paths: set[str] = set()
    for index, item in enumerate(value):
        field = f"snapshot.inputs[{index}]"
        if not isinstance(item, dict):
            raise _invalid(f"{field} must be a JSON object", {"field": field, "value": item})
        unknown = sorted(str(key) for key in item if str(key) not in _SNAPSHOT_INPUT_KEYS)
        if unknown:
            raise _invalid(
                f"unknown {field} key(s): {', '.join(unknown)}",
                {"field": f"{field}.{unknown[0]}", "unknown_keys": unknown},
            )
        missing = sorted(_SNAPSHOT_INPUT_KEYS - {str(key) for key in item})
        if missing:
            raise _invalid(f"{field}.{missing[0]} is required", {"field": f"{field}.{missing[0]}"})
        if not is_valid_entry_id(item["id"]):
            raise _invalid(
                f"{field}.id must be 32 lowercase hexadecimal characters",
                {"field": f"{field}.id", "value": item["id"]},
            )
        path = item["path"]
        if not isinstance(path, str) or not DIGEST_INPUT_PATH_RE.match(path):
            raise _invalid(
                f"{field}.path must be a fragment rel_path"
                " (Journals/YYYY/MM/life-index_YYYY-MM-DD_N.md)",
                {"field": f"{field}.path", "value": path},
            )
        sha256 = item["sha256"]
        if not isinstance(sha256, str) or not _is_sha256(sha256):
            raise _invalid(
                f"{field}.sha256 must be 64 lowercase hexadecimal characters",
                {"field": f"{field}.sha256", "value": sha256},
            )
        if path in seen_paths:
            raise _invalid(
                f"{field}.path is listed twice: {path}",
                {"field": "snapshot.inputs", "reason": "duplicate_path", "path": path},
            )
        seen_paths.add(path)
        inputs.append({"id": item["id"], "path": path, "sha256": sha256})
    return tuple(inputs)


def _validate_snapshot_existing(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _invalid(
            "snapshot.existing must be an object or null",
            {"field": "snapshot.existing", "value": value},
        )
    unknown = sorted(str(key) for key in value if str(key) not in _SNAPSHOT_EXISTING_KEYS)
    if unknown:
        raise _invalid(
            f"unknown snapshot.existing key(s): {', '.join(unknown)}",
            {"field": f"snapshot.existing.{unknown[0]}", "unknown_keys": unknown},
        )
    missing = sorted(_SNAPSHOT_EXISTING_KEYS - {str(key) for key in value})
    if missing:
        raise _invalid(
            f"snapshot.existing.{missing[0]} is required",
            {"field": f"snapshot.existing.{missing[0]}"},
        )
    if not is_valid_entry_id(value["id"]):
        raise _invalid(
            "snapshot.existing.id must be 32 lowercase hexadecimal characters",
            {"field": "snapshot.existing.id", "value": value["id"]},
        )
    revision = value["revision"]
    if type(revision) is not int or revision < 1:
        raise _invalid(
            "snapshot.existing.revision must be an integer ≥ 1",
            {"field": "snapshot.existing.revision", "value": revision},
        )
    file_sha256 = value["file_sha256"]
    if not isinstance(file_sha256, str) or not _is_sha256(file_sha256):
        raise _invalid(
            "snapshot.existing.file_sha256 must be 64 lowercase hexadecimal characters",
            {"field": "snapshot.existing.file_sha256", "value": file_sha256},
        )
    return {"id": value["id"], "revision": revision, "file_sha256": file_sha256}


def _validate_snapshot(
    value: Any,
) -> tuple[str, tuple[dict[str, str], ...], dict[str, Any] | None]:
    if not isinstance(value, dict):
        raise _invalid("snapshot is required and must be an object", {"field": "snapshot"})
    unknown = sorted(str(key) for key in value if str(key) not in _SNAPSHOT_KEYS)
    if unknown:
        raise _invalid(
            f"unknown snapshot key(s): {', '.join(unknown)}",
            {"field": f"snapshot.{unknown[0]}", "unknown_keys": unknown},
        )
    missing = sorted(_SNAPSHOT_KEYS - {str(key) for key in value})
    if missing:
        raise _invalid(f"snapshot.{missing[0]} is required", {"field": f"snapshot.{missing[0]}"})
    complete = value["complete"]
    if not isinstance(complete, bool):
        raise _invalid(
            "snapshot.complete must be a boolean",
            {"field": "snapshot.complete", "value": complete},
        )
    if not complete:
        raise _invalid(
            "snapshot.complete is false; run digest prepare again",
            {
                "field": "snapshot.complete",
                "reason": "incomplete_snapshot",
                "message": "run digest prepare again",
            },
        )
    try:
        boundary = canonical_day_boundary(value["day_boundary"])
    except DayBoundaryConfigError as exc:
        raise _invalid(
            "snapshot.day_boundary must be a canonical HH:MM time",
            {"field": "snapshot.day_boundary", "value": exc.value},
        ) from exc
    return (
        boundary,
        _validate_snapshot_inputs(value["inputs"]),
        _validate_snapshot_existing(value["existing"]),
    )


def validate_request(data: Any) -> WriteRequest:
    """Validate one ``digest write`` payload; raises :class:`InvalidDigestInput`."""
    if not isinstance(data, dict):
        raise _invalid("digest write input must be a JSON object", {"field": "payload"})
    unknown = sorted(str(key) for key in data if str(key) not in _ALLOWED_TOP_LEVEL)
    reserved = [key for key in unknown if key in _RESERVED_KEYS]
    if reserved:
        raise _invalid(_WRITTEN_BY_THE_TOOL, {"field": reserved[0], "reason": "reserved"})
    if unknown:
        raise _invalid(
            f"unknown input key(s): {', '.join(unknown)}",
            {"unknown_keys": unknown, "field": unknown[0]},
        )
    if "date" not in data:
        raise _invalid("date is required", {"field": "date", "value": None})
    day = parse_calendar_day(data["date"])
    if "body" not in data:
        raise _invalid("body is required", {"field": "body", "value": None})
    body = _validate_body(data["body"])
    written_by = _validate_written_by(data.get("written_by"))
    descriptive = _validate_descriptive(data)
    if descriptive and written_by is None:
        raise _invalid(
            "a digest carrying descriptive fields must be attributed:"
            " written_by is required when any of"
            " title/abstract/location/weather/project/topic/mood/tags/people is supplied",
            {
                "field": "written_by",
                "reason": "descriptive_fields_require_written_by",
                "descriptive_fields": sorted(descriptive),
            },
        )
    if "snapshot" not in data:
        raise _invalid("snapshot is required", {"field": "snapshot"})
    boundary, inputs, existing = _validate_snapshot(data["snapshot"])
    related_entries = _validate_related_entries(data.get("related_entries"), day)
    return WriteRequest(
        day=day,
        body=body,
        written_by=written_by,
        descriptive=descriptive,
        related_entries=related_entries,
        snapshot_day_boundary=boundary,
        snapshot_inputs=inputs,
        snapshot_existing=existing,
    )


# ---------------------------------------------------------------------------
# Quote claims
# ---------------------------------------------------------------------------


def check_quote_claims(parse: QuoteParse, inputs: tuple[FragmentInput, ...]) -> QuoteCheck:
    """Resolve and verify every claimed quote of one body against the day.

    A valid marker a reader would see inside a quote the parser did not model
    (a blockquote nested in a list item, or a lazy continuation) is refused
    first: the tool would otherwise store a sourced quote it never checked.
    Then, per claim, the documented order: the marker must name exactly one
    input (``source_unknown`` / ``source_ambiguous``), the quote must carry text
    (``quote_empty``), and it must occur verbatim in that fragment's original
    text (``quote_not_found``).
    """
    if parse.misplaced_markers:
        outside = parse.misplaced_markers[0]
        return QuoteCheck(
            [],
            [],
            {
                "reason": "marker_outside_quote",
                "marker": outside.marker,
                "body_line": outside.body_line,
            },
        )
    input_ids = [str(item.digest_id) for item in inputs]
    by_id = {str(item.digest_id): item for item in inputs}
    quoted_ids: list[str] = []
    for block in parse.quotes:
        marker = block.marker
        if marker is None:  # pragma: no cover - quotes only carries claims
            continue
        matches = resolve_marker(marker, input_ids)
        if not matches:
            return QuoteCheck(
                quoted_ids,
                [],
                {
                    "reason": "source_unknown",
                    "marker": marker,
                    "body_line": block.body_line,
                    "quote": block.quote,
                    "input_ids": input_ids,
                },
            )
        if len(matches) > 1:
            return QuoteCheck(
                quoted_ids,
                [],
                {
                    "reason": "source_ambiguous",
                    "marker": marker,
                    "body_line": block.body_line,
                    "quote": block.quote,
                    "candidates": matches,
                },
            )
        if not block.quote:
            return QuoteCheck(
                quoted_ids,
                [],
                {"reason": "quote_empty", "marker": marker, "body_line": block.body_line},
            )
        target = by_id[matches[0]]
        if not quote_in_original(block.quote, target.metadata, target.body):
            return QuoteCheck(
                quoted_ids,
                [],
                {
                    "reason": "quote_not_found",
                    "marker": marker,
                    "body_line": block.body_line,
                    "quote": block.quote,
                    "path": target.rel_path,
                },
            )
        if matches[0] not in quoted_ids:
            quoted_ids.append(matches[0])
    # Report in day order (the order of the written ``inputs``), not in body order.
    quoted = set(quoted_ids)
    quoted_ids = [str(item.digest_id) for item in inputs if str(item.digest_id) in quoted]
    fragments_not_quoted = [
        {"id": item.digest_id, "path": item.rel_path}
        for item in inputs
        if str(item.digest_id) not in quoted
    ]
    return QuoteCheck(quoted_ids, fragments_not_quoted, None)


def claim_report(
    parse: QuoteParse, inputs: tuple[Mapping[str, Any], ...]
) -> tuple[list[str], list[dict[str, Any]]]:
    """``(quoted_ids, fragments_not_quoted)`` of an already accepted body."""
    input_ids = [str(item["id"]) for item in inputs]
    quoted_ids: list[str] = []
    for block in parse.quotes:
        marker = block.marker
        if marker is None:  # pragma: no cover - quotes only carries claims
            continue
        matches = resolve_marker(marker, input_ids)
        if len(matches) == 1 and matches[0] not in quoted_ids:
            quoted_ids.append(matches[0])
    quoted = set(quoted_ids)
    quoted_ids = [str(item["id"]) for item in inputs if str(item["id"]) in quoted]
    fragments_not_quoted = [
        {"id": item["id"], "path": item["path"]} for item in inputs if str(item["id"]) not in quoted
    ]
    return quoted_ids, fragments_not_quoted


# ---------------------------------------------------------------------------
# Replay and preconditions
# ---------------------------------------------------------------------------


def _stored_input_triples(digest: DigestFile) -> set[tuple[Any, Any, Any]]:
    return {(item.get("path"), item.get("id"), item.get("sha256")) for item in digest.inputs}


def effective_related_entries(
    request: WriteRequest, existing: DigestFile | None
) -> tuple[str, ...]:
    """The final ``related_entries`` this request stores.

    Three states: a payload that omits the key preserves the existing digest's
    stored links (empty on a first write), an explicit list replaces them, and
    an empty list clears them.
    """
    if request.related_entries is not None:
        return tuple(request.related_entries)
    if existing is None:
        return ()
    return tuple(existing.related_entries)


def is_replay(request: WriteRequest, existing: DigestFile | None, day_boundary: str) -> bool:
    """Whether this exact request is what the existing digest already stores.

    The optional descriptive fields are part of the comparison: a pure
    metadata edit (say, a corrected ``mood`` over an otherwise identical
    request) is a new revision, never an idempotent replay. The effective
    ``related_entries`` are compared too, so a request that changes only the
    relation list is a new revision, while an identical retry (including one
    that omits the key over stored links) stays a replay.
    """
    if existing is None:
        return False
    if existing.date != request.day:
        return False
    requested = {(item["path"], item["id"], item["sha256"]) for item in request.snapshot_inputs}
    if _stored_input_triples(existing) != requested:
        return False
    if existing.day_boundary != day_boundary or request.snapshot_day_boundary != day_boundary:
        return False
    if (existing.written_by or None) != request.written_by:
        return False
    if existing.descriptive != request.descriptive:
        return False
    if tuple(existing.related_entries) != effective_related_entries(request, existing):
        return False
    if existing.body != request.body:
        return False
    expected_revision = (
        1 if request.snapshot_existing is None else request.snapshot_existing["revision"] + 1
    )
    if existing.revision != expected_revision:
        return False
    if request.snapshot_existing is not None and existing.id != request.snapshot_existing["id"]:
        return False
    return True


def _precondition_refusal(
    request: WriteRequest, existing: DigestFile | None, rel_path: str
) -> dict[str, Any] | None:
    """E0902/E0903 refusals, checked in the documented order."""
    if existing is not None and request.snapshot_existing is None:
        return error_envelope(
            ErrorCode.DIGEST_ALREADY_EXISTS,
            "a day digest already exists for this day; nothing was overwritten",
            {
                "path": rel_path,
                "reason": "digest_already_exists",
                "current_revision": existing.revision,
                "current_id": existing.id,
            },
            "Read the existing digest and rewrite it, or run `digest prepare` again"
            " and send its snapshot.existing back",
        )
    if existing is None and request.snapshot_existing is not None:
        return _precondition_failed(
            rel_path,
            "digest_missing",
            {
                "id": request.snapshot_existing["id"],
                "revision": request.snapshot_existing["revision"],
                "file_sha256": request.snapshot_existing["file_sha256"],
            },
            {},
        )
    if existing is None or request.snapshot_existing is None:
        return None
    expected = request.snapshot_existing
    if existing.id != expected["id"]:
        return _precondition_failed(
            rel_path, "id_mismatch", {"id": expected["id"]}, {"id": existing.id}
        )
    if existing.revision != expected["revision"]:
        return _precondition_failed(
            rel_path,
            "revision_mismatch",
            {"revision": expected["revision"]},
            {"revision": existing.revision},
        )
    if existing.file_sha256 != expected["file_sha256"]:
        return _precondition_failed(
            rel_path,
            "file_changed",
            {"file_sha256": expected["file_sha256"]},
            {"file_sha256": existing.file_sha256},
        )
    return None


def _precondition_failed(
    rel_path: str,
    reason: str,
    expected: dict[str, Any],
    actual: dict[str, Any],
) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.DIGEST_PRECONDITION_FAILED,
        f"the existing day digest is not the revision this request expected ({reason})",
        {"path": rel_path, "reason": reason, "expected": expected, "actual": actual},
        "Run `digest prepare` again and send the snapshot it returns; nothing was written",
    )


# ---------------------------------------------------------------------------
# Snapshot comparison
# ---------------------------------------------------------------------------


def snapshot_differences(
    request: WriteRequest, snapshot: DaySnapshot, day_boundary: str
) -> list[dict[str, Any]]:
    """Every difference between the echoed snapshot and the day as it is now."""
    return day_differences(
        request.snapshot_inputs,
        snapshot,
        recorded_day_boundary=request.snapshot_day_boundary,
        current_day_boundary=day_boundary,
    )


def _covered_fragment_refusal(
    request: WriteRequest, snapshot: DaySnapshot
) -> dict[str, Any] | None:
    """Refuse an explicit relation list that links a raw fragment of this day.

    A raw ``fragment`` input is already covered by the digest narrative, so
    linking it as ``related_entries`` would double-count the same file. A
    same-day structured ``journal`` entry (a fragment-named file without the
    new-form fragment frontmatter) is allowed: it is the user's own separate
    entry. Only an explicit non-empty relation list is checked — an omitted
    key preserves whatever the previous revision stored.
    """
    if not request.related_entries:
        return None
    requested = set(request.related_entries)
    covered = [
        item.rel_path
        for item in snapshot.inputs
        if item.rel_path in requested
        and classify_entry_kind(item.path, item.metadata) == "fragment"
    ]
    if not covered:
        return None
    return error_envelope(
        ErrorCode.INVALID_INPUT,
        "related_entries must not link a raw fragment of this day:"
        " the digest already covers it (quote it in the body instead)",
        {
            "field": "related_entries",
            "reason": "covered_fragment",
            "paths": sorted(covered),
        },
        "Remove the day's raw fragments from related_entries; a structured"
        " journal entry of the same day is allowed; nothing was written",
    )


# ---------------------------------------------------------------------------
# Command entry
# ---------------------------------------------------------------------------


def write_digest(data: Any) -> dict[str, Any]:
    """``digest write``: publish one day digest or replay the stored one."""
    timer = Timer().start()
    try:
        request = validate_request(data)
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "fix the named field and retry; nothing was written",
        )
    try:
        with FileLock(get_journals_lock_path(), timeout=FILE_LOCK_TIMEOUT_DEFAULT):
            result = _write_locked(request, timer)
    except LockTimeoutError as exc:
        return error_envelope(
            ErrorCode.LOCK_TIMEOUT,
            f"无法获取写入锁，请稍后重试：{exc}",
            {
                "lock_path": str(get_journals_lock_path()),
                "timeout": FILE_LOCK_TIMEOUT_DEFAULT,
            },
            "等待几秒后重试，或检查是否有其他进程正在写入",
        )
    if result.get("success") and result.get("deduplicated") is False:
        # CHARTER v1.19.0 C3/D4: a committed digest write refreshes the
        # derived projections (monthly/yearly/root indexes, Index B, and the
        # outgoing relation rows) non-blockingly, outside the journals lock.
        # The digest itself is already committed; a refresh failure degrades
        # the outcome, never the write. An idempotent replay skips the
        # refresh entirely.
        result["side_effects"].extend(_post_commit_refresh_side_effects(request.day))
        stored_related = result.get("related_entries")
        if isinstance(stored_related, list):
            digest_rel_path = rel_path_of(digest_path(request.day))
            result["side_effects"].append(
                sync_digest_relations_side_effect(digest_rel_path, stored_related)
            )
        result.update(derive_write_statuses(result["side_effects"], needs_confirmation=False))
    timer.stop()
    result["metrics"] = timer.to_dict()
    return result


_REFRESH_RECOVERY_STRATEGIES = {
    "legacy_indices": "life-index generate-index --rebuild",
    "index_b": "life-index index-tree ensure --json",
}


def _refresh_error_message(result: Mapping[str, Any]) -> str:
    """One compact message out of a refresh result's error shape."""
    error = result.get("error")
    if isinstance(error, Mapping):
        message = error.get("message")
        if message:
            return str(message)
    return str(error) if error else "index refresh failed"


def _post_commit_refresh_side_effects(day: str) -> list[dict[str, Any]]:
    """The two non-blocking ``post_commit`` refresh records of a committed write.

    ``legacy_indices`` regenerates the digest month's monthly/yearly/root
    indexes; ``index_b`` incrementally refreshes the deterministic Index B
    navigation tree. Each record is ``complete`` or ``failed`` with its
    documented recovery strategy; neither can fail the committed write.
    """
    from ..write_journal import index_updater

    year_text, month_text = digest_month_parts(day)
    records: list[dict[str, Any]] = []

    try:
        index_update = index_updater.update_index(int(year_text), int(month_text))
    except Exception as exc:  # noqa: BLE001 - the refresh must never raise past this point
        index_update = {"success": False, "error": {"message": str(exc)}}
    if index_update.get("success"):
        records.append(
            side_effect(
                "legacy_indices",
                phase="post_commit",
                status=SideEffectExecutionStatus.COMPLETE,
                blocking=False,
            )
        )
    else:
        record = side_effect(
            "legacy_indices",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
        )
        record["error"] = _refresh_error_message(index_update)
        record["recovery_strategy"] = _REFRESH_RECOVERY_STRATEGIES["legacy_indices"]
        records.append(record)

    try:
        index_b = index_updater.refresh_index_b()
    except Exception as exc:  # noqa: BLE001 - the refresh must never raise past this point
        index_b = {"success": False, "error": {"message": str(exc)}}
    if index_b.get("success"):
        records.append(
            side_effect(
                "index_b",
                phase="post_commit",
                status=SideEffectExecutionStatus.COMPLETE,
                blocking=False,
            )
        )
    else:
        record = side_effect(
            "index_b",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
        )
        record["error"] = _refresh_error_message(index_b)
        record["recovery_strategy"] = _REFRESH_RECOVERY_STRATEGIES["index_b"]
        records.append(record)
    return records


def _write_locked(request: WriteRequest, timer: Timer) -> dict[str, Any]:
    """The whole digest transaction, inside the journals lock.

    The day is evaluated under the natural-day boundary ``00:00`` for a first
    write, and under the **existing digest's own stored** ``day_boundary`` for
    a rewrite or a replay — so a legacy digest neither falsely turns stale nor
    loses its idempotent replay.
    """
    target = digest_path(request.day)
    rel_path = rel_path_of(target)

    try:
        existing = read_digest_file(target) if target.exists() else None
    except DigestFileReadError as exc:
        return error_envelope(
            ErrorCode.WRITE_FAILED,
            "the existing day digest could not be read; nothing was written",
            {"path": rel_path, "os_error": str(exc)},
            "Report the unreadable file to the user; do not retry automatically",
        )
    if existing is not None and existing.problems:
        return _invalid_digest_envelope(rel_path, existing.problems)

    # A misplaced or duplicated day digest means the day's digest state is
    # undecidable: writing here would create or move a second digest file for
    # one day. Refused before anything else — including the replay check —
    # so a conflicted day can never be written, not even idempotently.
    conflict_scan = scan_day_digest_conflicts(request.day)
    if conflict_scan.conflicts:
        return _invalid_digest_envelope(rel_path, list(conflict_scan.conflicts))
    # A conflict scan that could not list every digest directory proves even
    # less: a misplaced digest may be hidden behind the unreadable directory
    # and reappear once it becomes readable. Fail closed before the replay
    # check and before publish — a replay, like a fresh write, must not be
    # answered from an archive view the tool could not fully see.
    if not conflict_scan.complete:
        return error_envelope(
            ErrorCode.DIGEST_SNAPSHOT_INCOMPLETE,
            "the day's digest conflict scan could not list the whole archive;"
            " nothing was written",
            {
                "date": request.day,
                "problems": [
                    {
                        "kind": "conflict_scan_incomplete",
                        "unreadable_paths": list(conflict_scan.unreadable_paths),
                    }
                ],
                "unreadable_paths": list(conflict_scan.unreadable_paths),
            },
            "Restore the named directory's readability and re-run `digest prepare`;"
            " a day whose digest files cannot be fully listed is unknown, not free"
            " to write, and no digest is published from a partial view",
        )

    if existing is not None:
        day_boundary = canonical_day_boundary(existing.day_boundary)
    else:
        day_boundary = DEFAULT_DAY_BOUNDARY

    if existing is not None and is_replay(request, existing, day_boundary):
        return _replay_envelope(request, existing)

    refusal = _precondition_refusal(request, existing, rel_path)
    if refusal is not None:
        return refusal

    with timer.measure("snapshot"):
        snapshot = scan_day(request.day, day_boundary)
    if not snapshot.complete:
        return error_envelope(
            ErrorCode.DIGEST_SNAPSHOT_INCOMPLETE,
            "the day's fragments cannot be snapshotted completely; nothing was written",
            {
                "date": request.day,
                "problems": [dict(problem) for problem in snapshot.problems],
                "unreadable_paths": list(snapshot.unreadable_paths),
            },
            "Fix the named fragment problem(s) and run `digest prepare` again;"
            " a fragment is never silently skipped",
        )

    differences = snapshot_differences(request, snapshot, day_boundary)
    if differences:
        return error_envelope(
            ErrorCode.DIGEST_SNAPSHOT_STALE,
            "the day no longer matches the snapshot this request echoed back;"
            " nothing was written",
            {"date": request.day, "differences": differences},
            "Run `digest prepare` again and rewrite the digest from its new snapshot",
        )

    coverage_refusal = _covered_fragment_refusal(request, snapshot)
    if coverage_refusal is not None:
        return coverage_refusal

    parse = parse_quotes(request.body)
    check = check_quote_claims(parse, snapshot.inputs)
    if check.refusal is not None:
        return error_envelope(
            ErrorCode.DIGEST_QUOTE_INVALID,
            _quote_refusal_message(check.refusal),
            check.refusal,
            "Quote the fragment's own words verbatim, or drop the source marker so the"
            " blockquote is ordinary Markdown; nothing was written",
        )

    prepared = _prepare_write(request, snapshot, existing, day_boundary)
    if isinstance(prepared, dict):
        return prepared
    return _publish(
        request=request,
        existing=existing,
        day_boundary=day_boundary,
        parse=parse,
        check=check,
        outcome=prepared,
        timer=timer,
    )


def _quote_refusal_message(refusal: Mapping[str, Any]) -> str:
    reason = str(refusal.get("reason"))
    if reason == "marker_outside_quote":
        return (
            "a source marker sits on a line a reader sees as a quote the tool cannot"
            " check (inside a list item, or a lazy continuation)"
        )
    if reason == "source_unknown":
        return "a quoted block cites a fragment id that is not an input of this day"
    if reason == "source_ambiguous":
        return "a quote marker matches more than one input; use a longer prefix"
    if reason == "quote_empty":
        return "a quoted block claims a source but carries no text"
    return "a claimed quote does not occur verbatim in the cited fragment's own words"


def _invalid_digest_envelope(rel_path: str, problems: Any) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.DIGEST_FILE_INVALID,
        "the existing digest file is not a readable day digest; it will not be rewritten",
        {"path": rel_path, "problems": [dict(problem) for problem in problems]},
        "Report the file and its problems to the user; do not retry or repair it" " automatically",
    )


def _prepare_write(
    request: WriteRequest,
    snapshot: DaySnapshot,
    existing: DigestFile | None,
    day_boundary: str,
) -> WriteOutcome | dict[str, Any]:
    """Render the outgoing digest and run every self-check before any publish."""
    target = digest_path(request.day)
    rel_path = rel_path_of(target)
    if existing is None:
        digest_id = new_entry_id()
        revision = 1
        revision_rel_path: str | None = None
    else:
        blocker = frontmatter_rewrite_blocker(existing.text)
        if blocker is not None:
            return error_envelope(
                ErrorCode.FRONTMATTER_INVALID,
                f"Frontmatter cannot be rewritten without loss: {blocker}",
                {"path": rel_path, "reason": blocker},
                "Leave the file unchanged and report the file and reason to the user;"
                " do not retry or repair it automatically",
            )
        violations = closed_key_violations(existing.metadata)
        if violations:
            return _invalid_digest_envelope(
                rel_path, [{"kind": "unexpected_fields", "fields": violations}]
            )
        digest_id = str(existing.id)
        revision = int(existing.revision) + 1
        revision_rel_path = rel_path_of(digest_revision_path(target, int(existing.revision)))

    written_at = datetime.now().astimezone().isoformat(timespec="seconds")
    metadata = digest_metadata(
        day=request.day,
        digest_id=digest_id,
        revision=revision,
        day_boundary=day_boundary,
        inputs=[item.to_stored_dict() for item in snapshot.inputs],
        written_by=request.written_by,
        written_at=written_at,
        descriptive=request.descriptive,
        related_entries=list(effective_related_entries(request, existing)),
    )
    new_bytes = render_digest(metadata, request.body)
    reason = verify_rendered_digest(new_bytes, metadata, request.body)
    if reason is not None:
        return error_envelope(
            ErrorCode.FRONTMATTER_INVALID,
            f"Frontmatter cannot be rewritten without loss: {reason}",
            {"path": rel_path, "reason": reason},
            "Report the failure to the user; nothing was written",
        )
    return WriteOutcome(
        digest_id=digest_id,
        revision=revision,
        written_at=written_at,
        metadata=metadata,
        new_bytes=new_bytes,
        revision_rel_path=revision_rel_path,
    )


def _publish(
    *,
    request: WriteRequest,
    existing: DigestFile | None,
    day_boundary: str,
    parse: QuoteParse,
    check: QuoteCheck,
    outcome: WriteOutcome,
    timer: Timer,
) -> dict[str, Any]:
    """Stage, publish and report one digest revision."""
    target = digest_path(request.day)
    rel_path = rel_path_of(target)
    month_dir = digest_month_dir(request.day)
    side_effects: list[dict[str, Any]] = []
    try:
        with timer.measure("stage"):
            temp_path = stage_bytes(month_dir, outcome.new_bytes)
        try:
            if existing is None:
                side_effects.append(
                    side_effect(
                        "revision_publish",
                        phase="commit",
                        status=SideEffectExecutionStatus.SKIPPED,
                        blocking=False,
                        reason=NO_PREVIOUS_REVISION,
                    )
                )
                with timer.measure("publish"):
                    try:
                        publish_create_only(temp_path, target)
                    except FileExistsError:
                        return _publish_collision_envelope(target)
            else:
                try:
                    publish_digest_revision(target, int(existing.revision), existing.raw)
                except DigestRevisionConflict as exc:
                    return _sidecar_conflict_envelope(rel_path, exc)
                side_effects.append(
                    side_effect(
                        "revision_publish",
                        phase="commit",
                        status=SideEffectExecutionStatus.COMPLETE,
                        blocking=True,
                    )
                )
                with timer.measure("publish"):
                    publish_replace(temp_path, target)
        finally:
            unlink_quietly(temp_path)
        side_effects.append(
            side_effect(
                "journal_commit",
                phase="commit",
                status=SideEffectExecutionStatus.COMPLETE,
                blocking=True,
            )
        )
        fsync_directory(month_dir)
    except OSError as exc:
        return error_envelope(
            ErrorCode.WRITE_FAILED,
            "the digest could not be published; nothing was replaced",
            {"path": rel_path, "os_error": str(exc)},
            "Resolve the filesystem error and retry `digest write` with the same"
            " snapshot; a stored revision is reused, never overwritten",
        )

    side_effects.append(search_exclusion_side_effect())
    return _success_envelope(
        request=request,
        outcome=outcome,
        day_boundary=day_boundary,
        parse=parse,
        check=check,
        side_effects=side_effects,
    )


def _publish_collision_envelope(target: Path) -> dict[str, Any]:
    """A digest appeared between the existence check and the create-only publish."""
    rel_path = rel_path_of(target)
    current_revision, current_id = _peek_existing_summary(target)
    return error_envelope(
        ErrorCode.DIGEST_ALREADY_EXISTS,
        "a day digest appeared while publishing; nothing was overwritten",
        {
            "path": rel_path,
            "reason": "publish_collision",
            "last_allocated_path": rel_path,
            "current_revision": current_revision,
            "current_id": current_id,
        },
        "Run `digest prepare` again and rewrite the digest from the new snapshot",
    )


def _peek_existing_summary(target: Path) -> tuple[Any, Any]:
    """Best-effort ``(revision, id)`` of a digest that just appeared."""
    try:
        appeared = read_digest_file(target)
    except (DigestFileReadError, OSError):
        return (None, None)
    return (appeared.revision, appeared.id)


def _sidecar_conflict_envelope(rel_path: str, exc: DigestRevisionConflict) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.DIGEST_PRECONDITION_FAILED,
        "a stored digest revision already exists with different bytes;"
        " the digest was not replaced",
        {
            "path": rel_path,
            "reason": "revision_sidecar_conflict",
            "expected": {"revision": exc.revision},
            "actual": {"path": rel_path_of(exc.revision_path)},
        },
        "Inspect the stored revision file and report it to the user; nothing was" " overwritten",
    )


def _replay_envelope(request: WriteRequest, existing: DigestFile) -> dict[str, Any]:
    """The success envelope of a request that is already stored."""
    stored_inputs = tuple(
        {"id": item.get("id"), "path": item.get("path"), "sha256": item.get("sha256")}
        for item in existing.inputs
    )
    parse = parse_quotes(request.body)
    quoted_ids, fragments_not_quoted = claim_report(parse, stored_inputs)
    side_effects = [
        side_effect(
            "revision_publish",
            phase="commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
            reason="already stored",
        ),
        side_effect(
            "journal_commit",
            phase="commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
            reason="already stored",
        ),
        search_exclusion_side_effect(),
    ]
    return success_envelope(
        {
            "date": request.day,
            "id": existing.id,
            "revision": existing.revision,
            "revision_rel_path": None,
            "rel_path": existing.rel_path,
            "path": str(existing.path),
            "file_sha256": existing.file_sha256,
            "day_boundary": existing.day_boundary,
            "written_at": existing.written_at,
            "written_by": existing.written_by,
            "related_entries": list(existing.related_entries),
            "inputs": list(stored_inputs),
            "inputs_total": len(stored_inputs),
            "quoted_ids": quoted_ids,
            "fragments_not_quoted": fragments_not_quoted,
            "unchecked_blockquotes": parse.unchecked_blockquotes,
            "unchecked_markers": parse.unchecked_markers_report(),
            "deduplicated": True,
            "side_effects": side_effects,
            "write_outcome": "success",
            "index_status": "not_started",
            "side_effects_status": "complete",
        }
    )


def _success_envelope(
    *,
    request: WriteRequest,
    outcome: WriteOutcome,
    day_boundary: str,
    parse: QuoteParse,
    check: QuoteCheck,
    side_effects: list[dict[str, Any]],
) -> dict[str, Any]:
    target = digest_path(request.day)
    stored_inputs = [
        {"id": item["id"], "path": item["path"], "sha256": item["sha256"]}
        for item in outcome.metadata["inputs"]
    ]
    return success_envelope(
        {
            "date": request.day,
            "id": outcome.digest_id,
            "revision": outcome.revision,
            "revision_rel_path": outcome.revision_rel_path,
            "rel_path": rel_path_of(target),
            "path": str(target),
            "file_sha256": hashlib.sha256(outcome.new_bytes).hexdigest(),
            "day_boundary": day_boundary,
            "written_at": outcome.written_at,
            "written_by": request.written_by,
            "related_entries": list(outcome.metadata.get("related_entries") or []),
            "inputs": stored_inputs,
            "inputs_total": len(stored_inputs),
            "quoted_ids": check.quoted_ids,
            "fragments_not_quoted": check.fragments_not_quoted,
            "unchecked_blockquotes": parse.unchecked_blockquotes,
            "unchecked_markers": parse.unchecked_markers_report(),
            "deduplicated": False,
            "side_effects": side_effects,
        }
    )


__all__ = [
    "DIGEST_WRITE_FIELDS",
    "QuoteCheck",
    "WriteOutcome",
    "WriteRequest",
    "check_quote_claims",
    "claim_report",
    "effective_related_entries",
    "is_replay",
    "resolve_marker",
    "snapshot_differences",
    "validate_request",
    "write_digest",
]
