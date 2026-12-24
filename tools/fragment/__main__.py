#!/usr/bin/env python3
"""
Life Index - Fragment Tool - CLI Entry Point
把用户刚说过的话原样存为一条碎片。
"""

import argparse
import json
import sys
from typing import Any, Dict, cast

from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode, create_error_response
from ..lib.help_fields import render_field_help
from ..lib.json_output import add_json_compat_flag
from ..lib.paths import get_journals_dir, get_user_data_dir
from ..lib.stdin_text import read_stdin_utf8
from .core import FRAGMENT_ADD_FIELDS
from .note import FRAGMENT_NOTE_FIELDS


def _load_payload(args: argparse.Namespace) -> Dict[str, Any]:
    """Read the JSON payload from --data ('-' = stdin) or --data-file."""
    payload: Any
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
    return cast(Dict[str, Any], payload)


def _print_payload(payload: dict) -> None:
    """Print JSON safely across Windows console encodings."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        print(text)
    except UnicodeEncodeError:
        fallback_text = json.dumps(payload, ensure_ascii=True, indent=2)
        print(fallback_text)


def _emit_json(payload: dict) -> None:
    """Print JSON with the hitchhiking event notices attached."""
    from ..lib.events import detect_events
    from ..lib.event_detectors import register_all_detectors

    register_all_detectors()
    context = {"journals_dir": get_journals_dir(), "data_dir": get_user_data_dir()}
    events = detect_events(context=context)
    payload["events"] = [event.to_dict() for event in events]
    _print_payload(payload)


def _stdin_not_utf8_response(exc: UnicodeDecodeError) -> dict:
    """One invalid-input refusal for a stdin payload that is not UTF-8."""
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        f"stdin 不是合法 UTF-8：{exc}",
        details={"field": "data"},
    )


def _compact_add_payload(result: Dict[str, Any], stored_text: str) -> Dict[str, Any]:
    """The lean confirmation envelope for a healthy `fragment add --compact`.

    Only the confirmation fields plus the exact stored text echo; diagnostics
    (side_effects, metrics, events, error) stay out of a healthy write and are
    never suppressed on an error or a degraded one.
    """
    compact: Dict[str, Any] = {
        "success": result.get("success"),
        "id": result.get("id"),
        "rel_path": result.get("rel_path"),
        "date": result.get("date"),
        "expressed_at": result.get("expressed_at"),
        "ingested_at": result.get("ingested_at"),
        "deduplicated": result.get("deduplicated"),
        "write_outcome": result.get("write_outcome"),
        "index_status": result.get("index_status"),
        "stored_text": stored_text,
        "attachments": result.get("attachments") or [],
    }
    attachment_exif = result.get("attachment_exif")
    if attachment_exif:
        compact["attachment_exif"] = attachment_exif
    if result.get("deleted"):
        compact["deleted"] = True
    return compact


def _is_compact_eligible(result: Dict[str, Any]) -> bool:
    """Healthy commit or clean dedupe is eligible for the lean envelope."""
    if result.get("unapplied_attachments_count", 0) > 0:
        # A dedupe that left incoming attachments unapplied is a warning the
        # lean envelope must never hide.
        return False
    return (
        result.get("success") is True
        and result.get("write_outcome") == "success"
        and result.get("dedupe_check") != "incomplete"
    )


def run_fragment_add(
    payload: Dict[str, Any],
    *,
    compact: bool = False,
) -> Dict[str, Any]:
    """Run the canonical fragment add operation without CLI formatting.

    Shared application seam for the direct CLI and transport projections.
    Calls ``ensure_dirs()`` and ``add_fragment(payload)`` and preserves the
    full result envelope. When ``compact`` is true and the write committed
    healthily, returns the lean confirmation envelope with the exact stored
    text echo; errors, degraded writes, incomplete dedupe checks, and dedupes
    that leave incoming attachments unapplied always keep the full diagnostic
    envelope.
    """
    from .core import _normalize_text_form, add_fragment

    try:
        ensure_dirs()
    except OSError as exc:
        return create_error_response(
            ErrorCode.WRITE_FAILED,
            str(exc),
            suggestion=(
                "resolve the filesystem error, then retry fragment add; "
                "existing files were not modified"
            ),
        )
    result = add_fragment(payload)
    if compact and _is_compact_eligible(result):
        raw_text = payload.get("text") if isinstance(payload, dict) else None
        stored_text = _normalize_text_form(raw_text) if isinstance(raw_text, str) else ""
        return _compact_add_payload(result, stored_text)
    return result


def _cmd_add(args: argparse.Namespace) -> int:
    """Execute fragment add."""
    try:
        data = _load_payload(args)
    except json.JSONDecodeError as exc:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                f"JSON解析错误: {exc}",
                details={"raw_input": (args.data or "")[:200]},
            )
        )
        return 1
    except UnicodeDecodeError as exc:
        _emit_json(_stdin_not_utf8_response(exc))
        return 1
    except FileNotFoundError:
        _emit_json(
            create_error_response(
                ErrorCode.FILE_NOT_FOUND,
                f"文件未找到: {args.data_file or args.data[1:]}",
                details={"path": args.data_file or args.data[1:]},
            )
        )
        return 1

    compact = getattr(args, "compact", False)
    result = run_fragment_add(data, compact=compact)
    if compact and _is_compact_eligible(result):
        # Healthy commit or clean dedupe: the lean confirmation without
        # hitchhiking events. The stored text is echoed exactly as stored, so
        # the host can immediately confirm e.g. Chinese text was not mangled.
        _print_payload(result)
    else:
        # Errors and degraded writes always carry the full diagnostics.
        _emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_note(args: argparse.Namespace) -> int:
    """Execute fragment note."""
    ensure_dirs()
    try:
        data = _load_payload(args)
    except json.JSONDecodeError as exc:
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                f"JSON解析错误: {exc}",
                details={"raw_input": (args.data or "")[:200]},
            )
        )
        return 1
    except UnicodeDecodeError as exc:
        _emit_json(_stdin_not_utf8_response(exc))
        return 1
    except FileNotFoundError:
        _emit_json(
            create_error_response(
                ErrorCode.FILE_NOT_FOUND,
                f"文件未找到: {args.data_file or args.data[1:]}",
                details={"path": args.data_file or args.data[1:]},
            )
        )
        return 1

    from .note import add_note_to_fragment

    result = add_note_to_fragment(data)
    _emit_json(result)
    return 0 if result.get("success") else 1


# The one runnable example, shared with the contract test that executes it:
# the exact line shown in `--help` must be the payload the test sends.
ADD_EXAMPLE_PAYLOAD = '{"text":"用户刚说的话","expressed_at":"2026-11-12T15:02:10+01:00"}'
ADD_EXAMPLE = f"life-index fragment add --data '{ADD_EXAMPLE_PAYLOAD}'"

_ADD_EPILOG = (
    "Store the user's own words as a fragment: no title, no summary, no\n"
    "confirmation step, no network. Write command: success means the fragment\n"
    "journal file is durably committed on disk (side effect journal_commit);\n"
    "FTS indexing (side effects fts_row / mark_pending) is a best-effort\n"
    "write-through and is rebuildable after a degraded write (`life-index index\n"
    "--rebuild`), so a degraded index does not undo the commit.\n"
    "\n"
    "--compact trims a healthy success response to the lean confirmation\n"
    "object (success/id/rel_path/date/expressed_at/ingested_at/deduplicated/\n"
    "write_outcome/index_status, stored_text echoing the exact stored words,\n"
    "attachments, and attachment_exif when non-empty); any error, degraded\n"
    "write, incomplete dedupe_check, or dedupe that leaves incoming\n"
    "attachments unapplied (unapplied_attachments_count > 0) still prints the\n"
    "full diagnostic envelope with side_effects and recovery instructions.\n"
    "Batch capture can pass --compact on every call without ever hiding a\n"
    "failure or warning.\n"
    "\n"
    "A retry of a fragment the user has deleted writes nothing and answers\n"
    "deleted: true; `life-index journal restore` brings the fragment back.\n"
    "\n"
    "JSON payload fields (the accepted top-level keys; unknown keys are refused\n"
    "by name):\n"
    f"{render_field_help(FRAGMENT_ADD_FIELDS)}\n"
    "\n"
    "Examples:\n"
    f"    {ADD_EXAMPLE}\n"
    "    life-index fragment add --data-file fragment.json"
    "   # recommended on Windows (UTF-8 file)\n"
    "    life-index fragment add --data -"
    "                   # read UTF-8 JSON from stdin (ensure UTF-8 pipe)\n"
    "    life-index fragment add --data-file fragment.json --compact\n"
    "\n"
    "Refusals (exit 1, one JSON envelope, error.code says which; success exits 0):\n"
    "    E0001  the payload is not JSON / not UTF-8, or a field is broken as named\n"
    "           in error.message / details; fix the named field and retry\n"
    "    E0100  the payload file (--data-file or --data @file) does not exist\n"
    "    E0205  an attachment could not be staged; nothing was committed; fix the\n"
    "           named source and retry\n"
    "    E0206  this source.channel + message_id is already stored with different\n"
    "           text/reply_to; reuse the stored fragment (details.existing) or send\n"
    "           a distinct message_id\n"
    "    E0207  create-only publish kept colliding; retry; nothing was overwritten\n"
    "    E0200  a filesystem write failure (including a data directory whose\n"
    "           filesystem refuses hard links); resolve it and retry\n"
    "    E0005  the journals lock timed out; wait a moment and retry\n"
)

_NOTE_EPILOG = (
    "Record a user-confirmed correction as a note beside a fragment's words: the\n"
    "fragment's own words are never modified and no revision is saved. Write\n"
    "command; needs an existing fragment.\n"
    "\n"
    "JSON payload fields (the accepted top-level keys; unknown keys are refused\n"
    "by name):\n"
    f"{render_field_help(FRAGMENT_NOTE_FIELDS)}\n"
    "\n"
    "path and expect_id come from the target fragment's own rel_path and id (the\n"
    "values `fragment add` returned; `journal get` shows both).\n"
    "\n"
    "based_on cites the correction (basis) fragment the note is grounded in: its\n"
    "path is the basis fragment's rel_path (NOT the target fragment's), and\n"
    "based_on.quote must be verbatim text from that correction (basis) fragment\n"
    "-- never from the target fragment -- or the write is refused with E0208.\n"
    "\n"
    "Examples:\n"
    '    life-index fragment note --data \'{"path":"<target_rel_path>",'
    '"expect_id":"<target_id>","text":"the correction the user confirmed",'
    '"based_on":[{"path":"<basis_rel_path>",'
    '"quote":"verbatim words from the correction fragment"}],"by":"host-agent"}\'\n'
    "    life-index fragment note --data @note.json\n"
    "    life-index fragment note --data - < note.json\n"
    "\n"
    "Refusals (exit 1, one JSON envelope, error.code says which; success exits 0):\n"
    "    E0001  the payload is not JSON / not UTF-8, or a field is broken as named;\n"
    "           fix the named field and retry\n"
    "    E0100  the payload file (--data-file or --data @file) does not exist\n"
    "    E0500  path or based_on[].path names a fragment that does not exist; check\n"
    "           the rel_path and retry\n"
    "    E0208  the target or a basis is not what the payload claims (details.reason\n"
    "           names expect_id / basis id / quote); re-read the fragment and retry\n"
    "           with the actual values\n"
    "    E0209  the fragment's notes region is damaged; a note is never appended\n"
    "           after it; leave the file unchanged and report it to the user\n"
    "    E0202  the target's frontmatter cannot be rewritten without loss; leave the\n"
    "           file unchanged and report it to the user\n"
    "    E0200  a filesystem failure; resolve it and retry\n"
    "    E0005  the journals lock timed out; wait a moment and retry\n"
)


def main() -> None:
    """CLI entry point"""
    parser = argparse.ArgumentParser(
        prog="life-index fragment",
        description="Life Index - Fragment Tool (store the user's own words)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    life-index fragment add --data '{"text":"用户刚说的话","expressed_at":"2026-11-12T15:02:10+01:00"}'
    life-index fragment add --data-file fragment.json
    life-index fragment add --data -  # read UTF-8 JSON from stdin (ensure UTF-8 pipe)
    life-index fragment note --data @note.json
        """,
    )
    add_json_compat_flag(parser)
    subparsers = parser.add_subparsers(dest="command", required=True)

    add_parser = subparsers.add_parser(
        "add",
        help="Store the user's words as a fragment (no title, no summary)",
        description="Store the user's words as a fragment (no title, no summary).",
        epilog=_ADD_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    input_group = add_parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument(
        "--data", help="JSON payload; '-' reads the payload from stdin, '@file' from a file"
    )
    input_group.add_argument("--data-file", help="Read the JSON payload from a file")
    add_parser.add_argument(
        "--compact",
        action="store_true",
        default=False,
        help=(
            "Lean success envelope: only the confirmation fields plus the exact "
            "stored text (stored_text); errors and degraded writes always print "
            "the full diagnostic envelope"
        ),
    )
    add_json_compat_flag(add_parser)
    add_parser.set_defaults(func=_cmd_add)

    note_parser = subparsers.add_parser(
        "note",
        help="Record a user-confirmed correction as a note beside a fragment's words",
        description=("Record a user-confirmed correction as a note beside a fragment's words."),
        epilog=_NOTE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    note_group = note_parser.add_mutually_exclusive_group(required=True)
    note_group.add_argument(
        "--data", help="JSON payload; '-' reads the payload from stdin, '@file' from a file"
    )
    note_group.add_argument("--data-file", help="Read the JSON payload from a file")
    add_json_compat_flag(note_parser)
    note_parser.set_defaults(func=_cmd_note)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
