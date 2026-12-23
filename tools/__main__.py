#!/usr/bin/env python3
"""
Life Index - Unified CLI Entry Point
统一命令行入口

Usage:
    life-index <command> [options]
    python -m tools <command> [options]

Commands:
    write     Write a journal entry
    confirm   Apply write confirmation updates
    fragment  Store the user's own words as a fragment
    search    Search journals (pure dual-pipeline)
    smart-search  Deterministic evidence scaffold for host agents
    edit      Edit a journal entry
    journal   Read journals through stable get/list contracts
    attachment  Read/export/stream archived attachments
    entity    Manage entity graph
    weather   Query weather information
    index     Build/rebuild search index
    generate-index  Generate index tree and entity profile docs
    abstract  Alias for generate-index
    backup    Backup journal data
    verify    Verify data integrity
    timeline  Output chronological summary stream
    on-this-day  Find prior-year entries on same month/day
    brief     Read-only session or daily briefing snapshot (session / day)
    recall    Deprecated compatibility wrapper over search
    trajectory  Typed observations (weight/sleep/mood/location/project)
    migrate   Schema migration tool
    eval      Run search evaluation gate
    entity-graph-eval  Run graph ablation evaluation (gbrain #1)
    aggregate Deterministic counts, buckets, and claim envelopes
    analyze   Alias for aggregate
    maintenance  Run maintenance cycle (dry-run health checks)
    bootstrap    Detect install/data state and route onboarding (read-only)
    sync-skill    Synchronize SKILL.md and references into host skill directory
    health    Check installation health
              --data-audit  Summarize Data Doctor audit and next steps
              --cache-audit  Read-only cache version audit (JSON)
    import    Import provider (plan, run, status, rollback)
    index-tree  Index Tree Evidence Navigation
    digest    Day digests: pending / prepare / write / show / list / candidates / link
    version   Show package and bootstrap manifest version info
"""

import json
import sys
from typing import Any, Dict, Tuple

from tools.eval.compat import LANGUAGE_JUDGE_ERROR, language_judge_requested

if (
    len(sys.argv) > 1
    and sys.argv[1] == "eval"
    and language_judge_requested(sys.argv, command_offset=2)
):
    print(json.dumps({"success": False, "error": LANGUAGE_JUDGE_ERROR}, ensure_ascii=False))
    raise SystemExit(2)


def _should_guard_import_stdout(argv: list[str]) -> bool:
    return len(argv) > 1 and argv[1] in {"abstract", "generate-index"} and "--json" in argv[2:]


_IMPORT_STDOUT_ORIGINAL = sys.stdout if _should_guard_import_stdout(sys.argv) else None
if _IMPORT_STDOUT_ORIGINAL is not None:
    sys.stdout = sys.stderr

from tools import health as _health  # noqa: E402
from tools.lib.paths import (  # noqa: E402
    ValidationModeDataDirError,
    enforce_validation_mode_data_dir,
    get_journals_dir,
    get_user_data_dir,
)

# Compatibility surface: tools.health owns the implementation; public names
# re-export, private names alias the module, defs below are legacy path seams.
BOOTSTRAP_MANIFEST_PATH = _health.BOOTSTRAP_MANIFEST_PATH
build_health_payload = _health.build_health_payload
get_model_cache_dir = _health.get_model_cache_dir
get_package_version = _health.get_package_version
health_check = _health.health_check
print_health_usage = _health.print_health_usage
_check_entity_graph = _health._check_entity_graph
_check_index = _health._check_index
_check_upgrade_freshness = _health._check_upgrade_freshness
_detect_local_git_freshness = _health._detect_local_git_freshness
_detect_local_git_worktree = _health._detect_local_git_worktree
_detect_upgrade_freshness_state = _health._detect_upgrade_freshness_state
_raw_installed_package_version = _health._raw_installed_package_version
_run_data_audit = _health._run_data_audit
_run_git_local = _health._run_git_local


def read_bootstrap_manifest() -> Dict[str, Any]:
    return _health.read_bootstrap_manifest(BOOTSTRAP_MANIFEST_PATH)


def get_version_info() -> Dict[str, Any]:
    return {
        "package_version": get_package_version(),
        "commit": _health.get_program_commit(),
        "bootstrap_manifest": read_bootstrap_manifest(),
    }


def _check_data_dir() -> Tuple[Dict[str, Any], str]:
    return _health._check_data_dir(data_dir=get_user_data_dir(), journals_dir=get_journals_dir())


def _restore_import_stdout() -> None:
    global _IMPORT_STDOUT_ORIGINAL
    if _IMPORT_STDOUT_ORIGINAL is not None:
        sys.stdout = _IMPORT_STDOUT_ORIGINAL
        _IMPORT_STDOUT_ORIGINAL = None


def _wants_help_all(argv: list[str]) -> bool:
    """Whether argv asks for the full (tiered) command listing."""
    if len(argv) < 2:
        return False
    if argv[1] == "--help-all":
        return True
    return argv[1] in ("--help", "-h", "help") and "--all" in argv[2:]


def main() -> None:
    """Unified CLI entry point"""
    _restore_import_stdout()
    if len(sys.argv) < 2:
        print_usage()
        sys.exit(1)
    if _wants_help_all(sys.argv):
        print_usage(show_all=True)
        return

    subcmd = sys.argv[1]
    if subcmd == "health" and any(arg in ("--help", "-h", "help") for arg in sys.argv[2:]):
        print_health_usage()
        return

    if subcmd not in ("--help", "-h", "help"):
        try:
            enforce_validation_mode_data_dir()
        except ValidationModeDataDirError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(2)

    # Handle health check directly (no submodule import needed)
    if subcmd == "health":
        if "--cache-audit" in sys.argv[2:]:
            from tools.lib.metadata_cache import run_cache_audit

            report = run_cache_audit()
            print(json.dumps(report, ensure_ascii=False, indent=2))
        elif "--data-audit" in sys.argv[2:]:
            _run_data_audit()
        else:
            health_check()
        return

    if subcmd == "--version":
        print(json.dumps(get_version_info(), ensure_ascii=False, indent=2))
        return

    # Map subcommands to __main__ module paths
    # Each submodule has its own __main__.py with a main() function
    cmd_map = {
        "write": "tools.write_journal.__main__",
        "confirm": "tools.write_journal.__main__",
        "fragment": "tools.fragment.__main__",
        "search": "tools.search_journals.__main__",
        "edit": "tools.edit_journal.__main__",
        "journal": "tools.journal.__main__",
        "attachment": "tools.attachment.__main__",
        "entity": "tools.entity.__main__",
        "weather": "tools.query_weather.__main__",
        "index": "tools.build_index.__main__",
        "generate-index": "tools.generate_index.__main__",
        "abstract": "tools.generate_index.__main__",
        "backup": "tools.backup.__main__",
        "brief": "tools.brief.__main__",
        "verify": "tools.verify.__main__",  # Task 1.3.2
        "timeline": "tools.timeline.__main__",  # Task 3.2
        "migrate": "tools.migrate.__main__",  # Round 6 Phase 1
        "eval": "tools.eval.__main__",
        "entity-graph-eval": "tools.eval.ablation.__main__",
        "smart-search": "tools.smart_search.__main__",
        "aggregate": "tools.aggregate.__main__",
        "analyze": "tools.aggregate.__main__",
        "on-this-day": "tools.on_this_day.__main__",
        "recall": "tools.recall.__main__",
        "maintenance": "tools.maintenance.__main__",
        "bootstrap": "tools.bootstrap.__main__",
        "sync-skill": "tools.sync_skill.__main__",
        "upgrade": "tools.upgrade.__main__",
        "trajectory": "tools.trajectory.__main__",
        "import": "tools.ingest.__main__",
        "index-tree": "tools.index_tree.__main__",
        "digest": "tools.digest.__main__",
        "user-profile": "tools.user_profile.__main__",
        "steward": "tools.steward.__main__",
    }

    if subcmd in cmd_map:
        # Rewrite argv so the submodule's argparse works correctly
        # Keep the original argv[0] for proper error messages
        forwarded_args = sys.argv[2:]
        if subcmd == "confirm":
            forwarded_args = ["confirm", *forwarded_args]
        sys.argv = [f"life-index {subcmd}", *forwarded_args]

        # Import and run the submodule's main()
        module = __import__(cmd_map[subcmd], fromlist=["main"])
        ret = module.main()
        if isinstance(ret, int):
            sys.exit(ret)
    elif subcmd in ("-V", "version"):
        print(json.dumps(get_version_info(), ensure_ascii=False, indent=2))
    elif subcmd in ("--help", "-h", "help"):
        print_usage()
    else:
        print(f"Unknown command: {subcmd}")
        print_usage()
        sys.exit(1)


def print_usage(show_all: bool = False) -> None:
    """Print usage information.

    The default listing is the focused host-agent menu (core daily, analysis,
    and integrity commands, including the maintenance cycle).
    ``show_all=True`` (``--help-all`` / ``help --all``) adds onboarding,
    compatibility aliases, and eval commands.
    """
    print("Usage: life-index <command> [options]")
    print("       python -m tools <command> [options]")
    print()
    print("Core daily:")
    print("  fragment  Store the user's own words as a fragment")
    print("  write     Write a journal entry")
    print("  edit      Edit a journal entry")
    print("  brief     Read-only session or daily briefing snapshot (session / day)")
    print("  digest    Day digests: pending / prepare / write / show / list / candidates / link")
    print("  steward   User-owned standing document alfred.md: show / write")
    print(
        "  user-profile  Standing facts about the user (entity profile shows graph relationships)"
    )
    print("  search    Search journals")
    print("  smart-search  Deterministic evidence scaffold for host agents")
    print("  journal   Read journals through stable get/list contracts")
    print("  index-tree  Index Tree Evidence Navigation")
    print("  entity    Manage entity graph")
    print("  attachment  Read/export/stream archived attachments")
    print("  import    Import provider (plan, run, status, rollback)")
    print("  weather   Query weather information")
    print()
    print("Analysis:")
    print("  timeline  Output chronological summary stream")
    print("  aggregate  Deterministic counts, buckets, and claim envelopes")
    print("  trajectory  Typed observations (weight/sleep/mood/location/project)")
    print("  on-this-day  Find prior-year entries on same month/day")
    print()
    print("Integrity & index:")
    print("  index     Build/rebuild search index")
    print("  generate-index  Generate index tree and entity profile docs")
    print("  verify    Verify data integrity")
    print("  backup    Backup journal data")
    print("  health    Check installation health")
    print("            --data-audit  Summarize Data Doctor audit and next steps")
    print("            --cache-audit  Read-only cache version audit (JSON)")
    print("  maintenance  Run maintenance cycle (audit / repair / restore)")
    print()
    print("Run 'life-index <command> --help' for details on a specific command.")
    if show_all:
        print()
        print("Onboarding, compatibility aliases, and eval:")
        print("  bootstrap  Detect install/data state and route onboarding (read-only)")
        print("  sync-skill  Synchronize SKILL.md and references into host skill directory")
        print("  upgrade   Plan/apply deterministic host-agent CLI upgrade steps")
        print("  migrate   Schema migration tool")
        print("  version   Show package and bootstrap manifest version info")
        print("  confirm   Apply write confirmation updates")
        print("  abstract        Alias for generate-index")
        print("  analyze   Alias for deterministic aggregate counts")
        print("  recall    Deprecated compatibility wrapper over search")
        print("  timeline  Output chronological summary stream")
        print("  eval      Run search evaluation gate")
        print("  entity-graph-eval  Run graph ablation evaluation")
    else:
        print(
            "Run 'life-index --help-all' to list onboarding, "
            "compatibility aliases, and eval commands."
        )
    print()
    print("Developer mode:")
    print("  python -m tools.write_journal --data '{...}'")
    print("  python -m tools.search_journals --query '关键词'")


if __name__ == "__main__":
    main()
