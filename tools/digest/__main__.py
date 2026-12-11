#!/usr/bin/env python3
"""Life Index - Digest Tool - CLI Entry Point.

Four subcommands: ``pending`` (read-only work list), ``prepare`` (read-only
snapshot of one day), ``write`` (publish the day's digest) and ``show``
(read-only: serve a stored digest or one stored earlier revision).

Every invocation prints exactly one JSON object on stdout and exits 0 on
success / 1 on a refusal. The dump falls back to ``ensure_ascii=True`` when the
console encoding cannot represent the payload (Windows GBK cannot carry ``〔``
``〕`` or a CJK body), so the output is always parseable JSON.
"""

import argparse
import json
import sys
from typing import Any, Dict

from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode
from ..lib.stdin_text import read_stdin_utf8
from .files import error_envelope
from .pending import pending_digests
from .prepare import prepare_day
from .show import show_digest
from .write import write_digest


def _emit_json(payload: Dict[str, Any]) -> None:
    """Print one JSON object, falling back to an ASCII dump when needed."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        text = json.dumps(payload, ensure_ascii=True, indent=2)
    print(text)


def _load_payload(args: argparse.Namespace) -> Dict[str, Any]:
    """Read the JSON payload from --data ('-' = stdin, '@file' = file) or --data-file."""
    payload: Dict[str, Any]
    if args.data is not None:
        if args.data == "-":
            # Piped input is UTF-8; the text-mode stream would decode it with
            # the console code page (GBK) and store mojibake.
            payload = json.loads(read_stdin_utf8())
        elif args.data.startswith("@"):
            with open(args.data[1:], "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        else:
            payload = json.loads(args.data)
    else:
        with open(args.data_file, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    return payload


def _payload_error(args: argparse.Namespace, exc: Exception) -> Dict[str, Any]:
    """The E0001 (bad JSON / bad bytes) / E0100 (missing file) envelope of one load."""
    if isinstance(exc, FileNotFoundError):
        path = args.data_file or (args.data or "")[1:]
        return error_envelope(
            ErrorCode.FILE_NOT_FOUND,
            f"文件未找到: {path}",
            {"path": path},
            "check the payload path and retry; nothing was written",
        )
    if isinstance(exc, UnicodeDecodeError):
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            f"stdin 不是合法 UTF-8：{exc}",
            {"field": "data"},
            "pipe the payload as UTF-8 JSON; nothing was written",
        )
    details: Dict[str, Any] = {"raw_input": (args.data or "")[:200]}
    return error_envelope(
        ErrorCode.INVALID_INPUT,
        f"JSON解析错误: {exc}",
        details,
        "send one JSON object as the payload; nothing was written",
    )


def _cmd_prepare(args: argparse.Namespace) -> int:
    """Execute digest prepare (read-only: no lock, no writes, no directories)."""
    result = prepare_day(args.date)
    _emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_write(args: argparse.Namespace) -> int:
    """Execute digest write."""
    ensure_dirs()
    try:
        data = _load_payload(args)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        # FileNotFoundError is an OSError; the shared helper reports it as E0100.
        _emit_json(_payload_error(args, exc))
        return 1
    result = write_digest(data)
    _emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_show(args: argparse.Namespace) -> int:
    """Execute digest show (read-only: no lock, no writes, no directories)."""
    result = show_digest(date_text=args.date, id_text=args.id, revision_text=args.revision)
    _emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_pending(args: argparse.Namespace) -> int:
    """Execute digest pending (read-only: no lock, no writes, no directories)."""
    result = pending_digests(args.range)
    _emit_json(result)
    return 0 if result.get("success") else 1


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="life-index digest",
        description="Life Index - day digests (Host-Agent narrative over one day's fragments)",
        epilog="""
Examples:
    life-index digest pending
    life-index digest pending --range 2026-03-01..2026-03-31
    life-index digest prepare --date 2026-03-07
    life-index digest write --data @digest.json
    life-index digest show --date 2026-03-07
    life-index digest show --id <digest id> --revision 1
        """,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    pending_parser = subparsers.add_parser(
        "pending",
        help="Read-only work list: days missing a digest, stale digests, misfiled fragments",
    )
    pending_parser.add_argument(
        "--range",
        help="Only report days inside A..B (inclusive calendar days, YYYY-MM-DD..YYYY-MM-DD)",
    )
    pending_parser.set_defaults(func=_cmd_pending)

    prepare_parser = subparsers.add_parser(
        "prepare",
        help="Read-only snapshot of one day: its fragments, fingerprints and existing digest",
    )
    prepare_parser.add_argument("--date", required=True, help="The day to prepare, YYYY-MM-DD")
    prepare_parser.set_defaults(func=_cmd_prepare)

    write_parser = subparsers.add_parser(
        "write",
        help="Publish (or rewrite) the day digest from a prepare snapshot",
    )
    input_group = write_parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument(
        "--data", help="JSON payload; '-' reads the payload from stdin, '@file' from a file"
    )
    input_group.add_argument("--data-file", help="Read the JSON payload from a file")
    write_parser.set_defaults(func=_cmd_write)

    show_parser = subparsers.add_parser(
        "show",
        help="Read-only: serve one stored day digest (or one stored earlier revision)",
    )
    selector = show_parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--date", help="The digest's day, YYYY-MM-DD")
    selector.add_argument("--id", help="The digest's own 32-hex id")
    show_parser.add_argument(
        "--revision", help="Serve this stored revision instead of the live file (integer >= 1)"
    )
    show_parser.set_defaults(func=_cmd_show)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.error("a digest subcommand is required")
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
