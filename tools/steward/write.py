"""``steward write``: replace the whole steward file, atomically and only from
the caller's last read.

Everything that reads the existing file or the fragments happens **inside**
the journals lock, in a fixed order: parse and shape-validate the payload,
take the lock, read the stored file once (a grammar-broken file is never
rewritten), the sha precondition, the request body grammar, item-id
integrity, the withdrawn-set equality, the diff, source verification of the
new and changed items only, the replay test, render + self-check, publish.
A check made outside the lock proves nothing about what is replaced inside
it, and a replay therefore takes the lock too (it is cheap).

The caller sends the whole file text plus the ``file_sha256`` it last read
(``null`` exactly for a first write). The tool re-derives every frontmatter
key itself: caller frontmatter is ignored, never stored. Unchanged items are
never re-verified — their sources may have drifted, and that is ``steward
show``'s report, not a write blocker.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..lib.c8_documents import DocumentSpec, STEWARD
from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from ..lib.frontmatter import is_frontmatter_delimiter_line
from ..lib.help_fields import FieldHelp
from ..lib.journal_rewrite import normalize_lf, replace_with_retry
from ..lib.paths import get_user_data_dir
from ..lib.quote_check import quote_in_original
from ..lib.search_config import FILE_LOCK_TIMEOUT_DEFAULT
from ..lib.staging import fsync_directory, stage_bytes, unlink_quietly
from ..lib.timing import Timer
from ..lib.workflow_signals import SideEffectExecutionStatus
from .files import (
    HAND_MARKER,
    ITEM_ID_RE,
    REVISIONS_DIRNAME,
    SEPARATOR,
    SHA256_RE,
    BareLine,
    InvalidStewardInput,
    NO_PREVIOUS_REVISION,
    StewardFile,
    StewardFileReadError,
    StewardItem,
    StewardRevisionConflict,
    error_envelope,
    invalid_request_envelope,
    parse_body,
    publish_steward_revision,
    read_steward_file,
    read_steward_revisions,
    render_steward,
    resolve_fragments,
    search_exclusion_side_effect,
    side_effect,
    steward_body_region,
    steward_metadata,
    steward_path,
    success_envelope,
    verify_rendered_steward,
)

# The payload's own keys and the `steward write --help` field table share one
# source (tools/lib/help_fields.py): the accepted key set is derived from the
# table and the help renders the same table. Everything else is refused by name.
STEWARD_WRITE_FIELDS: tuple[FieldHelp, ...] = (
    FieldHelp(
        "text",
        "string",
        "required",
        "the whole standing document from full show, or just its "
        "sections; frontmatter inside is ignored, never stored",
    ),
    FieldHelp(
        "expected_sha256",
        "string or null",
        "required",
        "the file_sha256 of the caller's last full show; "
        "null exactly when the file does not exist (first write)",
    ),
    FieldHelp(
        "withdrawn",
        "array",
        "required",
        "the item ids removed from this request, each 8 lowercase hex; exactly "
        "the removed set, [] when none",
    ),
)
_ALLOWED_TOP_LEVEL = frozenset(field.name for field in STEWARD_WRITE_FIELDS)

_BOM = "﻿"


@dataclass(frozen=True)
class WriteRequest:
    """One shape-validated ``steward write`` request."""

    text: str
    expected_sha256: str | None
    withdrawn: tuple[str, ...]


def _is_sha256(value: Any) -> bool:
    """The one 64-lowercase-hex rule, shared with the stored-form module."""
    return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None


def _is_item_id(value: Any) -> bool:
    """The one 8-lowercase-hex item id rule, shared with the stored form."""
    return isinstance(value, str) and ITEM_ID_RE.fullmatch(value) is not None


# ---------------------------------------------------------------------------
# Payload validation (shapes only, no filesystem access)
# ---------------------------------------------------------------------------


def validate_request(data: Any) -> WriteRequest:
    """Validate one ``steward write`` payload; raises :class:`InvalidStewardInput`."""
    if not isinstance(data, dict):
        raise InvalidStewardInput(
            "standing document input must be a JSON object", {"field": "payload"}
        )
    unknown = sorted(str(key) for key in data if str(key) not in _ALLOWED_TOP_LEVEL)
    if unknown:
        raise InvalidStewardInput(
            f"unknown input key(s): {', '.join(unknown)}",
            {"unknown_keys": unknown, "field": unknown[0]},
        )
    text = data.get("text")
    if "text" not in data or not isinstance(text, str) or not text.strip():
        raise InvalidStewardInput(
            "text is required and must be a non-empty string (the whole standing"
            " document from full show, or just its sections)",
            {"field": "text"},
        )
    if "expected_sha256" not in data:
        raise InvalidStewardInput(
            "expected_sha256 is required (null exactly when the file does not exist)",
            {"field": "expected_sha256"},
        )
    expected = data.get("expected_sha256")
    if expected is not None and not _is_sha256(expected):
        raise InvalidStewardInput(
            "expected_sha256 must be 64 lowercase hexadecimal characters or null"
            " (null exactly when the file does not exist)",
            {"field": "expected_sha256", "value": expected},
        )
    withdrawn_value = data.get("withdrawn")
    if "withdrawn" not in data or not isinstance(withdrawn_value, list):
        raise InvalidStewardInput(
            "withdrawn is required and must be a list of item ids",
            {"field": "withdrawn", "value": withdrawn_value},
        )
    withdrawn: list[str] = []
    for index, item_id in enumerate(withdrawn_value):
        if not _is_item_id(item_id):
            raise InvalidStewardInput(
                f"withdrawn[{index}] must be an 8 lowercase hexadecimal item id",
                {"field": f"withdrawn[{index}]", "value": item_id},
            )
        if item_id in withdrawn:
            raise InvalidStewardInput(
                f"withdrawn[{index}] names the same id twice: {item_id}",
                {"field": f"withdrawn[{index}]", "value": item_id, "reason": "duplicate"},
            )
        withdrawn.append(item_id)
    return WriteRequest(text=text, expected_sha256=expected, withdrawn=tuple(withdrawn))


def request_body(text: str) -> tuple[str, int]:
    """``(body region text, its first 1-based request line number)``.

    A present frontmatter block is ignored (L4): the tool validates only the
    body region and re-derives every frontmatter key itself, so a first write
    may send nothing but the five sections.
    """
    body = normalize_lf(text)
    if body.startswith(_BOM):
        body = body[1:]
    lines = body.split("\n")
    if lines and is_frontmatter_delimiter_line(lines[0]):
        for index in range(1, len(lines)):
            if is_frontmatter_delimiter_line(lines[index]):
                # 1-based: the request's first body line sits after the
                # closing delimiter line (0-based index + 1, plus one).
                return "\n".join(lines[index + 1 :]), index + 2
    return body, 1


# ---------------------------------------------------------------------------
# Source verification (new + changed items only)
# ---------------------------------------------------------------------------


def _source_refusal(
    item: StewardItem,
    reason: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {"reason": reason, "item_id": item.id}
    if str(item.source.get("kind")) in ("fragment", "pending"):
        details["fragment_id"] = item.source.get("fragment_id")
    if extra:
        details.update(extra)
    return error_envelope(
        ErrorCode.STEWARD_ITEM_INVALID,
        f"a new or changed item failed its {reason} check;" " nothing was written",
        details,
        "Re-read the cited fragment and quote its own words verbatim"
        " (or re-run full show); nothing was written",
    )


def _hand_source_allowed(
    item: StewardItem, stored_items: dict[str, StewardItem], bare_lines: list[BareLine]
) -> bool:
    """Whether this ``hand`` item may pass (L2: a hand edit must have a way in).

    A ``hand`` source is accepted only when the same id already carried
    ``hand`` before, or the item's text equals the text of a bare line in the
    stored file (exact match after right-strip) — the adoption of a line the
    user wrote by hand. Everything else would have the command claim a
    hand-written item it never saw.
    """
    prior = stored_items.get(item.id)
    if prior is not None and prior.source.get("kind") == HAND_MARKER:
        return True
    return any(bare.text == item.text for bare in bare_lines)


def _verify_sources(
    items: list[StewardItem],
    interesting_ids: set[str],
    stored_items: dict[str, StewardItem],
    bare_lines: list[BareLine],
) -> tuple[dict[str, Any] | None, dict[int, str]]:
    """``(refusal, stamped lines)``; checks the new and changed items only.

    ``stamped lines`` maps a 1-based line number to the rewritten line of a
    pending-form item whose quote verified: the tool stamps the fragment's
    current whole-file sha256 in place of the ``-`` placeholder before
    storing, so the stored form never carries the request-only marker.
    """
    stamps: dict[int, str] = {}
    interesting = [item for item in items if item.id in interesting_ids]
    wanted = {
        str(item.source.get("fragment_id"))
        for item in interesting
        if str(item.source.get("kind")) in ("fragment", "pending")
    }
    resolution = resolve_fragments(wanted) if wanted else None
    for item in interesting:
        kind = str(item.source.get("kind"))
        if kind == "hand":
            if not _hand_source_allowed(item, stored_items, bare_lines):
                return _source_refusal(item, "hand_created"), stamps
            continue
        if kind not in ("fragment", "pending"):
            continue
        assert resolution is not None
        fragment_id = str(item.source.get("fragment_id"))
        hits = resolution.hits.get(fragment_id, [])
        if not hits:
            return _source_refusal(item, "source_missing"), stamps
        if len(hits) > 1:
            return (
                _source_refusal(
                    item,
                    "source_ambiguous",
                    {"rel_paths": [hit.rel_path for hit in hits]},
                ),
                stamps,
            )
        hit = hits[0]
        quote = str(item.source.get("quote", ""))
        if not quote_in_original(quote, hit.metadata, hit.body):
            return (
                _source_refusal(
                    item,
                    "quote_not_found",
                    {"quote": quote, "path": hit.rel_path},
                ),
                stamps,
            )
        if kind == "pending":
            stamps[item.line] = (
                f"- {item.id} {item.text}{SEPARATOR}{fragment_id}"
                f"{SEPARATOR}{hit.sha256}{SEPARATOR}{quote}"
            )
            continue
        if str(item.source.get("sha256")) != hit.sha256:
            return (
                _source_refusal(
                    item,
                    "source_sha_changed",
                    {"expected": item.source.get("sha256"), "actual": hit.sha256},
                ),
                stamps,
            )
    return None, stamps


def _is_changed(stored_item: StewardItem, item: StewardItem) -> bool:
    """The §2.3 changed-item rule: text, source kind, or source payload differs."""
    if stored_item.text != item.text:
        return True
    kind = str(item.source.get("kind"))
    if str(stored_item.source.get("kind")) != kind:
        return True
    if kind in ("fragment", "pending"):
        return (
            stored_item.source.get("fragment_id") != item.source.get("fragment_id")
            or stored_item.source.get("sha256", "-") != item.source.get("sha256", "-")
            or stored_item.source.get("quote") != item.source.get("quote")
        )
    if kind == "pointer":
        return stored_item.source.get("target_id") != item.source.get("target_id")
    return False


# ---------------------------------------------------------------------------
# Command entry
# ---------------------------------------------------------------------------


def write_steward(
    data: Any,
    spec: DocumentSpec = STEWARD,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """``steward write``: publish the standing document, replay, or preview diff."""
    timer = Timer().start()
    try:
        request = validate_request(data)
    except InvalidStewardInput as exc:
        return {**invalid_request_envelope(exc), "schema_version": spec.schema_version}
    if dry_run:
        result = _write_locked(request, timer, spec, dry_run=True)
    else:
        ensure_dirs()
        try:
            with FileLock(get_journals_lock_path(), timeout=FILE_LOCK_TIMEOUT_DEFAULT):
                result = _write_locked(request, timer, spec, dry_run=False)
        except LockTimeoutError as exc:
            result = error_envelope(
                ErrorCode.LOCK_TIMEOUT,
                f"无法获取写入锁，请稍后重试：{exc}",
                {
                    "lock_path": str(get_journals_lock_path()),
                    "timeout": FILE_LOCK_TIMEOUT_DEFAULT,
                },
                "等待几秒后重试，或检查是否有其他进程正在写入",
            )
    result["schema_version"] = spec.schema_version
    timer.stop()
    result["metrics"] = timer.to_dict()
    return result


def _write_locked(
    request: WriteRequest,
    timer: Timer,
    spec: DocumentSpec,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """The whole steward transaction, inside the journals lock."""
    target = steward_path(spec)
    rel_path = spec.filename

    # 1. The stored file, read once. A file the tool cannot parse is never
    #    rewritten and never repaired.
    try:
        stored = read_steward_file(spec)
    except StewardFileReadError as exc:
        return error_envelope(
            ErrorCode.WRITE_FAILED,
            "the existing standing document could not be read; nothing was written",
            {"path": rel_path, "os_error": str(exc)},
            "Report the unreadable file to the user; do not retry automatically",
        )
    if stored is not None and stored.problems:
        return error_envelope(
            ErrorCode.STEWARD_FILE_INVALID,
            "the existing standing document breaks the stored grammar;" " it will not be rewritten",
            {
                "path": rel_path,
                "problems": [dict(problem) for problem in stored.problems],
            },
            "Report the file and its problems to the user; do not retry or repair"
            " it automatically",
        )

    # 2. The sha precondition: the caller must have read exactly these bytes.
    conflict = _sha_precondition_refusal(request, stored, rel_path)
    if conflict is not None:
        return conflict

    # 3. The request body grammar. A request may not carry a bare line (L2):
    #    the steward adopts it (fresh id, ``hand`` source) or leaves it out.
    body_text, first_line = request_body(request.text)
    request_parsed = parse_body(body_text, first_line=first_line, stored=False, spec=spec)
    request_problems: list[dict[str, Any]] = [dict(problem) for problem in request_parsed.problems]
    request_problems.extend(
        {"line": bare.line, "kind": "bare_line", "detail": bare.text}
        for bare in request_parsed.bare_lines
    )
    if request_problems:
        return error_envelope(
            ErrorCode.STEWARD_FILE_INVALID,
            "the request body breaks the standing document grammar; nothing was written",
            {"field": "text", "problems": request_problems},
            "Fix the named line(s) and retry; nothing was written",
        )

    request_items = list(request_parsed.items)
    request_ids = {item.id for item in request_items}
    withdrawn = set(request.withdrawn)
    stored_items: dict[str, StewardItem] = (
        {item.id: item for item in stored.body.items} if stored is not None else {}
    )
    stored_item_ids = set(stored_items)
    bare_lines = list(stored.body.bare_lines) if stored is not None else []

    # 4. Item-id integrity: duplicates in the request; a withdrawn id reused.
    seen: set[str] = set()
    for item in request_items:
        if item.id in seen:
            return _item_refusal("id_duplicate", item.id)
        seen.add(item.id)
    for item_id in sorted(request_ids & withdrawn):
        return _item_refusal("id_reuse", item_id)

    # 5. The withdrawn set must equal exactly the removed ids.
    unnamed = sorted(stored_item_ids - request_ids - withdrawn)
    if unnamed:
        return error_envelope(
            ErrorCode.STEWARD_WITHDRAWN_INCOMPLETE,
            "items were removed from the request without being named in"
            f" `withdrawn`: {', '.join(unnamed)}; nothing was written",
            {"reason": "withdrawn_unnamed", "missing": unnamed},
            "Name each removed item id in `withdrawn` (or put it back);" " nothing was written",
        )
    unknown = sorted(withdrawn - stored_item_ids)
    if unknown:
        return error_envelope(
            ErrorCode.STEWARD_WITHDRAWN_INCOMPLETE,
            "`withdrawn` names ids that are not present in the stored file:"
            f" {', '.join(unknown)}; nothing was written",
            {"reason": "withdrawn_unknown", "unknown": unknown},
            "Remove the unknown id(s) from `withdrawn`; nothing was written",
        )

    written_at = datetime.now().astimezone().isoformat(timespec="seconds")
    today = written_at[:10]
    if spec.has_date_slot:
        for item in request_items:
            previous = stored_items.get(item.id)
            if item.date != "-" and (
                previous is None
                or previous.date != item.date
                or previous.section != item.section
                or _is_changed(previous, item)
            ):
                return error_envelope(
                    ErrorCode.STEWARD_ITEM_INVALID,
                    "A new or changed item requires a pending date",
                    {"reason": "date_must_be_pending", "item_id": item.id},
                    "Pass - in the date slot",
                )

    # 5b. Every pointer in the request must name an id the request keeps (no
    #     I/O): withdrawing an item an unchanged pointer still names is a
    #     dangling pointer, exactly like a changed one.
    for item in request_items:
        if (
            str(item.source.get("kind")) == "pointer"
            and str(item.source.get("target_id")) not in request_ids
        ):
            return _source_refusal(item, "pointer_dangling")

    # 6. The diff, by id.
    added_ids = request_ids - stored_item_ids
    changed_ids = {
        item.id
        for item in request_items
        if item.id in stored_item_ids
        and (
            _is_changed(stored_items[item.id], item)
            or (spec.has_date_slot and stored_items[item.id].section != item.section)
        )
    }

    # 7. Source verification, new + changed items only; pending quotes come
    #    back with their stamped line.
    refusal, stamps = _verify_sources(
        request_items,
        added_ids | changed_ids,
        stored_items,
        bare_lines,
    )
    if refusal is not None:
        return refusal
    if spec.has_date_slot:
        lines = body_text.split("\n")
        for item in request_items:
            if item.date != "-":
                continue
            original = lines[item.line - first_line]
            head, _, tail = original.partition(SEPARATOR)
            # A verified pending fragment already has a fully rendered source.
            if item.line in stamps:
                source = stamps[item.line].partition(SEPARATOR)[2]
            else:
                source = tail.partition(SEPARATOR)[2]
            stamps[item.line] = SEPARATOR.join((head, today, source))
            if item.id in stored_items and stored_items[item.id].date != today:
                changed_ids.add(item.id)
    if stamps:
        lines = body_text.split("\n")
        for line_no, stamped in stamps.items():
            lines[line_no - first_line] = stamped
        body_text = "\n".join(lines)

    # 8. Replay: what this request would store (after the step-7 sha stamps)
    #    is byte-for-byte the stored body region, and nothing is withdrawn —
    #    zero writes. Parsed equality is not enough: a section move or a
    #    persona blank line parses the same but stores different bytes, and
    #    both are real writes.
    if stored is not None and not withdrawn and stored.body_region is not None:
        if steward_body_region(body_text) == stored.body_region:
            replay = _replay_envelope(stored)
            if dry_run:
                replay["dry_run"] = True
                replay["previous_sha256"] = stored.file_sha256
                replay["diff"] = {"added": [], "changed": [], "withdrawn": []}
            return replay

    # 9. Render + self-check. The revision is max(live, highest stored) + 1
    #    (L1: a lost or hand-edited revision number never blocks a write).
    highest_stored = max((record.revision for record in read_steward_revisions(spec)), default=0)
    stored_revision = stored.revision if stored is not None else None
    base_revision = max(
        highest_stored,
        stored_revision if type(stored_revision) is int else 0,
    )
    revision = base_revision + 1
    body_region = steward_body_region(body_text)
    metadata = steward_metadata(revision=revision, written_at=written_at, body_region=body_region)
    new_bytes = render_steward(metadata, body_text)
    reason = verify_rendered_steward(new_bytes, metadata, spec)
    if reason is not None:
        return error_envelope(
            ErrorCode.FRONTMATTER_INVALID,
            f"the rendered document did not read back as intended: {reason}",
            {"path": rel_path, "reason": reason},
            "Report the failure to the user; nothing was written",
        )

    if dry_run:
        request_texts = {item.text for item in request_items}
        diff_payload = {
            "added": [
                {"id": item.id, "section": item.section, "text": item.text}
                for item in request_items
                if item.id in added_ids
            ],
            "changed": [
                {
                    "id": item.id,
                    "section": item.section,
                    "before_section": stored_items[item.id].section,
                    "before_text": stored_items[item.id].text,
                    "after_text": item.text,
                }
                for item in request_items
                if item.id in changed_ids
            ],
            "withdrawn": [
                {
                    "id": item_id,
                    "section": stored_items[item_id].section,
                    "text": stored_items[item_id].text,
                }
                for item_id in request.withdrawn
                if item_id in stored_items
            ],
        }
        return success_envelope(
            {
                "dry_run": True,
                "revision": revision,
                "rel_path": rel_path,
                "path": str(target),
                "file_sha256": hashlib.sha256(new_bytes).hexdigest(),
                "previous_sha256": stored.file_sha256 if stored is not None else None,
                "revision_rel_path": None,
                "written_at": written_at,
                "added": sorted(added_ids),
                "changed": sorted(changed_ids),
                "withdrawn": list(request.withdrawn),
                "diff": diff_payload,
                "items_total": len(request_items),
                "deduplicated": False,
                "replaced_hand_edited": bool(
                    stored is not None and stored.written_bytes_verified is False
                ),
                "bare_lines_dropped": [
                    bare.text for bare in bare_lines if bare.text not in request_texts
                ],
                "side_effects": [],
                "write_outcome": "preview",
                "index_status": "not_started",
                "side_effects_status": "skipped",
            }
        )

    # 10. Publish: stage, store the previous bytes create-only, replace.
    return _publish(
        spec=spec,
        stored=stored,
        stored_item_ids=stored_item_ids,
        added_ids=added_ids,
        changed_ids=changed_ids,
        bare_texts=[bare.text for bare in bare_lines],
        request_items=request_items,
        request=request,
        target=target,
        metadata=metadata,
        revision=revision,
        written_at=written_at,
        new_bytes=new_bytes,
        timer=timer,
    )


def _sha_precondition_refusal(
    request: WriteRequest, stored: StewardFile | None, rel_path: str
) -> dict[str, Any] | None:
    """The one ``E1000`` refusal when the caller's view of the file is stale."""
    if request.expected_sha256 is None and stored is not None:
        return _conflict_envelope(
            rel_path,
            "first_write_conflict",
            expected=None,
            actual=_actual_state(stored),
        )
    if request.expected_sha256 is not None and stored is None:
        return _conflict_envelope(
            rel_path,
            "file_missing",
            expected={"file_sha256": request.expected_sha256},
            actual=None,
        )
    if stored is not None and request.expected_sha256 != stored.file_sha256:
        return _conflict_envelope(
            rel_path,
            "sha_changed",
            expected={"file_sha256": request.expected_sha256},
            actual=_actual_state(stored),
        )
    return None


def _actual_state(stored: StewardFile) -> dict[str, Any]:
    return {"file_sha256": stored.file_sha256, "revision": stored.revision}


def _conflict_envelope(
    rel_path: str,
    reason: str,
    expected: dict[str, Any] | None,
    actual: dict[str, Any] | None,
) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.STEWARD_WRITE_CONFLICT,
        "the standing document is not the version this request expected"
        f" ({reason}); it was changed outside this session — re-run full show",
        {"path": rel_path, "reason": reason, "expected": expected, "actual": actual},
        "Re-run full show and write from what it serves; nothing was written",
    )


def _item_refusal(reason: str, item_id: str) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.STEWARD_ITEM_INVALID,
        f"an item id failed its integrity check ({reason}): {item_id};" " nothing was written",
        {"reason": reason, "item_id": item_id},
        "An id may not appear twice in one request, and an id named in"
        " `withdrawn` may not appear in the same request; nothing was written",
    )


def _publish(
    *,
    spec: DocumentSpec,
    stored: StewardFile | None,
    stored_item_ids: set[str],
    added_ids: set[str],
    changed_ids: set[str],
    bare_texts: list[str],
    request_items: list[StewardItem],
    request: WriteRequest,
    target: Path,
    metadata: dict[str, Any],
    revision: int,
    written_at: str,
    new_bytes: bytes,
    timer: Timer,
) -> dict[str, Any]:
    """Stage, publish the previous revision create-only, replace, report."""
    data_root = get_user_data_dir()
    rel_path = spec.filename
    request_texts = {item.text for item in request_items}
    side_effects: list[dict[str, Any]] = []
    try:
        with timer.measure("stage"):
            temp_path = stage_bytes(data_root, new_bytes, prefix=spec.temp_prefix)
        revision_published_path: Path | None = None
        try:
            if stored is None:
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
                        os.link(temp_path, target)
                    except FileExistsError:
                        return _publish_collision_envelope(rel_path)
            else:
                with timer.measure("publish"):
                    try:
                        revision_published_path = publish_steward_revision(
                            stored.raw, int(stored.revision), spec
                        )
                    except StewardRevisionConflict as exc:
                        return _sidecar_conflict_envelope(rel_path, exc)
                    # A hand edit saved while this write was running (editors
                    # take no lock) must not be silently overwritten: the
                    # stored revision is already safe, so re-read and refuse.
                    current_bytes = target.read_bytes()
                    if current_bytes != stored.raw:
                        return _conflict_envelope(
                            rel_path,
                            "sha_changed",
                            expected={"file_sha256": request.expected_sha256},
                            actual={"file_sha256": hashlib.sha256(current_bytes).hexdigest()},
                        )
                    replace_with_retry(temp_path, target)
                side_effects.append(
                    side_effect(
                        "revision_publish",
                        phase="commit",
                        status=SideEffectExecutionStatus.COMPLETE,
                        blocking=True,
                    )
                )
        finally:
            unlink_quietly(temp_path)
        side_effects.append(
            side_effect(
                "file_commit",
                phase="commit",
                status=SideEffectExecutionStatus.COMPLETE,
                blocking=True,
            )
        )
        fsync_directory(data_root)
    except OSError as exc:
        return error_envelope(
            ErrorCode.WRITE_FAILED,
            "the standing document could not be published; nothing was replaced",
            {"path": rel_path, "os_error": str(exc)},
            "Resolve the filesystem error and retry the same request;"
            " a stored revision is reused, never overwritten",
        )
    side_effects.append(search_exclusion_side_effect())

    revision_rel_path = (
        f"{REVISIONS_DIRNAME}/{revision_published_path.name}"
        if revision_published_path is not None
        else None
    )
    return success_envelope(
        {
            "revision": revision,
            "rel_path": rel_path,
            "path": str(target),
            "file_sha256": hashlib.sha256(new_bytes).hexdigest(),
            "revision_rel_path": revision_rel_path,
            "written_at": written_at,
            "added": sorted(added_ids),
            "changed": sorted(changed_ids),
            "withdrawn": list(request.withdrawn),
            "items_total": len(request_items),
            "deduplicated": False,
            "replaced_hand_edited": bool(
                stored is not None and stored.written_bytes_verified is False
            ),
            "bare_lines_dropped": [text for text in bare_texts if text not in request_texts],
            "side_effects": side_effects,
            "write_outcome": "success",
            "index_status": "not_started",
            "side_effects_status": "complete",
        }
    )


def _publish_collision_envelope(rel_path: str) -> dict[str, Any]:
    """A steward file appeared between the precondition and the create-only link."""
    return error_envelope(
        ErrorCode.STEWARD_WRITE_CONFLICT,
        "a standing document appeared while publishing; nothing was overwritten",
        {
            "path": rel_path,
            "reason": "publish_collision",
        },
        "Re-run full show and write from what it serves",
    )


def _sidecar_conflict_envelope(rel_path: str, exc: StewardRevisionConflict) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.STEWARD_WRITE_CONFLICT,
        "a stored steward revision already exists with different bytes;"
        " the standing document was not replaced",
        {
            "path": rel_path,
            "reason": "revision_sidecar_conflict",
            "expected": {"revision": exc.revision},
            "actual": {"path": f".revisions/{exc.revision_path.name}"},
        },
        "Inspect the stored revision file and report it to the user; nothing was" " overwritten",
    )


def _replay_envelope(stored: StewardFile) -> dict[str, Any]:
    """The success envelope of a request that is already stored."""
    side_effects = [
        side_effect(
            "revision_publish",
            phase="commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
            reason="already stored",
        ),
        side_effect(
            "file_commit",
            phase="commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
            reason="already stored",
        ),
        search_exclusion_side_effect(),
    ]
    return success_envelope(
        {
            "revision": stored.revision,
            "rel_path": stored.rel_path,
            "path": str(stored.path),
            "file_sha256": stored.file_sha256,
            "revision_rel_path": None,
            "written_at": stored.written_at,
            "added": [],
            "changed": [],
            "withdrawn": [],
            "items_total": len(stored.body.items),
            "deduplicated": True,
            "replaced_hand_edited": False,
            "bare_lines_dropped": [],
            "side_effects": side_effects,
            "write_outcome": "success",
            "index_status": "not_started",
            "side_effects_status": "complete",
        }
    )


__all__ = [
    "WriteRequest",
    "request_body",
    "validate_request",
    "write_steward",
]
