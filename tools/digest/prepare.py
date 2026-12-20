"""``digest prepare`` and the day snapshot every digest write is checked against.

``prepare`` is read-only: it takes no lock, writes nothing and creates no
directory. It returns the snapshot a following ``digest write`` must echo back
as its preconditions, so a caller never has to guess what the tool saw.

The snapshot is built by :func:`scan_day`, which ``digest write`` re-runs inside
the journals lock; the two therefore cannot disagree about what "the day" is.
The rules it implements are stated once in ``docs/ARCHITECTURE.md`` (*Day
attribution and ordering* and *Digest snapshot problems*):

- the day's fragments live in the month folder of ``D`` (under the natural-day
  boundary ``00:00``; a stored digest with a legacy non-``00:00`` boundary
  keeps its own ``D`` + ``D + 1`` window), because a fragment is *filed* by its
  wall clock's month and *attributed* by ``(wall clock - day boundary).date()``;
- each candidate file's bytes are read once and fingerprinted from those same
  bytes;
- a day is not writable while any problem exists, and a fragment is never
  silently dropped: a file without a usable id, with a malformed id, sharing an
  id with another file, or unreadable is reported as a problem instead.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..lib.config import DEFAULT_DAY_BOUNDARY, canonical_day_boundary
from ..lib.entry_id import classify_stored_entry_id
from ..lib.errors import ErrorCode
from ..lib.fragment_notes import split_fragment_notes
from ..lib.frontmatter import parse_frontmatter
from ..lib.journal_files import (
    JournalFileKind,
    digest_date_from_filename,
    iter_journal_files_of_kind,
)
from ..lib.paths import get_journals_dir
from ..lib.revisions import list_digest_revisions
from .attribution import Attribution, attribute_fragment, parse_day_boundary
from .files import (
    DigestFileReadError,
    InvalidDigestInput,
    digest_day,
    digest_month_parts,
    digest_path,
    error_envelope,
    parse_calendar_day,
    read_digest_file,
    rel_path_of,
    success_envelope,
)


@dataclass(frozen=True)
class FragmentInput:
    """One live fragment, read once and fingerprinted.

    The bytes are not kept: ``sha256`` is the fingerprint of exactly the bytes
    that were read, which is all a comparison or a stored ``inputs`` entry
    needs.
    """

    digest_id: Any
    path: Path
    rel_path: str
    sha256: str
    metadata: dict[str, Any]
    body: str
    attribution: Attribution

    def to_prepare_dict(self) -> dict[str, Any]:
        """The item ``digest prepare`` reports for one input."""
        notes = split_fragment_notes(self.metadata, self.body)
        stored_attachments = self.metadata.get("attachments")
        return {
            "id": self.digest_id,
            "path": self.rel_path,
            "sha256": self.sha256,
            "date": self.metadata.get("date"),
            "expressed_at": self.metadata.get("expressed_at"),
            "instant_utc": self.attribution.instant_utc,
            "attribution": {
                **self.attribution.to_dict(),
                "folder_month": self.attribution.folder_month,
            },
            # Stored factual fields, exposed as stored (never guessed): a raw
            # fragment keeps its original facts, and the digest body may state
            # them. Interpretation still belongs to the host agent.
            "location": self.metadata.get("location"),
            "place": self.metadata.get("place"),
            "weather": self.metadata.get("weather"),
            # The stored attachment entries, per-photo EXIF/GPS facts included
            # when the fragment carries them: day-level location proposals read
            # them here; a photo's GPS never becomes the fragment's own place.
            "attachments": [
                dict(entry)
                for entry in (stored_attachments if isinstance(stored_attachments, list) else [])
                if isinstance(entry, dict)
            ],
            "text": notes.original_text,
            "notes": [note.to_dict() for note in notes.notes],
            "reply_to": self.metadata.get("reply_to"),
        }

    def to_stored_dict(self) -> dict[str, str]:
        """The ``{id, path, sha256}`` triple a digest stores and a payload echoes."""
        return {"id": self.digest_id, "path": self.rel_path, "sha256": self.sha256}


@dataclass(frozen=True)
class DaySnapshot:
    """Everything ``digest prepare`` knows about one day.

    Two views of the same scan are reported: :meth:`to_write_snapshot` is the
    object ``digest write`` accepts verbatim (send it back unchanged), and
    :meth:`to_fragments` is the reading material the host agent writes the body
    from. They are built from the same input list, in the same order.
    """

    day: str
    day_boundary: str
    inputs: tuple[FragmentInput, ...]
    problems: tuple[dict[str, Any], ...]
    unreadable_paths: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.problems

    def to_write_snapshot(self, existing: dict[str, Any] | None) -> dict[str, Any]:
        """Exactly the ``snapshot`` object a ``digest write`` payload accepts."""
        return {
            "complete": self.complete,
            "day_boundary": self.day_boundary,
            "inputs": [item.to_stored_dict() for item in self.inputs],
            "existing": existing,
        }

    def to_fragments(self) -> list[dict[str, Any]]:
        """The day's reading material, in the same order as ``snapshot.inputs``."""
        return [item.to_prepare_dict() for item in self.inputs]

    def to_problems(self) -> list[dict[str, Any]]:
        """The day's snapshot problems (empty when the day is writable)."""
        return [dict(problem) for problem in self.problems]

    def to_scan_dict(self) -> dict[str, Any]:
        """The ``scan`` object of the prepare envelope."""
        scan_problems = [
            dict(problem) for problem in self.problems if problem.get("kind") == UNATTRIBUTABLE
        ]
        return {
            "complete": not (self.unreadable_paths or scan_problems),
            "unreadable_paths": list(self.unreadable_paths),
            "problems": scan_problems,
        }


# ---------------------------------------------------------------------------
# The day scan
# ---------------------------------------------------------------------------

# A fragment file the attribution rule cannot place on any day: it has no usable
# date field and its filename date is not a real calendar date.
UNATTRIBUTABLE = "unattributable"


def day_month_keys(day: str, day_boundary: str = DEFAULT_DAY_BOUNDARY) -> set[str]:
    """The ``YYYY/MM`` folders a day's own fragments may sit in.

    This is the one folder rule: it is expressed once (from the attributed day)
    and everything that needs "the day's folders" — the day scan, the archive
    pass of ``pending`` and the staleness pass of ``show`` — derives from it.

    Under the natural-day boundary ``00:00`` a fragment's attributed day is its
    wall-clock date, so the window is the single folder of that day's own
    month. A legacy non-``00:00`` boundary (the stored boundary of an existing
    digest) shifts early-morning fragments to the previous day, so its window
    is ``D`` and ``D + 1``'s months — one folder when the months coincide.
    """
    keys = {"/".join(digest_month_parts(day))}
    if parse_day_boundary(day_boundary) > timedelta():
        next_day = (digest_day(day) + timedelta(days=1)).isoformat()
        keys.add("/".join(digest_month_parts(next_day)))
    return keys


def day_month_folders(day: str, day_boundary: str = DEFAULT_DAY_BOUNDARY) -> list[Path]:
    """The month folders a day's fragments may sit in under ``day_boundary``."""
    journals_dir = get_journals_dir()
    return [
        journals_dir.joinpath(*key.split("/")) for key in sorted(day_month_keys(day, day_boundary))
    ]


def day_folder_rel_paths(day: str, day_boundary: str = DEFAULT_DAY_BOUNDARY) -> list[str]:
    """The day's own folders under ``day_boundary``, as data-relative paths."""
    journals_dir = get_journals_dir()
    folders = [
        journals_dir.joinpath(*key.split("/")) for key in sorted(day_month_keys(day, day_boundary))
    ]
    return [rel_path_of(folder) for folder in folders]


def day_folder_problems(
    day: str,
    *,
    day_boundary: str = DEFAULT_DAY_BOUNDARY,
    unreadable: Sequence[Mapping[str, Any]] = (),
    unattributable: Sequence[Mapping[str, Any]] = (),
    unreadable_directories: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Scan problems that belong to one day because they sit in its folders.

    ``scan_day`` reports every candidate in the day's folder window (under the
    boundary the day is being evaluated under) it cannot read, and every
    candidate it cannot attribute; a reader-side pass over the archive must
    reach the same verdict for the same day, so both use this function.
    """
    folders = set(day_folder_rel_paths(day, day_boundary))
    problems: list[dict[str, Any]] = []
    for entry in unreadable:
        if _parent_folder(entry) in folders:
            problems.append(
                {
                    "kind": "unreadable",
                    "path": str(entry["path"]),
                    "detail": str(entry.get("detail", "os_error")),
                }
            )
    for entry in unattributable:
        if _parent_folder(entry) in folders:
            problems.append({"kind": UNATTRIBUTABLE, "path": str(entry["path"])})
    for entry in unreadable_directories:
        if str(entry["path"]) in folders:
            problems.append({"kind": "unreadable_directory", "path": str(entry["path"])})
    return problems


def _parent_folder(entry: Mapping[str, Any]) -> str:
    """The folder part of one data-directory-relative file path."""
    path = str(entry["path"])
    return path.rsplit("/", 1)[0] if "/" in path else ""


def is_misfiled(record: FragmentInput, day_boundary: str = DEFAULT_DAY_BOUNDARY) -> bool:
    """Whether a fragment sits outside its attributed day's own folder window.

    The folder rule is the immediate parent: a fragment filed in a nested
    subdirectory of a month folder (``Journals/YYYY/MM/import/``) is as
    invisible to ``scan_day`` as one in a foreign month — its physical
    ``folder_month`` is not the day's canonical folder key — so it is never
    part of the day for a write, a staleness report or a pending entry;
    ``pending`` lists it in ``misfiled`` instead. ``day_boundary`` must be the
    same boundary the record's attribution was computed under (the boundary of
    the scan that produced it).
    """
    day = record.attribution.day
    folder_month = record.attribution.folder_month
    if not day or folder_month is None:
        return False
    return folder_month not in day_month_keys(day, day_boundary)


def _problem_sort_key(problem: dict[str, Any]) -> tuple[str, str]:
    """Problems sort by path, then by kind, so one report is one order."""
    path = problem.get("path")
    if path is None:
        paths = problem.get("paths") or [""]
        path = paths[0]
    return (str(path), str(problem.get("kind")))


def scan_day(day: str, day_boundary: str) -> DaySnapshot:
    """Read every fragment attributed to ``day`` and report the day's state.

    Each candidate file is read once; its fingerprint is the sha256 of exactly
    those bytes, so a note appended afterwards changes it. A folder or file the
    scan cannot read is reported, never treated as absent.
    """
    inputs: list[FragmentInput] = []
    problems: list[dict[str, Any]] = []
    unreadable_paths: list[str] = []
    walk_unreadable: list[Path] = []

    for folder in day_month_folders(day, day_boundary):
        for path in iter_journal_files_of_kind(
            folder, (JournalFileKind.FRAGMENT,), walk_unreadable
        ):
            if path.parent != folder:
                # The day's fragments sit directly in the month folder. The
                # shared walk recurses, so a fragment in a nested
                # subdirectory (``Journals/YYYY/MM/import/``) is skipped
                # here — and reported as ``misfiled`` by ``digest pending``
                # — so the two commands agree about the day.
                continue
            item = _read_day_candidate(path, day, day_boundary, problems)
            if item is not None:
                inputs.append(item)

    for path in walk_unreadable:
        rel = rel_path_of(path)
        unreadable_paths.append(rel)
        problems.append({"kind": "unreadable_directory", "path": rel})

    inputs.sort(key=lambda item: (item.attribution.instant, item.rel_path))
    problems.extend(fragment_problems(inputs))
    problems.sort(key=_problem_sort_key)
    return DaySnapshot(
        day=day,
        day_boundary=day_boundary,
        inputs=tuple(inputs),
        problems=tuple(problems),
        unreadable_paths=tuple(unreadable_paths),
    )


def _read_day_candidate(
    path: Path, day: str, day_boundary: str, problems: list[dict[str, Any]]
) -> FragmentInput | None:
    """Read one candidate fragment; ``None`` when it is not this day's."""
    rel = rel_path_of(path)
    try:
        raw = path.read_bytes()
    except OSError:
        problems.append({"kind": "unreadable", "path": rel, "detail": "os_error"})
        return None
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        problems.append({"kind": "unreadable", "path": rel, "detail": "not_utf8"})
        return None
    metadata, body = parse_frontmatter(content)
    attribution = attribute_fragment(path, metadata, day_boundary)
    if not attribution.day:
        # Readable but unplaceable: an impossible filename date and no usable
        # date field. Reported, never silently dropped.
        problems.append({"kind": UNATTRIBUTABLE, "path": rel})
        return None
    if attribution.day != day:
        return None
    return FragmentInput(
        digest_id=metadata.get("id"),
        path=path,
        rel_path=rel,
        sha256=hashlib.sha256(raw).hexdigest(),
        metadata=metadata,
        body=body,
        attribution=attribution,
    )


def fragment_problems(inputs: Sequence[FragmentInput]) -> list[dict[str, Any]]:
    """``missing_id`` / ``malformed_id`` / ``duplicate_id`` of one day's inputs."""
    problems: list[dict[str, Any]] = []
    by_id: dict[str, list[str]] = {}
    for item in inputs:
        state = classify_stored_entry_id(item.digest_id)
        if state == "missing":
            problems.append({"kind": "missing_id", "path": item.rel_path})
        elif state == "malformed":
            problems.append({"kind": "malformed_id", "path": item.rel_path, "id": item.digest_id})
        else:
            by_id.setdefault(str(item.digest_id), []).append(item.rel_path)
    for digest_id, paths in sorted(by_id.items()):
        if len(paths) > 1:
            problems.append({"kind": "duplicate_id", "id": digest_id, "paths": paths})
    return problems


def snapshot_inputs_by_path(snapshot: DaySnapshot) -> dict[str, FragmentInput]:
    """The day's inputs keyed by rel_path (the comparison key of a write)."""
    return {item.rel_path: item for item in snapshot.inputs}


def day_differences(
    expected_inputs: Sequence[Mapping[str, Any]],
    snapshot: DaySnapshot,
    *,
    recorded_day_boundary: Any,
    current_day_boundary: str,
) -> list[dict[str, Any]]:
    """Every difference between a stored/echoed input list and the day as it is now.

    The one comparison used by ``digest write``'s ``E0901``, by ``digest show``'s
    staleness report and by ``digest pending``. ``expected_inputs`` is any list
    of ``{path, id, sha256}`` mappings (a write payload's snapshot or a stored
    digest's ``inputs``); order is irrelevant. Difference kinds: ``added``,
    ``missing``, ``content_changed``, ``id_changed`` (fragment differences, by
    path) and ``day_boundary_changed`` (last).
    """
    expected = {str(item["path"]): item for item in expected_inputs}
    actual = snapshot_inputs_by_path(snapshot)
    differences: list[dict[str, Any]] = []
    for path in sorted(set(actual) - set(expected)):
        item = actual[path]
        differences.append(
            {"kind": "added", "path": path, "id": item.digest_id, "sha256": item.sha256}
        )
    for path in sorted(set(expected) - set(actual)):
        differences.append({"kind": "missing", "path": path, "expected": expected[path]["sha256"]})
    for path in sorted(set(expected) & set(actual)):
        item = actual[path]
        if expected[path]["id"] != item.digest_id:
            differences.append(
                {
                    "kind": "id_changed",
                    "path": path,
                    "expected": expected[path]["id"],
                    "actual": item.digest_id,
                }
            )
        elif expected[path]["sha256"] != item.sha256:
            differences.append(
                {
                    "kind": "content_changed",
                    "path": path,
                    "expected": expected[path]["sha256"],
                    "actual": item.sha256,
                }
            )
    if recorded_day_boundary != current_day_boundary:
        differences.append(
            {
                "kind": "day_boundary_changed",
                "expected": recorded_day_boundary,
                "actual": current_day_boundary,
            }
        )
    return differences


# ---------------------------------------------------------------------------
# The archive scan
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArchiveScan:
    """Every readable, attributable live fragment of the archive, read once.

    ``records`` never contains a fragment the attribution rule could not place
    on a day (that file is in ``unattributable`` instead) and never contains a
    misfiled one (a caller filters those with :func:`is_misfiled` — the field is
    here so a reader can report them without re-reading the file).

    ``day_boundary`` is the boundary every ``attribution`` was computed under,
    so a reader that needs a day under a different (stored) boundary
    re-attributes with :func:`day_records_for_boundary` instead of guessing.

    ``unreadable`` are the fragment files the walk could not read or decode,
    ``unattributable`` the files it read but could not attribute, and
    ``unreadable_directories`` the folders it could not list. A caller must
    never treat any of them as gone or as an empty day.
    """

    records: tuple[FragmentInput, ...]
    day_boundary: str = DEFAULT_DAY_BOUNDARY
    unreadable: tuple[dict[str, Any], ...] = ()
    unattributable: tuple[dict[str, Any], ...] = ()
    unreadable_directories: tuple[dict[str, Any], ...] = ()

    @property
    def unreadable_paths(self) -> tuple[str, ...]:
        """Every path the scan could not read, attribute or list."""
        paths = [
            *(str(entry["path"]) for entry in self.unreadable),
            *(str(entry["path"]) for entry in self.unattributable),
            *(str(entry["path"]) for entry in self.unreadable_directories),
        ]
        return tuple(dict.fromkeys(paths))

    @property
    def complete(self) -> bool:
        return not self.unreadable_paths

    def by_day(self) -> dict[str, list[FragmentInput]]:
        """The visible records grouped by attributed day (already in path order).

        Misfiled fragments are excluded: a day's set is exactly what
        ``scan_day`` would read for that day under the scan's own
        ``day_boundary``, so ``pending``, ``show`` and ``write`` can never
        disagree about it.
        """
        grouped: dict[str, list[FragmentInput]] = {}
        for record in self.records:
            if is_misfiled(record, self.day_boundary):
                continue
            grouped.setdefault(record.attribution.day, []).append(record)
        return grouped


def scan_archive(day_boundary: str) -> ArchiveScan:
    """Walk every live fragment once and attribute it to its day.

    Used by ``digest pending`` and by ``digest show``: one pass, in stable path
    order, reporting what it could not read or attribute instead of skipping it.
    """
    walk_unreadable: list[Path] = []
    unreadable: list[dict[str, Any]] = []
    unattributable: list[dict[str, Any]] = []
    records: list[FragmentInput] = []
    for path in iter_journal_files_of_kind(
        get_journals_dir(), (JournalFileKind.FRAGMENT,), walk_unreadable
    ):
        record, problem = _read_archive_candidate(path, day_boundary)
        if problem is not None:
            unreadable.append(problem)
            continue
        assert record is not None
        if not record.attribution.day:
            unattributable.append({"path": record.rel_path})
            continue
        records.append(record)
    return ArchiveScan(
        records=tuple(records),
        day_boundary=day_boundary,
        unreadable=tuple(unreadable),
        unattributable=tuple(unattributable),
        unreadable_directories=tuple({"path": rel_path_of(path)} for path in walk_unreadable),
    )


def day_records_for_boundary(
    archive: ArchiveScan, day: str, day_boundary: str
) -> list[FragmentInput]:
    """The archive records that are ``day``'s inputs under ``day_boundary``.

    A reader that already walked the archive once (``digest pending``,
    ``digest show``) reaches exactly the day set ``scan_day(day, day_boundary)``
    would read by re-running the one pure attribution rule per record: the
    record must sit in the day's own folder window under ``day_boundary`` and
    attribute to ``day`` under it. When ``day_boundary`` is the scan's own
    boundary the stored attribution is reused; otherwise it is recomputed from
    the metadata already in memory — no file is opened a second time.
    """
    folders = day_month_keys(day, day_boundary)
    selected: list[FragmentInput] = []
    for record in archive.records:
        if record.attribution.folder_month not in folders:
            continue
        if archive.day_boundary == day_boundary:
            if record.attribution.day == day:
                selected.append(record)
            continue
        attribution = attribute_fragment(record.path, record.metadata, day_boundary)
        if attribution.day == day:
            selected.append(
                FragmentInput(
                    digest_id=record.digest_id,
                    path=record.path,
                    rel_path=record.rel_path,
                    sha256=record.sha256,
                    metadata=record.metadata,
                    body=record.body,
                    attribution=attribution,
                )
            )
    selected.sort(key=lambda item: (item.attribution.instant, item.rel_path))
    return selected


def snapshot_from_records(
    day: str,
    day_boundary: str,
    records: Sequence[FragmentInput],
    *,
    problems: Sequence[Mapping[str, Any]] = (),
    unreadable_paths: Sequence[str] = (),
) -> DaySnapshot:
    """A ``DaySnapshot`` for one day from archive records already read.

    ``records`` must be the day's own records (the caller filters with
    :func:`is_misfiled` and the day's folders); nothing is read here, so a
    reader that already walked the archive never opens a file twice.
    """
    ordered = tuple(sorted(records, key=lambda item: (item.attribution.instant, item.rel_path)))
    return DaySnapshot(
        day=day,
        day_boundary=day_boundary,
        inputs=ordered,
        problems=tuple(dict(problem) for problem in problems),
        unreadable_paths=tuple(unreadable_paths),
    )


def _read_archive_candidate(
    path: Path, day_boundary: str
) -> tuple[FragmentInput | None, dict[str, Any] | None]:
    """Read one archive fragment; ``(record, problem)`` — one of them is set."""
    rel = rel_path_of(path)
    try:
        raw = path.read_bytes()
    except OSError:
        return None, {"path": rel, "detail": "os_error"}
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, {"path": rel, "detail": "not_utf8"}
    metadata, body = parse_frontmatter(content)
    return (
        FragmentInput(
            digest_id=metadata.get("id"),
            path=path,
            rel_path=rel,
            sha256=hashlib.sha256(raw).hexdigest(),
            metadata=metadata,
            body=body,
            attribution=attribute_fragment(path, metadata, day_boundary),
        ),
        None,
    )


# ---------------------------------------------------------------------------
# Existing digest
# ---------------------------------------------------------------------------


def day_digest_placement_problems(day: str, rel_paths: Sequence[str]) -> list[dict[str, Any]]:
    """The placement / duplicate problems of one day's digest rel_paths.

    The one decision rule behind :func:`scan_day_digest_conflicts`, kept pure
    so a reader that already walked the archive (``digest pending``) reaches
    the same verdict from its own walk without a second one:

    - ``misplaced_digest``: a ``digest_<day>.md`` outside its canonical month
      folder — the day has a digest, just not where the tools read or write;
    - ``duplicate_day_digest``: several ``digest_<day>.md`` files claim the
      day — none is silently picked.
    """
    canonical = rel_path_of(digest_path(day))
    problems: list[dict[str, Any]] = []
    misplaced = sorted(path for path in rel_paths if path != canonical)
    if misplaced:
        problems.append({"kind": "misplaced_digest", "paths": misplaced, "expected": canonical})
    if len(rel_paths) > 1:
        problems.append({"kind": "duplicate_day_digest", "paths": sorted(rel_paths)})
    return problems


@dataclass(frozen=True)
class DigestConflictScan:
    """One day-digest placement walk plus everything the walk could not list.

    ``conflicts`` are the placement / duplicate problems of the day's digest
    files (:func:`day_digest_placement_problems`); ``unreadable_paths`` are
    the data-relative paths the walk could not list or inspect. A non-empty
    ``unreadable_paths`` means the answer is partial: a misplaced day digest
    may be hiding behind a directory that could not be read, so a caller must
    treat the day's digest state as unknown instead of free to write.
    """

    conflicts: tuple[dict[str, Any], ...]
    unreadable_paths: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.unreadable_paths


def scan_day_digest_conflicts(day: str) -> DigestConflictScan:
    """Placement / duplicate problems of ``day``'s digest files, from one walk.

    The one shared guard for "does this day already have a digest file, and is
    it exactly one file in its canonical ``Journals/YYYY/MM/`` folder":
    ``digest prepare`` (through :func:`existing_digest_report`),
    ``digest write`` and ``digest pending`` all report the same problems
    instead of each re-deriving them. Placement and duplicate conflicts are
    reported, never resolved. The check is path-only: a misplaced or
    duplicated file is named even when its bytes cannot be read. A file whose
    filename date is not a real calendar date is never ``day``'s digest.

    Unlike :func:`find_day_digest_conflicts`, the walk's own failures are
    kept: every directory the walk could not list is reported in
    ``unreadable_paths`` so a caller can fail closed instead of silently
    treating the archive as fully seen.
    """
    found: list[str] = []
    walk_unreadable: list[Path] = []
    for path in iter_journal_files_of_kind(
        get_journals_dir(), (JournalFileKind.DIGEST,), walk_unreadable
    ):
        filename_date = digest_date_from_filename(path)
        if filename_date is None or filename_date != day:
            continue
        found.append(rel_path_of(path))
    unreadable_paths = tuple(sorted({rel_path_of(path) for path in walk_unreadable}))
    return DigestConflictScan(
        conflicts=tuple(day_digest_placement_problems(day, found)),
        unreadable_paths=unreadable_paths,
    )


def find_day_digest_conflicts(day: str) -> list[dict[str, Any]]:
    """Placement / duplicate problems of ``day``'s digest files (conflicts only).

    Backward-compatible view of :func:`scan_day_digest_conflicts` for callers
    that only need the conflict list; prefer the scan itself when a caller
    must also know whether the walk saw the whole archive.
    """
    return list(scan_day_digest_conflicts(day).conflicts)


def existing_digest_report(
    day: str,
    *,
    conflicts: Sequence[Mapping[str, Any]] | None = None,
    conflict_unreadable: Sequence[str] | None = None,
) -> dict[str, Any] | None:
    """The ``existing`` object of the prepare envelope, or ``None``.

    Information only, never a precondition by itself: it carries the current
    revision's identity, its body (so a rewrite needs no second read), its
    stored optional descriptive fields (so a rewrite that keeps the day's
    metadata can reuse them instead of silently dropping them) and whatever
    structural problems the file carries. A misplaced or duplicated
    day digest is reported here too (:func:`scan_day_digest_conflicts`): the
    day then has digest files, so ``existing`` is never ``null`` as if the day
    were free to write. A caller that already computed the conflict scan
    passes its results in ``conflicts`` / ``conflict_unreadable`` so the
    archive is walked once, not twice.

    An incomplete conflict scan is reported like a conflict: the canonical
    digest may be hidden behind a directory the walk could not list, so the
    day's digest state is unknown — ``existing`` carries a
    ``conflict_scan_incomplete`` problem (and is never ``null``) until the
    directory becomes readable again, instead of claiming a free day.
    """
    if conflicts is None or conflict_unreadable is None:
        conflict_scan = scan_day_digest_conflicts(day)
        conflicts = conflict_scan.conflicts if conflicts is None else conflicts
        if conflict_unreadable is None:
            conflict_unreadable = conflict_scan.unreadable_paths
    conflict_items: list[dict[str, Any]] = [dict(conflict) for conflict in conflicts]
    if conflict_unreadable:
        conflict_items.append(
            {
                "kind": "conflict_scan_incomplete",
                "unreadable_paths": list(conflict_unreadable),
            }
        )
    path = digest_path(day)
    if not path.exists():
        if not conflict_items:
            return None
        # The day has digest files (or the scan cannot prove it has none):
        # report what is known instead of pretending the day has no digest.
        return {
            "id": None,
            "revision": None,
            "day_boundary": None,
            "revisions_available": [],
            "rel_path": rel_path_of(path),
            "file_sha256": None,
            "written_at": None,
            "written_by": None,
            "related_entries": [],
            "descriptive": {},
            "body": "",
            "problems": conflict_items,
        }
    try:
        existing = read_digest_file(path)
    except DigestFileReadError as exc:
        return {
            "id": None,
            "revision": None,
            "day_boundary": None,
            "revisions_available": digest_revisions_available(
                None,
                [revision for revision, _revision_path in list_digest_revisions(path)],
            ),
            "rel_path": rel_path_of(path),
            "file_sha256": None,
            "written_at": None,
            "written_by": None,
            "related_entries": [],
            "descriptive": {},
            "body": "",
            "problems": [
                {"kind": "unreadable_file", "detail": str(exc)},
                *conflict_items,
            ],
        }
    existing_problems: list[dict[str, Any]] = [dict(problem) for problem in existing.problems]
    existing_problems.extend(conflict_items)
    return {
        "id": existing.id,
        "revision": existing.revision,
        "day_boundary": existing.day_boundary,
        "revisions_available": digest_revisions_available(
            existing.revision,
            [revision for revision, _revision_path in list_digest_revisions(path)],
        ),
        "rel_path": existing.rel_path,
        "file_sha256": existing.file_sha256,
        "written_at": existing.written_at,
        "written_by": existing.written_by,
        "related_entries": list(existing.related_entries),
        "descriptive": dict(existing.descriptive),
        "body": existing.body,
        "problems": existing_problems,
    }


def digest_revisions_available(current_revision: Any, stored_revisions: Sequence[int]) -> list[int]:
    """Every revision number stored for one digest, the current one included.

    The one implementation of the rule: ``prepare`` (from the stored revision
    files), ``show`` (from the report it already built) and the write path all
    call it, so a reader never lists a different set than another.
    """
    available = {int(revision) for revision in stored_revisions}
    if type(current_revision) is int and current_revision >= 1:
        available.add(current_revision)
    return sorted(available)


def write_snapshot_existing(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """The ``snapshot.existing`` precondition from the rich ``existing`` report.

    Only a fully readable day digest can be a rewrite precondition. A missing
    digest is ``None``; a digest the tool would refuse to rewrite has no usable
    ``{id, revision, file_sha256}``, so it is also ``None`` here — ``digest
    write`` reads the file itself and reports ``E0905`` with the file's
    problems rather than accepting a half-usable precondition.
    """
    if report is None or report["problems"]:
        return None
    return {
        "id": report["id"],
        "revision": report["revision"],
        "file_sha256": report["file_sha256"],
    }


# ---------------------------------------------------------------------------
# Command entry
# ---------------------------------------------------------------------------


def prepare_day(day_text: Any) -> dict[str, Any]:
    """``digest prepare``: the read-only snapshot of one day.

    ``snapshot`` is exactly the object a following ``digest write`` accepts
    (send it back unchanged); ``fragments`` is the reading material the body is
    written from. Nothing here is written or created.

    The day is scanned under the natural-day boundary ``00:00`` — unless the
    day already has a valid stored digest, in which case the snapshot is taken
    under **that digest's own stored** ``day_boundary``, so the echoed snapshot
    matches what a rewrite of that digest must precondition on.
    """
    try:
        day = parse_calendar_day(day_text)
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "pass --date as a calendar date in YYYY-MM-DD form",
        )

    # A misplaced or duplicated day digest — or a conflict scan that could
    # not list every digest directory — is a day problem in its own right:
    # the envelope names it (and `existing` carries it too), so the day is
    # never reported as cleanly writable while its digest files conflict or
    # the archive view is partial.
    conflict_scan = scan_day_digest_conflicts(day)
    conflict_items: list[dict[str, Any]] = list(conflict_scan.conflicts)
    if not conflict_scan.complete:
        conflict_items.append(
            {
                "kind": "conflict_scan_incomplete",
                "unreadable_paths": list(conflict_scan.unreadable_paths),
            }
        )
    existing = existing_digest_report(
        day,
        conflicts=conflict_scan.conflicts,
        conflict_unreadable=conflict_scan.unreadable_paths,
    )
    if existing is not None and not existing["problems"]:
        day_boundary = canonical_day_boundary(existing["day_boundary"])
    else:
        day_boundary = DEFAULT_DAY_BOUNDARY

    snapshot = scan_day(day, day_boundary)
    scan = snapshot.to_scan_dict()
    # The conflict walk sees the same archive; what it could not list is part
    # of what the scan could not see, so `scan.complete` is the AND of both
    # walks and `unreadable_paths` their union.
    scan["complete"] = scan["complete"] and conflict_scan.complete
    scan["unreadable_paths"] = sorted(
        set(scan["unreadable_paths"]) | set(conflict_scan.unreadable_paths)
    )
    return success_envelope(
        {
            "date": day,
            "day_boundary": day_boundary,
            "snapshot": snapshot.to_write_snapshot(write_snapshot_existing(existing)),
            "fragments": snapshot.to_fragments(),
            "problems": [*snapshot.to_problems(), *conflict_items],
            "inputs_total": len(snapshot.inputs),
            "existing": existing,
            "scan": scan,
        }
    )


__all__ = [
    "ArchiveScan",
    "DaySnapshot",
    "DigestConflictScan",
    "FragmentInput",
    "day_differences",
    "day_digest_placement_problems",
    "day_month_keys",
    "day_month_folders",
    "day_records_for_boundary",
    "existing_digest_report",
    "find_day_digest_conflicts",
    "fragment_problems",
    "prepare_day",
    "scan_archive",
    "scan_day",
    "scan_day_digest_conflicts",
    "snapshot_inputs_by_path",
    "write_snapshot_existing",
]
