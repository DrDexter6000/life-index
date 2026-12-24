"""Command-line parsing for commands that take the user's own words."""

import argparse
import sys
from typing import Sequence


def parse_args(
    parser: argparse.ArgumentParser, argv: Sequence[str] | None = None
) -> argparse.Namespace:
    """``parser.parse_args`` that accepts a value starting with a dash.

    argparse takes ``-5度`` in ``--query -5度`` for an unknown option. Here an
    option that needs one value gets the next argument, unless that argument is
    itself an option of the command (then the value was forgotten).
    """
    options = parser._option_string_actions
    given = list(sys.argv[1:] if argv is None else argv)
    joined: list[str] = []
    while given:
        argument = given.pop(0)
        action = options.get(argument)
        if (
            action is not None
            and action.nargs is None
            and argument.startswith("--")
            and given
            and given[0].startswith("-")
            and given[0].split("=", 1)[0] not in options
        ):
            argument = f"{argument}={given.pop(0)}"
        joined.append(argument)
    return parser.parse_args(joined)
