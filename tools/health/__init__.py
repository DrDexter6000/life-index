"""Installation health checks — canonical health domain envelope.

Extracted from the CLI composition root (``tools.__main__``) so production
code can build the health payload without importing command registration.
The direct ``health`` route in ``tools.__main__`` and the host-agent-channel
dispatcher both consume this package.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version as package_version
from pathlib import Path
from typing import Any, Dict, List, Tuple

from tools.lib.bootstrap_manifest import (
    read_bootstrap_manifest as _read_bootstrap_manifest,
)
from tools.lib.config import get_model_cache_dir  # noqa: F401 — tests patch this seam
from tools.lib.git_freshness import (
    detect_git_freshness,
    detect_git_worktree_status,
    run_git_local,
)
from tools.lib.journal_files import (
    days_since_journal_date,
    latest_journal_date,
    scan_journal_files,
)
from tools.lib.paths import get_journals_dir, get_user_data_dir
from tools.lib.program_identity import get_package_version, get_program_commit

HEALTH_SCHEMA_VERSION = "m16.health.v0"
INDEX_TREE_REBUILD_COMMAND = "life-index index"
CHRONIC_HEALTH_CHECKS = {"virtual_env", "data_directory", "entity_graph", "index_tree"}
CHANGELOG_POINTER = "CHANGELOG.md"
DIRTY_WORKTREE_WARNING = (
    "Repository clone has uncommitted changes; dirty clones can cause "
    "Life Index upgrades to fail."
)
DIRTY_WORKTREE_SUGGESTED_COMMAND = "git --no-optional-locks status --short"
DERIVED_INDEX_NOTE = "Writes derived index artifacts only; source journals are not modified."
REPO_RECOVERY_NOTE = (
    "Read-only inspection of uncommitted checkout changes; leave them untouched and ask the owner."
)
UPGRADE_REFRESH_NOTE = "Read-only upgrade planning; follow the returned onboarding pointer."
READ_ONLY_ENTITY_REVIEW_NOTE = (
    "Read-only review queue/audit command unless an explicit action is supplied."
)

BOOTSTRAP_MANIFEST_PATH = Path(__file__).resolve().parents[2] / "bootstrap-manifest.json"


def read_bootstrap_manifest(manifest_path: Path | None = None) -> Dict[str, Any]:
    return _read_bootstrap_manifest(manifest_path or BOOTSTRAP_MANIFEST_PATH)


def get_version_info() -> Dict[str, Any]:
    return {
        "package_version": get_package_version(),
        "commit": get_program_commit(),
        "bootstrap_manifest": read_bootstrap_manifest(),
    }


def _raw_installed_package_version() -> str | None:
    try:
        return package_version("life-index")
    except PackageNotFoundError:
        return None


def _run_git_local(checkout: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return run_git_local(checkout, args)


def _detect_local_git_worktree(checkout: Path) -> Dict[str, Any]:
    return detect_git_worktree_status(checkout, run_git=_run_git_local)


def _detect_local_git_freshness(checkout: Path | None) -> Dict[str, Any]:
    return detect_git_freshness(checkout, run_git=_run_git_local, include_worktree=True)


def _detect_upgrade_freshness_state() -> Dict[str, Any]:
    """Local-only session freshness signal for health output."""
    manifest = read_bootstrap_manifest()
    manifest_version = manifest.get("repo_version")
    if not isinstance(manifest_version, str):
        manifest_version = None

    installed_version = _raw_installed_package_version()
    checkout = BOOTSTRAP_MANIFEST_PATH.parent
    install_type = "editable" if (checkout / ".git").exists() else "package"
    git_status = _detect_local_git_freshness(checkout if install_type == "editable" else None)

    update_reasons: list[str] = []
    if installed_version and manifest_version and installed_version != manifest_version:
        update_reasons.append("install_mismatch")
    if int(git_status.get("git_behind_count") or 0) > 0:
        update_reasons.append("git_behind")

    freshness_error = git_status.get("git_error")
    offline_disabled = (
        os.environ.get("LIFE_INDEX_NO_NET") == "1"
        or freshness_error == "disabled by LIFE_INDEX_NO_NET"
    )
    suggested_refresh_step: str | None = None
    if not offline_disabled and (update_reasons or freshness_error):
        suggested_refresh_step = "life-index upgrade --plan --json"

    return {
        "installed_version": installed_version,
        "manifest_version": manifest_version,
        "install_type": install_type,
        "freshness": (
            "update_available" if update_reasons else "unknown" if freshness_error else "current"
        ),
        "update_available": (
            ("git-behind" if "git_behind" in update_reasons else "install-mismatch")
            if update_reasons
            else None
        ),
        "update_reasons": update_reasons,
        "suggested_refresh_step": suggested_refresh_step,
        "freshness_error": freshness_error,
        **git_status,
    }


def _check_upgrade_freshness() -> Tuple[Dict[str, Any], str]:
    try:
        state = _detect_upgrade_freshness_state()
    except Exception as exc:
        check: Dict[str, Any] = {
            "name": "upgrade_freshness",
            "status": "info",
            "freshness": "unknown",
            "installed_version": None,
            "manifest_version": None,
            "install_type": "unknown",
            "update_available": None,
            "update_reasons": [],
            "suggested_refresh_step": None,
            "freshness_error": str(exc),
            "changelog": CHANGELOG_POINTER,
            "git": {
                "freshness": "unknown",
                "upstream": None,
                "behind_count": None,
                "ahead_count": None,
                "error": str(exc),
                "dirty": None,
                "dirty_count": None,
                "dirty_error": str(exc),
            },
            "suggested_command": None,
        }
        return check, ""

    update_reasons = list(state.get("update_reasons") or [])
    dirty_worktree = state.get("git_worktree_dirty") is True
    status = (
        "warning"
        if update_reasons or dirty_worktree
        else "info" if state.get("freshness_error") else "ok"
    )
    suggested_refresh_step = state.get("suggested_refresh_step")
    if suggested_refresh_step:
        suggested_refresh_step = "life-index upgrade --plan --json"

    check = {
        "name": "upgrade_freshness",
        "status": status,
        "freshness": state.get("freshness", "unknown"),
        "installed_version": state.get("installed_version"),
        "manifest_version": state.get("manifest_version"),
        "install_type": state.get("install_type", "unknown"),
        "update_available": state.get("update_available"),
        "update_reasons": update_reasons,
        "suggested_refresh_step": suggested_refresh_step,
        "freshness_error": state.get("freshness_error"),
        "changelog": CHANGELOG_POINTER,
        "git": {
            "freshness": state.get("git_freshness"),
            "upstream": state.get("git_upstream"),
            "behind_count": state.get("git_behind_count"),
            "ahead_count": state.get("git_ahead_count"),
            "error": state.get("git_error"),
            "dirty": state.get("git_worktree_dirty"),
            "dirty_count": state.get("git_worktree_dirty_count"),
            "dirty_error": state.get("git_worktree_dirty_error"),
        },
        "suggested_command": (DIRTY_WORKTREE_SUGGESTED_COMMAND if dirty_worktree else None),
    }

    if check["suggested_refresh_step"]:
        check["suggested_refresh_step_side_effect"] = "read"
        check["suggested_refresh_step_side_effect_note"] = UPGRADE_REFRESH_NOTE

    if dirty_worktree:
        check["warning"] = DIRTY_WORKTREE_WARNING
        check["side_effect"] = "read"
        check["side_effect_note"] = REPO_RECOVERY_NOTE

    if not update_reasons:
        return check, ""

    reason = str(state.get("update_available") or ",".join(update_reasons))
    offline_disabled = (
        os.environ.get("LIFE_INDEX_NO_NET") == "1"
        or state.get("freshness_error") == "disabled by LIFE_INDEX_NO_NET"
    )
    if offline_disabled and not check["suggested_refresh_step"]:
        issue = (
            f"Life Index upgrade freshness reports {reason} "
            "(offline mode: network refresh check disabled by LIFE_INDEX_NO_NET=1). "
            f"See {CHANGELOG_POINTER}."
        )
    else:
        step = check["suggested_refresh_step"] or "life-index bootstrap --json"
        issue = (
            f"Life Index upgrade freshness reports {reason}; run: {step}; "
            f"then follow the returned onboarding pointer. See {CHANGELOG_POINTER}."
        )
    check["issue"] = issue
    return check, issue


def _check_python_version() -> Tuple[Dict[str, Any], str, bool]:
    """检查 Python 版本"""
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 11)
    check = {
        "name": "python_version",
        "status": "ok" if py_ok else "error",
        "value": py_version,
        "required": ">=3.11",
    }
    issue = f"Python {py_version} is too old. Requires >=3.11." if not py_ok else ""
    return check, issue, not py_ok


def _check_venv() -> Tuple[Dict[str, Any], str]:
    """检查虚拟环境"""
    in_venv = sys.prefix != sys.base_prefix
    venv_path = sys.prefix if in_venv else None
    check = {
        "name": "virtual_env",
        "status": "ok" if in_venv else "warning",
        "active": in_venv,
        "path": venv_path,
    }
    if not in_venv:
        issue = (
            "Not running inside a virtual environment. "
            "Recommended: create venv with 'python -m venv .venv' in skill directory."
        )
    else:
        issue = ""
    return check, issue


def _check_pyyaml() -> Tuple[Dict[str, Any], str, bool]:
    """检查 pyyaml 依赖"""
    try:
        import yaml

        yaml_version = getattr(yaml, "__version__", "unknown")
        return (
            {
                "name": "pyyaml",
                "status": "ok",
                "version": yaml_version,
            },
            "",
            False,
        )
    except ImportError:
        return (
            {
                "name": "pyyaml",
                "status": "error",
                "version": None,
            },
            "pyyaml is not installed. Run: pip install pyyaml",
            True,
        )


def _check_data_dir(
    *,
    data_dir: Path | None = None,
    journals_dir: Path | None = None,
) -> Tuple[Dict[str, Any], str]:
    """检查数据目录.

    ``data_dir`` / ``journals_dir`` are injectable so the CLI composition root
    can keep honoring its own legacy path-resolution seam.

    One ``scan_journal_files`` walk supplies the journal count, the newest
    journal date **and** the scan's completeness: when any path could not be
    read or listed, the newest journal may live behind an unreadable path, so
    the freshness answer is explicitly unknown and the check degrades to a
    warning instead of certifying a stale archive as healthy.
    """
    data_dir = data_dir if data_dir is not None else get_user_data_dir()
    journals_dir = journals_dir if journals_dir is not None else get_journals_dir()
    data_exists = data_dir.exists()
    scan = scan_journal_files(journals_dir)
    journal_count = len(scan.stats)
    last_journal_date = latest_journal_date(item.path for item in scan.stats)
    scan_complete = not scan.unreadable_paths
    check: Dict[str, Any] = {
        "name": "data_directory",
        "status": "ok" if data_exists else "info",
        "path": str(data_dir),
        "exists": data_exists,
        "journal_count": journal_count,
        "last_journal_date": last_journal_date,
        "days_since_last_journal": days_since_journal_date(last_journal_date),
        "scan_complete": scan_complete,
    }
    if not data_exists:
        issue = (
            f"Data directory not found: {data_dir}. "
            "It will be created automatically on first journal write."
        )
    elif not scan_complete:
        # Unreadable paths may hold the real newest journal: the staleness
        # number would be a confident answer built on an incomplete scan.
        check["status"] = "warning"
        check["unreadable_paths"] = [str(path) for path in scan.unreadable_paths]
        check["days_since_last_journal"] = None
        issue = (
            f"Journal scan incomplete: {len(scan.unreadable_paths)} path(s) under "
            f"{journals_dir} could not be read, so journal_count and "
            "days_since_last_journal may be wrong; inspect the named paths."
        )
    else:
        issue = ""
    return check, issue


def _check_index() -> Tuple[Dict[str, Any], str]:
    """检查索引状态"""
    data_dir = get_user_data_dir()
    index_dir = data_dir / ".index"
    fts_db = index_dir / "journals_fts.db"
    data_exists = get_user_data_dir().exists()
    semantic = {
        "status": "disabled",
        "reason": "in-tool semantic/vector search has been removed",
    }
    check = {
        "name": "search_index",
        "status": "ok" if fts_db.exists() else "info",
        "fts_index_exists": fts_db.exists(),
        "vector_index_exists": False,
        "semantic_status": "disabled",
        "semantic": semantic,
        "path": str(index_dir),
    }
    if fts_db.exists():
        error = _probe_fts_index(fts_db)
        check["fts_index_healthy"] = not error
        if error:
            check["status"] = "warning"
            check["error"] = error
            check["suggested_command"] = "life-index index --rebuild"
            check["side_effect"] = "write"
            check["side_effect_note"] = DERIVED_INDEX_NOTE
            return check, (
                f"Search index is unreadable or corrupt ({error}). Run: life-index index --rebuild"
            )
    elif data_exists:
        check["suggested_command"] = "life-index index"
        check["side_effect"] = "write"
        check["side_effect_note"] = DERIVED_INDEX_NOTE
        return check, "Search index not built. Run: life-index index"
    return check, ""


def _probe_fts_index(fts_db: Path) -> str:
    """Strictly read-only probe of the FTS database; ``""`` when it is healthy.

    A plain ``mode=ro`` open of a WAL database creates its ``-wal`` / ``-shm``
    files. With no WAL content the main file holds the whole database, so it
    is opened ``immutable=1`` and nothing is created; with WAL content those
    files already exist and are read normally.
    """
    uri_path = fts_db.as_posix().replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    if uri_path.startswith("//"):
        # A UNC path needs an empty URI authority, or SQLite cannot open it.
        uri_path = "//" + uri_path
    wal = fts_db.with_name(fts_db.name + "-wal")
    query = "mode=ro"
    try:
        if not wal.exists() or wal.stat().st_size == 0:
            query += "&immutable=1"
        conn = sqlite3.connect(f"file:{uri_path}?{query}", uri=True, timeout=2.0)
        try:
            verdict = [str(row[0]) for row in conn.execute("PRAGMA quick_check(1)")]
            conn.execute("SELECT 1 FROM journals LIMIT 1").fetchone()
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        return f"{type(exc).__name__}: {exc}"
    if verdict != ["ok"]:
        return f"quick_check: {'; '.join(verdict)}"
    return ""


def _check_entity_graph(graph_path: Path) -> Dict[str, Any]:
    """Check if entity graph exists and is populated (Round 10, T1.3)."""
    check: Dict[str, Any] = {
        "name": "entity_graph",
        "status": "ok",
        "entity_count": 0,
        "has_self_anchor": False,
        "self_entity_id": None,
        "suggested_command": None,
    }

    if not graph_path.exists():
        check["status"] = "warning"
        check["issue"] = "Entity graph not found — run review when candidates appear"
        check["suggested_command"] = "life-index entity --review"
        check["side_effect"] = "read"
        check["side_effect_note"] = READ_ONLY_ENTITY_REVIEW_NOTE
        check["maintenance"] = _build_entity_maintenance(graph_path, exists=False)
        return check

    try:
        from tools.lib.entity_graph import load_entity_graph

        entities = load_entity_graph(graph_path)
        check["entity_count"] = len(entities)
        self_entities = [
            entity
            for entity in entities
            if isinstance(entity, dict)
            and isinstance(entity.get("attributes"), dict)
            and entity["attributes"].get("self") is True
        ]
        check["has_self_anchor"] = bool(self_entities)
        first_self_id = self_entities[0].get("id") if self_entities else None
        check["self_entity_id"] = (
            first_self_id if isinstance(first_self_id, str) and first_self_id else None
        )
        maintenance = _build_entity_maintenance(graph_path, entities=entities)
        check["maintenance"] = maintenance

        if len(entities) == 0:
            check["status"] = "warning"
            check["issue"] = "Entity graph is empty — run review when candidates appear"
            check["suggested_command"] = "life-index entity --review"
            check["side_effect"] = "read"
            check["side_effect_note"] = READ_ONLY_ENTITY_REVIEW_NOTE
        elif maintenance["traffic_light"] == "red":
            check["status"] = "warning"
            check["issue"] = "Entity graph needs review — run life-index entity --review"
            check["suggested_command"] = "life-index entity --review"
            check["side_effect"] = "read"
            check["side_effect_note"] = READ_ONLY_ENTITY_REVIEW_NOTE
        elif maintenance["traffic_light"] == "yellow":
            check["status"] = "warning"
            check["issue"] = "Entity graph has pending maintenance — run life-index entity --review"
            check["suggested_command"] = "life-index entity --review"
            check["side_effect"] = "read"
            check["side_effect_note"] = READ_ONLY_ENTITY_REVIEW_NOTE
    except Exception as e:
        check["status"] = "warning"
        check["has_self_anchor"] = None
        check["self_entity_id"] = None
        check["issue"] = f"Entity graph error: {e}"
        check["suggested_command"] = "life-index entity --review"
        check["side_effect"] = "read"
        check["side_effect_note"] = READ_ONLY_ENTITY_REVIEW_NOTE
        check["maintenance"] = _build_entity_maintenance(
            graph_path,
            exists=True,
            structure_error=str(e),
        )

    return check


def _build_entity_maintenance(
    graph_path: Path,
    *,
    entities: List[Dict[str, Any]] | None = None,
    exists: bool = True,
    structure_error: str | None = None,
) -> Dict[str, Any]:
    """Build the session-visible entity maintenance traffic light."""
    from datetime import datetime, timezone

    review_command = "life-index entity --review"
    audit_age_days: int | None = None
    if graph_path.exists():
        modified = datetime.fromtimestamp(graph_path.stat().st_mtime, tz=timezone.utc)
        audit_age_days = (datetime.now(timezone.utc) - modified).days

    pending_count = 0
    duplicate_count = 0
    if entities is None:
        entities = []

    if structure_error is None and entities:
        # Pure-Python duplicate helper (no YAML/storage dependency) called only
        # after the graph has loaded cleanly, so broken-env diagnostics work.
        from tools.entity.duplicates import count_confirmed_duplicate_names

        pending_count = sum(
            1 for entity in entities if entity.get("status", "confirmed") == "candidate"
        )
        pending_count += sum(
            1
            for entity in entities
            for relationship in entity.get("relationships", []) or []
            if relationship.get("status", "confirmed") == "candidate"
        )
        duplicate_count = count_confirmed_duplicate_names(entities)

    if structure_error or duplicate_count:
        traffic_light = "red"
        reason = structure_error or "duplicate confirmed entities require review"
    elif pending_count or (audit_age_days is not None and audit_age_days > 30) or not exists:
        traffic_light = "yellow"
        reason = "pending review items or stale audit"
    else:
        traffic_light = "green"
        reason = "no pending entity review items"

    suggested_next_step: Dict[str, Any] = {
        "command": review_command,
        "reason": reason,
        "side_effect": "read",
        "side_effect_note": READ_ONLY_ENTITY_REVIEW_NOTE,
    }
    if traffic_light == "green" and pending_count == 0:
        suggested_next_step = {
            "command": None,
            "reason": "no pending entity review items",
        }

    return {
        "traffic_light": traffic_light,
        "pending_count": pending_count,
        "audit_age_days": audit_age_days,
        "duplicate_count": duplicate_count,
        "review_command": review_command,
        "suggested_next_step": suggested_next_step,
    }


def _check_index_tree() -> Dict[str, Any]:
    """Check Index B freshness via the read-only materialize freshness payload.

    Index B (``.life-index/index-b/``) is the canonical deterministic
    navigation, so health reads its own freshness contract
    (``build_freshness_payload``, zero writes) instead of the legacy debug
    tree (``tools.index_tree.navigation.check_index_tree_freshness`` stays
    intact for the legacy ``nodes``/``lens``/``shadow`` debug commands).
    """
    check: Dict[str, Any] = {
        "name": "index_tree",
        "status": "ok",
        "freshness_status": None,
        "total_nodes": 0,
        "issues": [],
        "suggested_command": None,
    }

    try:
        from tools.index_tree.materialize import build_freshness_payload

        result = build_freshness_payload()
        entry_count = int(result.get("entry_count") or 0)
        digest_count = int(result.get("digest_count") or 0)
        fresh_scopes = result.get("fresh_scopes") or []
        stale_scopes = result.get("stale_scopes") or []
        removed_scopes = result.get("removed_scopes") or []
        reasons = result.get("reasons") or {}

        if entry_count == 0 and digest_count == 0:
            check["status"] = "ok"
            check["freshness_status"] = "empty_tree"
            check["total_nodes"] = 0
            check["issues"] = []
        elif result.get("fresh") is True:
            check["status"] = "ok"
            check["freshness_status"] = "all_fresh"
            check["total_nodes"] = len(fresh_scopes)
            check["issues"] = []
        else:
            check["status"] = "warning"
            check["freshness_status"] = "has_issues"
            check["total_nodes"] = len(fresh_scopes) + len(stale_scopes)
            issues = [
                {"node_id": scope, "freshness": reasons.get(scope, "stale")}
                for scope in stale_scopes
            ]
            issues.extend(
                {"node_id": scope, "freshness": "removed_scope"} for scope in removed_scopes
            )
            check["issues"] = issues
            check["issue"] = (
                f"Index B is not fresh ({len(stale_scopes)} stale/removed scope(s), "
                f"{len(removed_scopes)} removed) — run '{INDEX_TREE_REBUILD_COMMAND}' to "
                "refresh the deterministic navigation"
            )
            check["suggested_command"] = INDEX_TREE_REBUILD_COMMAND
            check["side_effect"] = "write"
            check["side_effect_note"] = DERIVED_INDEX_NOTE
    except Exception as e:
        check["status"] = "info"
        check["issue"] = f"Could not check Index Tree: {e}"

    return check


def _record_health_issue(check: Dict[str, Any], issue: str, issues: List[str]) -> None:
    check["issue"] = issue
    issues.append(issue)


def _classify_health_issues(checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    actionable: List[str] = []
    chronic: List[str] = []

    for check in checks:
        issue = check.get("issue")
        if not isinstance(issue, str) or not issue:
            continue

        if check.get("name") in CHRONIC_HEALTH_CHECKS:
            check["issue_class"] = "chronic_debt"
            chronic.append(issue)
        else:
            check["issue_class"] = "actionable"
            actionable.append(issue)

    return {
        "actionable_issues": actionable,
        "chronic_debt": chronic,
        "issue_summary": {
            "actionable_count": len(actionable),
            "chronic_debt_count": len(chronic),
            "non_blocking_count": len(chronic),
        },
    }


def build_health_payload() -> Dict[str, Any]:
    """Build the canonical health domain envelope without printing it.

    检查项:
    1. Python 版本 (>=3.11)
    2. 虚拟环境状态
    3. 核心依赖 (pyyaml)
    4. 数据目录
    5. 索引状态
    """
    checks: List[Dict[str, Any]] = []
    issues: List[str] = []
    has_critical = False

    # 1. Python version
    check, issue, critical = _check_python_version()
    checks.append(check)
    if issue:
        _record_health_issue(check, issue, issues)
    has_critical = has_critical or critical

    # 2. Virtual environment
    check, issue = _check_venv()
    checks.append(check)
    if issue:
        _record_health_issue(check, issue, issues)

    # 3. Core dependency: pyyaml
    check, issue, critical = _check_pyyaml()
    checks.append(check)
    if issue:
        _record_health_issue(check, issue, issues)
    has_critical = has_critical or critical

    # 4. Data directory
    check, issue = _check_data_dir()
    checks.append(check)
    if issue:
        _record_health_issue(check, issue, issues)

    # 5. Index status
    check, issue = _check_index()
    checks.append(check)
    if issue:
        _record_health_issue(check, issue, issues)

    # 6. Entity graph (Round 10, T1.3)
    from tools.lib.paths import resolve_user_data_dir

    graph_path = resolve_user_data_dir() / "entity_graph.yaml"
    check = _check_entity_graph(graph_path)
    entity_maintenance = check.get("maintenance", {})
    checks.append(check)
    if check.get("issue"):
        issues.append(check["issue"])

    # 9. Index Tree freshness
    check = _check_index_tree()
    checks.append(check)
    if check.get("issue"):
        issues.append(check["issue"])

    # Session-visible upgrade freshness; non-blocking unless an update signal is present.
    upgrade_check, issue = _check_upgrade_freshness()
    checks.append(upgrade_check)
    if issue:
        _record_health_issue(upgrade_check, issue, issues)

    issue_groups = _classify_health_issues(checks)

    # Build result
    overall = "healthy" if not has_critical else "unhealthy"
    if not has_critical and issues:
        overall = "degraded"

    result: Dict[str, Any] = {
        "success": True,
        "schema_version": HEALTH_SCHEMA_VERSION,
        "data": {
            "status": overall,
            "checks": checks,
            "upgrade_freshness": upgrade_check,
            "entity_maintenance": entity_maintenance,
            "issues": issues,
            "issue_count": len(issues),
            **issue_groups,
        },
    }

    # Attach piggyback events
    from tools.lib.events import detect_events
    from tools.lib.event_detectors import register_all_detectors

    register_all_detectors()
    context = {"journals_dir": get_journals_dir(), "data_dir": get_user_data_dir()}
    events = detect_events(context=context)
    result["events"] = [e.to_dict() for e in events]

    return result


def health_check() -> None:
    """Print the canonical health domain envelope for the direct CLI."""
    print(json.dumps(build_health_payload(), ensure_ascii=False, indent=2))


def _run_data_audit() -> None:
    """Run Data Doctor audit summary and print health-compatible JSON result."""
    from tools.maintenance.audit import run_audit

    audit = run_audit(data_dir=get_user_data_dir())
    summary = audit.get("summary", {})
    total_issues = int(summary.get("total_issues", 0) or 0)
    preview_limit = 10
    result = {
        "success": True,
        "schema_version": HEALTH_SCHEMA_VERSION,
        "data": {
            "status": "ok" if total_issues == 0 else "issues_found",
            "source": "maintenance audit",
            "issue_count": total_issues,
            "summary": summary,
            "detectors": audit.get("detectors", []),
            "issues_preview": (audit.get("issues", []) or [])[:preview_limit],
            "preview_limit": preview_limit,
            "truncated": total_issues > preview_limit,
            "next_command": "life-index maintenance audit --json",
            "plan_command_template": "life-index maintenance plan --issue-id <issue-id> --json",
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def print_health_usage() -> None:
    """Print health command usage without running health checks."""
    print("Usage: life-index health [options]")
    print("       python -m tools health [options]")
    print()
    print("Options:")
    print("  --json         Emit health JSON output (default).")
    print("  --data-audit   Summarize Data Doctor audit and next steps (JSON).")
    print("  --cache-audit  Run read-only cache version audit (JSON).")
    print("  --help, -h     Show this help text.")
