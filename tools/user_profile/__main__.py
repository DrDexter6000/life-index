"""Command line interface for the user-owned standing profile."""

import argparse
import sys

from ..lib.c8_documents import USER_PROFILE, c8_payload_error, load_c8_payload
from ..lib.help_fields import render_field_help
from ..lib.json_output import add_json_compat_flag, emit_json
from ..steward.write import STEWARD_WRITE_FIELDS
from .show import show_user_profile
from .write import write_user_profile


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="life-index user-profile",
        description=(
            "Read or write user_profile.md, the user-owned standing portrait "
            "(for entity-graph profiles, use `life-index entity profile`)."
        ),
    )
    add_json_compat_flag(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show", help="Read the user profile")
    show.add_argument(
        "--view",
        choices=("full", "session"),
        default="full",
        help="Use --view session at session start. Use default full show before calling write.",
    )
    add_json_compat_flag(show)
    write = commands.add_parser(
        "write",
        help="Replace the profile from a full show",
        description=render_field_help(STEWARD_WRITE_FIELDS),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Use - in the date slot for new or changed items. "
            "Sections: identity, preferences, wellbeing, focus."
        ),
    )
    inputs = write.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--data", help="JSON payload, - for stdin, or @file")
    inputs.add_argument("--data-file", help="Path to a UTF-8 JSON payload")
    write.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Validate precondition, grammar, quotes, and withdrawn ids and "
            "return a structured diff without writing to disk"
        ),
    )
    add_json_compat_flag(write)
    args = parser.parse_args()
    if args.command == "show":
        result = show_user_profile(args.view)
    else:
        try:
            payload = load_c8_payload(args)
        except (ValueError, OSError) as exc:
            result = c8_payload_error(args, exc, USER_PROFILE.schema_version)
        else:
            result = write_user_profile(payload, dry_run=bool(getattr(args, "dry_run", False)))
    emit_json(result)
    sys.exit(0 if result["success"] else 1)


if __name__ == "__main__":
    main()
