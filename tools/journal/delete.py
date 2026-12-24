"""``journal delete`` / ``journal restore``: take one entry out, or bring it back.

Nothing is erased. Deleting moves the entry, and the attachments no other live
file uses, to the deleted-entries area (:mod:`tools.lib.deleted_entries`), each
beside an archive manifest; restoring moves them back. Files that link to or
cite the entry are never rewritten.

Whether an entry *should* go is the user's decision and never made here: the
preview reports what is affected, and the real run needs the hash that the
preview returned.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from tools.lib.config import FILE_LOCK_TIMEOUT_DEFAULT
from tools.lib.deleted_entries import DELETED_ENTRIES_ROOT, deleted_counterpart, is_deleted
from tools.lib.entry_id import is_valid_entry_id
from tools.lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from tools.lib.fragment_notes import split_fragment_notes
from tools.lib.frontmatter import (
    empty_indexable_metadata,
    normalize_indexable_metadata,
    parse_frontmatter,
)
from tools.lib.journal_files import (
    classify_entry_kind,
    display_label,
    fragment_date_from_filename,
    iter_journal_files,
)
from tools.lib.metadata_cache import (
    init_metadata_cache,
    invalidate_cache,
    replace_entry_relations,
    upsert_journal_cache_row,
)
from tools.lib.paths import get_journals_dir, get_user_data_dir
from tools.lib.search_index import delete_fts_row, upsert_fts_row
from tools.lib.workflow_signals import (
    SideEffectExecutionStatus,
    derive_write_statuses,
    record_side_effect,
)
from tools.maintenance.audit import _collect_markdown_attachment_refs, _iter_live_markdown
from tools.maintenance.repair import (
    ArchivedBytesDiffer,
    _archive_destination_under,
    _orphan_attachment_source,
    archive_file,
)
from tools.maintenance.restore import (
    _archive_manifest_path,
    _is_symlink_or_reparse,
    _load_manifest,
    _original_target,
    _validate_manifest_against_archive,
    _write_json_atomic,
)
from tools.write_journal.index_updater import refresh_index_b

_CATEGORY = Path(DELETED_ENTRIES_ROOT).name


class EntryDeletionError(Exception):
    """A refused delete or restore; no entry was moved."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


def delete_entry(
    rel_path: str, *, apply: bool, expected_sha256: str | None = None
) -> dict[str, Any]:
    """Preview or carry out the deletion of one live entry.

    ``rel_path`` is a canonical ``Journals/...`` entry path. The preview is
    strictly read-only and returns the same plan the real run follows.
    """
    root = get_user_data_dir().resolve()
    if not apply:
        plan, _raw = _plan(root, rel_path)
        return {**plan, "dry_run": True, "applied": False}

    with _journals_lock():
        plan, raw = _plan(root, rel_path)
        if plan["file_sha256"] != expected_sha256:
            raise EntryDeletionError(
                "JOURNAL_CONTENT_CHANGED",
                "The entry is not the version that was previewed. Preview it again.",
                {"rel_path": rel_path, "file_sha256": plan["file_sha256"]},
            )
        try:
            manifest = _archive(root, rel_path, raw)
        except ArchivedBytesDiffer as exc:
            raise EntryDeletionError(
                "JOURNAL_CONTENT_CHANGED",
                "The entry changed while it was being deleted; it was left in place.",
                {"rel_path": rel_path},
            ) from exc
        except OSError as exc:
            raise _move_refused(rel_path, exc, "JOURNAL_DELETE_FAILED") from exc

        result: dict[str, Any] = {
            **plan,
            "dry_run": False,
            "applied": True,
            "deleted_at": manifest["archived_at"],
            "side_effects": [],
        }
        _record(result, "journal_commit", "commit")
        _move_attachments(root, result)
        _refresh(
            result,
            fts_row=lambda: delete_fts_row(rel_path),
            cache_row=lambda: invalidate_cache(get_user_data_dir() / rel_path),
            links=lambda: _set_links(rel_path, []),
        )
    return result


def restore_entry(rel_path: str, *, apply: bool) -> dict[str, Any]:
    """Preview or carry out the return of one deleted entry and its attachments."""
    root = get_user_data_dir().resolve()
    if not apply:
        facts, _raw, moves = _plan_restore(root, rel_path)
        return {**facts, "attachments": sorted(moves), "dry_run": True, "applied": False}

    with _journals_lock():
        facts, raw, moves = _plan_restore(root, rel_path)
        try:
            # The entry comes last: a live entry never lacks its attachments.
            for each in [*sorted(moves), rel_path]:
                _bring_back(root, each)
        except OSError as exc:
            raise _move_refused(rel_path, exc, "JOURNAL_RESTORE_FAILED") from exc

        path = get_user_data_dir() / rel_path
        metadata, _body = parse_frontmatter(raw.decode("utf-8", errors="replace"))
        indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
        result: dict[str, Any] = {
            **facts,
            "attachments": sorted(moves),
            "dry_run": False,
            "applied": True,
            "side_effects": [],
        }
        _record(result, "journal_commit", "commit")
        _refresh(
            result,
            fts_row=lambda: _needs_row(upsert_fts_row(path, get_journals_dir())),
            cache_row=lambda: _needs_row(upsert_journal_cache_row(path, get_journals_dir())),
            links=lambda: _set_links(rel_path, indexable["related_entries"]),
        )
    return result


def deleted_entries() -> Iterator[tuple[Path, str, str]]:
    """Every deleted entry as ``(archived file, original rel_path, deleted_at)``."""
    root = get_user_data_dir()
    archive_root = root / DELETED_ENTRIES_ROOT
    for archived in iter_journal_files(archive_root / "Journals"):
        rel_path = archived.relative_to(archive_root).as_posix()
        if is_deleted(rel_path, root):
            yield archived, rel_path, _deleted_at(archived)


def already_deleted(rel_path: str) -> dict[str, Any] | None:
    """What a reader is told about a deleted path, or ``None`` when it is not one."""
    root = get_user_data_dir()
    if not is_deleted(rel_path, root):
        return None
    return {
        "rel_path": rel_path,
        "deleted": True,
        "deleted_at": _deleted_at(deleted_counterpart(root / rel_path, root)),
        "restore_command": _restore_command(rel_path),
    }


# ── planning (read-only) ─────────────────────────────────────────────


def _plan(root: Path, rel_path: str) -> tuple[dict[str, Any], bytes]:
    path = _live_entry(root, rel_path)
    raw = path.read_bytes()
    facts = _facts(path, rel_path, raw)
    own_attachments = _attachments_of(path, raw, root)

    referenced_by: list[dict[str, str]] = []
    used_by: dict[str, list[str]] = {}
    unlisted: list[Path] = []
    unread: list[str] = []
    for other in _iter_live_markdown(root, unlisted):
        if other == path:
            continue
        other_rel = other.relative_to(root).as_posix()
        try:
            text = other.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unread.append(other_rel)
            continue
        # Every way one file points at another carries the file name (links) or
        # the entry id (citations, replies). Generated pages are not counted.
        named = path.name in text or (facts["id"] is not None and facts["id"] in text)
        if named and not other_rel.startswith("Entities/"):
            referenced_by.append({"rel_path": other_rel, "entry_kind": _kind_of(other, text, root)})
        for rel in _used_in(text, own_attachments, other, root):
            used_by.setdefault(rel, []).append(other_rel)
    unread += [blocked.relative_to(root).as_posix() for blocked in unlisted]

    moves: list[str] = []
    kept: list[dict[str, Any]] = []
    for rel in own_attachments:
        if rel in used_by:
            kept.append({"rel_path": rel, "reason": "shared", "used_by": used_by[rel]})
        elif not (root / rel).exists():
            kept.append({"rel_path": rel, "reason": "missing", "used_by": []})
        elif _orphan_attachment_source(root, rel)[0] is None:
            kept.append({"rel_path": rel, "reason": "not_a_regular_file", "used_by": []})
        elif unread:
            # A file nobody could read may use it too.
            kept.append({"rel_path": rel, "reason": "scan_incomplete", "used_by": []})
        else:
            moves.append(rel)

    plan = {
        **facts,
        "file_sha256": hashlib.sha256(raw).hexdigest(),
        "attachments": {"moves": moves, "kept": kept},
        "referenced_by": referenced_by,
        "unreadable_paths": sorted(unread),
        "recoverable": True,
        "restore_command": _restore_command(rel_path),
    }
    return plan, raw


def _live_entry(root: Path, rel_path: str) -> Path:
    path = root / rel_path
    if not path.exists():
        deleted = already_deleted(rel_path)
        if deleted is not None:
            raise EntryDeletionError(
                "JOURNAL_ALREADY_DELETED", "This entry was already deleted.", deleted
            )
        raise EntryDeletionError("JOURNAL_NOT_FOUND", "Journal file was not found.")
    if not path.is_file() or os.path.normcase(path.resolve()) != os.path.normcase(path):
        raise EntryDeletionError(
            "JOURNAL_PATH_INVALID", "Journal path is a link or not a regular file."
        )
    return path


def _plan_restore(root: Path, rel_path: str) -> tuple[dict[str, Any], bytes, list[str]]:
    target = root / rel_path
    archived = deleted_counterpart(target, root)
    if target.exists():
        raise EntryDeletionError(
            "JOURNAL_NOT_DELETED", "The entry is in place; there is nothing to restore."
        )
    if not archived.is_file():
        raise EntryDeletionError("JOURNAL_NOT_FOUND", "No deleted entry has this path.")
    if _is_symlink_or_reparse(archived) or _original_target(root, rel_path) is None:
        raise EntryDeletionError("JOURNAL_PATH_INVALID", "The deleted entry is a link.")
    raw = archived.read_bytes()
    manifest, problem = _load_manifest(_archive_manifest_path(archived))
    if manifest is not None:
        archive_rel = archived.relative_to(root).as_posix()
        _original, _code, problem = _validate_manifest_against_archive(manifest, archive_rel, raw)
    if problem is not None:
        raise EntryDeletionError("JOURNAL_RESTORE_FAILED", problem, {"rel_path": rel_path})

    # What the entry itself refers to, not what was moved with it: an attachment
    # two deleted entries share comes back with whichever returns first.
    moves: list[str] = []
    missing: list[str] = []
    for rel in _attachments_of(target, raw, root):
        live = root / rel
        stored = deleted_counterpart(live, root)
        if not stored.is_file():
            if not live.exists():
                missing.append(rel)
        elif not live.exists():
            moves.append(rel)
        elif live.read_bytes() != stored.read_bytes():
            raise EntryDeletionError(
                "JOURNAL_RESTORE_TARGET_EXISTS",
                "Another file now has the name of an attachment of this entry.",
                {"rel_path": rel_path, "attachment": rel},
            )
    facts = _facts(archived, rel_path, raw)
    return {**facts, "missing_attachments": missing}, raw, moves


def _used_in(text: str, attachments: list[str], path: Path, root: Path) -> list[str]:
    """Which of ``attachments`` the live file ``path`` uses.

    A file that spells out an attachment's dated path uses it, whatever the
    notation around it. Other spellings are resolved the way every reader
    resolves them; that is slow, so only where the file name occurs at all, or
    where YAML escapes may hide it.
    """
    folded = _folded(unquote(text))
    used = [rel for rel in attachments if _folded(rel.removeprefix("attachments/")) in folded]
    rest = [rel for rel in attachments if rel not in used]
    if any("\\" in text or _folded(rel.rsplit("/", 1)[-1]) in folded for rel in rest):
        refs: dict[str, list[dict[str, Any]]] = {}
        _collect_markdown_attachment_refs(path, text, root, refs)
        used += [rel for rel in rest if rel in refs]
    return used


def _folded(text: str) -> str:
    """Letter case and line wrapping do not tell two references apart."""
    return "".join(text.split()).casefold()


def _attachments_of(path: Path, raw: bytes, root: Path) -> list[str]:
    """The attachment paths an entry at ``path`` refers to."""
    refs: dict[str, list[dict[str, Any]]] = {}
    _collect_markdown_attachment_refs(path, raw.decode("utf-8", errors="replace"), root, refs)
    return sorted(
        rel
        for rel in refs
        if rel.startswith("attachments/") and _original_target(root, rel) is not None
    )


def _facts(path: Path, rel_path: str, raw: bytes) -> dict[str, Any]:
    """What a person needs to recognise the entry; a damaged file has them too."""
    metadata, body = parse_frontmatter(raw.decode("utf-8", errors="replace"))
    indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
    original = split_fragment_notes(metadata, body).original_text
    stored_id = metadata.get("id")
    return {
        "rel_path": rel_path,
        "id": stored_id if is_valid_entry_id(stored_id) else None,
        "title": indexable["title"],
        "display_label": display_label(indexable["title"], original, path),
        "date": str(metadata.get("date") or fragment_date_from_filename(path)),
        "entry_kind": classify_entry_kind(path, metadata),
    }


def _kind_of(path: Path, text: str, root: Path) -> str:
    if path.parent == root:
        return "document"
    return classify_entry_kind(path, parse_frontmatter(text)[0])


# ── moving files (journals lock held) ────────────────────────────────


def _archive(root: Path, rel_path: str, raw: bytes) -> dict[str, Any]:
    source = root / rel_path
    destination = deleted_counterpart(source, root)
    _set_aside_older_copy(root, rel_path, destination)
    return archive_file(
        root,
        source,
        raw,
        destination,
        issue_id=f"{_CATEGORY}:{rel_path}",
        category=_CATEGORY,
        facts={},
    )


def _set_aside_older_copy(root: Path, rel_path: str, destination: Path) -> None:
    """Keep a copy left by an earlier deletion (put back by hand, not restored)."""
    if not destination.exists():
        return
    aside = _archive_destination_under(
        root, DELETED_ENTRIES_ROOT, rel_path, destination.read_bytes()
    )
    manifest, _problem = _load_manifest(_archive_manifest_path(destination))
    destination.replace(aside)
    if manifest is not None:
        manifest["archive_path"] = aside.relative_to(root).as_posix()
        _write_json_atomic(_archive_manifest_path(aside), manifest)


def _move_attachments(root: Path, result: dict[str, Any]) -> None:
    """Move the attachments after their entry; one that cannot move stays put."""
    moved: list[str] = []
    problems: list[str] = []
    for rel in result["attachments"]["moves"]:
        try:
            _archive(root, rel, (root / rel).read_bytes())
            moved.append(rel)
        except (OSError, ArchivedBytesDiffer) as exc:
            problems.append(f"{rel}: {exc}")
            result["attachments"]["kept"].append({"rel_path": rel, "reason": "busy", "used_by": []})
    result["attachments"]["moves"] = moved
    if problems:
        _record(result, "attachments", "post_commit", "; ".join(problems))
    else:
        _record(result, "attachments", "post_commit")


def _bring_back(root: Path, rel_path: str) -> None:
    target = root / rel_path
    archived = deleted_counterpart(target, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    archived.replace(target)
    manifest_path = _archive_manifest_path(archived)
    manifest, _problem = _load_manifest(manifest_path)
    if manifest is not None:
        manifest["status"] = "restored"
        manifest["restored_at"] = datetime.now(timezone.utc).isoformat()
        try:
            _write_json_atomic(manifest_path, manifest)
        except OSError:
            pass  # The file is back; only the record of it is behind.


def _move_refused(rel_path: str, exc: OSError, code: str) -> EntryDeletionError:
    if isinstance(exc, PermissionError):
        return EntryDeletionError(
            "JOURNAL_FILE_BUSY",
            "A file is open in another program or not writable; the entry was not moved.",
            {"rel_path": rel_path, "cause": str(exc)},
        )
    return EntryDeletionError(code, str(exc), {"rel_path": rel_path})


# ── derived state (journals lock held; never undoes the move) ────────


def _refresh(
    result: dict[str, Any],
    *,
    fts_row: Callable[[], Any],
    cache_row: Callable[[], Any],
    links: Callable[[], Any],
) -> None:
    steps = (
        ("fts_row", fts_row),
        ("metadata_cache_row", cache_row),
        ("metadata_relations", links),
        ("index_b", _refresh_index_b),
    )
    for name, step in steps:
        try:
            step()
        except Exception as exc:  # noqa: BLE001 - the entry has already moved
            _record(result, name, "post_commit", str(exc))
        else:
            _record(result, name, "post_commit")
    result.update(derive_write_statuses(result["side_effects"], needs_confirmation=False))
    result.pop("success")


def _record(result: dict[str, Any], name: str, phase: str, error: str | None = None) -> None:
    failed = error is not None
    record_side_effect(
        result,
        name=name,
        phase=phase,
        status=(SideEffectExecutionStatus.FAILED if failed else SideEffectExecutionStatus.COMPLETE),
        blocking=phase == "commit",
        error=error,
        recovery_strategy="life-index index" if failed and name != "attachments" else None,
    )


def _refresh_index_b() -> None:
    outcome = refresh_index_b(False)
    if not outcome.get("success"):
        raise RuntimeError(str(outcome.get("error") or "Index B refresh failed"))


def _set_links(rel_path: str, targets: list[str]) -> None:
    conn = init_metadata_cache()
    try:
        replace_entry_relations(conn, rel_path, targets)
    finally:
        conn.close()


def _needs_row(row: Any) -> None:
    if row is None:
        raise RuntimeError("the restored entry produced no index row")


# ── small helpers ────────────────────────────────────────────────────


class _journals_lock:
    """The shared journals lock, with its timeout reported in this contract."""

    def __enter__(self) -> None:
        self._lock = FileLock(get_journals_lock_path(), timeout=FILE_LOCK_TIMEOUT_DEFAULT)
        try:
            self._lock.__enter__()
        except LockTimeoutError as exc:
            raise EntryDeletionError(
                "JOURNAL_LOCK_TIMEOUT", "Another write is in progress; try again shortly."
            ) from exc

    def __exit__(self, *exc_info: Any) -> None:
        self._lock.__exit__(*exc_info)


def _deleted_at(archived: Path) -> str:
    manifest, _problem = _load_manifest(_archive_manifest_path(archived))
    return str((manifest or {}).get("archived_at") or "")


def _restore_command(rel_path: str) -> str:
    return f"life-index journal restore --path {rel_path} --apply"


__all__ = [
    "EntryDeletionError",
    "already_deleted",
    "delete_entry",
    "deleted_entries",
    "restore_entry",
]
