"""``digest link``: add/remove ``related_entries`` on one stored day digest.

The one transaction for editing a digest's structural relation list after the
digest exists. Everything that reads the digest or the day's digest placement
happens inside the journals lock, in this order: parse and shape-validate the
arguments, take the lock, read the existing digest once, refusals (missing,
invalid, conflicted or partially-scanned day, optimistic-concurrency
preconditions, add-target checks), compute the final ordered list, then either
answer as an idempotent no-op or rewrite.

The rewrite is a metadata-only transaction: the original body bytes are
preserved exactly (the untouched ``split_journal_bytes`` suffix) and only
``revision``, ``written_at`` and ``related_entries`` change. Legacy digests
are first-class here: a stale digest, a legacy ``04:00`` boundary digest and a
legacy 10-field digest without ``written_by`` are all linkable — the day's
fragments are never re-scanned, and ``inputs``, ``day_boundary``, ``body``,
``written_by``, the descriptive fields and ``schema_version`` stay exactly as
stored. Removing a broken, missing or legacy-shaped path is allowed, so dead
links stay cleanable.

The relation projection (``metadata_relations``) runs outside the journals
lock, together with the two other non-blocking post-commit refreshes, so a
retry of an otherwise idempotent no-op can heal a previously failed
projection.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Sequence

from ..lib.errors import ErrorCode
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from ..lib.frontmatter import frontmatter_rewrite_blocker, parse_frontmatter
from ..lib.journal_files import classify_entry_kind
from ..lib.journal_rewrite import render_frontmatter_block, split_journal_bytes
from ..lib.paths import get_user_data_dir
from ..lib.revisions import (
    DigestRevisionConflict,
    digest_revision_path,
    publish_digest_revision,
)
from ..lib.schema import (
    DIGEST_RELATED_ENTRIES_MAX,
    digest_self_relation_path,
    validate_canonical_relation_target,
)
from ..lib.search_config import FILE_LOCK_TIMEOUT_DEFAULT
from ..lib.staging import fsync_directory, stage_bytes, unlink_quietly
from ..lib.timing import Timer
from ..lib.workflow_signals import SideEffectExecutionStatus, derive_write_statuses
from .files import (
    DigestFile,
    DigestFileReadError,
    InvalidDigestInput,
    digest_month_dir,
    digest_path,
    error_envelope,
    parse_calendar_day,
    publish_replace,
    read_digest_file,
    rel_path_of,
    search_exclusion_side_effect,
    side_effect,
    success_envelope,
    sync_digest_relations_side_effect,
    verify_rendered_digest,
)
from .prepare import scan_day_digest_conflicts
from .write import _post_commit_refresh_side_effects

# The revision-change kind a real link update reports: only the relation list
# (plus the identity fields ``revision`` / ``written_at``) moved.
RELATION_ONLY = "relation_only"


def _invalid(message: str, details: dict[str, Any]) -> InvalidDigestInput:
    return InvalidDigestInput(message, details)


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(char in "0123456789abcdef" for char in value)


# ---------------------------------------------------------------------------
# Argument normalization (outside the lock)
# ---------------------------------------------------------------------------


def _normalize_relation_paths(value: Sequence[Any] | None, *, field: str) -> list[str]:
    """One ``--add`` / ``--remove`` list as normalized canonical-shape texts.

    Whitespace is stripped and backslash separators are rewritten to ``/``;
    duplicates are kept here (the final-list rule deduplicates) so an
    ``--add a a`` stays an idempotent request, never an error.
    """
    if value is None:
        return []
    items = [value] if isinstance(value, str) else list(value)
    paths: list[str] = []
    for index, item in enumerate(items):
        if not isinstance(item, str) or not item.strip():
            raise _invalid(
                f"{field}[{index}] must be a non-empty relation target path",
                {"field": f"{field}[{index}]", "value": item},
            )
        paths.append(item.strip().replace("\\", "/"))
    return paths


def _parse_expected_revision(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise _invalid(
            "expected-revision must be an integer >= 1",
            {"field": "expected-revision", "value": value},
        )
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            raise _invalid(
                "expected-revision must be an integer >= 1",
                {"field": "expected-revision", "value": value},
            )
        value = int(text)
    if not isinstance(value, int) or value < 1:
        raise _invalid(
            "expected-revision must be an integer >= 1",
            {"field": "expected-revision", "value": value},
        )
    return value


def _parse_expected_sha256(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _is_sha256(value.strip().lower()):
        raise _invalid(
            "expected-file-sha256 must be 64 lowercase hexadecimal characters",
            {"field": "expected-file-sha256", "value": value},
        )
    return value.strip().lower()


def _validate_link_arguments(
    *,
    date_text: Any,
    add: Sequence[Any] | None,
    remove: Sequence[Any] | None,
    expected_revision: Any,
    expected_file_sha256: Any,
) -> tuple[str, list[str], list[str], int | None, str | None]:
    """Shape-validate everything the lock phase will need; raises on refusal."""
    day = parse_calendar_day(date_text)
    add_paths = _normalize_relation_paths(add, field="add")
    remove_paths = _normalize_relation_paths(remove, field="remove")
    if not add_paths and not remove_paths:
        raise _invalid(
            "at least one of --add or --remove is required; nothing to link",
            {"reason": "no_add_or_remove"},
        )
    overlap = sorted(set(add_paths) & set(remove_paths))
    if overlap:
        raise _invalid(
            "the same path appears in both --add and --remove:"
            " split the request, or correct the path",
            {"reason": "add_remove_conflict", "paths": overlap},
        )
    for index, path in enumerate(add_paths):
        problem = validate_canonical_relation_target(path)
        if problem is not None:
            raise _invalid(
                f"add[{index}] {problem}",
                {"field": f"add[{index}]", "value": path},
            )
    revision = _parse_expected_revision(expected_revision)
    sha256 = _parse_expected_sha256(expected_file_sha256)
    return day, add_paths, remove_paths, revision, sha256


# ---------------------------------------------------------------------------
# Refusals (inside the lock)
# ---------------------------------------------------------------------------


def _invalid_digest_envelope(rel_path: str, problems: Any) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.DIGEST_FILE_INVALID,
        "the existing digest file is not a readable day digest; it will not be edited",
        {"path": rel_path, "problems": [dict(problem) for problem in problems]},
        "Report the file and its problems to the user; do not retry or repair it"
        " automatically",
    )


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
        "Re-read the digest (`digest show --date`) and retry with its current"
        " revision / sha256; nothing was changed",
    )


def _add_target_refusal(
    day: str, add_paths: Sequence[str], existing: DigestFile
) -> dict[str, Any] | None:
    """Why an ``--add`` path is refused, checked in order per path.

    A digest never links to itself; a target must exist on disk; and a target
    that is one of this digest's stored ``inputs`` must not be a raw
    ``fragment`` (the digest already covers those files) — a same-day
    structured ``journal`` entry is allowed. ``--remove`` paths are never
    checked: removing a broken, missing or legacy-shaped path is how dead
    links get cleaned.
    """
    self_path = digest_self_relation_path(day)
    input_paths = {str(item.get("path")) for item in existing.inputs}
    data_dir = get_user_data_dir()
    for path in add_paths:
        if path == self_path:
            return _add_refusal_envelope(path, "self_link", "a digest must not link to itself")
        target = data_dir.joinpath(*path.split("/"))
        if not target.is_file():
            return _add_refusal_envelope(
                path, "target_missing", "the relation target does not exist on disk"
            )
        if path in input_paths:
            try:
                metadata, _body = parse_frontmatter(target.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                metadata = None
            if classify_entry_kind(target, metadata) == "fragment":
                return _add_refusal_envelope(
                    path,
                    "covered_fragment",
                    "the target is a raw fragment this digest already covers"
                    " (quote it in the body instead)",
                )
    return None


def _add_refusal_envelope(path: str, reason: str, message: str) -> dict[str, Any]:
    return error_envelope(
        ErrorCode.INVALID_INPUT,
        f"--add refused: {message}",
        {"field": "add", "path": path, "reason": reason},
        "Drop the named path from --add and retry; nothing was changed",
    )


# ---------------------------------------------------------------------------
# Final list and envelopes
# ---------------------------------------------------------------------------


def _final_relation_list(
    existing: DigestFile, add_paths: Sequence[str], remove_paths: Sequence[str]
) -> tuple[list[str], list[str], list[str]] | dict[str, Any]:
    """``(final, added, removed)`` after one add/remove request, or a refusal.

    The kept entries preserve the stored order; newly added entries are
    appended in request order (an already-present path is an idempotent skip,
    never a duplicate). Refuses cleanly when the final list would exceed
    :data:`DIGEST_RELATED_ENTRIES_MAX` — it is never silently truncated.
    """
    removed_set = set(remove_paths)
    final = [path for path in existing.related_entries if path not in removed_set]
    removed = [path for path in existing.related_entries if path in removed_set]
    seen = set(final)
    added: list[str] = []
    for path in add_paths:
        if path in seen:
            continue
        seen.add(path)
        final.append(path)
        added.append(path)
    if len(final) > DIGEST_RELATED_ENTRIES_MAX:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            "the final relation list would exceed"
            f" {DIGEST_RELATED_ENTRIES_MAX} entries; nothing was changed",
            {
                "field": "related_entries",
                "reason": "too_many",
                "final_count": len(final),
                "max": DIGEST_RELATED_ENTRIES_MAX,
            },
            "Remove links first (a second `digest link --remove` request)"
            " or add fewer; the list is never truncated automatically",
        )
    return final, added, removed


def _noop_envelope(existing: DigestFile) -> dict[str, Any]:
    """The idempotent no-op answer: nothing moved except the heal attempt.

    The file is untouched — no revision bump, no stored revision — but the
    relation projection still runs outside the lock, so a retry heals a
    previously failed ``metadata_relations`` refresh.
    """
    sync = sync_digest_relations_side_effect(existing.rel_path, list(existing.related_entries))
    complete = sync["status"] == SideEffectExecutionStatus.COMPLETE
    side_effects = [
        side_effect(
            "revision_publish",
            phase="commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
            reason="no relation change",
        ),
        side_effect(
            "journal_commit",
            phase="commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
            reason="no relation change",
        ),
        sync,
    ]
    return success_envelope(
        {
            "date": existing.date,
            "id": existing.id,
            "revision": existing.revision,
            "previous_revision": existing.revision,
            "revision_rel_path": None,
            "rel_path": existing.rel_path,
            "path": str(existing.path),
            "file_sha256": existing.file_sha256,
            "related_entries": list(existing.related_entries),
            "added": [],
            "removed": [],
            "revision_change_kind": "none",
            "deduplicated": True,
            "side_effects": side_effects,
            "write_outcome": "success" if complete else "success_degraded",
            "index_status": "not_started",
            "side_effects_status": "complete" if complete else "degraded",
        }
    )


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
        "Inspect the stored revision file and report it to the user; nothing was"
        " overwritten",
    )


def _apply_update(
    *,
    day: str,
    existing: DigestFile,
    final_related: list[str],
    added: list[str],
    removed: list[str],
    timer: Timer,
) -> dict[str, Any]:
    """Rewrite the digest's front-matter block only; body bytes stay exact."""
    target = digest_path(day)
    rel_path = rel_path_of(target)
    month_dir = digest_month_dir(day)

    blocker = frontmatter_rewrite_blocker(existing.text)
    if blocker is not None:
        return error_envelope(
            ErrorCode.FRONTMATTER_INVALID,
            f"Frontmatter cannot be rewritten without loss: {blocker}",
            {"path": rel_path, "reason": blocker},
            "Leave the file unchanged and report the file and reason to the user;"
            " do not retry or repair it automatically",
        )
    split = split_journal_bytes(existing.raw)
    if split is None:  # defensive: a problem-free digest always splits
        return error_envelope(
            ErrorCode.DIGEST_FILE_INVALID,
            "the digest file has no front-matter block; it will not be edited",
            {"path": rel_path, "problems": [{"kind": "no_frontmatter_block"}]},
            "Report the file to the user; do not retry or repair it automatically",
        )

    new_revision = int(existing.revision) + 1
    written_at = datetime.now().astimezone().isoformat(timespec="seconds")
    metadata = dict(existing.metadata)
    metadata["revision"] = new_revision
    metadata["written_at"] = written_at
    if final_related:
        metadata["related_entries"] = list(final_related)
    else:
        # An empty relation list is stored by omission, never as a key.
        metadata.pop("related_entries", None)

    new_bytes = render_frontmatter_block(metadata) + split.suffix
    reason = verify_rendered_digest(new_bytes, metadata, existing.body)
    if reason is not None:
        return error_envelope(
            ErrorCode.FRONTMATTER_INVALID,
            f"Frontmatter cannot be rewritten without loss: {reason}",
            {"path": rel_path, "reason": reason},
            "Report the failure to the user; nothing was changed",
        )

    revision_rel_path = rel_path_of(digest_revision_path(target, int(existing.revision)))
    side_effects: list[dict[str, Any]] = []
    try:
        with timer.measure("stage"):
            temp_path = stage_bytes(month_dir, new_bytes)
        try:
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
            "Resolve the filesystem error and retry `digest link` with the same"
            " arguments; a stored revision is reused, never overwritten",
        )

    side_effects.append(search_exclusion_side_effect())
    return success_envelope(
        {
            "date": day,
            "id": existing.id,
            "revision": new_revision,
            "previous_revision": existing.revision,
            "revision_rel_path": revision_rel_path,
            "rel_path": rel_path,
            "path": str(target),
            "file_sha256": hashlib.sha256(new_bytes).hexdigest(),
            "related_entries": list(final_related),
            "added": added,
            "removed": removed,
            "revision_change_kind": RELATION_ONLY,
            "deduplicated": False,
            "side_effects": side_effects,
        }
    )


def _link_locked(
    day: str,
    add_paths: Sequence[str],
    remove_paths: Sequence[str],
    expected_revision: int | None,
    expected_file_sha256: str | None,
    timer: Timer,
) -> dict[str, Any]:
    """The whole link transaction, inside the journals lock."""
    target = digest_path(day)
    rel_path = rel_path_of(target)
    if not target.exists():
        return error_envelope(
            ErrorCode.DIGEST_NOT_FOUND,
            "no day digest exists for this day",
            {"date": day, "rel_path": rel_path},
            "Build it with `digest prepare --date` and `digest write`, or check"
            " the date",
        )
    try:
        existing = read_digest_file(target)
    except DigestFileReadError as exc:
        return error_envelope(
            ErrorCode.DIGEST_FILE_INVALID,
            "the digest file could not be read",
            {"path": rel_path, "problems": [{"kind": "unreadable_file", "detail": str(exc)}]},
            "Report the unreadable file to the user; do not retry automatically",
        )
    if existing.problems:
        return _invalid_digest_envelope(rel_path, existing.problems)

    conflict_scan = scan_day_digest_conflicts(day)
    if conflict_scan.conflicts:
        return _invalid_digest_envelope(rel_path, list(conflict_scan.conflicts))
    if not conflict_scan.complete:
        return error_envelope(
            ErrorCode.DIGEST_SNAPSHOT_INCOMPLETE,
            "the day's digest conflict scan could not list the whole archive;"
            " nothing was changed",
            {
                "date": day,
                "problems": [
                    {
                        "kind": "conflict_scan_incomplete",
                        "unreadable_paths": list(conflict_scan.unreadable_paths),
                    }
                ],
                "unreadable_paths": list(conflict_scan.unreadable_paths),
            },
            "Restore the named directory's readability and retry; a day whose"
            " digest files cannot be fully listed is unknown, not editable",
        )

    if expected_revision is not None and existing.revision != expected_revision:
        return _precondition_failed(
            rel_path,
            "revision_mismatch",
            {"revision": expected_revision},
            {"revision": existing.revision},
        )
    if expected_file_sha256 is not None and existing.file_sha256 != expected_file_sha256:
        return _precondition_failed(
            rel_path,
            "file_changed",
            {"file_sha256": expected_file_sha256},
            {"file_sha256": existing.file_sha256},
        )

    target_refusal = _add_target_refusal(day, add_paths, existing)
    if target_refusal is not None:
        return target_refusal

    outcome = _final_relation_list(existing, add_paths, remove_paths)
    if isinstance(outcome, dict):
        return outcome
    final_related, added, removed = outcome

    if final_related == list(existing.related_entries):
        return _noop_envelope(existing)
    return _apply_update(
        day=day,
        existing=existing,
        final_related=final_related,
        added=added,
        removed=removed,
        timer=timer,
    )


def link_digest(
    *,
    date_text: Any,
    add: Sequence[Any] | None = None,
    remove: Sequence[Any] | None = None,
    expected_revision: Any = None,
    expected_file_sha256: Any = None,
) -> dict[str, Any]:
    """``digest link``: edit one day digest's ``related_entries`` list."""
    timer = Timer().start()
    try:
        day, add_paths, remove_paths, revision, sha256 = _validate_link_arguments(
            date_text=date_text,
            add=add,
            remove=remove,
            expected_revision=expected_revision,
            expected_file_sha256=expected_file_sha256,
        )
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "fix the named field and retry; nothing was changed",
        )
    try:
        with FileLock(get_journals_lock_path(), timeout=FILE_LOCK_TIMEOUT_DEFAULT):
            result = _link_locked(day, add_paths, remove_paths, revision, sha256, timer)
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
        # A committed relation-only update refreshes the three derived
        # projections non-blockingly, outside the journals lock: the legacy
        # indexes, Index B, and this digest's outgoing relation rows. A
        # refresh failure degrades the outcome, never the committed update.
        result["side_effects"].extend(_post_commit_refresh_side_effects(day))
        result["side_effects"].append(
            sync_digest_relations_side_effect(
                str(result["rel_path"]), list(result.get("related_entries") or [])
            )
        )
        result.update(derive_write_statuses(result["side_effects"], needs_confirmation=False))
    timer.stop()
    result["metrics"] = timer.to_dict()
    return result


__all__ = [
    "RELATION_ONLY",
    "link_digest",
]
