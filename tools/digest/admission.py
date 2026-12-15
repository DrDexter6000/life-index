"""Current valid day-digest admission: the one enumeration every projection shares.

CHARTER v1.19.0 (Revision 19, §1.10 C3) lets Core deterministically project the
stored descriptive fields of a **current, structurally valid** day digest into
rebuildable navigation and generated time indexes (Index B and the
monthly/yearly indexes). Everything that projects a digest reads it through
:func:`scan_digest_admission` so the two consumers can never disagree about
which digest files are "current valid day digests":

- the filename must match ``DIGEST_FILENAME_RE`` and carry a real calendar day;
- the file must live exactly at its canonical ``Journals/<YYYY>/<MM>/`` place;
- no second ``digest_<day>.md`` may claim the same day anywhere in the archive;
- :func:`tools.digest.files.read_digest_file` must read it with no problems
  (this admits both the legacy 10-field digests and the new metadata-bearing
  ones, and excludes unreadable or malformed files).

Anything else a digest-kind walk sees (misplaced, duplicate, invalid filename
date, unreadable, or problem-bearing) is excluded from projection and reported
once in ``skipped`` — never silently dropped, and never mixed into the
fragment-scan ``exhaustive_reasons`` of the consumers.

The staleness rule of ``docs/ARCHITECTURE.md`` §4.12 lives above this module: a
digest whose day has drifted stays admitted until it is rewritten — admission
never computes or materializes a ``stale`` flag.

Dependency direction: ``tools.lib`` never imports this module; the consumers
(``tools.index_tree`` and ``tools.generate_index``) import it by name.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from ..lib.journal_files import (
    JournalFileKind,
    digest_date_from_filename,
    iter_journal_files_of_kind,
)
from ..lib.journal_files import display_label
from ..lib.paths import get_journals_dir
from .files import DigestFile, DigestFileReadError, digest_path, read_digest_file, rel_path_of

# The closed set of ``skipped`` reasons. A skip record is
# ``{"path": <data-relative path>, "reason": <one of these>}``.
REASON_INVALID_FILENAME_DATE = "invalid_filename_date"
REASON_MISPLACED_DIGEST = "misplaced_digest"
REASON_DUPLICATE_DAY_DIGEST = "duplicate_day_digest"
REASON_UNREADABLE_DIGEST = "unreadable_digest"
REASON_INVALID_DIGEST = "invalid_digest"
REASON_UNREADABLE_DIRECTORY = "unreadable_directory"


@dataclass(frozen=True)
class AdmittedDigest:
    """One admitted current day digest, read once.

    ``date`` is the calendar-validated day the filename (and, by the problems
    check, the stored ``date`` field) carries. ``display_label`` is the one
    shared label rule: the stored ``title`` when present, otherwise the label
    derived from the digest body (a legacy digest therefore still shows a
    label read from its own text).
    """

    path: Path
    rel_path: str
    date: str
    year: str
    month: str
    file: DigestFile

    @property
    def metadata(self) -> dict[str, Any]:
        """The digest's front-matter mapping, exactly as stored."""
        return self.file.metadata

    @property
    def inputs(self) -> tuple[dict[str, Any], ...]:
        """The stored ``inputs`` triples of the current revision."""
        return self.file.inputs

    @property
    def id(self) -> Any:
        """The digest's stored ``id`` (32 lowercase hex on a valid digest)."""
        return self.file.id

    @property
    def revision(self) -> Any:
        """The digest's stored ``revision`` (integer ≥ 1 on a valid digest)."""
        return self.file.revision

    @property
    def written_by(self) -> Any:
        """The digest's stored ``written_by`` attribution, exactly as stored."""
        return self.file.written_by

    @property
    def title(self) -> str:
        """The stored ``title`` field, or ``""`` when absent."""
        value = self.file.metadata.get("title")
        return str(value).strip() if value is not None else ""

    @property
    def display_label(self) -> str:
        """Display label preferring ``title``, else the body-derived label."""
        return display_label(self.title, self.file.body, self.path)

    @property
    def descriptive(self) -> dict[str, Any]:
        """The present optional descriptive fields, exactly as stored."""
        return self.file.descriptive


@dataclass(frozen=True)
class DigestAdmissionScan:
    """One archive walk's admission verdict for every digest-kind file.

    ``admitted`` is sorted by rel_path; ``skipped`` is sorted by (path,
    reason). ``unreadable_paths`` names every directory the walk could not
    list — a caller must treat the digest state behind them as unknown, which
    is why they are also reported as ``unreadable_directory`` skip records.
    """

    admitted: tuple[AdmittedDigest, ...]
    skipped: tuple[dict[str, str], ...]
    unreadable_paths: tuple[str, ...]

    @property
    def complete(self) -> bool:
        """Whether the walk listed the whole archive."""
        return not self.unreadable_paths

    def for_month_dir(self, month_dir: Path) -> list[AdmittedDigest]:
        """The admitted digests that live directly in one month folder."""
        return [item for item in self.admitted if item.path.parent == month_dir]


def scan_digest_admission(journals_dir: Path | None = None) -> DigestAdmissionScan:
    """Walk the archive once and admit every current valid day digest.

    One pass, stable order: every live digest-kind file under ``Journals/``
    (dot-directories such as ``.revisions/`` are never seen) is classified by
    the four admission rules, and each file ends up either in ``admitted`` or
    exactly once in ``skipped``. Placement and duplicates are reported, never
    resolved — the same policy ``digest prepare`` / ``digest write`` apply.
    """
    root = get_journals_dir() if journals_dir is None else journals_dir
    walk_unreadable: list[Path] = []
    candidates = list(iter_journal_files_of_kind(root, (JournalFileKind.DIGEST,), walk_unreadable))

    skipped: list[dict[str, str]] = []
    unreadable_paths = sorted({rel_path_of(path) for path in walk_unreadable})
    for path in walk_unreadable:
        skipped.append({"path": rel_path_of(path), "reason": REASON_UNREADABLE_DIRECTORY})

    # Group every valid-day digest file by its day first — including misplaced
    # ones. The placement/duplicate policy is the same one `digest prepare`
    # applies: a day with more than one digest file has an undecidable digest
    # state, so none of its files is admitted, and each file is named with the
    # reason that fits it (misplaced files keep `misplaced_digest`; a
    # conflicted day's canonical file is reported as `duplicate_day_digest`).
    by_day: dict[str, list[Path]] = {}
    for path in candidates:
        rel = rel_path_of(path)
        filename_day = _calendar_day_from_filename(path)
        if filename_day is None:
            skipped.append({"path": rel, "reason": REASON_INVALID_FILENAME_DATE})
            continue
        by_day.setdefault(filename_day, []).append(path)

    admitted: list[AdmittedDigest] = []
    for day in sorted(by_day):
        paths = sorted(by_day[day])
        canonical = digest_path(day, journals_dir=root)
        conflicted = len(paths) > 1
        for path in paths:
            rel = rel_path_of(path)
            if path != canonical:
                skipped.append({"path": rel, "reason": REASON_MISPLACED_DIGEST})
                continue
            if conflicted:
                skipped.append({"path": rel, "reason": REASON_DUPLICATE_DAY_DIGEST})
                continue
            try:
                file = read_digest_file(path)
            except DigestFileReadError:
                skipped.append({"path": rel, "reason": REASON_UNREADABLE_DIGEST})
                continue
            if file.problems:
                skipped.append({"path": rel, "reason": REASON_INVALID_DIGEST})
                continue
            year, month = day[:4], day[5:7]
            admitted.append(
                AdmittedDigest(
                    path=path,
                    rel_path=rel,
                    date=day,
                    year=year,
                    month=month,
                    file=file,
                )
            )

    skipped.sort(key=lambda record: (record["path"], record["reason"]))
    return DigestAdmissionScan(
        admitted=tuple(admitted),
        skipped=tuple(skipped),
        unreadable_paths=tuple(unreadable_paths),
    )


def _calendar_day_from_filename(path: Path) -> str | None:
    """The calendar-valid ``YYYY-MM-DD`` day a digest filename carries, else ``None``."""
    filename_day = digest_date_from_filename(path)
    if filename_day is None:
        return None
    try:
        date.fromisoformat(filename_day)
    except ValueError:
        return None
    return filename_day


__all__ = [
    "AdmittedDigest",
    "DigestAdmissionScan",
    "REASON_DUPLICATE_DAY_DIGEST",
    "REASON_INVALID_DIGEST",
    "REASON_INVALID_FILENAME_DATE",
    "REASON_MISPLACED_DIGEST",
    "REASON_UNREADABLE_DIGEST",
    "REASON_UNREADABLE_DIRECTORY",
    "scan_digest_admission",
]
