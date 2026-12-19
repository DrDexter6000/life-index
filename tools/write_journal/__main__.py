#!/usr/bin/env python3
"""
Life Index - Write Journal Tool - CLI Entry Point
写入日志并自动维护索引体系
"""

import argparse
import json
import logging
import sys
from contextlib import suppress
from pathlib import Path

from .core import apply_confirmation_updates
from .core import write_journal
from .prepare import prepare_journal_metadata
from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode, create_error_response
from ..lib.journal_files import JOURNAL_FILENAME_RE
from ..lib.json_output import add_json_compat_flag
from ..lib.paths import get_journals_dir, get_user_data_dir
from ..lib.stdin_text import read_stdin_utf8
from ..lib.topics import VALID_TOPICS
from ..lib.trace import Trace
from ..lib.workflow_signals import derive_write_statuses

logger = logging.getLogger(__name__)

_WRITE_EPILOG = (
    "Write one journal entry (with conditional confirmation follow-up via\n"
    "`life-index confirm`).\n"
    "\n"
    "Payload fields (--data JSON, --data-file <path>, @file.json, or '-' for\n"
    "UTF-8 stdin):\n"
    "    title                the entry title\n"
    "    content              the entry body (Markdown text)\n"
    "    date                 YYYY-MM-DD; defaults to today\n"
    "    abstract             short summary (<=100 chars); required by the host\n"
    "                         titled-write workflow\n"
    "    topic                one of the valid topics: " + ", ".join(sorted(VALID_TOPICS)) + "\n"
    "    tags / mood / people lists (strings); project a single project name\n"
    "    location             optional; omitted falls back to the configured default\n"
    "    weather              optional; auto-queried when omitted\n"
    "    attachments          list of source paths or attachment objects\n"
    "    related_entries      list of existing journal rel_paths to link\n"
    "    Reserved keys (rejected with E0001): id (auto-assigned by write) and\n"
    "    notes_boundary (internal; written only by `life-index fragment note`).\n"
    "\n"
    "Key response fields:\n"
    "    id / journal_path    the stored entry id and path to the saved journal\n"
    "                         file (resolved under LIFE_INDEX_DATA_DIR — absolute\n"
    "                         by default, or relative if LIFE_INDEX_DATA_DIR is\n"
    "                         configured as a relative path)\n"
    "    write_outcome        success / success_pending_confirmation /\n"
    "                         success_degraded / failed\n"
    "    needs_confirmation   true only when the committed write still asks the\n"
    "                         user for input: auto-filled location/weather, a\n"
    "                         missing location or weather, or candidate links\n"
    "                         that need explicit approval; false when location\n"
    "                         and weather were both explicitly supplied and no\n"
    "                         candidates were found (then follow up with\n"
    "                         `life-index confirm` only for real corrections;\n"
    "                         confirmation_message is the human-facing text).\n"
    "                         Stays false under --dry-run preview where nothing\n"
    "                         is committed yet\n"
    "    confirmation         structured follow-up facts, decoupled from the\n"
    "                         save itself: persisted (the journal itself is\n"
    "                         durably saved either way), auto_filled_fields\n"
    "                         (which of location/weather were recorded as\n"
    "                         defaults), pending_approval_candidates (candidate\n"
    "                         links apply only after explicit approval), plus\n"
    "                         location, weather, related_candidates,\n"
    "                         journal_path, supports_related_entry_approval\n"
    "    index_status         index update outcome: complete / degraded /\n"
    "                         not_started\n"
    "    side_effects_status  side-effect outcome (attachments, abstracts, ...):\n"
    "                         complete / degraded / not_started\n"
    "    related_candidates   candidate links to approve/reject via confirm\n"
    "    side_effects[]       journal_commit, fts_row, mark_pending,\n"
    "                         recovery_strategy (per side effect); when\n"
    "                         journal_commit is complete the journal is durably\n"
    "                         committed even if write_outcome is success_degraded:\n"
    "                         never re-write the same entry, follow\n"
    "                         side_effects[].recovery_strategy instead\n"
    "    attachments_processed  per-attachment results (success items carry\n"
    "                         rel_path; failed items carry error)\n"
    "    attachments_detected_count  local paths auto-detected from content\n"
    "                         (excludes explicit `attachments` inputs)\n"
    "    attachments_processed_count  explicit + auto-detected attachments\n"
    "                         accepted with a target rel_path (archived on real\n"
    "                         write; simulated under --dry-run without copying)\n"
    "    attachments_failed_count  explicit + auto-detected attachments that\n"
    "                         failed processing\n"
    "\n"
    "Key error codes (exit 1, one JSON envelope):\n"
    "    E0001  the payload is not valid JSON, or a reserved/unwritable key was\n"
    "           sent; fix the payload and retry\n"
    "    E0100  the payload file (--data-file or --data @file) does not exist\n"
    "    E0200  the write failed; nothing or only part was committed; read\n"
    "           side_effects[] before retrying\n"
    "\n"
    "Examples:\n"
    '    life-index write --data \'{"date":"2026-03-04","title":"测试",'
    '"abstract":"摘要","topic":"work","mood":["平静"],"tags":["示例"],'
    '"content":"内容"}\'\n'
    "    life-index write --data-file input.json\n"
    "    life-index write --data @input.json --dry-run\n"
    "    life-index write --data @input.json --auto-index\n"
)

_CONFIRM_EPILOG = (
    "Apply post-write confirmation updates to one existing canonical journal.\n"
    "\n"
    "--journal must be the canonical path returned by `life-index write`:\n"
    "    Journals/YYYY/MM/life-index_YYYY-MM-DD_NNN.md\n"
    "Approve or reject candidate links with --approve-related / --reject-related\n"
    "(repeatable rel_paths) or --approve-related-id / --reject-related-id.\n"
    "\n"
    "Key error codes (exit 1, one JSON envelope):\n"
    "    E0103  the --journal path is not canonical (must match\n"
    "           Journals/YYYY/MM/life-index_YYYY-MM-DD_NNN.md inside the\n"
    "           configured data directory)\n"
    "    E0500  the journal file does not exist\n"
    "\n"
    "Example:\n"
    '    life-index confirm --journal "Journals/2026/03/life-index_2026-03-04_001.md" \\\n'
    '        --location "Beijing, China" --weather "多云"\n'
)


def _journal_was_committed(result: dict) -> bool:
    return any(
        record.get("name") == "journal_commit" and record.get("status") == "complete"
        for record in result.get("side_effects", [])
    )


def _record_auto_index(result: dict, index_result: dict) -> None:
    success = bool(index_result.get("success"))
    record = {
        "name": "auto_index",
        "phase": "post_commit",
        "status": "complete" if success else "failed",
        "blocking": False,
    }
    if not success:
        record["error"] = str(index_result.get("error") or "Index update failed")
        record["recovery_strategy"] = "life-index index --rebuild"
    result.setdefault("side_effects", []).append(record)
    try:
        result.update(
            derive_write_statuses(
                result["side_effects"],
                needs_confirmation=bool(result.get("needs_confirmation")),
            )
        )
    except Exception as exc:
        with suppress(Exception):
            logger.warning("write --auto-index projection failed: %s", exc)
        result["side_effects"].append(
            {
                "name": "postcommit_envelope",
                "phase": "post_commit",
                "status": "failed",
                "blocking": False,
                "error": str(exc),
                "recovery_strategy": "inspect this committed journal by journal_path",
            }
        )
        result.update(
            {
                "success": True,
                "write_outcome": "success_degraded",
                "index_status": "degraded",
                "side_effects_status": "degraded",
            }
        )


def _emit_json(payload: dict) -> None:
    """Print JSON safely across Windows console encodings."""
    # Attach piggyback events before emitting
    from ..lib.events import detect_events
    from ..lib.event_detectors import register_all_detectors

    register_all_detectors()
    context = {"journals_dir": get_journals_dir(), "data_dir": get_user_data_dir()}
    events = detect_events(context=context)
    payload["events"] = [e.to_dict() for e in events]

    text = json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        print(text)
    except UnicodeEncodeError:
        fallback_text = json.dumps(payload, ensure_ascii=True, indent=2)
        print(fallback_text)


def _load_write_payload(args: argparse.Namespace) -> dict:
    """Read the JSON payload from --data-file, --data ('-' = stdin, '@file')."""
    data_file = getattr(args, "data_file", None)
    if data_file is not None:
        if not str(data_file).strip():
            raise ValueError("--data-file 不能为空路径")
        with open(data_file, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    elif args.data == "-":
        # Piped input is UTF-8; the text-mode stream would decode it with the
        # console code page (GBK) and store mojibake.
        payload = json.loads(read_stdin_utf8())
    elif isinstance(args.data, str) and args.data.startswith("@"):
        with open(args.data[1:], "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    else:
        payload = json.loads(args.data)
    if not isinstance(payload, dict):
        raise ValueError("write payload 必须是 JSON 对象（dict）")
    return payload


def _missing_payload_path(args: argparse.Namespace) -> str:
    """The payload file path to name in a FILE_NOT_FOUND refusal."""
    data_file = getattr(args, "data_file", None)
    if data_file:
        return str(data_file)
    return str(args.data[1:])


def _cmd_write(args: argparse.Namespace) -> int:
    """Execute write command."""
    ensure_dirs()

    # Parse input data
    try:
        data = _load_write_payload(args)
    except json.JSONDecodeError as e:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                f"JSON解析错误: {e}",
                details={"raw_input": (getattr(args, "data", None) or "")[:200]},
            )
        )
        return 1
    except UnicodeDecodeError as e:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                f"payload 不是合法 UTF-8：{e}",
                details={"field": "data"},
            )
        )
        return 1
    except FileNotFoundError:
        _emit_json(
            create_error_response(
                ErrorCode.FILE_NOT_FOUND,
                f"文件未找到: {_missing_payload_path(args)}",
                details={"path": _missing_payload_path(args)},
            )
        )
        return 1
    except OSError as e:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                f"无法读取 payload 文件: {e}",
                details={"path": _missing_payload_path(args)},
            )
        )
        return 1
    except ValueError as e:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                str(e),
                details={"field": "data"},
            )
        )
        return 1

    if args.verbose:
        print(f"[INFO] 输入数据: {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)

    with Trace("write") as trace:
        with trace.step("write_journal"):
            result = write_journal(data, dry_run=args.dry_run)

        # Task 1.2.2: Auto-index after successful write
        if _journal_was_committed(result) and args.auto_index and not args.dry_run:
            from ..build_index import build_all

            with trace.step("auto_index") as idx_step:
                try:
                    index_result = build_all(incremental=True, fts_only=False)
                    result["index_result"] = index_result

                    if not index_result.get("success"):
                        idx_step.set_status(
                            "degraded", index_result.get("error", "Index update failed")
                        )
                        result["index_warning"] = index_result.get("error", "Index update failed")
                except Exception as exc:
                    logger.warning("write --auto-index failed: %s", exc)
                    idx_step.set_status("error", str(exc))
                    result["index_result"] = {"success": False, "error": str(exc)}
                    result["index_warning"] = str(exc)
                _record_auto_index(result, result["index_result"])

    result["_trace"] = trace.to_dict()
    _emit_json(result)
    return 0 if result["success"] else 1


def _cmd_enrich(args: argparse.Namespace) -> int:
    """Execute enrich command - prepare metadata without writing.

    This command extracts/enriches metadata from content using:
    1. Rule-based fallbacks
    2. Project preservation from explicit input
    3. Weather auto-fill

    Returns the prepared metadata for preview/validation without writing a journal.
    """
    try:
        if args.data.startswith("@"):
            file_path = args.data[1:]
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = json.loads(args.data)
    except json.JSONDecodeError as e:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                f"JSON解析错误: {e}",
                details={"raw_input": args.data[:200]},
            )
        )
        return 1
    except FileNotFoundError:
        _emit_json(
            create_error_response(
                ErrorCode.FILE_NOT_FOUND,
                f"文件未找到: {args.data[1:]}",
                details={"path": args.data[1:]},
            )
        )
        return 1

    if args.verbose:
        print(f"[INFO] 输入数据: {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)

    try:
        result = prepare_journal_metadata(data)
        _emit_json({"success": True, "data": result})
        return 0
    except ValueError as e:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                str(e),
            )
        )
        return 1
    except Exception as e:
        logger.exception("write_journal metadata preparation failed: %s", e)
        _emit_json(
            create_error_response(
                ErrorCode.WRITE_FAILED,
                f"元数据准备失败: {e}",
            )
        )
        return 1


def _cmd_confirm(args: argparse.Namespace) -> int:
    """Execute confirm command - apply post-write confirmation updates."""
    try:
        journal_path = _resolve_confirm_journal_path(args.journal)
    except (OSError, ValueError) as exc:
        result = create_error_response(
            ErrorCode.PATH_INVALID,
            f"Invalid confirm journal path: {exc}",
            {"journal_path": args.journal},
            ("Use a canonical journal path under Journals/YYYY/MM/" "life-index_YYYY-MM-DD_NNN.md"),
        )
        result["confirm_status"] = "failed"
        _emit_json(result)
        return 1

    result = apply_confirmation_updates(
        journal_path=journal_path,
        location=args.location,
        weather=args.weather,
        approved_related_entries=args.approve_related,
        approved_related_candidate_ids=args.approve_related_id,
        rejected_related_entries=args.reject_related,
        rejected_related_candidate_ids=args.reject_related_id,
    )
    _emit_json(result)
    return 0 if result.get("success") else 1


def _resolve_confirm_journal_path(raw_path: str) -> Path:
    """Resolve a CLI confirm target inside the configured canonical Journals tree."""
    input_path = Path(raw_path)
    if not input_path.is_absolute() and input_path.parts[:1] == ("Journals",):
        candidate = get_user_data_dir() / input_path
    else:
        candidate = input_path

    resolved_candidate = candidate.resolve(strict=False)
    journals_root = get_journals_dir().resolve(strict=False)
    try:
        relative = resolved_candidate.relative_to(journals_root)
    except ValueError as exc:
        raise ValueError("target is outside the configured Journals directory") from exc

    if len(relative.parts) != 3:
        raise ValueError("target does not match the canonical YYYY/MM/file structure")

    year, month, filename = relative.parts
    if (
        len(year) != 4
        or not year.isdigit()
        or len(month) != 2
        or not month.isdigit()
        or not 1 <= int(month) <= 12
        or JOURNAL_FILENAME_RE.fullmatch(filename) is None
        or filename[len("life-index_") : len("life-index_") + 7] != f"{year}-{month}"
    ):
        raise ValueError("target is not a canonical journal path")

    if resolved_candidate.exists() and not resolved_candidate.is_file():
        raise ValueError("target is not a journal file")

    return resolved_candidate


def main() -> None:
    """CLI entry point"""
    # Check if we're in legacy mode (no subcommand, first arg is --data)
    if len(sys.argv) > 1 and sys.argv[1].startswith("--"):
        # Legacy mode: rewrite args to include 'write' subcommand
        sys.argv.insert(1, "write")

    parser = argparse.ArgumentParser(
        description="Life Index - Write Journal Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands:
  write    Write a journal entry (default)
  enrich   Extract/enrich metadata without writing
  confirm  Apply post-write confirmation updates

Examples:
    # Write a journal
    life-index write --data '{"date":"2026-03-04","title":"测试","content":"内容"}'
    life-index write --data @input.json --dry-run

    # Enrich metadata (for preview, deterministic by default)
    life-index write enrich --data '{"content":"今天看到晴岚以前的照片..."}'
    life-index write enrich --data @draft.json

    # Confirm a post-write follow-up
    life-index confirm --journal "Journals/2026/03/life-index_2026-03-04_001.md" \\
        --location "Beijing, China" --weather "多云"
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Command to execute")

    # Write command (default)
    write_parser = subparsers.add_parser(
        "write",
        prog="life-index write",
        help="Write a journal entry",
        description="Write a journal entry.",
        epilog=_WRITE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    write_input_group = write_parser.add_mutually_exclusive_group(required=True)
    write_input_group.add_argument(
        "--data", help="JSON数据；'-' 读取 stdin（UTF-8），'@文件路径' 读文件"
    )
    write_input_group.add_argument(
        "--data-file", help="从 UTF-8 JSON 文件读取 payload（同 fragment add --data-file）"
    )
    write_parser.add_argument("--dry-run", action="store_true", help="模拟运行，不实际写入文件")
    write_parser.add_argument(
        "--auto-index",
        action="store_true",
        help="写入后自动更新搜索索引（Task 1.2.2）",
    )
    write_parser.add_argument("--verbose", action="store_true", help="输出详细日志")
    add_json_compat_flag(write_parser)
    write_parser.set_defaults(func=_cmd_write)

    # Enrich command
    enrich_parser = subparsers.add_parser(
        "enrich",
        help="Extract/enrich metadata without writing",
        description=(
            "Prepare journal metadata from content using rule-based "
            "extraction. Returns enriched data without writing a journal."
        ),
    )
    enrich_parser.add_argument(
        "--data", required=True, help="JSON数据，或 @文件路径 (如 @input.json)"
    )
    enrich_parser.add_argument("--verbose", action="store_true", help="输出详细日志")
    add_json_compat_flag(enrich_parser)
    enrich_parser.set_defaults(func=_cmd_enrich)

    # Confirm command
    confirm_parser = subparsers.add_parser(
        "confirm",
        prog="life-index confirm",
        help="Apply post-write confirmation updates",
        description=(
            "Apply confirmed location/weather corrections and approved related "
            "entry selections to an existing journal."
        ),
        epilog=_CONFIRM_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    confirm_parser.add_argument("--journal", required=True, help="日志文件路径")
    confirm_parser.add_argument("--location", help="确认后的地点")
    confirm_parser.add_argument("--weather", help="确认后的天气")
    confirm_parser.add_argument(
        "--approve-related",
        action="append",
        default=[],
        help="批准写回的关联日志路径（可重复多次）",
    )
    confirm_parser.add_argument(
        "--approve-related-id",
        action="append",
        type=int,
        default=[],
        help="批准写回的关联候选 ID（可重复多次）",
    )
    confirm_parser.add_argument(
        "--reject-related",
        action="append",
        default=[],
        help="拒绝的关联日志路径（可重复多次）",
    )
    confirm_parser.add_argument(
        "--reject-related-id",
        action="append",
        type=int,
        default=[],
        help="拒绝的关联候选 ID（可重复多次）",
    )
    add_json_compat_flag(confirm_parser)
    confirm_parser.set_defaults(func=_cmd_confirm)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
