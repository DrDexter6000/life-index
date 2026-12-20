"""``digest pending``: what is left to write, and what moved under a written digest.

Read-only: no lock, no writes, no directories. One archive-wide pass over the
live fragments (each read once) and one over the day-digest files answers four
questions:

- **pending**: a day with no digest file that has at least one **raw
  fragment** (``is_new_form_fragment``) still uncovered — a day holding only
  structured ``write`` journals never enters ``pending``, and a raw fragment
  already covered by an existing legacy digest does not trigger a duplicate
  day either. Coverage is strict: the legacy digest's stored ``inputs`` must
  name the fragment by **path and id together**, and re-attributing the
  fragment under that digest's own stored boundary must still land it on the
  digest's day — a fragment whose time or id was edited after the digest was
  written has left that digest's day and is uncovered work again;
- **stale**: the day has a digest file, and the day as it is now **under that
  digest's own stored ``day_boundary``** differs from the digest's stored
  ``inputs`` (the same difference kinds ``digest write`` refuses with,
  ``E0901``) — a digest whose sources are all gone is stale, not deleted and
  not re-pointed; a legacy ``"04:00"`` digest therefore stays current under
  its own boundary even though the archive reads ``"00:00"``;
- **misfiled**: a fragment whose attributed day's own month folder is not the
  folder it physically sits in (a foreign month, or a nested subdirectory of
  the month folder), so the day scan cannot see it.
  Nothing is moved; the report distinguishes a real misfile from a fragment
  legitimately covered by a legacy digest's cross-month window;
- **digest_problems**: a digest file that cannot be read as a day digest, a
  ``digest_YYYY-MM-DD.md`` with a filename date that is not a real calendar
  date, a ``digest_YYYY-MM-DD.md`` misplaced outside its canonical
  ``Journals/YYYY/MM/`` folder, or several day-digest files claiming one day —
  reported, never silently resolved by picking one.

``scan.problems`` names what the day lists above do **not** show, so nothing
is ever silently dropped: a ``kind: fragment`` file whose ``id`` is missing,
blank or malformed (``raw_fragment_invalid_id``), and a raw fragment the
natural-day rule attributes to a day whose own valid digest uses a legacy
boundary that excludes it, with no other valid digest evaluating it either
(``orphaned_by_legacy_boundary``).

``--range A..B`` limits every day list to days inside the inclusive calendar
range; the scan itself is always archive-wide.

The current day is reported like any other day under the natural-day boundary
``00:00``: whether it is "too early to write" is the host agent's judgment,
not the tool's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..lib.config import (
    DEFAULT_DAY_BOUNDARY,
    DayBoundaryConfigError,
    canonical_day_boundary,
)
from ..lib.entry_id import classify_stored_entry_id
from ..lib.errors import ErrorCode
from ..lib.fragment_notes import split_fragment_notes
from ..lib.journal_files import (
    JournalFileKind,
    classify_entry_kind,
    is_new_form_fragment,
    iter_journal_files_of_kind,
)
from ..lib.paths import get_journals_dir
from .admission import AdmittedDigest
from .attribution import attribute_fragment, parse_day_boundary
from .files import (
    DigestFile,
    DigestFileReadError,
    InvalidDigestInput,
    digest_date_from_filename,
    digest_path,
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
    day_digest_placement_problems,
    day_folder_problems,
    day_month_keys,
    day_records_for_boundary,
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


def _collect_digests() -> tuple[
    list[_DigestEntry],
    list[str],
    dict[str, list[dict[str, Any]]],
    list[dict[str, Any]],
]:
    """Every day-digest file of the archive, read once; plus what went wrong.

    Returns the readable/problematic day-digest entries, the unreadable file
    paths, the **placement problems** per day (a ``digest_YYYY-MM-DD.md``
    found outside its canonical ``Journals/YYYY/MM/`` folder, or several
    day-digest files claiming the same day — both reported, never silently
    resolved by the ``{day: entry}`` map overwriting one with another), and
    the **invalid filename dates**: a ``digest_YYYY-MM-DD.md`` whose filename
    date is not a real calendar date (``digest_2026-02-30.md``) has no
    canonical month folder to resolve, so it is reported as a digest problem
    and the walk continues with every other file.
    """
    entries: list[_DigestEntry] = []
    unreadable: list[str] = []
    filename_problems: list[dict[str, Any]] = []
    walk_unreadable: list[Path] = []
    for path in iter_journal_files_of_kind(
        get_journals_dir(), (JournalFileKind.DIGEST,), walk_unreadable
    ):
        filename_date = digest_date_from_filename(path)
        if filename_date is None:
            continue
        rel = rel_path_of(path)
        try:
            # Calendar-validate the filename date BEFORE resolving the day's
            # canonical path: an impossible name has no month folder.
            parse_calendar_day(filename_date)
        except InvalidDigestInput:
            filename_problems.append(
                {
                    "date": filename_date,
                    "path": rel,
                    "problems": [
                        {
                            "kind": "invalid_digest_filename_date",
                            "path": rel,
                            "filename_date": filename_date,
                        }
                    ],
                }
            )
            continue
        try:
            digest = read_digest_file(path)
        except DigestFileReadError:
            entries.append(
                _DigestEntry(
                    day=filename_date,
                    digest=None,
                    problems=({"kind": "unreadable_file"},),
                    rel_path=rel,
                )
            )
            continue
        entries.append(
            _DigestEntry(
                day=filename_date,
                digest=digest,
                problems=digest.problems,
                rel_path=digest.rel_path,
            )
        )
    unreadable.extend(rel_path_of(path) for path in walk_unreadable)
    entries.sort(key=lambda entry: (entry.day, entry.rel_path))

    placement_problems: dict[str, list[dict[str, Any]]] = {}
    by_day: dict[str, list[_DigestEntry]] = {}
    for entry in entries:
        by_day.setdefault(entry.day, []).append(entry)
    for day, group in by_day.items():
        problems = day_digest_placement_problems(day, [entry.rel_path for entry in group])
        if problems:
            placement_problems[day] = problems
    return entries, unreadable, placement_problems, filename_problems


def _day_problems(
    day: str,
    records: Sequence[FragmentInput],
    archive: ArchiveScan,
    *,
    day_boundary: str = DEFAULT_DAY_BOUNDARY,
) -> list[dict]:
    """Every problem that makes one day unwritable, exactly as ``prepare`` sees it.

    The day's own fragment problems plus the scan problems that sit in the
    day's folder window under ``day_boundary`` (an unreadable or unplaceable
    candidate file, an unlistable folder) — the same folder rule ``scan_day``
    uses, through one shared helper.
    """
    problems = fragment_problems(records)
    problems.extend(
        day_folder_problems(
            day,
            day_boundary=day_boundary,
            unreadable=archive.unreadable,
            unattributable=archive.unattributable,
            unreadable_directories=archive.unreadable_directories,
        )
    )
    problems.sort(key=lambda problem: (str(problem.get("path", "")), str(problem.get("kind"))))
    return problems


def _wall_clock_date(value: Any) -> str | None:
    """Extract the wall-clock ``YYYY-MM-DD`` from an ISO timestamp with offset.

    Missing, offset-less, or malformed values return ``None`` and are never
    treated as fresh activity.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) < 10:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.date().isoformat()


def _record_activity_dates(record: FragmentInput) -> list[str]:
    """Wall-clock calendar dates on which ``record`` was ingested or noted."""
    dates: set[str] = set()
    ingested_day = _wall_clock_date(record.metadata.get("ingested_at"))
    if ingested_day is not None:
        dates.add(ingested_day)
    if record.metadata.get("notes_boundary") is not None:
        notes_block = split_fragment_notes(record.metadata, record.body)
        for note in notes_block.notes:
            noted_day = _wall_clock_date(note.noted_at)
            if noted_day is not None:
                dates.add(noted_day)
    return sorted(dates)


def _pending_entry(
    day: str,
    records: Sequence[FragmentInput],
    archive: ArchiveScan,
    uncovered_raw: Sequence[FragmentInput] | None = None,
) -> dict[str, Any]:
    """One ``pending`` item: a day with an uncovered raw fragment and no digest.

    ``fragment_count`` stays the day's whole snapshot-input count (what a
    ``digest prepare`` for this day would read); ``raw_fragment_count`` is the
    raw-fragment subset that triggered the entry; ``latest_ingested_date`` is
    the newest wall-clock ``YYYY-MM-DD`` across those uncovered raw fragments'
    ``ingested_at`` timestamps (or ``None`` when absent/malformed).
    """
    problems = _day_problems(day, records, archive)
    raw_records = (
        list(uncovered_raw)
        if uncovered_raw is not None
        else [record for record in records if is_new_form_fragment(record.path, record.metadata)]
    )
    ingested_dates = [
        ingested_day
        for record in raw_records
        if (ingested_day := _wall_clock_date(record.metadata.get("ingested_at"))) is not None
    ]
    return {
        "date": day,
        "fragment_count": len(records),
        "raw_fragment_count": len(raw_records),
        "latest_ingested_date": max(ingested_dates) if ingested_dates else None,
        "writable": not problems,
        "problems": problems,
    }


def _record_covered_by(record: FragmentInput, *, digest_day: str, boundary: str) -> bool:
    """The one coverage verification rule, shared by legacy and admitted reads.

    A digest input names its fragment by **path and id together** (checked by
    the caller's record lookup): the pair still covers the record only when
    re-attributing the record under the digest's own stored boundary lands it
    on the digest's own day **and** the record sits in that day's folder
    window. A fragment whose time or id was edited after the digest was
    written has left that digest's day and is uncovered again.
    """
    if attribute_fragment(record.path, record.metadata, boundary).day != digest_day:
        return False
    return record.attribution.folder_month in day_month_keys(digest_day, boundary)


def fragment_records_by_key(archive_scan: ArchiveScan) -> dict[tuple[str, str], FragmentInput]:
    """The scan's **raw fragments** keyed by ``(rel_path, id)``.

    Only records whose ``classify_entry_kind`` is ``"fragment"`` enter the
    map, so a same-day structured ``write`` journal can never be treated as a
    covered raw fragment even when a digest names it among its inputs.
    """
    records: dict[tuple[str, str], FragmentInput] = {}
    for record in archive_scan.records:
        if classify_entry_kind(record.path, record.metadata) != "fragment":
            continue
        records.setdefault((record.rel_path, str(record.digest_id)), record)
    return records


def covered_fragment_paths_for_digest(
    admitted: AdmittedDigest,
    records_by_key: Mapping[tuple[str, str], FragmentInput],
) -> set[str]:
    """The raw-fragment rel_paths one admitted digest strictly covers.

    Works for every admitted digest — natural-day ``00:00`` and legacy
    (e.g. ``04:00``) boundaries alike: the digest's own stored ``day_boundary``
    decides the re-attribution and the folder window. The input must name the
    fragment by **path and id together**, so a fragment edited after the
    digest was written is uncovered, never silently folded.
    """
    try:
        boundary = canonical_day_boundary(admitted.file.day_boundary)
    except DayBoundaryConfigError:
        return set()
    covered: set[str] = set()
    for item in admitted.inputs:
        path = item.get("path")
        item_id = item.get("id")
        if not (isinstance(path, str) and path and isinstance(item_id, str) and item_id):
            continue
        record = records_by_key.get((path, item_id))
        if record is None:
            continue
        if _record_covered_by(record, digest_day=admitted.date, boundary=boundary):
            covered.add(record.rel_path)
    return covered


def digest_covered_fragment_paths(
    admitted_digests: Sequence[AdmittedDigest],
    archive_scan: ArchiveScan,
) -> set[str]:
    """The raw-fragment rel_paths these admitted digests strictly cover.

    The one reusable coverage read for every consumer that folds covered raw
    fragments (``digest candidates`` pool assembly and its callers): every
    admitted digest — ``00:00`` natural-day and legacy ``04:00`` boundaries
    alike — is checked with the same strict rule ``pending`` applies to
    legacy digests (path + id together, re-attributed under the digest's own
    stored boundary, inside its folder window, raw fragments only).
    """
    records_by_key = fragment_records_by_key(archive_scan)
    covered: set[str] = set()
    for admitted in admitted_digests:
        covered |= covered_fragment_paths_for_digest(admitted, records_by_key)
    return covered


def _legacy_coverage(
    digest_entries: Sequence[_DigestEntry],
    placement_problems: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[tuple[str, str], list[dict[str, str]]]:
    """The ``(path, id)`` pairs an existing legacy digest already covers.

    Only a valid, canonically-placed, non-duplicate day digest whose stored
    ``day_boundary`` is not the natural ``00:00`` can cover anything: a
    ``00:00`` digest's inputs are evaluated by the natural-day staleness pass,
    and a misplaced or duplicated day digest is reported as a digest problem
    instead of silently deciding coverage. Each input names its fragment by
    **path and id together** — a record whose path matches but whose stored id
    has since changed is a different record and no longer covered.
    """
    covered: dict[tuple[str, str], list[dict[str, str]]] = {}
    for entry in digest_entries:
        if entry.digest is None or entry.problems:
            continue
        if placement_problems.get(entry.day):
            continue
        try:
            stored_boundary = canonical_day_boundary(entry.digest.day_boundary)
        except DayBoundaryConfigError:
            continue
        if stored_boundary == DEFAULT_DAY_BOUNDARY:
            continue
        for item in entry.digest.inputs:
            path = item.get("path")
            item_id = item.get("id")
            if not (isinstance(path, str) and path and isinstance(item_id, str) and item_id):
                continue
            covered.setdefault((path, item_id), []).append(
                {
                    "date": entry.day,
                    "day_boundary": stored_boundary,
                    "rel_path": entry.rel_path,
                }
            )
    return covered


def _legacy_cover(
    record: FragmentInput,
    archive: ArchiveScan,
    covered: Mapping[tuple[str, str], Sequence[Mapping[str, str]]],
) -> dict[str, str] | None:
    """The legacy digest covering ``record`` right now, or ``None``.

    A named ``(path, id)`` pair only still covers the record when
    re-attributing the record under that legacy digest's own stored boundary
    lands it on the digest's own day **and** the record sits in that day's
    folder window: a ``02:00`` fragment covered by a ``"04:00"`` digest stops
    being covered the moment it is edited to ``08:00`` (or given a new id),
    and must be reported as uncovered work again.
    """
    for candidate in covered.get((record.rel_path, str(record.digest_id)), ()):
        if not _record_covered_by(
            record, digest_day=candidate["date"], boundary=candidate["day_boundary"]
        ):
            continue
        return dict(candidate)
    return None


def _evaluated_by_any_valid_digest(
    record: FragmentInput,
    digests_by_day: Mapping[str, _DigestEntry],
    placement_problems: Mapping[str, Sequence[Mapping[str, Any]]],
    archive: ArchiveScan,
) -> bool:
    """Whether some valid existing digest's staleness pass sees ``record``.

    A valid digest (readable, canonically placed, not duplicated) evaluates
    the day records of its own day under its own stored boundary: a record in
    that evaluated set is visible through the digest's staleness report (or
    genuinely covered by its inputs), never silent.
    """
    for day, entry in digests_by_day.items():
        if entry.digest is None or entry.problems or placement_problems.get(day):
            continue
        try:
            boundary = canonical_day_boundary(entry.digest.day_boundary)
        except DayBoundaryConfigError:
            continue
        if record.attribution.folder_month not in day_month_keys(day, boundary):
            continue
        if boundary == archive.day_boundary:
            if record.attribution.day == day:
                return True
            continue
        if attribute_fragment(record.path, record.metadata, boundary).day == day:
            return True
    return False


def _raw_fragment_scan_problems(
    archive: ArchiveScan,
    digests_by_day: Mapping[str, _DigestEntry],
    placement_problems: Mapping[str, Sequence[Mapping[str, Any]]],
    covered_by_legacy: Mapping[tuple[str, str], Sequence[Mapping[str, str]]],
) -> list[dict[str, Any]]:
    """Scan problems over raw fragments the day lists above do not show.

    Two kinds keep nothing silently dropped:

    - ``raw_fragment_invalid_id``: a file whose frontmatter declares
      ``kind: fragment`` while its ``id`` is missing, blank or malformed. It
      is not a raw fragment for the work lists (``is_new_form_fragment``
      requires a usable id), but it is a broken fragment all the same;
    - ``orphaned_by_legacy_boundary``: a raw fragment the natural-day rule
      attributes to a day whose own valid digest uses a legacy non-``00:00``
      boundary that excludes it, while no other valid digest evaluates it
      either. The day reads as current and the fragment would vanish — so it
      is named here instead, with the day whose legacy boundary orphaned it.
    """
    problems: list[dict[str, Any]] = []
    for record in archive.records:
        if record.metadata.get("kind") != "fragment":
            continue
        state = classify_stored_entry_id(record.digest_id)
        if state != "valid":
            problems.append(
                {"kind": "raw_fragment_invalid_id", "path": record.rel_path, "reason": state}
            )
    for record in archive.records:
        if not is_new_form_fragment(record.path, record.metadata):
            continue
        if is_misfiled(record, archive.day_boundary):
            continue  # named in `misfiled`, never dropped
        if _legacy_cover(record, archive, covered_by_legacy) is not None:
            continue  # genuinely covered by a valid legacy digest
        day = record.attribution.day
        if day in placement_problems or day not in digests_by_day:
            continue  # digest_problems / pending already names this day
        entry = digests_by_day[day]
        if entry.digest is None or entry.problems:
            continue  # digest_problems already names this day
        if _evaluated_by_any_valid_digest(record, digests_by_day, placement_problems, archive):
            continue  # visible through a valid digest's staleness pass
        problems.append(
            {
                "kind": "orphaned_by_legacy_boundary",
                "path": record.rel_path,
                "date": day,
                "legacy_digest_date": entry.day,
            }
        )
    problems.sort(key=lambda problem: (str(problem.get("path", "")), str(problem.get("kind"))))
    return problems


def _misfiled_entries(
    archive: ArchiveScan,
    window: tuple[str, str] | None,
    covered_by_legacy: Mapping[tuple[str, str], Sequence[Mapping[str, str]]],
) -> list[dict[str, Any]]:
    """Fragments the day scan of their attributed day cannot see.

    ``covered_by_legacy_digest`` distinguishes a real misfile (``None``: the
    folder is wrong under the natural-day rule too) from a fragment a legacy
    non-``00:00`` digest covers inside its own cross-month window — by the
    same strict rule the ``pending`` list uses (path and id, re-attributed
    under the digest's own boundary).
    """
    misfiled: list[dict[str, Any]] = []
    for record in archive.records:
        if not is_misfiled(record, archive.day_boundary):
            continue
        day = record.attribution.day
        if not _in_range(day, window):
            continue
        misfiled.append(
            {
                "path": record.rel_path,
                "attributed_day": day,
                "folder_month": record.attribution.folder_month,
                "covered_by_legacy_digest": _legacy_cover(record, archive, covered_by_legacy),
            }
        )
    misfiled.sort(key=lambda entry: (entry["attributed_day"], entry["path"]))
    return misfiled


def _current_day(day_boundary: str) -> str:
    """The day "now" is attributed to under the natural-day boundary."""
    now = datetime.now().replace(tzinfo=None)
    return (now - parse_day_boundary(day_boundary)).date().isoformat()


def _scan_pending_state(
    range_text: Any = None,
    *,
    anchor_day: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    """Single archive-wide read powering ``pending_digests`` and ``brief``."""
    try:
        window = parse_range(range_text)
    except InvalidDigestInput as exc:
        return (
            error_envelope(
                ErrorCode.INVALID_INPUT,
                str(exc),
                exc.details,
                "pass --range as A..B with inclusive calendar days (YYYY-MM-DD..YYYY-MM-DD)",
            ),
            [],
            0,
        )

    window_start: str | None = None
    window_end: str | None = None
    if anchor_day is not None:
        anchor_date = date.fromisoformat(anchor_day)
        window_start = (anchor_date - timedelta(days=1)).isoformat()
        window_end = anchor_date.isoformat()

    day_boundary = DEFAULT_DAY_BOUNDARY
    archive = scan_archive(day_boundary)
    fragments_by_day = archive.by_day()
    (
        digest_entries,
        digest_unreadable,
        placement_problems,
        filename_problems,
    ) = _collect_digests()
    digests_by_day: dict[str, _DigestEntry] = {}
    for digest_entry in digest_entries:
        if rel_path_of(digest_path(digest_entry.day)) == digest_entry.rel_path:
            digests_by_day[digest_entry.day] = digest_entry
    covered_by_legacy = _legacy_coverage(digest_entries, placement_problems)

    pending: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    recently_touched: list[dict[str, Any]] = []
    digest_problems: list[dict[str, Any]] = list(filename_problems)
    up_to_date = 0
    days = sorted(set(fragments_by_day) | set(digests_by_day) | set(placement_problems))
    for day in days:
        if not _in_range(day, window):
            continue
        if day in placement_problems:
            digest_problems.append(
                {
                    "date": day,
                    "path": min(entry.rel_path for entry in digest_entries if entry.day == day),
                    "problems": [dict(problem) for problem in placement_problems[day]],
                }
            )
            continue
        entry = digests_by_day.get(day)
        records = fragments_by_day.get(day, [])
        if entry is None:
            # A day without a digest is pending only for an uncovered raw
            # fragment: structured ``write`` journals alone never trigger it,
            # and neither does a raw fragment a legacy digest still covers
            # (strictly: same path and id, re-attributed to the digest's own
            # day under its own boundary).
            uncovered_raw = [
                record
                for record in records
                if is_new_form_fragment(record.path, record.metadata)
                and _legacy_cover(record, archive, covered_by_legacy) is None
            ]
            if not uncovered_raw:
                continue
            pending.append(_pending_entry(day, records, archive, uncovered_raw=uncovered_raw))
            if window_start is not None and window_end is not None:
                in_window = [
                    act_day
                    for record in uncovered_raw
                    for act_day in _record_activity_dates(record)
                    if window_start <= act_day <= window_end
                ]
                if in_window:
                    recently_touched.append(
                        {
                            "date": day,
                            "status": "pending",
                            "latest_activity_date": max(in_window),
                        }
                    )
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
        # State 2: an existing valid digest is compared under its own stored
        # boundary, so a legacy digest neither falsely turns stale nor hides
        # its cross-month inputs.
        stored_boundary = canonical_day_boundary(entry.digest.day_boundary)
        day_records = day_records_for_boundary(archive, day, stored_boundary)
        problems = _day_problems(day, day_records, archive, day_boundary=stored_boundary)
        reasons = day_differences(
            entry.digest.inputs,
            snapshot_from_records(day, stored_boundary, day_records, problems=problems),
            recorded_day_boundary=stored_boundary,
            current_day_boundary=stored_boundary,
        )
        if reasons or problems:
            activity_dates = [
                act_day for record in day_records for act_day in _record_activity_dates(record)
            ]
            stale.append(
                {
                    "date": day,
                    "id": entry.digest.id,
                    "revision": entry.digest.revision,
                    "rel_path": entry.rel_path,
                    "latest_activity_date": max(activity_dates) if activity_dates else None,
                    "reasons": reasons,
                    "problems": problems,
                }
            )
            if window_start is not None and window_end is not None:
                in_window = [
                    act_day for act_day in activity_dates if window_start <= act_day <= window_end
                ]
                if in_window:
                    recently_touched.append(
                        {
                            "date": day,
                            "status": "stale",
                            "latest_activity_date": max(in_window),
                        }
                    )
        else:
            up_to_date += 1

    ingested_today_count = 0
    if anchor_day is not None:
        for record in archive.records:
            if not is_new_form_fragment(record.path, record.metadata):
                continue
            if anchor_day in _record_activity_dates(record):
                ingested_today_count += 1

    recently_touched.sort(key=lambda item: item["date"], reverse=True)

    misfiled = _misfiled_entries(archive, window, covered_by_legacy)
    scan_problems = _raw_fragment_scan_problems(
        archive, digests_by_day, placement_problems, covered_by_legacy
    )
    # `scan.problems` is archive-wide (a range never hides a broken file); a
    # non-empty list means the day lists above are not the whole truth.
    scan_problems.extend(dict(problem) for problem in archive.unattributable)
    unreadable_paths = list(dict.fromkeys([*archive.unreadable_paths, *digest_unreadable]))
    payload = success_envelope(
        {
            "day_boundary": day_boundary,
            "current_day": _current_day(day_boundary),
            "range": None if window is None else {"from": window[0], "to": window[1]},
            "scan": {
                "complete": not unreadable_paths and not scan_problems,
                "unreadable_paths": unreadable_paths,
                "problems": scan_problems,
                "fragment_files_seen": len(archive.records),
                "digest_files_seen": len(digest_entries) + len(filename_problems),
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
    return payload, recently_touched, ingested_today_count


def pending_digests(range_text: Any = None) -> dict[str, Any]:
    """``digest pending``: the read-only, archive-wide digest work list.

    The archive is scanned under the natural-day boundary ``00:00``: that is
    what decides the ``pending`` days and the ``misfiled`` report. A day with
    an existing valid digest is instead judged **under that digest's own
    stored ``day_boundary``** for its staleness check.
    """
    payload, _recently_touched, _ingested_today_count = _scan_pending_state(range_text=range_text)
    return payload


def brief_digest_snapshot(anchor_day: str) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    """Read-only archive scan for ``brief --view day`` anchored to ``anchor_day``.

    Returns ``(pending_payload, recently_touched, ingested_today_count)`` in
    one pass: ``recently_touched`` lists ``pending ∪ stale`` days whose raw
    fragments have wall-clock ``ingested_at`` or ``noted_at`` inside
    ``[anchor_day - 1, anchor_day]`` (entries strictly after ``anchor_day`` are
    ignored so historical ``brief --date`` queries stay deterministic);
    ``ingested_today_count`` counts raw fragments across the archive ingested
    or noted on ``anchor_day`` itself.
    """
    return _scan_pending_state(range_text=None, anchor_day=anchor_day)


__all__ = [
    "brief_digest_snapshot",
    "covered_fragment_paths_for_digest",
    "digest_covered_fragment_paths",
    "fragment_records_by_key",
    "parse_range",
    "pending_digests",
]
