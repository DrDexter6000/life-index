"""Reversible restore of files archived under ``.trash/maintenance/``.

The maintenance archive trees hold non-canonical files that were moved out of
active paths after explicit confirmation. Restores are explicit, fail-closed,
and byte-verified: an archived copy is moved back to its original data-relative
path under the shared journals lock, never overwritten, and never unlinked.
"""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from ..lib.config import FILE_LOCK_TIMEOUT_DEFAULT
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from .audit import _historical_revision_attachment_refs

RESTORE_SCHEMA_VERSION = "m33.maintenance_restore.v0"
MAINTENANCE_TRASH_ROOT = ".trash/maintenance"
ARCHIVE_MANIFEST_SCHEMA_VERSION = "m33.maintenance_archive_manifest.v0"
ARCHIVE_MANIFEST_SUFFIX = ".manifest.json"
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _data_dir(data_dir: str | Path | None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    override = os.environ.get("LIFE_INDEX_DATA_DIR")
    if override:
        return Path(override)
    return Path.home() / "Documents" / "Life-Index"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_symlink_or_reparse(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        stat_result = path.lstat()
    except OSError:
        return False
    return bool(getattr(stat_result, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)


_is_symlink_or_reparse = is_symlink_or_reparse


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


def archive_manifest_path(archive_file: Path) -> Path:
    return archive_file.with_name(archive_file.name + ARCHIVE_MANIFEST_SUFFIX)


_archive_manifest_path = archive_manifest_path


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Atomically replace one JSON sidecar; the staging temp is dot-prefixed."""
    temp_path = path.with_name(f".{path.name}.tmp")
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(path)
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


_write_json_atomic = write_json_atomic


def _normalize_relative_posix(raw_path: Any) -> str | None:
    if not isinstance(raw_path, str) or not raw_path or "\\" in raw_path:
        return None
    pure = PurePosixPath(raw_path)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        return None
    normalized = pure.as_posix()
    if normalized != raw_path:
        return None
    return normalized


def _is_valid_archive_relative(archive_rel: str) -> bool:
    parts = PurePosixPath(archive_rel).parts
    if len(parts) < 3 or parts[0] != ".trash" or parts[1] != "maintenance":
        return False
    if parts[-1].endswith(ARCHIVE_MANIFEST_SUFFIX):
        return False
    return not any(part.startswith(".") for part in parts[2:])


def _is_valid_original_relative(original_rel: str) -> bool:
    parts = PurePosixPath(original_rel).parts
    return bool(parts) and parts[0] != ".trash"


def _archive_candidate(root: Path, archive_rel: str) -> Path | None:
    if not _is_valid_archive_relative(archive_rel):
        return None
    maintenance_root = root / ".trash" / "maintenance"
    candidate = root.joinpath(*PurePosixPath(archive_rel).parts)
    try:
        candidate.relative_to(maintenance_root)
        candidate.resolve(strict=False).relative_to(maintenance_root.resolve(strict=False))
    except (OSError, ValueError):
        return None
    return candidate


def original_target(root: Path, original_rel: str) -> Path | None:
    if not _is_valid_original_relative(original_rel):
        return None
    candidate = root.joinpath(*PurePosixPath(original_rel).parts)
    root_resolved = root.resolve(strict=False)
    try:
        resolved_relative = candidate.resolve(strict=False).relative_to(root_resolved)
    except (OSError, ValueError):
        return None
    if not resolved_relative.parts or resolved_relative.parts[0] == ".trash":
        return None
    return candidate


_original_target = original_target


def _infer_original_path(archive_rel: str) -> str | None:
    """Strip the ``.trash/maintenance/<category>/`` prefix from a legacy archive."""
    parts = PurePosixPath(archive_rel).parts
    if len(parts) < 3 or parts[0] != ".trash" or parts[1] != "maintenance":
        return None
    under_maintenance = parts[2:]
    if len(under_maintenance) >= 2:
        return PurePosixPath(*under_maintenance[1:]).as_posix()
    return under_maintenance[0]


def load_manifest(manifest_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not manifest_path.is_file():
        return None, None
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"Archive manifest is not valid JSON: {exc}"
    if not isinstance(payload, dict):
        return None, "Archive manifest root must be a JSON object."
    return payload, None


_load_manifest = load_manifest


def validate_manifest_against_archive(
    manifest: dict[str, Any],
    archive_rel: str,
    archive_bytes: bytes,
) -> tuple[str | None, str | None, str | None]:
    """Return ``(original_path, error_code, error_message)`` for one manifest."""
    manifest_archive = manifest.get("archive_path")
    if not isinstance(manifest_archive, str) or manifest_archive != archive_rel:
        return (
            None,
            "MAINTENANCE_RESTORE_HASH_MISMATCH",
            "Archive manifest archive_path does not match the requested archive.",
        )
    manifest_original = _normalize_relative_posix(manifest.get("original_path"))
    if manifest_original is None or not _is_valid_original_relative(manifest_original):
        return (
            None,
            "MAINTENANCE_RESTORE_PATH_INVALID",
            "Archive manifest original_path is not a safe data-relative path.",
        )
    manifest_sha = manifest.get("sha256")
    if not isinstance(manifest_sha, str) or manifest_sha != _sha256_bytes(archive_bytes):
        return (
            None,
            "MAINTENANCE_RESTORE_HASH_MISMATCH",
            "Archived file bytes do not match the archive manifest sha256.",
        )
    manifest_size = manifest.get("size")
    if (
        isinstance(manifest_size, int)
        and not isinstance(manifest_size, bool)
        and manifest_size != len(archive_bytes)
    ):
        return (
            None,
            "MAINTENANCE_RESTORE_HASH_MISMATCH",
            "Archived file size does not match the archive manifest size.",
        )
    return manifest_original, None, None


_validate_manifest_against_archive = validate_manifest_against_archive


def _historical_refs_for(
    manifest: dict[str, Any] | None,
    root: Path,
    original_path: str,
) -> list[str]:
    if manifest is not None:
        value = manifest.get("historical_revision_refs")
        if isinstance(value, list):
            return sorted({item for item in value if isinstance(item, str) and item})
    return sorted(_historical_revision_attachment_refs(root).get(original_path, []))


def _error_payload(base: dict[str, Any], code: str, message: str) -> dict[str, Any]:
    payload = dict(base)
    payload["success"] = False
    payload["applied"] = False
    payload["error"] = {"code": code, "message": message}
    return payload


def run_restore_list(
    data_dir: str | Path | None = None,
) -> tuple[dict[str, Any], int]:
    root = _data_dir(data_dir)
    entries: list[dict[str, Any]] = []
    maintenance_root = root / ".trash" / "maintenance"
    historical_cache: dict[str, list[str]] | None = None
    if maintenance_root.is_dir():
        for archive_file in sorted(maintenance_root.rglob("*")):
            if not archive_file.is_file() or archive_file.is_symlink():
                continue
            relative_to_maintenance = archive_file.relative_to(maintenance_root)
            if any(part.startswith(".") for part in relative_to_maintenance.parts):
                continue
            if archive_file.name.endswith(ARCHIVE_MANIFEST_SUFFIX):
                continue
            if _is_symlink_or_reparse(archive_file):
                continue
            archive_rel = archive_file.relative_to(root).as_posix()
            if not _is_valid_archive_relative(archive_rel):
                continue
            manifest_path = _archive_manifest_path(archive_file)
            manifest, _manifest_error = _load_manifest(manifest_path)
            if manifest is not None and manifest.get("status") == "restored":
                continue
            manifest_rel: str | None = None
            original_path: str | None = None
            if manifest is not None:
                candidate_original = _normalize_relative_posix(manifest.get("original_path"))
                if candidate_original is not None and _is_valid_original_relative(
                    candidate_original
                ):
                    original_path = candidate_original
                if manifest_path.is_file():
                    manifest_rel = manifest_path.relative_to(root).as_posix()
            if original_path is None:
                original_path = _infer_original_path(archive_rel)
            if original_path is None:
                continue
            if _original_target(root, original_path) is None:
                continue
            if manifest is not None:
                sha_value = manifest.get("sha256")
                sha256 = (
                    sha_value
                    if isinstance(sha_value, str) and sha_value
                    else _sha256_file(archive_file)
                )
                size_value = manifest.get("size")
                size = (
                    size_value
                    if isinstance(size_value, int) and not isinstance(size_value, bool)
                    else archive_file.stat().st_size
                )
                status_value = manifest.get("status")
                status = status_value if isinstance(status_value, str) else "archived"
                archived_at_value = manifest.get("archived_at")
                archived_at = archived_at_value if isinstance(archived_at_value, str) else None
                refs_value = manifest.get("historical_revision_refs")
                if isinstance(refs_value, list):
                    historical_refs = sorted(
                        {item for item in refs_value if isinstance(item, str) and item}
                    )
                else:
                    if historical_cache is None:
                        historical_cache = _historical_revision_attachment_refs(root)
                    historical_refs = sorted(historical_cache.get(original_path, []))
            else:
                sha256 = _sha256_file(archive_file)
                size = archive_file.stat().st_size
                status = "archived"
                archived_at = None
                if historical_cache is None:
                    historical_cache = _historical_revision_attachment_refs(root)
                historical_refs = sorted(historical_cache.get(original_path, []))
            entries.append(
                {
                    "archive_path": archive_rel,
                    "original_path": original_path,
                    "sha256": sha256,
                    "size": size,
                    "status": status,
                    "archived_at": archived_at,
                    "historical_revision_refs": historical_refs,
                    "manifest_path": manifest_rel,
                    "category": PurePosixPath(archive_rel).parts[2],
                }
            )
    payload: dict[str, Any] = {
        "success": True,
        "schema_version": RESTORE_SCHEMA_VERSION,
        "command": "maintenance restore",
        "mode": "list",
        "dry_run": True,
        "applied": False,
        "count": len(entries),
        "archives": entries,
        "items": entries,
        "archived_files": entries,
        "error": None,
    }
    return payload, 0


def run_restore(
    data_dir: str | Path | None,
    archive_path: str,
    *,
    apply: bool,
) -> tuple[dict[str, Any], int]:
    root = _data_dir(data_dir)
    dry_run = not apply
    archive_input = archive_path if isinstance(archive_path, str) else ""
    base: dict[str, Any] = {
        "success": False,
        "schema_version": RESTORE_SCHEMA_VERSION,
        "command": "maintenance restore",
        "mode": "apply" if apply else "dry_run",
        "dry_run": dry_run,
        "applied": False,
        "archive_path": archive_input,
        "original_path": None,
        "sha256": None,
        "error": None,
    }
    normalized_archive = _normalize_relative_posix(archive_input)
    if normalized_archive is None or not _is_valid_archive_relative(normalized_archive):
        return (
            _error_payload(
                base,
                "MAINTENANCE_RESTORE_PATH_INVALID",
                "Archive path must stay strictly inside .trash/maintenance/.",
            ),
            2,
        )
    archive_file = _archive_candidate(root, normalized_archive)
    if archive_file is None or _is_symlink_or_reparse(archive_file) or not archive_file.is_file():
        return (
            _error_payload(
                base,
                "MAINTENANCE_RESTORE_PATH_INVALID",
                "Archive path is not a restorable regular file under .trash/maintenance/.",
            ),
            2,
        )
    manifest_path = _archive_manifest_path(archive_file)
    manifest, manifest_error = _load_manifest(manifest_path)
    if manifest_error is not None:
        return (
            _error_payload(base, "MAINTENANCE_RESTORE_MANIFEST_INVALID", manifest_error),
            2,
        )
    try:
        archive_bytes = archive_file.read_bytes()
    except OSError as exc:
        return (
            _error_payload(
                base,
                "MAINTENANCE_RESTORE_PATH_INVALID",
                f"Cannot read archived file: {exc}",
            ),
            2,
        )
    if manifest is not None:
        original_path, error_code, error_message = _validate_manifest_against_archive(
            manifest, normalized_archive, archive_bytes
        )
        if error_code is not None:
            return _error_payload(base, error_code, error_message or ""), 2
        if original_path is None:  # pragma: no cover - defensive guard
            return (
                _error_payload(
                    base,
                    "MAINTENANCE_RESTORE_PATH_INVALID",
                    "Archive manifest original_path is missing.",
                ),
                2,
            )
    else:
        inferred = _infer_original_path(normalized_archive)
        normalized_original = _normalize_relative_posix(inferred)
        if normalized_original is None or not _is_valid_original_relative(normalized_original):
            return (
                _error_payload(
                    base,
                    "MAINTENANCE_RESTORE_PATH_INVALID",
                    "Cannot infer a safe original path for the archived file.",
                ),
                2,
            )
        original_path = normalized_original
    original_file = _original_target(root, original_path)
    if original_file is None:
        return (
            _error_payload(
                base,
                "MAINTENANCE_RESTORE_PATH_INVALID",
                "Original path escapes the data directory or targets .trash/.",
            ),
            2,
        )
    sha256 = _sha256_bytes(archive_bytes)
    historical_refs = _historical_refs_for(manifest, root, original_path)
    base["archive_path"] = normalized_archive
    base["original_path"] = original_path
    base["sha256"] = sha256
    if original_file.exists() or original_file.is_symlink():
        return (
            _error_payload(
                base,
                "MAINTENANCE_RESTORE_TARGET_EXISTS",
                "Original path is already occupied; refusing to overwrite.",
            ),
            2,
        )
    lock_path = _journals_lock_path(root)
    lock_cm: Any = (
        nullcontext()
        if dry_run and not lock_path.exists()
        else FileLock(lock_path, timeout=FILE_LOCK_TIMEOUT_DEFAULT)
    )
    try:
        with lock_cm:
            locked_archive = _archive_candidate(root, normalized_archive)
            if (
                locked_archive is None
                or _is_symlink_or_reparse(locked_archive)
                or not locked_archive.is_file()
            ):
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_PATH_INVALID",
                        "Archived file disappeared before restore.",
                    ),
                    2,
                )
            if original_file.exists() or original_file.is_symlink():
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_TARGET_EXISTS",
                        "Original path is already occupied; refusing to overwrite.",
                    ),
                    2,
                )
            try:
                current_bytes = locked_archive.read_bytes()
            except OSError as exc:
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_PATH_INVALID",
                        f"Cannot read archived file: {exc}",
                    ),
                    2,
                )
            if _sha256_bytes(current_bytes) != sha256:
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_HASH_MISMATCH",
                        "Archived file bytes changed after manifest verification.",
                    ),
                    2,
                )
            if dry_run:
                payload = dict(base)
                payload["success"] = True
                payload["dry_run"] = True
                payload["applied"] = False
                payload["historical_revision_refs"] = historical_refs
                payload["error"] = None
                return payload, 0
            try:
                original_file.parent.mkdir(parents=True, exist_ok=True)
                locked_archive.replace(original_file)
            except OSError as exc:
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_COMMAND_FAILED",
                        f"Cannot restore archived file: {exc}",
                    ),
                    1,
                )
            try:
                restored_bytes = original_file.read_bytes()
            except OSError as exc:
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_COMMAND_FAILED",
                        f"Cannot verify restored file: {exc}",
                    ),
                    1,
                )
            if restored_bytes != current_bytes:
                return (
                    _error_payload(
                        base,
                        "MAINTENANCE_RESTORE_HASH_MISMATCH",
                        "Restored file failed byte-for-byte verification.",
                    ),
                    2,
                )
            if manifest is not None:
                updated_manifest = dict(manifest)
                updated_manifest["status"] = "restored"
                updated_manifest["restored_at"] = _now_iso()
                try:
                    _write_json_atomic(manifest_path, updated_manifest)
                except OSError as exc:
                    return (
                        _error_payload(
                            base,
                            "MAINTENANCE_RESTORE_COMMAND_FAILED",
                            f"Cannot update archive manifest: {exc}",
                        ),
                        1,
                    )
            payload = dict(base)
            payload["success"] = True
            payload["dry_run"] = False
            payload["applied"] = True
            payload["historical_revision_refs"] = historical_refs
            payload["error"] = None
            return payload, 0
    except LockTimeoutError as exc:
        return (
            _error_payload(base, "MAINTENANCE_RESTORE_COMMAND_FAILED", str(exc)),
            1,
        )
    except OSError as exc:
        return (
            _error_payload(base, "MAINTENANCE_RESTORE_COMMAND_FAILED", str(exc)),
            1,
        )


__all__ = [
    "ARCHIVE_MANIFEST_SCHEMA_VERSION",
    "ARCHIVE_MANIFEST_SUFFIX",
    "MAINTENANCE_TRASH_ROOT",
    "RESTORE_SCHEMA_VERSION",
    "run_restore",
    "run_restore_list",
]
