"""``digest pending``: what is left to write, and what moved under a written digest.

Read-only: no lock, no writes, no directories. One archive-wide pass over the
live fragments (each read once) and one over the day-digest files answers three
questions:

- **pending**: an attributed day has at least one fragment and no digest file;
- **stale**: the day has a digest file, and the day as it is now differs from
  the digest's stored ``inputs`` (the same difference kinds ``digest write``
  refuses with, ``E0901``) — a digest whose sources are all gone is stale, not
  deleted and not re-pointed;
- **misfiled**: a fragment whose attributed day's own month folders (``D`` and
  ``D + 1``) are not the folder it physically sits in, so the two-folder scan of
  ``digest prepare`` / ``digest write`` cannot see it. Nothing is moved; the
  report exists so the host agent can ask for a re-file or a re-date.

``--range A..B`` limits every list to days inside the inclusive calendar range;
the scan itself is always archive-wide. Days whose digest file cannot be read as
a day digest are reported in ``digest_problems`` — they are neither pending nor
stale, because nothing about them can be decided here.

The current day is reported like any other day: whether it is "too early to
write" is the host agent's judgment, not the tool's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence

from ..lib.config import DayBoundaryConfigError, get_day_boundary
from ..lib.errors import ErrorCode
from ..lib.journal_files import JournalFileKind, iter_journal_files_of_kind
from ..lib.paths import get_journals_dir
from .attribution import parse_day_boundary
from .files import (
    DigestFile,
    DigestFileReadError,
    InvalidDigestInput,
    day_boundary_error_envelope,
    digest_date_from_filename,
    error_envelope,
    parse_calendar_day,
    read_digest_file,
    rel_path_of,
    success_envelope,
)
from .prepare import (
    ArchiveScan,
    FragmentInput,
    day_differences,
    day_folder_problems,
    fragment_problems,
    is_misfiled,
    scan_archive,
    snapshot_from_records,
)

_RANGE_SEPARATOR = ".."


@dataclass(frozen=True)
class _DigestEntry:
    """One day digest file found by the archive pass."""

    day: str
    digest: DigestFile | None
    problems: tuple[dict[str, Any], ...]
    rel_path: str


def parse_range(value: Any) -> tuple[str, str] | None:
    """``A..B`` as two calendar days (inclusive), or ``None`` when omitted."""
    if value is None:
        return None
    if not isinstance(value, str) or _RANGE_SEPARATOR not in value:
        raise InvalidDigestInput(
            "range must be A..B with calendar days", {"field": "range", "value": value}
        )
    start_text, end_text = value.split(_RANGE_SEPARATOR, 1)
    try:
        start = parse_calendar_day(start_text.strip(), field="range")
        end = parse_calendar_day(end_text.strip(), field="range")
    except InvalidDigestInput as exc:
        raise InvalidDigestInput(
            "range must be A..B with calendar days", {"field": "range", "value": value}
        ) from exc
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise InvalidDigestInput(
            "range start is after range end",
            {"field": "range", "value": value, "reason": "start_after_end"},
        )
    return (start, end)


def _in_range(day: str, window: tuple[str, str] | None) -> bool:
    if window is None:
        return True
    return window[0] <= day <= window[1]


def _collect_digests() -> tuple[list[_DigestEntry], list[str]]:
    """Every day-digest file of the archive, read once; plus unreadable paths."""
    entries: list[_DigestEntry] = []
    unreadable: list[str] = []
    walk_unreadable: list[Path] = []
    for path in iter_journal_files_of_kind(
        get_journals_dir(), (JournalFileKind.DIGEST,), walk_unreadable
    ):
        day = digest_date_from_filename(path)
        if day is None:
            continue
        try:
            digest = read_digest_file(path)
        except DigestFileReadError:
            entries.append(
                _DigestEntry(
                    day=day,
                    digest=None,
                    problems=({"kind": "unreadable_file"},),
                    rel_path=rel_path_of(path),
                )
            )
            continue
        entries.append(
            _DigestEntry(
                day=day,
                digest=digest,
                problems=digest.problems,
                rel_path=digest.rel_path,
            )
        )
    unreadable.extend(rel_path_of(path) for path in walk_unreadable)
    entries.sort(key=lambda entry: (entry.day, entry.rel_path))
    return entries, unreadable


def _day_problems(day: str, records: Sequence[FragmentInput], archive: ArchiveScan) -> list[dict]:
    """Every problem that makes one day unwritable, exactly as ``prepare`` sees it.

    The day's own fragment problems plus the scan problems that sit in the day's
    two folders (an unreadable or unplaceable candidate file, an unlistable
    folder) — the same folder rule ``scan_day`` uses, through one shared helper.
    """
    problems = fragment_problems(records)
    problems.extend(
        day_folder_problems(
            day,
            unreadable=archive.unreadable,
            unattributable=archive.unattributable,
            unreadable_directories=archive.unreadable_directories,
        )
    )
    problems.sort(key=lambda problem: (str(problem.get("path", "")), str(problem.get("kind"))))
    return problems


def _pending_entry(
    day: str, records: Sequence[FragmentInput], archive: ArchiveScan
) -> dict[str, Any]:
    """One ``pending`` item: a day with fragments and no digest."""
    problems = _day_problems(day, records, archive)
    return {
        "date": day,
        "fragment_count": len(records),
        "writable": not problems,
        "problems": problems,
    }


def _misfiled_entries(archive: ArchiveScan, window: tuple[str, str] | None) -> list[dict[str, Any]]:
    """Fragments the two-folder day scan of their attributed day cannot see."""
    misfiled: list[dict[str, Any]] = []
    for record in archive.records:
        if not is_misfiled(record):
            continue
        day = record.attribution.day
        if not _in_range(day, window):
            continue
        misfiled.append(
            {
                "path": record.rel_path,
                "attributed_day": day,
                "folder_month": record.attribution.folder_month,
            }
        )
    misfiled.sort(key=lambda entry: (entry["attributed_day"], entry["path"]))
    return misfiled


def _current_day(day_boundary: str) -> str:
    """The day "now" is attributed to under the configured boundary."""
    now = datetime.now().replace(tzinfo=None)
    return (now - parse_day_boundary(day_boundary)).date().isoformat()


def pending_digests(range_text: Any = None) -> dict[str, Any]:
    """``digest pending``: the read-only, archive-wide digest work list."""
    try:
        window = parse_range(range_text)
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "pass --range as A..B with inclusive calendar days (YYYY-MM-DD..YYYY-MM-DD)",
        )
    try:
        day_boundary = get_day_boundary()
    except DayBoundaryConfigError as exc:
        return day_boundary_error_envelope(exc)

    archive = scan_archive(day_boundary)
    fragments_by_day = archive.by_day()
    digest_entries, digest_unreadable = _collect_digests()
    digests_by_day = {entry.day: entry for entry in digest_entries}

    pending: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    digest_problems: list[dict[str, Any]] = []
    up_to_date = 0
    days = sorted(set(fragments_by_day) | set(digests_by_day))
    for day in days:
        if not _in_range(day, window):
            continue
        entry = digests_by_day.get(day)
        records = fragments_by_day.get(day, [])
        if entry is None:
            pending.append(_pending_entry(day, records, archive))
            continue
        if entry.digest is None or entry.problems:
            digest_problems.append(
                {
                    "date": day,
                    "path": entry.rel_path,
                    "problems": [dict(problem) for problem in entry.problems],
                }
            )
            continue
        problems = _day_problems(day, records, archive)
        reasons = day_differences(
            entry.digest.inputs,
            snapshot_from_records(day, day_boundary, records, problems=problems),
            recorded_day_boundary=entry.digest.day_boundary,
            current_day_boundary=day_boundary,
        )
        if reasons or problems:
            stale.append(
                {
                    "date": day,
                    "id": entry.digest.id,
                    "revision": entry.digest.revision,
                    "rel_path": entry.rel_path,
                    "reasons": reasons,
                    "problems": problems,
                }
            )
        else:
            up_to_date += 1

    misfiled = _misfiled_entries(archive, window)
    unreadable_paths = list(dict.fromkeys([*archive.unreadable_paths, *digest_unreadable]))
    return success_envelope(
        {
            "day_boundary": day_boundary,
            "current_day": _current_day(day_boundary),
            "range": None if window is None else {"from": window[0], "to": window[1]},
            "scan": {
                "complete": not unreadable_paths,
                "unreadable_paths": unreadable_paths,
                "problems": [dict(problem) for problem in archive.unattributable],
                "fragment_files_seen": len(archive.records),
                "digest_files_seen": len(digest_entries),
            },
            "pending": pending,
            "pending_count": len(pending),
            "stale": stale,
            "stale_count": len(stale),
            "misfiled": misfiled,
            "misfiled_count": len(misfiled),
            "digest_problems": digest_problems,
            "digest_problem_count": len(digest_problems),
            "up_to_date_count": up_to_date,
        }
    )


__all__ = [
    "parse_range",
    "pending_digests",
]
