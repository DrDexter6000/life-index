"""The one JSON stdout emitter for the JSON-per-invocation commands.

Every command that promises "exactly one JSON object on stdout" prints through
:func:`emit_json`: the dump falls back to ``ensure_ascii=True`` when the console
encoding cannot represent the payload (a Windows GBK console cannot carry
``〔`` ``〕`` ``⤷`` or a CJK body), so the output is always parseable JSON no
matter the console. Nothing is ever written to stdout by these commands except
this one object.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Mapping


def add_json_compat_flag(parser: argparse.ArgumentParser) -> None:
    """Register ``--json`` as a compatibility no-op flag on JSON-only commands."""
    parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Output JSON (default behavior; accepted for CLI flag consistency)",
    )


def emit_json(payload: Mapping[str, Any]) -> None:
    """Print one JSON object, falling back to an ASCII dump when needed."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        text = json.dumps(payload, ensure_ascii=True, indent=2)
    print(text)


__all__ = ["add_json_compat_flag", "emit_json"]
