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
from ..lib.help_fields import render_field_help
from ..lib.json_output import emit_json
from ..lib.stdin_text import read_stdin_utf8
from .files import error_envelope
from .show import show_steward
from .write import STEWARD_WRITE_FIELDS, write_steward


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
    result = show_steward(_args.view)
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


# The one runnable example, shared with the contract test that executes it:
# the exact line shown in `--help` must be the command the test runs.
SHOW_EXAMPLE = "life-index steward show"

_SHOW_EPILOG = (
    "Read-only: serve the steward file alfred.md (the user-owned standing\n"
    "document) as text plus parsed items, each item's source state against the\n"
    "live fragments, its bare lines, and its stored revisions. Creates nothing:\n"
    "a missing file is the normal pre-first-write state and returns exists=false,\n"
    "not an error.\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    exists                false before the first write; nothing was created\n"
    "    text / file_sha256    the file as last stored. For `steward write`, send\n"
    "                          this text as the write payload's text, and pass\n"
    "                          the returned file_sha256 VALUE as expected_sha256\n"
    "                          (expected_sha256 is the write payload key;\n"
    "                          never send file_sha256 as a payload key, it is\n"
    "                          refused with E0001)\n"
    "    items                 parsed items: id, section, text, and (for items\n"
    "                          citing a fragment) source_state: unchanged / changed /\n"
    "                          missing / ambiguous\n"
    "    structure_valid /     grammar breaks with 1-based line numbers; a broken\n"
    "    problems              file is still served, never repaired\n"
    "    bare_lines            hand-written list lines stored without an id\n"
    "    revisions             stored earlier versions under .revisions/\n"
    "\n"
    "Example:\n"
    f"    {SHOW_EXAMPLE}\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0200  the steward file exists but could not be read; report it, do not\n"
    "           retry automatically\n"
)

_WRITE_EPILOG = (
    "Replace the whole steward file from the caller's last read (whole-file round\n"
    "trip: send the text `steward show` served plus the file_sha256 it reported).\n"
    "Write command, inside the journals lock; the tool re-derives every frontmatter\n"
    "key itself, so frontmatter inside text is ignored, never stored.\n"
    "\n"
    "JSON payload fields (the accepted top-level keys; unknown keys are refused\n"
    "by name):\n"
    f"{render_field_help(STEWARD_WRITE_FIELDS)}\n"
    "\n"
    "A first write may send nothing but the five section headers; unchanged items\n"
    "are never re-verified, so only new and changed items need verbatim quotes.\n"
    "\n"
    "Key response fields:\n"
    "    deduplicated          true when the identical write was already stored and\n"
    "                          nothing new was written\n"
    "    bare_lines_dropped    bare list lines of the stored file that the request\n"
    "                          did not carry; they are removed by this write\n"
    "    replaced_hand_edited  true when a stored hand-edited item was replaced by\n"
    "                          this request\n"
    "\n"
    "Examples (a first write inline; the usual round trip through a file):\n"
    '    life-index steward write --data \'{"text":"## persona\\n\\n## about\\n## watch\\n'
    '## rules\\n## open","expected_sha256":null,"withdrawn":[]}\'\n'
    "    life-index steward write --data @alfred.json\n"
    "    life-index steward write --data - < alfred.json\n"
    "\n"
    "Refusals (exit 1, one JSON envelope, error.code says which; success exits 0):\n"
    "    E0001  the payload is not JSON / not UTF-8, or a field is broken as named;\n"
    "           fix the named field and retry\n"
    "    E0100  the payload file (--data-file or --data @file) does not exist\n"
    "    E1000  the file is not the version this request expected (sha precondition,\n"
    "           a file appearing while publishing, or a revision conflict); re-run\n"
    "           steward show and write from what it serves\n"
    "    E1001  the stored file or the request body breaks the stored grammar (line\n"
    "           numbers named); a broken stored file is never rewritten - report it;\n"
    "           fix the named request line(s) and retry\n"
    "    E1002  a new or changed item failed its source or id check\n"
    "           (details.reason names it); re-read the cited fragment and quote its\n"
    "           words verbatim\n"
    "    E1003  withdrawn does not exactly name the ids removed from the request;\n"
    "           name each removed id (or put it back)\n"
    "    E0202  the rendered file did not read back as intended; report it\n"
    "    E0200  a filesystem failure; resolve it and retry the same request\n"
    "    E0005  the journals lock timed out; wait a moment and retry\n"
)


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
        description=(
            "Read-only: serve the steward file, its items' source states and its revisions."
        ),
        epilog=_SHOW_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    show_parser.add_argument(
        "--view",
        choices=("full", "session"),
        default="full",
        help="Use --view session at session start. Use default full show before calling write.",
    )
    show_parser.set_defaults(func=_cmd_show)

    write_parser = subparsers.add_parser(
        "write",
        help="Replace the steward file from the caller's last read (whole-file round trip)",
        description=(
            "Replace the steward file from the caller's last read (whole-file round trip)."
        ),
        epilog=_WRITE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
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
