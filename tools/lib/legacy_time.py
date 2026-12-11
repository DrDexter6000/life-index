"""The one reader for a legacy journal's ``time`` field.

Older journals store the clock time of an entry in a separate ``time`` field
next to a plain-date ``date``. Two shapes exist in the archive: a string
``HH:MM`` or ``HH:MM:SS`` (a one- or two-digit hour was accepted), and an
integer — minutes since midnight when it is at most ``1439``, otherwise
seconds since midnight.

This module owns that reading. ``tools/aggregate/core.py`` (which has always
parsed it) and the digest day-attribution rule (``date`` + legacy ``time``)
both call :func:`legacy_time_string`, so a fragment lands on the same day and
the same clock time in both places. The rule itself is stated in
``docs/ARCHITECTURE.md`` (*Day attribution and ordering*).
"""

from __future__ import annotations

import re
from typing import Any

# ``H:MM`` / ``HH:MM`` / ``H:MM:SS`` / ``HH:MM:SS`` after trimming.
_LEGACY_TIME_RE = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)$")

_LEGACY_MINUTES_MAX = 1439


def legacy_time_string(value: Any) -> str | None:
    """The legacy ``time`` field as ``HH:MM`` or ``HH:MM:SS``, else ``None``.

    ``None`` means the field carries no usable time: absent, blank, a shape
    the rule does not accept, or a value that is neither a string nor an
    integer. Integers are minutes when ``value <= 1439`` and seconds
    otherwise (``3661`` -> ``01:01:01``, ``61`` -> ``01:01``).
    """
    if isinstance(value, str) and value:
        match = _LEGACY_TIME_RE.match(value.strip())
        return match.group(1) if match else None
    if isinstance(value, int):
        if value <= _LEGACY_MINUTES_MAX:
            return f"{value // 60:02d}:{value % 60:02d}"
        hours = value // 3600
        remainder = value % 3600
        minutes = remainder // 60
        seconds = remainder % 60
        if seconds > 0:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{hours:02d}:{minutes:02d}"
    return None


__all__ = ["legacy_time_string"]
