#!/usr/bin/env python3
"""Life Index - Brief Tool - CLI Entry Point.

One read-only command: serve the session or daily briefing snapshot as pure
deterministic facts (``schema_version = "brief.v1"``). No lock, no writes, no
directories, no derived-state refresh, no subprocesses — a nonexistent data
directory stays nonexistent.

Every invocation prints exactly one JSON object on stdout and exits 0 on
success / 1 on a refusal. The dump falls back to ``ensure_ascii=True`` when
the console encoding cannot represent the payload (the shared emitter of
``tools/lib/json_output.py``), so the output is always parseable JSON.
"""

import argparse
import sys
from typing import Any

from ..lib.json_output import add_json_compat_flag, emit_json
from .core import run_brief

# The one runnable example, shared with the contract test that executes it:
# the exact line shown in `--help` must be the command the test runs.
SESSION_EXAMPLE = "life-index brief"

_BRIEF_EPILOG = (
    "Strictly read-only: no lock, no writes, no directories, no subprocesses.\n"
    "Pure deterministic facts only — scheduling, silence cadences, and any\n"
    "recommended action belong to the Host Agent, never to this command.\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    view=session      the steward and user-profile session payloads\n"
    "                      (exactly what their `--view session` shows serve)\n"
    "    view=day          everything from session plus:\n"
    "    calendar          the day's ISO weekday facts (1=Monday..7=Sunday)\n"
    "    standing_ages     open / watch / focus standing items with their\n"
    "                      age in days against the anchor date (null date\n"
    "                      and null age when an item carries no valid date)\n"
    "    digest_status     today / yesterday digest state plus the exact\n"
    "                      pending backlog count (dates preview capped at 20)\n"
    "    recent_7_days     the exact [day-6 .. day] calendar window across\n"
    "                      month/year boundaries; fragments, journals, and\n"
    "                      admitted day digests, sorted by (date, path)\n"
    "    archive_activity  the newest entry at or before the day and its age\n"
    "                      in days; future-dated entries are ignored\n"
    "    on_this_day       prior-year same-month/day matches (10 years back,\n"
    "                      at most 5 matches)\n"
    "    scan_complete     false means an answer above is incomplete;\n"
    "                      unreadable_paths names what could not be read\n"
    "\n"
    "Examples:\n"
    f"    {SESSION_EXAMPLE}\n"
    "    life-index brief --view day --date 2026-12-20\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  --view is not session/day, or --date is not a real calendar\n"
    "           day in YYYY-MM-DD form\n"
)


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="life-index brief",
        description=(
            "Life Index - read-only session or daily briefing snapshot"
            " (pure deterministic facts; never a write)"
        ),
        epilog=_BRIEF_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_json_compat_flag(parser)
    parser.add_argument(
        "--view",
        default="session",
        help="Briefing view: 'session' (standing session snapshot) or 'day'"
        " (full daily facts packet)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Anchor date (YYYY-MM-DD). Defaults to the local wall-clock today.",
    )

    args = parser.parse_args()
    result: dict[str, Any] = run_brief(view=args.view, date_str=args.date)
    emit_json(result)
    sys.exit(0 if result.get("success") else 1)


if __name__ == "__main__":
    main()
