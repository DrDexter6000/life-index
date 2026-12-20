#!/usr/bin/env python3
"""Life Index - Brief Core Logic (strictly physical read-only).

``brief`` serves pure deterministic facts for a session start or a single day:
the steward and user-profile session payloads, calendar facts, standing-item
ages, digest backlog status, the exact seven-day calendar window, archive
activity, and prior-year ``on-this-day`` matches.

Boundary (``docs/API.md`` §brief):

- **Physically read-only**: no locks, no writes, no directories, no derived
  store refresh, no subprocesses. Running ``brief`` on a nonexistent data
  directory leaves it nonexistent.
- **Pure facts only**: no ``should_knock``, silence-cadence, sweep, or
  recommended-action policy fields — scheduling and judgment belong to the
  Host Agent, never Core.

Every derived fact is anchored to the ``--date`` target day (local wall-clock
today when omitted), so historical queries stay deterministic.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..digest.files import (
    DigestFileReadError,
    InvalidDigestInput,
    digest_path,
    parse_calendar_day,
    read_digest_file,
    rel_path_of,
)
from ..digest.pending import brief_digest_snapshot
from ..lib.errors import ErrorCode
from ..lib.frontmatter import (
    empty_indexable_metadata,
    normalize_indexable_metadata,
    parse_journal_file,
)
from ..lib.journal_files import (
    JournalFileKind,
    classify_entry_kind,
    digest_date_from_filename,
    display_label,
    fragment_date_from_filename,
    iter_month_journal_files,
)
from ..lib.paths import get_journals_dir
from ..on_this_day.core import run_on_this_day
from ..steward.show import show_steward
from ..user_profile.show import show_user_profile

SCHEMA_VERSION = "brief.v1"
COMMAND_NAME = "brief"
VIEWS = ("session", "day")
BACKLOG_PREVIEW_CAP = 20
RECENT_WINDOW_DAYS = 7
ON_THIS_DAY_YEARS_BACK = 10
ON_THIS_DAY_LIMIT = 5

_DATE_TEXT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

_STANDING_SECTIONS = {
    "steward": ("open", "watch"),
    "user_profile": ("focus",),
}


def _error_envelope(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    recovery_strategy: str = "ask_user",
) -> dict[str, Any]:
    """One structured brief error envelope (never a partial success)."""
    return {
        "success": False,
        "command": COMMAND_NAME,
        "schema_version": SCHEMA_VERSION,
        "error": {
            "code": code,
            "message": message,
            "details": details if details is not None else {},
            "recovery_strategy": recovery_strategy,
        },
    }


def _parse_calendar_day_text(value: str) -> date | None:
    """A real calendar day, or ``None`` when the text is not ``YYYY-MM-DD``."""
    if not isinstance(value, str) or not _DATE_TEXT_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _now() -> datetime:
    """Local wall-clock now with its UTC offset."""
    return datetime.now().astimezone()


def _offset_text(now: datetime) -> str:
    """The machine's UTC offset as ``±HH:MM``."""
    offset = now.utcoffset() or timedelta(0)
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    minutes = abs(total_minutes)
    return f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def _without_success(result: dict[str, Any]) -> dict[str, Any]:
    """The exact payload of one tool envelope without the outer ``success`` key."""
    return {key: value for key, value in result.items() if key != "success"}


def _session_sections() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    """``(steward, user_profile, error)`` of the two session reads."""
    steward_result = show_steward("session")
    profile_result = show_user_profile("session")
    for name, result in (("steward", steward_result), ("user_profile", profile_result)):
        if not result.get("success", False):
            return (
                {},
                {},
                _error_envelope(
                    ErrorCode.WRITE_FAILED,
                    f"the {name} session read failed",
                    {"section": name, "error": result.get("error")},
                    "report the underlying error to the user; do not retry automatically",
                ),
            )
    return _without_success(steward_result), _without_success(profile_result), None


def _calendar(target: date) -> dict[str, Any]:
    """Pure calendar facts of the target day (ISO weekday 1=Monday..7=Sunday)."""
    return {
        "date": target.isoformat(),
        "yesterday": (target - timedelta(days=1)).isoformat(),
        "weekday": target.isoweekday(),
        "weekday_name": _WEEKDAY_NAMES[target.weekday()],
        "is_sunday": target.isoweekday() == 7,
    }


def _standing_item_age(item: dict[str, Any], target: date) -> dict[str, Any]:
    """One standing item's pure calendar age against the target day."""
    item_date_text = item.get("date")
    parsed = None
    if isinstance(item_date_text, str):
        parsed = _parse_calendar_day_text(item_date_text.strip())
    return {
        "id": item.get("id"),
        "text": item.get("text"),
        "date": parsed.isoformat() if parsed is not None else None,
        "age_days": (target - parsed).days if parsed is not None else None,
        "source_kind": item.get("source_kind"),
    }


def _standing_ages(
    steward: dict[str, Any], profile: dict[str, Any], target: date
) -> dict[str, Any]:
    """Standing items of the watched sections with their target-day ages."""
    sources: dict[str, list[dict[str, Any]]] = {
        "steward": list(steward.get("items", [])),
        "user_profile": list(profile.get("items", [])),
    }
    ages: dict[str, Any] = {}
    for source_name, sections in _STANDING_SECTIONS.items():
        for section in sections:
            ages[section] = [
                _standing_item_age(item, target)
                for item in sources[source_name]
                if item.get("section") == section
            ]
    return ages


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _month_dir(month_key: str) -> Path:
    year, month = month_key.split("-")
    return get_journals_dir() / year / month


def _entry_date(path: Path) -> str | None:
    """The calendar-valid ``YYYY-MM-DD`` a fragment or day-digest filename carries."""
    text = fragment_date_from_filename(path) or digest_date_from_filename(path)
    if text is None:
        return None
    return text if _parse_calendar_day_text(text) is not None else None


def _scan_month(
    month_key: str, unreadable: list[str], cache: dict[str, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    """Every live fragment/digest file of one month folder, read once.

    The scan opens only ``Journals/YYYY/MM/`` directory reads and per-file
    reads; it never creates anything and never touches derived stores.
    Unreadable directories or files are collected for honest reporting, never
    silently treated as empty.
    """
    cached = cache.get(month_key)
    if cached is not None:
        return cached
    entries: list[dict[str, Any]] = []
    walk_unreadable: list[Path] = []
    for path in iter_month_journal_files(
        _month_dir(month_key),
        (JournalFileKind.FRAGMENT, JournalFileKind.DIGEST),
        walk_unreadable,
    ):
        entry_date = _entry_date(path)
        if entry_date is None:
            continue
        metadata = parse_journal_file(path)
        if "_error" in metadata:
            unreadable.append(rel_path_of(path))
            continue
        indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
        entries.append(
            {
                "date": entry_date,
                "rel_path": rel_path_of(path),
                "entry_kind": classify_entry_kind(path, metadata),
                "title": indexable["title"],
                "display_label": display_label(
                    indexable["title"], str(metadata.get("_body", "")), path
                ),
                "topic": indexable["topic"],
                "mood": indexable["mood"],
                "tags": indexable["tags"],
            }
        )
    unreadable.extend(rel_path_of(path) for path in walk_unreadable)
    entries.sort(key=lambda entry: (entry["date"], entry["rel_path"]))
    cache[month_key] = entries
    return entries


def _recent_7_days(
    target: date, unreadable: list[str], cache: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    """The exact seven-day calendar window, across month/year boundaries."""
    window_from = target - timedelta(days=RECENT_WINDOW_DAYS - 1)
    month_keys = sorted(
        {_month_key(window_from + timedelta(days=offset)) for offset in range(RECENT_WINDOW_DAYS)}
    )
    entries: list[dict[str, Any]] = []
    for month_key in month_keys:
        entries.extend(_scan_month(month_key, unreadable, cache))
    windowed = [
        entry for entry in entries if window_from.isoformat() <= entry["date"] <= target.isoformat()
    ]
    windowed.sort(key=lambda entry: (entry["date"], entry["rel_path"]))
    return {
        "window_from": window_from.isoformat(),
        "window_to": target.isoformat(),
        "months_scanned": month_keys,
        "scan_complete": not unreadable,
        "unreadable_paths": sorted(unreadable),
        "counts": {
            "total": len(windowed),
            "fragments": sum(1 for e in windowed if e["entry_kind"] == "fragment"),
            "journals": sum(1 for e in windowed if e["entry_kind"] == "journal"),
            "digests": sum(1 for e in windowed if e["entry_kind"] == "digest"),
        },
        "entries": windowed,
    }


def _digest_status(
    target: date, unreadable: list[str], cache: dict[str, list[dict[str, Any]]]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(digest_status, error)`` of one read-only ``digest pending`` reuse."""
    pending_result, recently_touched, ingested_today_count = brief_digest_snapshot(
        target.isoformat()
    )
    if not pending_result.get("success", False):
        return None, _error_envelope(
            ErrorCode.WRITE_FAILED,
            "the digest backlog read failed",
            {"section": "digest_status", "error": pending_result.get("error")},
            "report the underlying error to the user; do not retry automatically",
        )
    scan = pending_result.get("scan", {})
    pending_by_day = {str(entry.get("date")): entry for entry in pending_result.get("pending", [])}
    stale_days = {str(entry.get("date")) for entry in pending_result.get("stale", [])}
    yesterday = (target - timedelta(days=1)).isoformat()
    backlog = sorted((day for day in pending_by_day if day < yesterday), reverse=True)

    def day_status(day: date) -> dict[str, Any]:
        day_str = day.isoformat()
        has_digest = False
        digest_revision: int | None = None
        digest_file = digest_path(day_str)
        if digest_file.is_file():
            has_digest = True
            try:
                stored = read_digest_file(digest_file)
            except DigestFileReadError:
                stored = None
            if (
                stored is not None
                and isinstance(stored.revision, int)
                and not isinstance(stored.revision, bool)
            ):
                digest_revision = stored.revision
        month_entries = _scan_month(_month_key(day), unreadable, cache)
        fragment_count = sum(
            1
            for entry in month_entries
            if entry["date"] == day_str and entry["entry_kind"] == "fragment"
        )
        return {
            "date": day_str,
            "pending": day_str in pending_by_day,
            "stale": day_str in stale_days,
            "has_digest": has_digest,
            "digest_revision": digest_revision,
            "fragment_count": fragment_count,
        }

    return (
        {
            "today": day_status(target),
            "yesterday": day_status(target - timedelta(days=1)),
            "backlog_pending_count": len(backlog),
            "backlog_pending_dates": backlog[:BACKLOG_PREVIEW_CAP],
            "stale_dates": sorted(stale_days, reverse=True),
            "recently_touched": recently_touched,
            "ingested_today_count": ingested_today_count,
            "scan_complete": bool(scan.get("complete", False)),
            "scan_problems": list(scan.get("problems", [])),
            "unreadable_paths": list(scan.get("unreadable_paths", [])),
        },
        None,
    )


def _archive_activity(target: date) -> dict[str, Any]:
    """Newest archive entry at or before the target day, anchored to it."""
    journals_dir = get_journals_dir()
    walk_unreadable: list[Path] = []
    latest: date | None = None
    if journals_dir.is_dir():
        try:
            year_dirs = sorted(
                path for path in journals_dir.iterdir() if path.name.isdigit() and path.is_dir()
            )
        except OSError:
            year_dirs = []
            walk_unreadable.append(journals_dir)
        for year_dir in year_dirs:
            try:
                month_dirs = sorted(path for path in year_dir.iterdir() if path.is_dir())
            except OSError:
                month_dirs = []
                walk_unreadable.append(year_dir)
            for month_dir in month_dirs:
                for path in iter_month_journal_files(
                    month_dir,
                    (JournalFileKind.FRAGMENT, JournalFileKind.DIGEST),
                    walk_unreadable,
                ):
                    entry_day = _entry_date(path)
                    if entry_day is None:
                        continue
                    parsed = _parse_calendar_day_text(entry_day)
                    if parsed is None or parsed > target:
                        continue
                    if latest is None or parsed > latest:
                        latest = parsed
    scan_complete = not walk_unreadable
    days_since: int | None = None
    if latest is not None:
        days_since = (target - latest).days
        if not scan_complete and latest != target:
            # An incomplete scan never claims a positive staleness it could
            # not verify: a missing answer is never reported as a number.
            days_since = None
    return {
        "last_entry_date": latest.isoformat() if latest is not None else None,
        "days_since_last_journal": days_since,
        "scan_complete": scan_complete,
        "unreadable_paths": sorted(rel_path_of(path) for path in walk_unreadable),
    }


def _on_this_day_section(target_str: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(on_this_day, error)`` of one direct pure-read on-this-day call."""
    result = run_on_this_day(
        date_str=target_str, years_back=ON_THIS_DAY_YEARS_BACK, limit=ON_THIS_DAY_LIMIT
    )
    if not result.get("success", False):
        error = result.get("error")
        message = error.get("message") if isinstance(error, dict) else None
        return None, _error_envelope(
            ErrorCode.WRITE_FAILED,
            str(message or "the on-this-day read failed"),
            {"section": "on_this_day", "error": error if isinstance(error, dict) else {}},
            "report the underlying error to the user; do not retry automatically",
        )
    return {"total": result.get("total", 0), "matches": result.get("matches", [])}, None


def run_brief(view: str = "session", date_str: str | None = None) -> dict[str, Any]:
    """Serve the read-only session or daily briefing snapshot (never a write).

    Args:
        view: ``"session"`` (standing session snapshot) or ``"day"`` (full
            daily facts packet).
        date_str: Optional ``YYYY-MM-DD`` anchor date; defaults to the local
            wall-clock today.

    Returns:
        One ``brief.v1`` envelope. Pure deterministic facts only: no
        scheduling or cadence policy fields.
    """
    if view not in VIEWS:
        return _error_envelope(
            ErrorCode.INVALID_INPUT,
            f"Invalid --view value: '{view}'. Expected 'session' or 'day'.",
            {"field": "view", "value": view},
            "pass --view session or --view day",
        )
    now = _now()
    target: date
    if date_str is None:
        target = now.date()
    else:
        try:
            target = date.fromisoformat(parse_calendar_day(date_str, field="date"))
        except InvalidDigestInput:
            return _error_envelope(
                ErrorCode.INVALID_INPUT,
                f"Invalid --date value: '{date_str}'. Expected YYYY-MM-DD.",
                {"field": "date", "value": date_str},
                "pass --date as a real calendar day in YYYY-MM-DD form",
            )

    steward, profile, sections_error = _session_sections()
    if sections_error is not None:
        return sections_error

    payload: dict[str, Any] = {
        "success": True,
        "command": COMMAND_NAME,
        "schema_version": SCHEMA_VERSION,
        "view": view,
        "as_of": now.isoformat(timespec="seconds"),
        "date": target.isoformat(),
        "timezone": _offset_text(now),
        "steward": steward,
        "user_profile": profile,
    }
    if view == "day":
        payload["calendar"] = _calendar(target)
        payload["standing_ages"] = _standing_ages(steward, profile, target)
        unreadable: list[str] = []
        month_cache: dict[str, list[dict[str, Any]]] = {}
        payload["recent_7_days"] = _recent_7_days(target, unreadable, month_cache)
        payload["archive_activity"] = _archive_activity(target)
        digest_status, digest_error = _digest_status(target, unreadable, month_cache)
        if digest_error is not None:
            return digest_error
        payload["digest_status"] = digest_status
        on_this_day, on_this_day_error = _on_this_day_section(target.isoformat())
        if on_this_day_error is not None:
            return on_this_day_error
        payload["on_this_day"] = on_this_day
    return payload


__all__ = ["COMMAND_NAME", "SCHEMA_VERSION", "VIEWS", "run_brief"]
