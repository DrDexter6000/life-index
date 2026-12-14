#!/usr/bin/env python3
"""Life Index - Backup Tool - CLI Entry Point"""

import argparse
import json
import sys
from pathlib import Path

from . import create_backup, inspect_backup_catalog, restore_backup
from ..lib.c8_documents import C8_DOCUMENTS
from ..lib.config import ensure_dirs


def main() -> None:
    """CLI entry point"""
    standing_docs = "  ".join(spec.filename for spec in C8_DOCUMENTS.values())
    parser = argparse.ArgumentParser(
        description="Life Index - Backup Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
Contract:
    Canonical sources (backed up):
        Journals/  attachments/  entity_graph.yaml  {standing_docs}  .revisions/
    Rebuildable derived cache (NOT backed up):
        .index/ is excluded; rebuild it after a restore with
        `life-index index --rebuild`.

    files_excluded   count of source files skipped by built-in rules (.cache,
                     .life-index-backup-manifest.json) or caller patterns. If
                     source files exist but every one was excluded, the
                     backup fails closed: success=false with errors[].
    --full           also writes a recovery manifest into the backup
                     (recovery_manifest_path holds its path). Caller
                     exclusion patterns cannot drop canonical sources from a
                     full backup (fail-closed), and artifact paths that
                     collide case-insensitively on the target filesystem
                     fail closed.

Restore contract (--restore):
    Target must be absent or completely empty: no overlay, no overwrite of
    existing files. If a copy fails mid-way, restore compensates back to the
    empty state; retry only after compensation leaves the target empty.
    Verification modes:
        restore_mode="manifest_verified" with
        recovery_manifest_verified=true     manifest-backed backup, each file
                                           verified against its stored sha256
        restore_mode="legacy_unverified" with
        recovery_manifest_verified=false    legacy backup without a recovery
                                           manifest; warnings[] says so

Examples:
    # 增量备份到指定目录
    life-index backup --dest /path/to/backup

    # 全量备份（附恢复清单 recovery_manifest_path）
    life-index backup --dest /path/to/backup --full

    # 模拟运行（不实际复制文件）
    life-index backup --dest /path/to/backup --dry-run

    # 列出所有备份
    life-index backup --dest /path/to/backup --list

    # 从备份恢复（目标必须为空）
    life-index backup --restore /path/to/backup/life-index-backup-20260101_120000
        """,
    )

    parser.add_argument("--dest", help="备份目标目录")
    parser.add_argument("--full", action="store_true", help="执行全量备份")
    parser.add_argument("--dry-run", action="store_true", help="模拟运行")
    parser.add_argument("--list", action="store_true", help="列出备份记录")
    parser.add_argument("--restore", help="从指定备份恢复")

    args = parser.parse_args()

    if args.list:
        if not args.dest:
            print(
                json.dumps(
                    {"success": False, "error": "需要指定 --dest"},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            sys.exit(1)

        catalog = inspect_backup_catalog(Path(args.dest))
        payload = {k: v for k, v in catalog.items() if k != "manifest"}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        sys.exit(0 if catalog["success"] else 1)

    elif args.restore:
        result = restore_backup(args.restore, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result["success"] else 1)

    elif args.dest:
        ensure_dirs()
        result = create_backup(
            dest_path=args.dest,
            full=args.full,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result["success"] else 1)

    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
