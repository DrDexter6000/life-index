"""Day attribution and in-day ordering for digest sources.

Which day does one fragment belong to, and where does it sort inside that day?
Both answers are pure functions of the fragment's front matter, its filename and
the configured day boundary. The rule is stated once in
``docs/ARCHITECTURE.md`` (*Day attribution and ordering*); this module is its
only implementation.

Attribution precedence (first rule that parses wins; a value that does not
parse falls through, it never refuses a digest):

0. an explicit archive ``date`` on a **different calendar day** from
   ``expressed_at``'s wall clock wins outright (historical backfill filed
   under its own archive date): a ``date`` that parses as a date-time
   attributes like rule 2 (``rule="date_time"``, boundary-shifted); a plain
   ``date`` attributes like rules 3-4 (``"date_plus_time"`` with the legacy
   ``time``, else ``"date_only"``, unshifted). When ``date`` parses and its
   calendar day **equals** ``expressed_at``'s wall-clock day — every
   ``fragment add`` written before explicit dates, and every same-day
   explicit date — this rule is skipped and the order below applies
   unchanged (``rule="expressed_at"``, its offset, instant and boundary
   shift preserved).
1. ``expressed_at`` — ISO 8601 date-time, offset optional.
2. ``date`` — ``YYYY-MM-DD`` + ``T``/space + ``HH:MM[:SS[.fff]]``, offset
   optional.
3. ``date`` plain + the legacy ``time`` field (the reading
   :mod:`tools.lib.legacy_time` owns).
4. ``date`` plain and no usable ``time`` — that date, no boundary subtraction.
5. the filename date — no usable date field, no boundary subtraction.

"Wall clock" is the expressed time with its UTC offset **dropped**, never
converted. For rules 0-3 the attributed day is ``(wall_clock - boundary).date()``;
rules 4-5 use the date itself.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo as tzinfo_type
from pathlib import Path
from typing import Any, Mapping

from ..lib.journal_files import fragment_date_from_filename
from ..lib.legacy_time import legacy_time_string
from ..lib.paths import get_journals_dir

# ``YYYY-MM-DD`` + a time, with an optional trailing offset.
_DATETIME_TEXT_RE = re.compile(
    r"^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})[T ]"
    r"(?P<time>[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?)"
    r"(?P<offset>Z|z|[+-][0-9]{2}:?[0-9]{2})?$"
)
_PLAIN_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


@dataclass(frozen=True)
class WallClockReading:
    """One date-time value read as a wall clock plus the offset it carried."""

    wall_clock: datetime
    offset: tzinfo_type | None

    @property
    def has_offset(self) -> bool:
        return self.offset is not None

    @property
    def instant(self) -> datetime:
        """The sort instant (naive UTC): the real instant, else wall clock as UTC."""
        if self.offset is None:
            return self.wall_clock
        return (
            self.wall_clock.replace(tzinfo=self.offset)
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )


@dataclass(frozen=True)
class Attribution:
    """One fragment's attributed day, ordering instant and diagnosis fields."""

    day: str
    rule: str
    instant_source: str
    has_offset: bool
    instant: datetime
    wall_clock: str | None
    file_date: str | None
    folder_month: str | None

    @property
    def instant_utc(self) -> str:
        """The ordering instant in ``Z`` form (display only; see ``instant``)."""
        return self.instant.isoformat() + "Z"

    def to_dict(self) -> dict[str, Any]:
        """The JSON shape the digest commands report."""
        return {
            "rule": self.rule,
            "instant_source": self.instant_source,
            "has_offset": self.has_offset,
            "wall_clock": self.wall_clock,
            "file_date": self.file_date,
        }


def folder_month_of(path: Path, *, journals_dir: Path | None = None) -> str | None:
    """The month-folder key a fragment file physically sits in, from its full path.

    The key is derived from the file's **entire** path relative to the
    journals directory (``get_journals_dir()``, or the explicit
    ``journals_dir``): exactly ``Journals/YYYY/MM/<file>`` yields the
    canonical ``YYYY/MM``; every other depth inside the journals tree yields
    its full parent path — ``import/2026/04`` for
    ``Journals/import/2026/04/file.md``, ``2026/04/import`` for
    ``Journals/2026/04/import/file.md``, ``""`` for a file directly in
    ``Journals/``. Because the day-folder windows
    (:func:`tools.digest.prepare.day_month_keys`) contain only canonical
    ``YYYY/MM`` strings, a fragment at any non-canonical depth is outside its
    day's window for every reader — ``scan_day`` / ``prepare`` do not see it
    and ``pending``'s ``misfiled`` names it — so the two can never disagree
    about a fragment buried under an extra folder.

    Paths outside the journals tree keep a two-segment fallback (the immediate
    ``parent.parent/parent`` names) so isolated callers passing bare relative
    ``YYYY/MM/<file>`` paths still resolve; ``None`` when even those two
    components do not exist.

    Returned so a caller can tell that a fragment's folder is not the month of
    its attributed day (a fragment whose stored date was changed after it was
    written). ``digest pending``'s archive-wide pass reports those in B2b; the
    two-folder day scan simply does not see them.
    """
    path = Path(os.path.normpath(path))
    root = Path(os.path.normpath(get_journals_dir() if journals_dir is None else journals_dir))
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = None
    if relative is not None:
        parts = relative.parts
        if len(parts) == 3:
            return f"{parts[0]}/{parts[1]}"
        if len(parts) > 1:
            # A fragment at any other depth inside the journals tree: its full
            # parent path is never a canonical ``YYYY/MM`` key, so the day
            # scans exclude it and the misfiled report names it.
            return "/".join(parts[:-1])
        # A file directly in ``Journals/``: it sits in no folder at all, and
        # the empty key is (correctly) never one of a day's folder keys.
        return ""
    parts = path.parts
    if not path.is_absolute() and len(parts) == 3:
        return f"{parts[0]}/{parts[1]}"
    if not path.is_absolute() and len(parts) > 3:
        return "/".join(parts[:-1])
    month_dir = path.parent
    year_dir = month_dir.parent
    if not month_dir.name or not year_dir.name:
        return None
    return f"{year_dir.name}/{month_dir.name}"


def _parse_datetime_text(value: Any) -> WallClockReading | None:
    """Read one ISO 8601 date-time value (offset optional), or ``None``."""
    if not isinstance(value, str):
        return None
    match = _DATETIME_TEXT_RE.match(value.strip())
    if match is None:
        return None
    try:
        wall_clock = datetime.fromisoformat(f"{match.group('date')}T{match.group('time')}")
    except ValueError:
        return None
    offset_text = match.group("offset")
    offset: tzinfo_type | None = None
    if offset_text is not None:
        normalised = "+00:00" if offset_text in ("Z", "z") else offset_text
        try:
            parsed_offset = datetime.fromisoformat(f"2000-01-01T00:00{normalised}")
        except ValueError:
            return None
        parsed_tz = parsed_offset.tzinfo
        if parsed_tz is None:
            return None
        offset = parsed_tz
    return WallClockReading(wall_clock=wall_clock, offset=offset)


def _parse_plain_date(value: Any) -> date | None:
    """Read a plain ``YYYY-MM-DD`` value, or ``None``."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _PLAIN_DATE_RE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _time_delta(time_text: str) -> timedelta:
    """The ``HH:MM[:SS]`` text as a time of day (legacy hours may be one digit)."""
    parts = [int(part) for part in time_text.split(":")]
    if len(parts) == 2:
        return timedelta(hours=parts[0], minutes=parts[1])
    return timedelta(hours=parts[0], minutes=parts[1], seconds=parts[2])


def parse_day_boundary(value: str) -> timedelta:
    """The canonical ``HH:MM`` day boundary as an offset from midnight."""
    hours, minutes = value.split(":")
    return timedelta(hours=int(hours), minutes=int(minutes))


def attribute_fragment(path: Path, metadata: Mapping[str, Any], day_boundary: str) -> Attribution:
    """Attribute one fragment file to a day under the one precedence rule."""
    shift = parse_day_boundary(day_boundary)
    file_date = fragment_date_from_filename(Path(path))
    folder_month = folder_month_of(Path(path))

    expressed_reading = _parse_datetime_text(metadata.get("expressed_at"))
    date_reading = _parse_datetime_text(metadata.get("date"))
    plain_date = _parse_plain_date(metadata.get("date"))

    # Rule 0: an explicit archive date moved to another calendar day wins the
    # attribution outright; the same-day case (every pre-existing fragment)
    # keeps the unchanged order below, expressed_at first.
    if expressed_reading is not None and (date_reading is not None or plain_date is not None):
        explicit_day = date_reading.wall_clock.date() if date_reading is not None else plain_date
        if explicit_day != expressed_reading.wall_clock.date():
            if date_reading is not None:
                return Attribution(
                    day=(date_reading.wall_clock - shift).date().isoformat(),
                    rule="date_time",
                    instant_source="offset" if date_reading.has_offset else "wall_clock",
                    has_offset=date_reading.has_offset,
                    instant=date_reading.instant,
                    wall_clock=date_reading.wall_clock.isoformat(),
                    file_date=file_date,
                    folder_month=folder_month,
                )
            time_text = legacy_time_string(metadata.get("time", ""))
            if time_text is not None and plain_date is not None:
                wall_clock = datetime.combine(plain_date, datetime.min.time()) + _time_delta(
                    time_text
                )
                return Attribution(
                    day=(wall_clock - shift).date().isoformat(),
                    rule="date_plus_time",
                    instant_source="wall_clock",
                    has_offset=False,
                    instant=wall_clock,
                    wall_clock=wall_clock.isoformat(),
                    file_date=file_date,
                    folder_month=folder_month,
                )
            if plain_date is not None:
                return _date_only_attribution(
                    plain_date, rule="date_only", file_date=file_date, folder_month=folder_month
                )

    # Rules 1 and 2: a stored date-time in either field.
    for rule, reading in (("expressed_at", expressed_reading), ("date_time", date_reading)):
        if reading is not None:
            return Attribution(
                day=(reading.wall_clock - shift).date().isoformat(),
                rule=rule,
                instant_source="offset" if reading.has_offset else "wall_clock",
                has_offset=reading.has_offset,
                instant=reading.instant,
                wall_clock=reading.wall_clock.isoformat(),
                file_date=file_date,
                folder_month=folder_month,
            )

    if plain_date is not None:
        # Rule 3: the legacy separate ``time`` field.
        time_text = legacy_time_string(metadata.get("time", ""))
        if time_text is not None:
            wall_clock = datetime.combine(plain_date, datetime.min.time()) + _time_delta(time_text)
            return Attribution(
                day=(wall_clock - shift).date().isoformat(),
                rule="date_plus_time",
                instant_source="wall_clock",
                has_offset=False,
                instant=wall_clock,
                wall_clock=wall_clock.isoformat(),
                file_date=file_date,
                folder_month=folder_month,
            )
        # Rule 4: a plain date with no usable time is that date, unshifted.
        return _date_only_attribution(
            plain_date, rule="date_only", file_date=file_date, folder_month=folder_month
        )

    # Rule 5: no usable date field at all — the filename date, unshifted.
    filename_day = _parse_plain_date(file_date)
    if filename_day is not None:
        return _date_only_attribution(
            filename_day, rule="filename_date", file_date=file_date, folder_month=folder_month
        )

    # No date anywhere: the file cannot be attributed. The caller reports it as
    # a problem instead of silently dropping it.
    return Attribution(
        day="",
        rule="none",
        instant_source="day_start",
        has_offset=False,
        instant=datetime.min,
        wall_clock=None,
        file_date=file_date,
        folder_month=folder_month,
    )


def _date_only_attribution(
    day: date, *, rule: str, file_date: str | None, folder_month: str | None
) -> Attribution:
    """A date-only attribution: midnight of the date, never boundary-shifted."""
    midnight = datetime.combine(day, datetime.min.time())
    return Attribution(
        day=day.isoformat(),
        rule=rule,
        instant_source="day_start",
        has_offset=False,
        instant=midnight,
        wall_clock=None,
        file_date=file_date,
        folder_month=folder_month,
    )


__all__ = [
    "Attribution",
    "WallClockReading",
    "attribute_fragment",
    "folder_month_of",
    "parse_day_boundary",
]
