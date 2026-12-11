#!/usr/bin/env python3
"""Life Index - Steward Tool - CLI Entry Point.

Two subcommands: ``show`` (read-only: serve the steward file, creating
nothing) and ``write`` (replace the whole file under a sha precondition,
inside the journals lock).

Every invocation prints exactly one JSON object on stdout and exits 0 on
success / 1 on a refusal. The dump falls back to ``ensure_ascii=True`` when
the console encoding cannot represent the payload (the shared emitter of
``tools/lib/json_output.py``), so the output is always parseable JSON.
"""

import argparse
import json
import sys
from typing import Any, Dict

from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode
from ..lib.json_output import emit_json
from ..lib.stdin_text import read_stdin_utf8
from .files import error_envelope
from .show import show_steward
from .write import write_steward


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


def _cmd_show(_args: argparse.Namespace) -> int:
    """Execute steward show (read-only: no lock, no writes, no directories)."""
    result = show_steward()
    emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_write(args: argparse.Namespace) -> int:
    """Execute steward write."""
    ensure_dirs()
    try:
        data = _load_payload(args)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        # FileNotFoundError is an OSError; the shared helper reports it as E0100.
        emit_json(_payload_error(args, exc))
        return 1
    result = write_steward(data)
    emit_json(result)
    return 0 if result.get("success") else 1


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="life-index steward",
        description=(
            "Life Index - the user-owned standing document alfred.md"
            " (the tool guards the shape and the quotes, never the prose)"
        ),
        epilog="""
Examples:
    life-index steward show
    life-index steward write --data @alfred.json
    life-index steward write --data-file alfred.json
        """,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    show_parser = subparsers.add_parser(
        "show",
        help="Read-only: serve the steward file, its items' source states and its revisions",
    )
    show_parser.set_defaults(func=_cmd_show)

    write_parser = subparsers.add_parser(
        "write",
        help="Replace the steward file from the caller's last read (whole-file round trip)",
    )
    input_group = write_parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument(
        "--data", help="JSON payload; '-' reads the payload from stdin, '@file' from a file"
    )
    input_group.add_argument("--data-file", help="Read the JSON payload from a file")
    write_parser.set_defaults(func=_cmd_write)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.error("a steward subcommand is required")
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
