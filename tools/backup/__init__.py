#!/usr/bin/env python3
"""
Life Index - Backup Tool
数据备份工具（支持增量备份）

Usage:
    python -m tools.backup --dest /path/to/backup
    python -m tools.backup --dest /path/to/backup --full
    python -m tools.backup --dest /path/to/backup --dry-run

Public API:
    from tools.backup import create_backup
    result = create_backup(dest_path="/path/to/backup")
"""

import hashlib
import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, cast

from ..lib.c8_documents import C8_DOCUMENTS
from ..lib.paths import get_journals_dir, get_by_topic_dir, get_attachments_dir, get_user_data_dir
from ..lib.journal_files import JournalFileKind, classify_journal_path
from ..lib.logger import get_logger
from ..lib.file_lock import FileLock, LockTimeoutError

logger = get_logger(__name__)

RECOVERY_MANIFEST_NAME = ".life-index-recovery-manifest.json"
RECOVERY_MANIFEST_SCHEMA = "life-index.backup-manifest.v1"
RECOVERY_MANIFEST_FIELDS = frozenset({"schema_version", "hash_algorithm", "complete", "artifacts"})
RECOVERY_ARTIFACT_FIELDS = frozenset({"path", "classification", "included", "sha256", "size"})
CANONICAL_SOURCE = "canonical_source"
REBUILDABLE_DERIVED = "rebuildable_derived"
LEGACY_RESTORE_WARNING = (
    "Legacy backup has no verified recovery manifest; restored files are unverified."
)
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
BACKUP_CATALOG_NAME = ".life-index-backup-manifest.json"
BACKUP_CATALOG_LOCK_NAME = ".life-index-backup-manifest.lock"
BACKUP_CATALOG_LOCK_TIMEOUT = 30.0

# Built-in exclusions are matched against the path relative to the source root
# being walked: one path component and one exact file name.
#
# There is deliberately no "*.tmp" rule. The old list carried one, but it was
# compared as literal text and never matched, so `.tmp` files under a source
# root have always been backed up. A file under Journals/ or attachments/ is
# canonical source whatever its name; dropping it by a name pattern would lose
# user data and would make a full backup disagree with its own inventory.
BUILTIN_EXCLUDED_PATH_COMPONENTS = frozenset({".cache"})
BUILTIN_EXCLUDED_NAMES = frozenset({BACKUP_CATALOG_NAME})


@dataclass(frozen=True)
class ArtifactPathPolicy:
    path: str
    classification: str
    included: bool
    canonical_required: bool


def calculate_file_hash(file_path: Path) -> str:
    """计算文件的 MD5 哈希值"""
    hash_md5 = hashlib.md5()
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()
    except (IOError, OSError) as e:
        logger.error(f"计算哈希失败 {file_path}: {e}")
        return ""


def load_backup_manifest(backup_dir: Path) -> Dict[str, Any]:
    """加载备份清单文件"""
    manifest_path = backup_dir / BACKUP_CATALOG_NAME
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data: Dict[str, Any] = json.load(f)
                return data
        except (json.JSONDecodeError, IOError) as e:
            logger.warning(f"无法加载备份清单: {e}")
    return {"backups": [], "files": {}}


def inspect_backup_catalog(backup_dir: Path) -> Dict[str, Any]:
    """Read-only inspection of a backup destination's catalog.

    Distinguishes a valid empty destination (existing directory with no catalog
    yet) from a missing/non-directory destination, an unreadable catalog,
    malformed JSON, or an invalid schema (e.g. non-object root or non-list
    ``backups``). Never writes to disk.
    """
    if not backup_dir.exists():
        return {
            "success": False,
            "error": f"Backup destination does not exist: {backup_dir}",
            "error_kind": "missing_dest",
            "backups": [],
        }
    if not backup_dir.is_dir():
        return {
            "success": False,
            "error": f"Backup destination is not a directory: {backup_dir}",
            "error_kind": "invalid_dest",
            "backups": [],
        }

    manifest_path = backup_dir / BACKUP_CATALOG_NAME
    if not manifest_path.exists():
        return {
            "success": True,
            "backups": [],
            "manifest_exists": False,
        }

    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "success": False,
            "error": f"Cannot read backup catalog: {exc}",
            "error_kind": "read_error",
            "backups": [],
        }

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "success": False,
            "error": f"Backup catalog JSON is malformed: {exc}",
            "error_kind": "malformed_json",
            "backups": [],
        }

    if not isinstance(data, dict):
        return {
            "success": False,
            "error": "Backup catalog root must be a JSON object",
            "error_kind": "invalid_schema",
            "backups": [],
        }

    if "files" in data and not isinstance(data["files"], dict):
        return {
            "success": False,
            "error": "Backup catalog 'files' field must be an object",
            "error_kind": "invalid_schema",
            "backups": [],
        }

    if "backups" not in data:
        backups: List[Any] = []
    else:
        raw_backups = data.get("backups")
        if not isinstance(raw_backups, list) or not all(
            isinstance(item, dict) for item in raw_backups
        ):
            return {
                "success": False,
                "error": "Backup catalog 'backups' field must be a list of objects",
                "error_kind": "invalid_schema",
                "backups": [],
            }
        backups = raw_backups

    return {
        "success": True,
        "backups": backups,
        "manifest_exists": True,
        "manifest": {
            **data,
            "backups": list(backups),
            "files": dict(data.get("files") or {}),
        },
    }


def save_backup_manifest(backup_dir: Path, manifest: Dict[str, Any]) -> bool:
    """保存备份清单文件"""
    manifest_path = backup_dir / BACKUP_CATALOG_NAME
    temp_path = manifest_path.with_name(manifest_path.name + ".tmp")
    try:
        temp_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(manifest_path)
        return True
    except (IOError, OSError, TypeError) as e:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError as cleanup_error:
            logger.error(f"无法清理备份清单临时文件 {temp_path}: {cleanup_error}")
        logger.error(f"无法保存备份清单: {e}")
        return False


def _publish_backup_catalog(
    backup_dir: Path,
    *,
    backup_record: Dict[str, Any],
    file_entries: Dict[str, Dict[str, Any]],
) -> bool:
    lock_path = backup_dir / BACKUP_CATALOG_LOCK_NAME
    try:
        with FileLock(lock_path, timeout=BACKUP_CATALOG_LOCK_TIMEOUT):
            catalog = inspect_backup_catalog(backup_dir)
            if not catalog["success"]:
                logger.error(f"拒绝覆写损坏的备份清单: {catalog['error']}")
                return False
            latest: Dict[str, Any] = catalog.get("manifest") or {"backups": [], "files": {}}
            merged_files = dict(latest.get("files") or {})
            merged_files.update(file_entries)

            merged_backups = list(latest.get("backups") or [])
            merged_backups.append(backup_record)
            return save_backup_manifest(
                backup_dir,
                {**latest, "backups": merged_backups, "files": merged_files},
            )
    except (IOError, OSError, LockTimeoutError) as e:
        logger.error(f"无法发布备份清单: {e}")
        return False


def _calculate_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with open(file_path, "rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_generated_journal_artifact(relative_path: Path) -> bool:
    # Shared kind rule (tools/lib/journal_files.py): index_/monthly_/yearly_ are
    # rebuildable derived artifacts, not user-authored journal content.
    return classify_journal_path(relative_path) is JournalFileKind.DERIVED_INDEX


def _create_backup_subdir(dest: Path, timestamp: str, *, dry_run: bool) -> Path:
    base_name = f"life-index-backup-{timestamp}"
    if dry_run:
        return dest / base_name

    counter = 0
    while True:
        suffix = "" if counter == 0 else f"-{counter:03d}"
        candidate = dest / f"{base_name}{suffix}"
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            counter += 1


def _is_reparse_point(path: Path) -> bool:
    try:
        stat_result = path.lstat()
    except OSError:
        return False
    if path.is_symlink():
        return True
    return bool(getattr(stat_result, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)


def _assert_contained_without_reparse(root: Path, candidate: Path) -> None:
    root_resolved = root.resolve(strict=True)
    try:
        relative = candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"artifact is outside recovery root: {candidate}") from exc

    current = root
    if _is_reparse_point(current):
        raise ValueError(f"reparse point is not allowed in recovery path: {current}")
    for part in relative.parts:
        current = current / part
        if current.exists() or current.is_symlink():
            if _is_reparse_point(current):
                raise ValueError(f"reparse point is not allowed in recovery path: {current}")

    candidate_resolved = candidate.resolve(strict=True)
    try:
        candidate_resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"artifact resolves outside recovery root: {candidate}") from exc


def _assert_existing_path_components_without_reparse(path: Path) -> None:
    absolute_path = path.absolute()
    current = Path(absolute_path.anchor)
    for part in absolute_path.parts[1:]:
        current = current / part
        if (current.exists() or current.is_symlink()) and _is_reparse_point(current):
            raise ValueError(f"reparse point is not allowed in restore path: {current}")


def _assert_destination_contained_without_reparse(root: Path, candidate: Path) -> None:
    _assert_existing_path_components_without_reparse(root)
    try:
        relative = candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"destination is outside requested root: {candidate}") from exc
    if root.exists() and _is_reparse_point(root):
        raise ValueError(f"restore destination root is a reparse point: {root}")
    root_resolved = root.resolve(strict=False)
    current = root
    for part in relative.parts:
        current = current / part
        if current.exists() or current.is_symlink():
            if _is_reparse_point(current):
                raise ValueError(f"reparse point is not allowed in restore path: {current}")
    try:
        candidate.resolve(strict=False).relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"destination resolves outside requested root: {candidate}") from exc


def _normalize_manifest_path(raw_path: Any) -> str:
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("artifact path must be a nonempty string")
    if "\\" in raw_path:
        raise ValueError(f"artifact path is not normalized: {raw_path}")
    pure_path = PurePosixPath(raw_path)
    if pure_path.is_absolute() or any(part in {"", ".", ".."} for part in pure_path.parts):
        raise ValueError(f"artifact path is unsafe: {raw_path}")
    normalized = pure_path.as_posix()
    if normalized != raw_path:
        raise ValueError(f"artifact path is not normalized: {raw_path}")
    return normalized


def _artifact_path_policy(raw_path: Any) -> ArtifactPathPolicy:
    path = _normalize_manifest_path(raw_path)
    parts = PurePosixPath(path).parts
    first = parts[0]
    if path == "entity_graph.yaml":
        return ArtifactPathPolicy(path, CANONICAL_SOURCE, True, True)
    if any(path == spec.filename for spec in C8_DOCUMENTS.values()):
        # The user-owned standing document (C8) and the stored revisions of
        # its previous versions under the data-root .revisions/ directory.
        return ArtifactPathPolicy(path, CANONICAL_SOURCE, True, True)
    if first == ".revisions" and len(parts) > 1:
        return ArtifactPathPolicy(path, CANONICAL_SOURCE, True, True)
    if len(parts) > 2 and parts[0] == ".trash" and parts[1] == "maintenance":
        # Reversible maintenance quarantine (archived orphans, manifests and
        # legacy maintenance archives) holds unique user bytes; it is canonical
        # source for full backups so machine restore never loses them.
        return ArtifactPathPolicy(path, CANONICAL_SOURCE, True, True)
    if first == "attachments" and len(parts) > 1:
        return ArtifactPathPolicy(path, CANONICAL_SOURCE, True, True)
    if first == "Journals" and len(parts) > 1:
        if _is_generated_journal_artifact(Path(parts[-1])):
            return ArtifactPathPolicy(path, REBUILDABLE_DERIVED, True, False)
        return ArtifactPathPolicy(path, CANONICAL_SOURCE, True, True)
    if first == "by-topic" and len(parts) > 1:
        return ArtifactPathPolicy(path, REBUILDABLE_DERIVED, True, False)
    if first == ".index" and len(parts) > 1:
        return ArtifactPathPolicy(path, REBUILDABLE_DERIVED, False, False)
    raise ValueError(f"artifact path is outside the closed recovery schema: {path}")


def _destination_filesystem_case_sensitive(destination: Path) -> bool:
    probe_parent = destination
    while not probe_parent.exists():
        parent = probe_parent.parent
        if parent == probe_parent:
            raise OSError(f"no existing directory is available for case probe: {destination}")
        probe_parent = parent
    if not probe_parent.is_dir():
        raise OSError(f"case probe parent is not a directory: {probe_parent}")

    probe_dir = Path(tempfile.mkdtemp(prefix=".life-index-case-probe-", dir=probe_parent))
    lower = probe_dir / "case-sensitive-probe"
    upper = probe_dir / "CASE-SENSITIVE-PROBE"
    try:
        lower.write_text("probe", encoding="utf-8")
        try:
            with upper.open("x", encoding="utf-8") as stream:
                stream.write("probe")
        except FileExistsError:
            return False
        return True
    finally:
        upper.unlink(missing_ok=True)
        lower.unlink(missing_ok=True)
        probe_dir.rmdir()


def _validate_manifest_path_identities(
    paths: List[str],
    *,
    included_paths: Optional[List[str]] = None,
    destination_case_sensitive: Optional[bool] = None,
    destination: Optional[Path] = None,
) -> None:
    exact_paths: set[str] = set()
    normalized_paths: List[str] = []
    for raw_path in paths:
        path = _normalize_manifest_path(raw_path)
        if path in exact_paths:
            raise ValueError(f"duplicate recovery artifact path: {path}")
        exact_paths.add(path)
        normalized_paths.append(path)

    case_paths = (
        normalized_paths
        if included_paths is None
        else [_normalize_manifest_path(path) for path in included_paths]
    )
    folded_paths: Dict[str, str] = {}
    case_collision: Optional[tuple[str, str]] = None
    for path in case_paths:
        folded = path.casefold()
        prior = folded_paths.get(folded)
        if prior is not None and prior != path and case_collision is None:
            case_collision = (prior, path)
        folded_paths[folded] = path

    if case_collision is None:
        return
    if destination_case_sensitive is None:
        if destination is None:
            raise ValueError("destination is required to validate case-colliding paths")
        destination_case_sensitive = _destination_filesystem_case_sensitive(destination)
    if not destination_case_sensitive:
        first, second = case_collision
        raise ValueError(
            "case-colliding recovery artifact paths are unsafe for destination: "
            f"{first}, {second}"
        )


def _validate_recovery_artifact(artifact: Any) -> ArtifactPathPolicy:
    if not isinstance(artifact, dict) or set(artifact) != RECOVERY_ARTIFACT_FIELDS:
        raise ValueError("artifact must contain exactly path/classification/included/sha256/size")
    policy = _artifact_path_policy(artifact["path"])
    if artifact["classification"] != policy.classification:
        raise ValueError(
            f"artifact classification mismatch for {policy.path}: "
            f"expected {policy.classification}"
        )
    if not isinstance(artifact["included"], bool) or artifact["included"] != policy.included:
        raise ValueError(
            f"artifact inclusion mismatch for {policy.path}: expected {policy.included}"
        )
    if not isinstance(artifact["sha256"], str) or not _SHA256_PATTERN.fullmatch(artifact["sha256"]):
        raise ValueError(f"artifact sha256 is invalid: {policy.path}")
    if (
        not isinstance(artifact["size"], int)
        or isinstance(artifact["size"], bool)
        or artifact["size"] < 0
    ):
        raise ValueError(f"artifact size is invalid: {policy.path}")
    return policy


def _is_dot_prefixed_relative_path(relative_path: Path) -> bool:
    """Whether any component is a dot-prefixed staging temp (skipped everywhere)."""
    return any(part.startswith(".") for part in relative_path.parts)


def _canonical_source_inventory(data_root: Path) -> Dict[str, Path]:
    inventory: Dict[str, Path] = {}
    journals = data_root / "Journals"
    if journals.exists():
        for file_path in sorted(journals.rglob("*")):
            if file_path.is_file():
                relative = file_path.relative_to(data_root).as_posix()
                if _artifact_path_policy(relative).canonical_required:
                    inventory[relative] = file_path
    attachments = data_root / "attachments"
    if attachments.exists():
        for file_path in sorted(attachments.rglob("*")):
            if file_path.is_file():
                relative = file_path.relative_to(data_root).as_posix()
                if _artifact_path_policy(relative).canonical_required:
                    inventory[relative] = file_path
    entity_graph = data_root / "entity_graph.yaml"
    if entity_graph.is_file() and _artifact_path_policy("entity_graph.yaml").canonical_required:
        inventory["entity_graph.yaml"] = entity_graph
    for spec in C8_DOCUMENTS.values():
        document = data_root / spec.filename
        if document.is_file():
            inventory[spec.filename] = document
    revisions_root = data_root / ".revisions"
    if revisions_root.is_dir():
        # Staging temps are never canonical: a dot-named entry (a mid-backup
        # `.steward-*` or `.steward-revision-*` temp) is skipped here and in
        # the copy walk, so the full-backup inventory-equality check stays
        # stable against a concurrent steward write.
        for file_path in sorted(revisions_root.iterdir()):
            if file_path.is_file() and not file_path.name.startswith("."):
                relative = file_path.relative_to(data_root).as_posix()
                if _artifact_path_policy(relative).canonical_required:
                    inventory[relative] = file_path
    maintenance_root = data_root / ".trash" / "maintenance"
    if maintenance_root.is_dir():
        # Quarantined bytes are canonical source: archive files and their
        # sidecar manifests are included, dot-prefixed staging temps skipped
        # here and in the copy walk so the full-backup inventory-equality
        # check stays exact.
        for file_path in sorted(maintenance_root.rglob("*")):
            if not file_path.is_file():
                continue
            if _is_dot_prefixed_relative_path(file_path.relative_to(maintenance_root)):
                continue
            relative = file_path.relative_to(data_root).as_posix()
            if _artifact_path_policy(relative).canonical_required:
                inventory[relative] = file_path
    return dict(sorted(inventory.items()))


def _iter_backup_source_files(src_dir: Path, *, skip_dot_prefixed: bool) -> List[Path]:
    """Regular source files under one backup root, optionally skipping dot temps."""
    files: List[Path] = []
    for file_path in src_dir.rglob("*"):
        if not file_path.is_file():
            continue
        if skip_dot_prefixed and _is_dot_prefixed_relative_path(file_path.relative_to(src_dir)):
            continue
        files.append(file_path)
    return files


def _backup_maintenance_archive(
    data_root: Path,
    backup_directory: Callable[..., None],
) -> None:
    """Copy ``.trash/maintenance/`` into the backup when present."""
    maintenance_dir = data_root / ".trash" / "maintenance"
    if not maintenance_dir.is_dir():
        return
    logger.info("备份维护归档文件...")
    backup_directory(maintenance_dir, ".trash/maintenance", skip_dot_prefixed=True)


def _relative_path_matches_pattern(relative_path: Path, pattern: str) -> bool:
    """Match a caller exclusion pattern against a relative path only.

    Caller patterns keep their documented "pattern" meaning: a glob over the
    slash-separated relative path or its file name, plus the historical
    substring test. The absolute path is deliberately not considered, because
    where the data directory lives must not change what a backup copies.
    """
    posix_path = relative_path.as_posix()
    return (
        pattern in posix_path
        or fnmatch(posix_path, pattern)
        or fnmatch(relative_path.name, pattern)
    )


def _is_excluded_relative_path(relative_path: Path, caller_patterns: List[str]) -> bool:
    """Decide exclusion from a path relative to the source root being walked."""
    if any(part in BUILTIN_EXCLUDED_PATH_COMPONENTS for part in relative_path.parts):
        return True
    if relative_path.name in BUILTIN_EXCLUDED_NAMES:
        return True
    return any(
        _relative_path_matches_pattern(relative_path, pattern) for pattern in caller_patterns
    )


def _canonical_relative_path_views(relative_path: str) -> List[Path]:
    """Relative views of one canonical artifact, never its absolute path.

    The inventory names an artifact relative to the data root; the copy walk
    sees a file relative to its own source root. The full-backup refusal checks
    both views so a caller pattern cannot be missed because of either base.
    """
    parts = PurePosixPath(relative_path).parts
    views = [Path(*parts)]
    if len(parts) > 1 and parts[0] in {"Journals", "attachments"}:
        views.append(Path(*parts[1:]))
    if len(parts) > 2 and parts[0] == ".trash" and parts[1] == "maintenance":
        views.append(Path(*parts[2:]))
    return views


def _artifact_record(
    *,
    path: str,
    file_path: Path,
) -> Dict[str, Any]:
    policy = _artifact_path_policy(path.replace("\\", "/"))
    return {
        "path": policy.path,
        "classification": policy.classification,
        "included": policy.included,
        "sha256": _calculate_sha256(file_path),
        "size": file_path.stat().st_size,
    }


def _write_recovery_manifest(backup_subdir: Path, artifacts: List[Dict[str, Any]]) -> Path:
    manifest_path = backup_subdir / RECOVERY_MANIFEST_NAME
    temp_path = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    payload = {
        "schema_version": RECOVERY_MANIFEST_SCHEMA,
        "hash_algorithm": "sha256",
        "complete": True,
        "artifacts": sorted(artifacts, key=lambda item: cast(str, item["path"])),
    }
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(manifest_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return manifest_path


def _validate_recovery_manifest(
    recovery_manifest: Any,
    *,
    backup: Path,
    dest: Path,
) -> List[tuple[Path, Path]]:
    if (
        not isinstance(recovery_manifest, dict)
        or set(recovery_manifest) != RECOVERY_MANIFEST_FIELDS
    ):
        raise ValueError("recovery manifest contains unknown or missing fields")
    if recovery_manifest.get("schema_version") != RECOVERY_MANIFEST_SCHEMA:
        raise ValueError("unsupported recovery manifest schema")
    if recovery_manifest.get("hash_algorithm") != "sha256":
        raise ValueError("unsupported recovery manifest hash algorithm")
    if recovery_manifest.get("complete") is not True:
        raise ValueError("recovery manifest is not complete")
    artifacts = recovery_manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("recovery manifest artifacts must be a list")

    validated_artifacts: List[tuple[Dict[str, Any], ArtifactPathPolicy]] = []
    for artifact in artifacts:
        policy = _validate_recovery_artifact(artifact)
        validated_artifacts.append((artifact, policy))
    _validate_manifest_path_identities(
        [policy.path for _, policy in validated_artifacts],
        included_paths=[policy.path for _, policy in validated_artifacts if policy.included],
        destination=dest,
    )

    restore_files: List[tuple[Path, Path]] = []
    backup_resolved = backup.resolve(strict=True)
    dest_resolved = dest.resolve(strict=False)
    for artifact, policy in validated_artifacts:
        if not policy.included:
            continue

        relative_path = Path(*PurePosixPath(policy.path).parts)
        source_file = backup / relative_path
        if not source_file.is_file():
            raise ValueError(f"recovery artifact missing: {policy.path}")
        _assert_contained_without_reparse(backup, source_file)
        try:
            source_file.resolve(strict=True).relative_to(backup_resolved)
        except ValueError as exc:
            raise ValueError(f"recovery artifact resolves outside backup: {policy.path}") from exc
        if source_file.stat().st_size != artifact["size"]:
            raise ValueError(f"recovery artifact size mismatch: {policy.path}")
        if _calculate_sha256(source_file) != artifact["sha256"]:
            raise ValueError(f"recovery artifact hash mismatch: {policy.path}")

        destination_file = dest / relative_path
        try:
            destination_file.resolve(strict=False).relative_to(dest_resolved)
        except ValueError as exc:
            raise ValueError(f"recovery destination escapes requested root: {policy.path}") from exc
        restore_files.append((source_file, destination_file))
    return restore_files


def _backup_standing_documents(
    *,
    data_root: Path,
    backup_subdir: Path,
    caller_exclude_patterns: List[str],
    manifest: Dict[str, Any],
    pending_file_entries: Dict[str, Dict[str, Any]],
    recovery_artifacts: List[Dict[str, Any]],
    result: Dict[str, Any],
    dry_run: bool,
    full: bool,
) -> None:
    """Back up ``alfred.md`` and its stored root ``.revisions/`` revisions.

    Both are canonical source (the recovery schema admits them). Dot-named
    entries in ``.revisions/`` are staging temps, never canonical: the
    canonical inventory skips them, so the copy walk must too — otherwise a
    mid-backup staging race would break the full-backup inventory-equality
    check.
    """
    for spec in C8_DOCUMENTS.values():
        document = data_root / spec.filename
        if not document.is_file():
            continue
        if _is_excluded_relative_path(Path(spec.filename), caller_exclude_patterns):
            result["files_excluded"] += 1
            continue
        try:
            _assert_contained_without_reparse(data_root, document)
            destination = backup_subdir / spec.filename
            if not dry_run:
                shutil.copy2(document, destination)
                recovery_artifacts.append(
                    _artifact_record(path=spec.filename, file_path=destination)
                )
            result["files_backed_up"] += 1
            file_entry = {
                "hash": calculate_file_hash(document),
                "mtime": document.stat().st_mtime,
                "size": document.stat().st_size,
            }
            manifest["files"][spec.filename] = file_entry
            pending_file_entries[spec.filename] = file_entry
        except (OSError, ValueError) as e:
            error_msg = f"备份失败 {document}: {e}"
            logger.error(error_msg)
            result["errors"].append(error_msg)

    revisions_root = data_root / ".revisions"
    if not revisions_root.is_dir():
        return
    for file_path in sorted(revisions_root.iterdir()):
        if not file_path.is_file() or file_path.name.startswith("."):
            continue
        relative_path = Path(".revisions") / file_path.name
        if _is_excluded_relative_path(relative_path, caller_exclude_patterns):
            result["files_excluded"] += 1
            continue
        file_key = relative_path.as_posix()
        try:
            _assert_contained_without_reparse(revisions_root, file_path)
            destination = backup_subdir / ".revisions" / file_path.name
            file_hash = calculate_file_hash(file_path)
            if not full and file_key in manifest.get("files", {}):
                old_hash = manifest["files"][file_key].get("hash", "")
                if old_hash == file_hash:
                    result["files_skipped"] += 1
                    continue
            if not dry_run:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file_path, destination)
                recovery_artifacts.append(
                    _artifact_record(
                        path=file_key,
                        file_path=destination,
                    )
                )
            result["files_backed_up"] += 1
            file_entry = {
                "hash": file_hash,
                "mtime": file_path.stat().st_mtime,
                "size": file_path.stat().st_size,
            }
            manifest["files"][file_key] = file_entry
            pending_file_entries[file_key] = file_entry
        except (IOError, OSError, ValueError) as e:
            error_msg = f"备份失败 {file_path}: {e}"
            logger.error(error_msg)
            result["errors"].append(error_msg)


def create_backup(
    dest_path: str,
    full: bool = False,
    dry_run: bool = False,
    exclude_patterns: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    创建 Life Index 数据备份

    Args:
        dest_path: 备份目标路径
        full: 是否执行全量备份（默认增量）
        dry_run: 模拟运行，不实际复制文件
        exclude_patterns: 排除的文件模式列表

    Returns:
        {
            "success": bool,
            "backup_path": str,
            "files_backed_up": int,
            "files_skipped": int,
            "files_excluded": int,
            "errors": List[str],
            "manifest_path": str,
            "recovery_manifest_path": str,
        }
    """
    result: Dict[str, Any] = {
        "success": False,
        "backup_path": "",
        "files_backed_up": 0,
        "files_skipped": 0,
        "files_excluded": 0,
        "errors": [],
        "manifest_path": "",
        "recovery_manifest_path": "",
    }

    try:
        dest = Path(dest_path)
        data_root = get_user_data_dir()
        if not dry_run:
            dest.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_subdir = _create_backup_subdir(dest, timestamp, dry_run=dry_run)
        result["backup_path"] = str(backup_subdir)

        # 加载之前的备份清单（用于增量备份）
        if dest.exists() and (dest / BACKUP_CATALOG_NAME).exists():
            catalog = inspect_backup_catalog(dest)
            if not catalog["success"]:
                result["errors"].append(f"备份清单无效: {catalog['error']}")
                return result
            manifest: Dict[str, Any] = catalog.get("manifest") or {"backups": [], "files": {}}
        else:
            manifest = {"backups": [], "files": {}}
        manifest.setdefault("files", {})
        pending_file_entries: Dict[str, Dict[str, Any]] = {}
        recovery_artifacts: List[Dict[str, Any]] = []

        caller_exclude_patterns = list(exclude_patterns or [])

        canonical_inventory = _canonical_source_inventory(data_root)
        if full:
            for relative_path in canonical_inventory:
                matched_pattern = next(
                    (
                        pattern
                        for pattern in caller_exclude_patterns
                        if any(
                            _relative_path_matches_pattern(view, pattern)
                            for view in _canonical_relative_path_views(relative_path)
                        )
                    ),
                    None,
                )
                if matched_pattern is not None:
                    result["errors"].append(
                        "Canonical source cannot be excluded from a full backup: "
                        f"{relative_path} (matched caller pattern {matched_pattern!r})"
                    )
            if result["errors"]:
                return result

        def backup_directory(
            src_dir: Path,
            dest_subdir: str,
            *,
            skip_dot_prefixed: bool = False,
        ) -> None:
            """备份单个目录"""
            if not src_dir.exists():
                logger.warning(f"源目录不存在: {src_dir}")
                return

            backup_dest = backup_subdir / dest_subdir
            if not dry_run:
                backup_dest.mkdir(parents=True, exist_ok=True)

            for file_path in _iter_backup_source_files(
                src_dir, skip_dot_prefixed=skip_dot_prefixed
            ):
                # 计算相对路径；排除规则只看相对路径，不看绝对位置
                rel_path = file_path.relative_to(src_dir)
                if _is_excluded_relative_path(rel_path, caller_exclude_patterns):
                    result["files_excluded"] += 1
                    continue
                try:
                    _assert_contained_without_reparse(src_dir, file_path)
                    dest_file = backup_dest / rel_path

                    # 增量备份：检查文件是否已更改
                    file_hash = calculate_file_hash(file_path)
                    file_key = f"{dest_subdir}/{rel_path}"

                    if not full and file_key in manifest.get("files", {}):
                        old_hash = manifest["files"][file_key].get("hash", "")
                        if old_hash == file_hash:
                            result["files_skipped"] += 1
                            continue

                    if not dry_run:
                        dest_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(file_path, dest_file)

                    result["files_backed_up"] += 1

                    # 更新清单
                    file_entry = {
                        "hash": file_hash,
                        "mtime": file_path.stat().st_mtime,
                        "size": file_path.stat().st_size,
                    }
                    manifest["files"][file_key] = file_entry
                    pending_file_entries[file_key] = file_entry
                    if not dry_run:
                        recovery_artifacts.append(
                            _artifact_record(
                                path=file_key,
                                file_path=dest_file,
                            )
                        )

                except (IOError, OSError, ValueError) as e:
                    error_msg = f"备份失败 {file_path}: {e}"
                    logger.error(error_msg)
                    result["errors"].append(error_msg)

        # 备份各个目录
        logger.info("备份日志文件...")
        backup_directory(get_journals_dir(), "Journals")

        logger.info("备份索引文件...")
        backup_directory(get_by_topic_dir(), "by-topic")

        logger.info("备份附件文件...")
        backup_directory(get_attachments_dir(), "attachments")

        _backup_maintenance_archive(data_root, backup_directory)

        entity_graph = get_user_data_dir() / "entity_graph.yaml"
        if entity_graph.is_file():
            if _is_excluded_relative_path(Path("entity_graph.yaml"), caller_exclude_patterns):
                result["files_excluded"] += 1
            else:
                try:
                    _assert_contained_without_reparse(data_root, entity_graph)
                    destination = backup_subdir / "entity_graph.yaml"
                    if not dry_run:
                        shutil.copy2(entity_graph, destination)
                        recovery_artifacts.append(
                            _artifact_record(
                                path="entity_graph.yaml",
                                file_path=destination,
                            )
                        )
                    result["files_backed_up"] += 1
                    file_entry = {
                        "hash": calculate_file_hash(entity_graph),
                        "mtime": entity_graph.stat().st_mtime,
                        "size": entity_graph.stat().st_size,
                    }
                    manifest["files"]["entity_graph.yaml"] = file_entry
                    pending_file_entries["entity_graph.yaml"] = file_entry
                except (IOError, OSError, ValueError) as e:
                    error_msg = f"备份失败 {entity_graph}: {e}"
                    logger.error(error_msg)
                    result["errors"].append(error_msg)

        _backup_standing_documents(
            data_root=data_root,
            backup_subdir=backup_subdir,
            caller_exclude_patterns=caller_exclude_patterns,
            manifest=manifest,
            pending_file_entries=pending_file_entries,
            recovery_artifacts=recovery_artifacts,
            result=result,
            dry_run=dry_run,
            full=full,
        )

        index_dir = get_user_data_dir() / ".index"
        if index_dir.exists():
            for file_path in sorted(index_dir.rglob("*")):
                if file_path.is_file():
                    try:
                        _assert_contained_without_reparse(index_dir, file_path)
                        recovery_artifacts.append(
                            _artifact_record(
                                path=f".index/{file_path.relative_to(index_dir).as_posix()}",
                                file_path=file_path,
                            )
                        )
                    except (IOError, OSError, ValueError) as e:
                        error_msg = f"备份源路径校验失败 {file_path}: {e}"
                        logger.error(error_msg)
                        result["errors"].append(error_msg)

        if (
            result["files_excluded"] > 0
            and result["files_backed_up"] == 0
            and result["files_skipped"] == 0
            and not result["errors"]
        ):
            result["errors"].append(
                "No source files were backed up: "
                f"{result['files_excluded']} source file(s) were excluded by pattern"
            )

        # 保存备份清单
        if not dry_run and not result["errors"]:
            if full:
                try:
                    _validate_manifest_path_identities(
                        [cast(str, artifact["path"]) for artifact in recovery_artifacts],
                        included_paths=[
                            cast(str, artifact["path"])
                            for artifact in recovery_artifacts
                            if _artifact_path_policy(artifact["path"]).included
                        ],
                        destination=backup_subdir,
                    )
                    manifest_canonical_paths = {
                        cast(str, artifact["path"])
                        for artifact in recovery_artifacts
                        if _artifact_path_policy(artifact["path"]).canonical_required
                    }
                    expected_canonical_paths = set(canonical_inventory)
                    if manifest_canonical_paths != expected_canonical_paths:
                        missing = sorted(expected_canonical_paths - manifest_canonical_paths)
                        unexpected = sorted(manifest_canonical_paths - expected_canonical_paths)
                        raise RuntimeError(
                            "canonical source inventory mismatch: "
                            f"missing={missing}, unexpected={unexpected}"
                        )
                    recovery_manifest_path = _write_recovery_manifest(
                        backup_subdir, recovery_artifacts
                    )
                    result["recovery_manifest_path"] = str(recovery_manifest_path)
                except (IOError, OSError, RuntimeError, ValueError) as e:
                    error_msg = f"无法保存恢复清单 {backup_subdir / RECOVERY_MANIFEST_NAME}: {e}"
                    logger.error(error_msg)
                    result["errors"].append(error_msg)

        if not dry_run and not result["errors"]:
            backup_record: Dict[str, Any] = {
                "timestamp": timestamp,
                "type": "full" if full else "incremental",
                "path": str(backup_subdir),
                "files_backed_up": result["files_backed_up"],
                "files_skipped": result["files_skipped"],
            }
            if _publish_backup_catalog(
                dest,
                backup_record=backup_record,
                file_entries=pending_file_entries,
            ):
                result["manifest_path"] = str(dest / BACKUP_CATALOG_NAME)
            else:
                result["errors"].append(
                    f"无法保存备份清单: {dest / '.life-index-backup-manifest.json'}"
                )

        result["success"] = len(result["errors"]) == 0

        logger.info(
            f"备份完成: {result['files_backed_up']} 个文件已备份, "
            f"{result['files_skipped']} 个文件已跳过, "
            f"{result['files_excluded']} 个文件已排除"
        )

    except (OSError, IOError, RuntimeError) as e:
        error_msg = f"备份过程出错: {e}"
        logger.error(error_msg)
        result["errors"].append(error_msg)

    return result


def list_backups(backup_dir: Path) -> List[Dict[str, Any]]:
    """列出所有备份记录"""
    manifest = load_backup_manifest(backup_dir)
    return cast(List[Dict[str, Any]], manifest.get("backups", []))


def _collect_legacy_restore_files(
    backup: Path, dest: Path
) -> tuple[List[tuple[Path, Path]], Optional[str]]:
    """Collect validated ``(src, dest)`` pairs for an unmanifested backup directory."""
    restore_files: List[tuple[Path, Path]] = []
    for subdir in ["Journals", "by-topic", "attachments", ".trash/maintenance", ".revisions"]:
        src = backup / subdir
        if not src.exists():
            continue
        if not src.is_dir() or _is_reparse_point(src):
            return [], f"Legacy restore path is not a real directory: {src}"
        for file_path in src.rglob("*"):
            if not file_path.is_file():
                continue
            try:
                _assert_contained_without_reparse(backup, file_path)
                destination_file = dest / subdir / file_path.relative_to(src)
                _assert_destination_contained_without_reparse(dest, destination_file)
                restore_files.append((file_path, destination_file))
            except (OSError, ValueError) as e:
                return [], f"Legacy restore path validation failed {file_path}: {e}"
    for root_filename in [
        "entity_graph.yaml",
        *(spec.filename for spec in C8_DOCUMENTS.values()),
    ]:
        src_file = backup / root_filename
        if not src_file.exists():
            continue
        if not src_file.is_file() or _is_reparse_point(src_file):
            return [], f"Legacy restore path is not a real file: {src_file}"
        try:
            _assert_contained_without_reparse(backup, src_file)
            destination_file = dest / root_filename
            _assert_destination_contained_without_reparse(dest, destination_file)
            restore_files.append((src_file, destination_file))
        except (OSError, ValueError) as e:
            return [], f"Legacy restore path validation failed {src_file}: {e}"
    return restore_files, None


def restore_backup(
    backup_path: str,
    dest_path: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    从备份恢复数据

    Args:
        backup_path: 备份目录路径
        dest_path: 恢复目标路径（默认 get_user_data_dir()）
        dry_run: 模拟运行

    Returns:
        恢复结果
    """
    result: Dict[str, Any] = {
        "success": False,
        "files_restored": 0,
        "errors": [],
        "restore_mode": "unknown",
        "recovery_manifest_verified": False,
        "warnings": [],
    }

    try:
        backup = Path(backup_path)
        dest = Path(dest_path) if dest_path else get_user_data_dir()

        if not backup.exists():
            cast(List[str], result["errors"]).append(f"备份目录不存在: {backup}")
            return result
        if not backup.is_dir() or _is_reparse_point(backup):
            cast(List[str], result["errors"]).append(
                f"Restore backup root must be a real directory, not a reparse point: {backup}"
            )
            return result

        try:
            _assert_existing_path_components_without_reparse(dest)
        except ValueError as e:
            cast(List[str], result["errors"]).append(
                f"Restore destination path validation failed: {e}"
            )
            return result

        if dest.exists():
            if not dest.is_dir() or _is_reparse_point(dest):
                cast(List[str], result["errors"]).append(
                    f"Restore destination must be a real directory, not a reparse point: {dest}"
                )
                return result
            if any(dest.iterdir()):
                cast(List[str], result["errors"]).append(
                    f"Restore destination is nonempty; refusing overlay before mutation: {dest}"
                )
                return result

        recovery_manifest_path = backup / RECOVERY_MANIFEST_NAME
        restore_files: List[tuple[Path, Path]] = []
        if recovery_manifest_path.exists():
            try:
                recovery_manifest = json.loads(recovery_manifest_path.read_text(encoding="utf-8"))
                restore_files = _validate_recovery_manifest(
                    recovery_manifest,
                    backup=backup,
                    dest=dest,
                )
                result["restore_mode"] = "manifest_verified"
                result["recovery_manifest_verified"] = True
            except (IOError, OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                cast(List[str], result["errors"]).append(
                    f"恢复清单验证失败 {recovery_manifest_path}: {e}"
                )
                return result
        else:
            result["restore_mode"] = "legacy_unverified"
            cast(List[str], result["warnings"]).append(LEGACY_RESTORE_WARNING)
            restore_files, legacy_error = _collect_legacy_restore_files(backup, dest)
            if legacy_error is not None:
                cast(List[str], result["errors"]).append(legacy_error)
                return result

        if dry_run:
            result["files_restored"] = len(restore_files)
            result["success"] = True
            return result

        destination_existed = dest.exists()
        created_directories: List[Path] = []
        attempted_files: List[Path] = []

        def ensure_directory(directory: Path) -> None:
            missing: List[Path] = []
            current = directory
            while not current.exists():
                missing.append(current)
                if current == dest:
                    break
                current = current.parent
            _assert_destination_contained_without_reparse(dest, directory)
            directory.mkdir(parents=True, exist_ok=True)
            created_directories.extend(reversed(missing))

        for file_path, dest_file in restore_files:
            try:
                _assert_contained_without_reparse(backup, file_path)
                _assert_destination_contained_without_reparse(dest, dest_file)
                ensure_directory(dest_file.parent)
                attempted_files.append(dest_file)
                shutil.copy2(file_path, dest_file)
                result["files_restored"] += 1
            except (IOError, OSError, ValueError) as e:
                error_msg = f"恢复失败 {file_path}: {e}"
                logger.error(error_msg)
                cast(List[str], result["errors"]).append(error_msg)
                rollback_errors: List[str] = []
                for attempted_file in reversed(attempted_files):
                    try:
                        attempted_file.unlink(missing_ok=True)
                    except OSError as rollback_error:
                        rollback_errors.append(f"{attempted_file}: {rollback_error}")
                for created_directory in sorted(
                    set(created_directories), key=lambda path: len(path.parts), reverse=True
                ):
                    try:
                        created_directory.rmdir()
                    except FileNotFoundError:
                        pass
                    except OSError as rollback_error:
                        rollback_errors.append(f"{created_directory}: {rollback_error}")
                if not destination_existed and dest.exists():
                    try:
                        dest.rmdir()
                    except OSError as rollback_error:
                        rollback_errors.append(f"{dest}: {rollback_error}")
                result["files_restored"] = 0
                if rollback_errors:
                    cast(List[str], result["errors"]).append(
                        "Restore compensation failed: " + "; ".join(rollback_errors)
                    )
                return result

        result["success"] = True
        logger.info(f"恢复完成: {result['files_restored']} 个文件已恢复")

    except (OSError, IOError, RuntimeError) as e:
        error_msg = f"恢复过程出错: {e}"
        logger.error(error_msg)
        cast(List[str], result["errors"]).append(error_msg)

    return result


__all__ = [
    "create_backup",
    "restore_backup",
    "list_backups",
    "RECOVERY_MANIFEST_NAME",
    "RECOVERY_MANIFEST_SCHEMA",
]
