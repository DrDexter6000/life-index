"""Low-risk maintenance repair execution."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from ..lib.config import FILE_LOCK_TIMEOUT_DEFAULT
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from .audit import _attachment_refs, _historical_revision_attachment_refs
from .plan import build_plan
from .restore import (
    ARCHIVE_MANIFEST_SCHEMA_VERSION,
    ARCHIVE_MANIFEST_SUFFIX,
    _write_json_atomic,
)

REPAIR_SCHEMA_VERSION = "m33.maintenance_repair.v0"
_TIMESTAMPED_JOURNAL_COPY_RE = re.compile(
    r"^(life-index_\d{4}-\d{2}-\d{2}_\d+)_\d{8}_\d{6}_\d{6}(?:_\d+)?\.md$"
)
_TIMESTAMPED_COPY_ARCHIVE_ROOT = ".trash/maintenance/timestamped-journal-copies"
_ENTITY_GRAPH_BACKUP_ARCHIVE_ROOT = ".trash/maintenance/entity-graph-backups"
_ORPHAN_ATTACHMENT_ARCHIVE_ROOT = ".trash/maintenance/orphan-attachments"
_ORPHAN_ATTACHMENT_CATEGORY = "orphan-attachments"
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _data_dir(data_dir: str | Path | None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    override = os.environ.get("LIFE_INDEX_DATA_DIR")
    if override:
        return Path(override)
    return Path.home() / "Documents" / "Life-Index"


def _file_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if not root.exists():
        return hashes
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            if rel == ".cache/journals.lock":
                # The shared journals lock is held (and therefore unreadable
                # through a second handle on Windows) while snapshots run.
                continue
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _changed_paths(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = set(before) ^ set(after)
    changed.update(path for path in before.keys() & after.keys() if before[path] != after[path])
    return sorted(changed)


def _allowed_index_b_path(path: str) -> bool:
    """The Index B repair may only touch the derived navigation tree (plus caches)."""
    if path.startswith(".life-index/index-b/"):
        return True
    return _allowed_index_cache_path(path)


def _allowed_index_cache_path(path: str) -> bool:
    return (
        path.startswith(".index/")
        or path.startswith(".cache/")
        or path.startswith(".life-index/cache/")
    )


def _is_relative_inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _canonical_rel_for_timestamped_copy(rel_path: str) -> str | None:
    path = Path(rel_path)
    match = _TIMESTAMPED_JOURNAL_COPY_RE.match(path.name)
    if not match:
        return None
    return path.with_name(f"{match.group(1)}.md").as_posix()


def _archive_destination(root: Path, rel_path: str, source_bytes: bytes) -> Path:
    base = root / _TIMESTAMPED_COPY_ARCHIVE_ROOT / rel_path
    if not base.exists():
        return base
    stem = base.stem
    suffix = base.suffix
    digest = hashlib.sha256(source_bytes).hexdigest()[:12]
    return base.with_name(f"{stem}.{digest}{suffix}")


def archive_destination_under(
    root: Path, archive_root: str, rel_path: str, source_bytes: bytes
) -> Path:
    base = root / archive_root / rel_path
    if not base.exists():
        return base
    stem = base.stem
    suffix = base.suffix
    digest = hashlib.sha256(source_bytes).hexdigest()[:12]
    candidate = base.with_name(f"{stem}.{digest}{suffix}")
    counter = 2
    while candidate.exists():
        candidate = base.with_name(f"{stem}.{digest}-{counter}{suffix}")
        counter += 1
    return candidate


_archive_destination_under = archive_destination_under


def _is_symlink_or_reparse_existing(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        stat_result = path.lstat()
    except OSError:
        return False
    return bool(getattr(stat_result, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)


def _path_has_reparse_component(base: Path, relative_parts: tuple[str, ...]) -> bool:
    if _is_symlink_or_reparse_existing(base):
        return True
    current = base
    for part in relative_parts:
        current = current / part
        try:
            if current.is_symlink():
                return True
            stat_result = current.lstat()
        except OSError:
            return False
        if getattr(stat_result, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT:
            return True
    return False


def _journals_lock_path(root: Path) -> Path:
    """The shared journals lock path, anchored to the explicit data root when given."""
    try:
        from ..lib.paths import get_user_data_dir

        env_root = get_user_data_dir().resolve()
    except Exception:
        env_root = None
    if env_root is not None and env_root == root.resolve():
        return get_journals_lock_path()
    return root / ".cache" / "journals.lock"


def orphan_attachment_source(root: Path, orphan_rel: str) -> tuple[Path | None, str]:
    pure = PurePosixPath(orphan_rel)
    if (
        not orphan_rel
        or "\\" in orphan_rel
        or pure.is_absolute()
        or pure.as_posix() != orphan_rel
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        return None, "Orphan attachment path is not a normalized data-relative path."
    if len(pure.parts) < 2 or pure.parts[0] != "attachments":
        return None, "Orphan attachment path is outside attachments/."
    attachments_root = root / "attachments"
    source = root.joinpath(*pure.parts)
    try:
        source.relative_to(attachments_root)
        source.resolve(strict=False).relative_to(attachments_root.resolve(strict=False))
    except (OSError, ValueError):
        return None, "Orphan attachment path escapes attachments/."
    if _path_has_reparse_component(attachments_root, pure.parts[1:]):
        return None, "Orphan attachment path passes through a symlink or reparse point."
    if not source.is_file():
        return None, "Orphan attachment is no longer a regular file."
    return source, ""


_orphan_attachment_source = orphan_attachment_source


def _orphan_attachment_precheck(root: Path, orphan_rel: str) -> str | None:
    source, message = _orphan_attachment_source(root, orphan_rel)
    if source is None:
        return message
    if orphan_rel in _attachment_refs(root):
        return "Attachment is now referenced by a live Markdown fixture."
    return None


def _orphan_rel_from_planned(planned_paths: list[str]) -> str | None:
    for path in planned_paths:
        if path.startswith("attachments/"):
            return path
    return None


def _looks_like_orphan_relative(rel: str) -> bool:
    pure = PurePosixPath(rel)
    return (
        bool(rel)
        and "\\" not in rel
        and not pure.is_absolute()
        and pure.as_posix() == rel
        and len(pure.parts) >= 2
        and pure.parts[0] == "attachments"
        and all(part not in {"", ".", ".."} for part in pure.parts)
    )


class ArchivedBytesDiffer(RuntimeError):
    """The file changed between being read and being moved; it was put back."""


def archive_file(
    root: Path,
    source: Path,
    source_bytes: bytes,
    destination: Path,
    *,
    issue_id: str,
    category: str,
    facts: dict[str, Any],
) -> dict[str, Any]:
    """Move one file under ``.trash/maintenance/`` beside its archive manifest.

    The caller holds the journals lock and has read ``source_bytes``. Either
    the file ends up archived, or an exception is raised and it is still in
    its original place. ``facts`` are added to the manifest. Returns it.
    """
    manifest: dict[str, Any] = {
        "schema_version": ARCHIVE_MANIFEST_SCHEMA_VERSION,
        "status": "archiving",
        "issue_id": issue_id,
        "category": category,
        "original_path": source.relative_to(root).as_posix(),
        "archive_path": destination.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(source_bytes).hexdigest(),
        "size": len(source_bytes),
        "archived_at": datetime.now(timezone.utc).isoformat(),
        **facts,
    }
    manifest_path = destination.with_name(destination.name + ARCHIVE_MANIFEST_SUFFIX)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(manifest_path, manifest)
    try:
        source.replace(destination)
        if destination.read_bytes() != source_bytes:
            raise ArchivedBytesDiffer(source.name)
    except (OSError, ArchivedBytesDiffer):
        if not source.exists():
            destination.replace(source)
        manifest_path.unlink(missing_ok=True)
        raise
    manifest["status"] = "archived"
    try:
        _write_json_atomic(manifest_path, manifest)
    except OSError:
        # The file is archived and its manifest restorable; only the status
        # word is behind.
        manifest["status"] = "archiving"
    return manifest


def _archive_orphan_attachment_locked(root: Path, issue_id: str, orphan_rel: str) -> dict[str, Any]:
    source, message = _orphan_attachment_source(root, orphan_rel)
    if source is None:
        return {
            "error_code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
            "exit_code": 2,
            "message": message,
        }
    if orphan_rel in _attachment_refs(root):
        return {
            "error_code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
            "exit_code": 2,
            "message": "Attachment is now referenced by a live Markdown fixture.",
        }
    source_bytes = source.read_bytes()
    historical_revision_refs = sorted(
        _historical_revision_attachment_refs(root).get(orphan_rel, [])
    )
    destination = _archive_destination_under(
        root, _ORPHAN_ATTACHMENT_ARCHIVE_ROOT, orphan_rel, source_bytes
    )
    if not _is_relative_inside(root, destination):
        return {
            "error_code": "MAINTENANCE_REPAIR_COMMAND_FAILED",
            "exit_code": 1,
            "message": "Archive destination escapes LIFE_INDEX_DATA_DIR.",
        }
    try:
        manifest = archive_file(
            root,
            source,
            source_bytes,
            destination,
            issue_id=issue_id,
            category=_ORPHAN_ATTACHMENT_CATEGORY,
            facts={"historical_revision_refs": historical_revision_refs},
        )
    except ArchivedBytesDiffer:
        return {
            "error_code": "MAINTENANCE_REPAIR_COMMAND_FAILED",
            "exit_code": 1,
            "message": "Archived attachment failed byte-for-byte verification.",
        }
    except OSError as exc:
        return {
            "error_code": "MAINTENANCE_REPAIR_COMMAND_FAILED",
            "exit_code": 1,
            "message": f"Archive move failed: {exc}",
        }
    return {
        "error_code": None,
        "exit_code": 0,
        "message": "",
        "archive_rel": manifest["archive_path"],
        "manifest_rel": manifest["archive_path"] + ARCHIVE_MANIFEST_SUFFIX,
    }


def _archive_loose_timestamped_copy(root: Path, planned_paths: list[str]) -> tuple[int, str]:
    duplicate_rel = next(
        (path for path in planned_paths if _canonical_rel_for_timestamped_copy(path) is not None),
        None,
    )
    if duplicate_rel is None:
        return 2, "No timestamped journal copy path was present in the repair plan."

    canonical_rel = _canonical_rel_for_timestamped_copy(duplicate_rel)
    if canonical_rel is None:
        return 2, "Timestamped journal copy path did not match the expected filename contract."

    source = root / duplicate_rel
    canonical = root / canonical_rel
    if not _is_relative_inside(root, source) or not _is_relative_inside(root, canonical):
        return 2, "Repair path escapes LIFE_INDEX_DATA_DIR."
    if not source.is_file():
        return 2, "Timestamped journal copy is no longer present."
    if not canonical.is_file():
        return 2, "Canonical journal original is missing."
    if ".revisions" in source.parts:
        return 2, "Timestamped copy is already inside .revisions; refusing automatic archive."

    source_bytes = source.read_bytes()
    canonical.read_bytes()
    destination = _archive_destination(root, duplicate_rel, source_bytes)
    if not _is_relative_inside(root, destination):
        return 2, "Archive destination escapes LIFE_INDEX_DATA_DIR."
    destination.parent.mkdir(parents=True, exist_ok=True)
    source.replace(destination)
    if destination.read_bytes() != source_bytes:
        return 2, "Archived timestamped copy failed byte-for-byte verification."
    return 0, ""


def _archive_entity_graph_backup(root: Path, planned_paths: list[str]) -> tuple[int, str]:
    backup_rel = next(
        (path for path in planned_paths if Path(path).name.startswith("entity_graph.yaml.backup")),
        None,
    )
    if backup_rel is None:
        return 2, "No entity_graph.yaml backup path was present in the repair plan."

    source = root / backup_rel
    canonical = root / "entity_graph.yaml"
    if not _is_relative_inside(root, source) or not _is_relative_inside(root, canonical):
        return 2, "Repair path escapes LIFE_INDEX_DATA_DIR."
    if not source.is_file():
        return 2, "Entity graph backup copy is no longer present."
    if not canonical.is_file():
        return 2, "Canonical entity_graph.yaml is missing."
    if source.name == "entity_graph.yaml":
        return 2, "Refusing to archive the canonical entity_graph.yaml."

    source_bytes = source.read_bytes()
    canonical.read_bytes()
    destination = _archive_destination_under(
        root, _ENTITY_GRAPH_BACKUP_ARCHIVE_ROOT, backup_rel, source_bytes
    )
    if not _is_relative_inside(root, destination):
        return 2, "Archive destination escapes LIFE_INDEX_DATA_DIR."
    destination.parent.mkdir(parents=True, exist_ok=True)
    source.replace(destination)
    if destination.read_bytes() != source_bytes:
        return 2, "Archived entity graph backup failed byte-for-byte verification."
    return 0, ""


def _run_subprocess(args: list[str], root: Path) -> tuple[int, str]:
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(root)
    proc = subprocess.run(
        [sys.executable, "-m", "tools", *args],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    return proc.returncode, proc.stdout + proc.stderr


def _base_payload(issue_id: str, dry_run: bool, planned_paths: list[str]) -> dict[str, Any]:
    return {
        "success": True,
        "schema_version": REPAIR_SCHEMA_VERSION,
        "command": "maintenance repair",
        "issue_id": issue_id,
        "dry_run": dry_run,
        "applied": False,
        "planned_paths": planned_paths,
        "changed_paths": [],
        "error": None,
    }


def run_repair(
    data_dir: str | Path | None,
    issue_id: str,
    *,
    apply: bool,
    ack: bool = False,
) -> tuple[dict[str, Any], int]:
    plan, plan_exit = build_plan(data_dir=data_dir, issue_id=issue_id)
    if plan_exit != 0:
        orphan_prefix = "attachments.orphan_attachment_candidate:"
        missing_orphan_rel = (
            issue_id[len(orphan_prefix) :] if issue_id.startswith(orphan_prefix) else ""
        )
        if apply and _looks_like_orphan_relative(missing_orphan_rel):
            error_code = (
                "MAINTENANCE_REPAIR_ACK_REQUIRED"
                if not ack
                else "MAINTENANCE_REPAIR_PRECONDITION_FAILED"
            )
            message = (
                "Archiving an orphan attachment requires explicit --ack confirmation."
                if not ack
                else (
                    "Orphan attachment is no longer referenced only by itself "
                    "(missing or now referenced by live Markdown)."
                )
            )
            return (
                {
                    "success": False,
                    "schema_version": REPAIR_SCHEMA_VERSION,
                    "command": "maintenance repair",
                    "issue_id": issue_id,
                    "dry_run": not apply,
                    "applied": False,
                    "planned_paths": [missing_orphan_rel],
                    "changed_paths": [],
                    "error": {"code": error_code, "message": message},
                },
                2,
            )
        return (
            {
                "success": False,
                "schema_version": REPAIR_SCHEMA_VERSION,
                "command": "maintenance repair",
                "issue_id": issue_id,
                "dry_run": not apply,
                "applied": False,
                "planned_paths": [],
                "changed_paths": [],
                "error": plan.get("error"),
            },
            plan_exit,
        )

    planned_paths = list(plan.get("touched_paths", []) or [])
    payload = _base_payload(issue_id, dry_run=not apply, planned_paths=planned_paths)
    if not plan.get("repairable"):
        payload["success"] = False
        payload["error"] = {
            "code": "MAINTENANCE_REPAIR_NOT_ALLOWED",
            "message": "Issue is not eligible for automatic maintenance repair.",
        }
        return payload, 2

    issue_domain = plan.get("domain")
    issue_type = plan.get("type")
    is_orphan_attachment = (
        issue_domain == "attachments" and issue_type == "orphan_attachment_candidate"
    )

    if is_orphan_attachment and not apply:
        root = _data_dir(data_dir)
        orphan_rel = _orphan_rel_from_planned(planned_paths)
        if orphan_rel is None:
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
                "message": "Orphan attachment path is missing from the repair plan.",
            }
            return payload, 2
        source, message = _orphan_attachment_source(root, orphan_rel)
        if source is None:
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
                "message": message,
            }
            return payload, 2
        source_bytes = source.read_bytes()
        destination = _archive_destination_under(
            root, _ORPHAN_ATTACHMENT_ARCHIVE_ROOT, orphan_rel, source_bytes
        )
        if not _is_relative_inside(root, destination):
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
                "message": "Archive destination escapes LIFE_INDEX_DATA_DIR.",
            }
            return payload, 2
        payload["archive_destination"] = destination.relative_to(root).as_posix()
        return payload, 0

    if is_orphan_attachment and not ack:
        payload["success"] = False
        payload["error"] = {
            "code": "MAINTENANCE_REPAIR_ACK_REQUIRED",
            "message": "Archiving an orphan attachment requires explicit --ack confirmation.",
        }
        return payload, 2

    if is_orphan_attachment:
        root = _data_dir(data_dir)
        orphan_rel = _orphan_rel_from_planned(planned_paths)
        if orphan_rel is None:
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
                "message": "Orphan attachment path is missing from the repair plan.",
            }
            return payload, 2
        precheck_error = _orphan_attachment_precheck(root, orphan_rel)
        if precheck_error is not None:
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_PRECONDITION_FAILED",
                "message": precheck_error,
            }
            return payload, 2
        lock_path = _journals_lock_path(root)
        try:
            with FileLock(lock_path, timeout=FILE_LOCK_TIMEOUT_DEFAULT):
                before = _file_hashes(root)
                result = _archive_orphan_attachment_locked(root, issue_id, orphan_rel)
                if result["error_code"] is not None:
                    payload["success"] = False
                    payload["applied"] = False
                    payload["error"] = {
                        "code": result["error_code"],
                        "message": result["message"],
                    }
                    return payload, int(result["exit_code"])
                after = _file_hashes(root)
                changed = _changed_paths(before, after)
                payload["changed_paths"] = changed
                payload["applied"] = True
                payload["archive_path"] = result["archive_rel"]
                payload["manifest_path"] = result["manifest_rel"]
                unsafe = [
                    path
                    for path in changed
                    if not (
                        path == orphan_rel or path.startswith(f"{_ORPHAN_ATTACHMENT_ARCHIVE_ROOT}/")
                    )
                ]
                if unsafe:
                    payload["success"] = False
                    payload["error"] = {
                        "code": "MAINTENANCE_REPAIR_UNSAFE_CHANGED_PATH",
                        "message": ("Repair changed paths outside the archive allowlist."),
                        "paths": unsafe,
                    }
                    return payload, 1
                return payload, 0
        except LockTimeoutError as exc:
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_COMMAND_FAILED",
                "message": str(exc),
            }
            return payload, 1
        except OSError as exc:
            payload["success"] = False
            payload["error"] = {
                "code": "MAINTENANCE_REPAIR_COMMAND_FAILED",
                "message": str(exc),
            }
            return payload, 1

    if not apply:
        return payload, 0

    root = _data_dir(data_dir)
    before = _file_hashes(root)

    if issue_domain == "layout" and issue_type == "stale_index_b":
        # Materializing Index B writes only .life-index/index-b/* (never the
        # legacy INDEX.md / index_YYYY*.md exports, never by-topic/), so the
        # derived-artifact allowlist passes cleanly.
        code, output = _run_subprocess(["index-tree", "materialize", "--json"], root)
        allowed = _allowed_index_b_path
    elif issue_domain == "search_index" and issue_type == "missing_rebuildable_index":
        code, output = _run_subprocess(["index", "--rebuild", "--fts-only", "--json"], root)
        allowed = _allowed_index_cache_path
    elif issue_domain == "revisions" and issue_type == "loose_timestamped_journal_copy":
        duplicate_rel = next(
            (
                path
                for path in planned_paths
                if _canonical_rel_for_timestamped_copy(path) is not None
            ),
            "",
        )
        code, output = _archive_loose_timestamped_copy(root, planned_paths)

        def allowed(path: str) -> bool:
            return path == duplicate_rel or path.startswith(f"{_TIMESTAMPED_COPY_ARCHIVE_ROOT}/")

    elif issue_domain == "revisions" and issue_type == "entity_graph_backup_copy":
        backup_rel = next(
            (
                path
                for path in planned_paths
                if Path(path).name.startswith("entity_graph.yaml.backup")
            ),
            "",
        )
        code, output = _archive_entity_graph_backup(root, planned_paths)

        def allowed(path: str) -> bool:
            return path == backup_rel or path.startswith(f"{_ENTITY_GRAPH_BACKUP_ARCHIVE_ROOT}/")

    else:
        payload["success"] = False
        payload["error"] = {
            "code": "MAINTENANCE_REPAIR_NOT_IMPLEMENTED",
            "message": "No automatic repair implementation exists for this issue type.",
        }
        return payload, 2

    after = _file_hashes(root)
    changed = _changed_paths(before, after)
    payload["changed_paths"] = changed
    payload["applied"] = code == 0

    unsafe = [path for path in changed if not allowed(path)]
    if code != 0:
        payload["success"] = False
        payload["applied"] = False
        payload["error"] = {
            "code": "MAINTENANCE_REPAIR_COMMAND_FAILED",
            "message": "Underlying rebuild command failed.",
            "detail": output[-500:],
        }
        return payload, 1
    if unsafe:
        payload["success"] = False
        payload["error"] = {
            "code": "MAINTENANCE_REPAIR_UNSAFE_CHANGED_PATH",
            "message": "Repair changed paths outside the derived-artifact allowlist.",
            "paths": unsafe,
        }
        return payload, 1
    return payload, 0


__all__ = ["REPAIR_SCHEMA_VERSION", "run_repair"]
