"""Canonical Life Index journal file enumeration and kind classification."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any

JOURNAL_FILENAME_RE = re.compile(r"^life-index_(\d{4}-\d{2}-\d{2})_\d+\.md$")

# The one canonical day-digest filename rule (``docs/ARCHITECTURE.md`` §4.2).
# Other ``digest_*`` names still classify as a digest kind, but only a file
# matching this rule is a day digest the digest commands read or write.
DIGEST_FILENAME_RE = re.compile(r"^digest_(\d{4}-\d{2}-\d{2})\.md$")

DIGEST_FILENAME_PREFIX = "digest_"
DERIVED_INDEX_FILENAME_PREFIXES = ("index_", "monthly_", "yearly_")


class JournalFileKind(StrEnum):
    """Closed kind enumeration for files under a Journals directory."""

    FRAGMENT = "fragment"
    DIGEST = "digest"
    DERIVED_INDEX = "derived_index"
    UNKNOWN = "unknown"


def classify_journal_path(path: Path) -> JournalFileKind:
    """Classify a path under Journals/ from the filename alone.

    Pure path classification: never opens the file and never touches the
    filesystem. Rules, in order:

    - ``life-index_YYYY-MM-DD_<digits>.md`` → fragment (the user's own words)
    - ``digest_*.md`` → digest (Host-Agent-authored narrative; not implemented yet)
    - ``index_`` / ``monthly_`` / ``yearly_`` prefixes → derived index
      (same rule backup uses for rebuildable journal artifacts)
    - anything else → unknown
    """
    name = Path(path).name
    if JOURNAL_FILENAME_RE.match(name):
        return JournalFileKind.FRAGMENT
    if name.startswith(DIGEST_FILENAME_PREFIX) and name.endswith(".md"):
        return JournalFileKind.DIGEST
    if name.startswith(DERIVED_INDEX_FILENAME_PREFIXES):
        return JournalFileKind.DERIVED_INDEX
    return JournalFileKind.UNKNOWN


def is_journal_file(path: Path) -> bool:
    """Return whether path name matches the canonical journal filename contract."""
    return path.is_file() and JOURNAL_FILENAME_RE.match(path.name) is not None


def is_new_form_fragment(path: Path, frontmatter: Mapping[str, Any]) -> bool:
    """New-form raw fragment: the filename kind rule AND the frontmatter agree.

    ``True`` exactly when the path classifies as a fragment (the rule above),
    the parsed frontmatter carries ``kind: fragment``, and ``id`` is a
    non-empty trimmed string. The one shared discriminator for the new-form
    fragment identity: ``edit`` reads it from the frontmatter snapshot taken
    inside the lock, ``digest pending`` uses it to separate raw fragments from
    structured ``write`` journals on the same day.
    """
    if classify_journal_path(path) is not JournalFileKind.FRAGMENT:
        return False
    if frontmatter.get("kind") != "fragment":
        return False
    fragment_id = frontmatter.get("id")
    return isinstance(fragment_id, str) and bool(fragment_id.strip())


def classify_entry_kind(path: Path, frontmatter: Mapping[str, Any] | None) -> str:
    """Content-aware entry identity: 'fragment' | 'journal' | 'digest' | 'derived_index' | 'unknown'.

    The additive read-side projection on top of the untouched file-name kind
    rule (:func:`classify_journal_path`): a fragment-named file whose
    frontmatter passes :func:`is_new_form_fragment` is a raw ``fragment``
    (the user's own words through ``fragment add``); any other fragment-named
    file is a structured ``journal``. Every other kind is the file kind.
    ``frontmatter`` is the already-parsed frontmatter mapping, or ``None``
    when the caller has none — a ``None`` frontmatter can never prove the
    new-form identity, so the entry reads as a ``journal``. The existing
    ``kind`` field stays the pure file-name classification; this value never
    replaces it.
    """
    file_kind = classify_journal_path(path)
    if file_kind is JournalFileKind.FRAGMENT:
        if frontmatter is not None and is_new_form_fragment(path, frontmatter):
            return "fragment"
        return "journal"
    return file_kind.value


def fragment_date_from_filename(path: Path) -> str | None:
    """Return the ``YYYY-MM-DD`` date carried by a fragment filename, else None.

    Uses the one canonical filename rule (``JOURNAL_FILENAME_RE``) so callers
    that need a fallback date for an unparsable fragment never add a second
    filename regex.
    """
    match = JOURNAL_FILENAME_RE.match(Path(path).name)
    return match.group(1) if match else None


def digest_date_from_filename(path: Path) -> str | None:
    """Return the ``YYYY-MM-DD`` day a day-digest filename carries, else None.

    Uses the one canonical day-digest filename rule (``DIGEST_FILENAME_RE``),
    the way ``fragment_date_from_filename`` uses ``JOURNAL_FILENAME_RE``.
    """
    match = DIGEST_FILENAME_RE.match(Path(path).name)
    return match.group(1) if match else None


def canonical_journal_date_from_filename(path: Path) -> date | None:
    """Return the calendar-validated date a fragment filename carries, else None.

    The one canonical calendar-date freshness rule: the filename must match
    ``JOURNAL_FILENAME_RE`` *and* its ``YYYY-MM-DD`` must be a real calendar
    date (``date.fromisoformat``), so ``life-index_2026-02-30_001.md`` is not
    a fresh journal. Freshness consumers (``health``'s
    ``days_since_last_journal``, ``no_journal_streak``) share this rule so a
    filename that spells a non-existent day can never count as the newest
    journal.
    """
    date_text = fragment_date_from_filename(path)
    if date_text is None:
        return None
    try:
        return date.fromisoformat(date_text)
    except ValueError:
        return None


def latest_journal_date(paths: Iterable[Path]) -> str | None:
    """Return the newest canonical calendar-date fragment filename, else None.

    ``paths`` are candidate fragment paths (typically from one
    ``scan_journal_files`` pass). Only calendar-valid canonical filenames
    count (see :func:`canonical_journal_date_from_filename`); the result is
    the maximum ``YYYY-MM-DD`` string, or ``None`` when there is none.
    """
    latest: date | None = None
    for path in paths:
        journal_date = canonical_journal_date_from_filename(path)
        if journal_date is not None and (latest is None or journal_date > latest):
            latest = journal_date
    return latest.isoformat() if latest is not None else None


def days_since_journal_date(latest_date: str | None, *, as_of: date | None = None) -> int | None:
    """Full days between ``latest_date`` and the local today (or ``as_of``).

    ``None`` in, ``None`` out: an empty or digest-only archive has no
    measurable staleness. A future journal date (clock skew, deliberate
    backdating) clamps to ``0`` so it never reads as negative staleness.
    """
    if latest_date is None:
        return None
    reference = as_of if as_of is not None else date.today()
    return max((reference - date.fromisoformat(latest_date)).days, 0)


def _link_target_kind(path: Path) -> tuple[bool, JournalFileKind | None]:
    """Return ``(is_link, resolved_kind)`` when ``path`` is a symbolic link.

    ``(False, None)`` for non-links; ``(True, None)`` when link resolution fails
    (fail closed).
    """
    try:
        if not os.path.islink(path):
            return False, None
    except OSError:
        return True, None
    try:
        resolved = Path(path).resolve(strict=False)
    except (OSError, RuntimeError):
        return True, None
    return True, classify_journal_path(resolved)


def is_live_fragment_target(path: Path) -> bool:
    """Whether a fragment-named path avoids resolving to a digest or derived index.

    The zero-leakage guard every fragment consumer shares: a symbolic link named
    ``life-index_YYYY-MM-DD_NNN.md`` whose target classifies as a digest or a
    derived index (``digest_*.md`` / ``index_*`` / ``monthly_*`` / ``yearly_*``)
    is **not** a live fragment, so neither a derived store (FTS, metadata cache)
    nor a direct read (``journal get``, steward citation resolution, Index B)
    may ever serve digest text as the user's own words.

    A real file is never resolved; only a symbolic link is. A link that cannot
    be resolved is refused (fail closed). Symlinks pointing to non-digest
    outside files are left to each command's own symlink/containment refusal
    (e.g. ``edit_journal`` returns ``E0200``).
    """
    is_link, kind = _link_target_kind(path)
    if not is_link:
        return True
    if kind is None:
        return False
    return kind not in (JournalFileKind.DIGEST, JournalFileKind.DERIVED_INDEX)


def is_live_fragment_path(path: Path, journals_dir: Path) -> bool:
    """Return whether one path is a live fragment of this journals tree.

    The single admission rule for a derived store that keeps per-fragment
    rows (FTS index, metadata cache): the path must live under ``journals_dir``,
    no component of its relative path may be a dot-directory (for example
    ``.revisions/``), the filename must classify as a fragment, and — when the
    path is a symbolic link — its resolved target must still be a fragment (see
    :func:`is_live_fragment_target`).

    A real file is never opened or read, so callers can use it before writing to
    a derived store without touching the journals tree.
    """
    try:
        relative = Path(path).relative_to(Path(journals_dir))
    except ValueError:
        return False
    if not relative.parts:
        return False
    if any(part.startswith(".") for part in relative.parts[:-1]):
        return False
    if classify_journal_path(path) is not JournalFileKind.FRAGMENT:
        return False
    return is_live_fragment_target(path)


def month_source_signature(
    month_dir: Path,
    digest_files: Iterable[tuple[str, bytes]] = (),
) -> str:
    """Deterministic signature over one month's live files and admitted digests.

    Covers file name + full bytes for every live ``life-index_*.md`` file of the
    month and, in stable name order, each admitted digest the caller passes as
    ``(file name, bytes)``. A same-count rewrite or edit (a digest metadata-only
    rewrite included) therefore changes the signature, so a stored month
    summary derived from it can never serve stale aggregate values.

    The signature is a rebuildable derived-index freshness fact; it is not
    user data and is stored only in the generated month index frontmatter.
    """
    signature = hashlib.sha256()
    for path in sorted(iter_journal_files(month_dir)):
        signature.update(path.name.encode("utf-8"))
        signature.update(b"\0")
        try:
            signature.update(path.read_bytes())
        except OSError:
            signature.update(b"\0unreadable\0")
        signature.update(b"\0")
    for name, raw in sorted(digest_files, key=lambda item: item[0]):
        signature.update(name.encode("utf-8"))
        signature.update(b"\0")
        signature.update(raw)
        signature.update(b"\0")
    return f"v2:{signature.hexdigest()}"


@dataclass(frozen=True, slots=True)
class JournalFileStat:
    """Path plus the stat facts the metadata cache stores and compares.

    ``mtime`` is the same float ``Path.stat().st_mtime`` returns for the file
    (both come from ``os.stat_result.st_mtime``), so cache signatures stay
    exactly comparable with rows written by ``get_file_signature``.
    """

    path: Path
    mtime: float
    size: int


def _iter_live_markdown_entries(
    root: Path, unreadable: list[Path] | None = None
) -> Iterator[os.DirEntry[str]]:
    """Yield live ``.md`` directory entries under root (dot-directories skipped).

    Entries are yielded while their directory handle is still open, so callers
    can take ``entry.stat()`` from the same walk without re-opening the file.
    ``unreadable`` (when supplied) collects every path the walk could not list
    (a directory) or inspect (an entry): the caller must not treat those paths
    as gone.
    """
    root = Path(root)
    if not root.is_dir():
        return
    pending = [str(root)]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                found: list[os.DirEntry[str]] = []
                for entry in entries:
                    try:
                        if entry.is_dir():
                            if not entry.name.startswith("."):
                                pending.append(entry.path)
                        elif entry.name.endswith(".md") and entry.is_file():
                            found.append(entry)
                    except OSError:
                        if unreadable is not None:
                            unreadable.append(Path(entry.path))
                yield from found
        except OSError:
            if unreadable is not None:
                unreadable.append(Path(current))
            continue


def _iter_live_markdown(root: Path, unreadable: list[Path] | None = None) -> Iterator[Path]:
    """Yield .md files under root without descending into dot-directories.

    Files inside a directory whose name starts with a dot (for example
    ``.revisions/``) are never live journal-tree files of any kind.
    ``unreadable`` is handed to the shared walk (see
    :func:`_iter_live_markdown_entries`).
    """
    for entry in _iter_live_markdown_entries(root, unreadable):
        yield Path(entry.path)


@dataclass(frozen=True, slots=True)
class JournalFileScan:
    """One journals-tree scan: fragment stat facts plus what it could not read.

    ``unreadable_paths`` names every path the walk could not stat (a file) or
    list (a directory). A derived store must keep what it already has for those
    paths instead of treating them as deleted, and a freshness check must not
    call the index current while such paths exist.
    """

    stats: tuple[JournalFileStat, ...] = ()
    unreadable_paths: tuple[Path, ...] = ()

    def is_unreadable(self, path: Path | str) -> bool:
        """Whether this scan could not read ``path`` or a directory above it."""
        target = os.path.normcase(os.path.abspath(str(path)))
        for blocked in self.unreadable_paths:
            key = os.path.normcase(os.path.abspath(str(blocked)))
            if target == key or target.startswith(key + os.sep):
                return True
        return False


def scan_journal_files(journals_dir: Path) -> JournalFileScan:
    """Walk the Journals tree once and return stat facts for live fragments.

    Uses the same kind rule and dot-directory rule as ``iter_journal_files``
    (fragments only), in the same stable path order. The stat facts come from
    ``DirEntry.stat()``: on Windows that costs no extra system call per file;
    elsewhere it is one ``stat``. ``mtime`` compares equal to
    ``Path.stat().st_mtime`` for the same file on the same platform.

    A file whose ``stat`` fails, or a directory that cannot be listed, is not
    reported as deleted: its path is returned in ``unreadable_paths`` instead.
    """
    stats: list[JournalFileStat] = []
    unreadable: list[Path] = []
    for entry in _iter_live_markdown_entries(journals_dir, unreadable):
        path = Path(entry.path)
        if classify_journal_path(path) is not JournalFileKind.FRAGMENT:
            continue
        if not is_live_fragment_target(path):
            # A fragment-named link to a digest (or derived index) is never a
            # live fragment: it must not enter any per-fragment derived store.
            continue
        try:
            info = entry.stat()
        except OSError:
            unreadable.append(path)
            continue
        stats.append(JournalFileStat(path=path, mtime=info.st_mtime, size=info.st_size))
    stats.sort(key=lambda item: item.path)
    return JournalFileScan(
        stats=tuple(stats),
        unreadable_paths=tuple(sorted(unreadable)),
    )


def _normalize_kinds(kinds: Iterable[JournalFileKind]) -> frozenset[JournalFileKind]:
    return frozenset(JournalFileKind(kind) for kind in kinds)


def iter_journal_files_of_kind(
    journals_dir: Path,
    kinds: Iterable[JournalFileKind] = (JournalFileKind.FRAGMENT,),
    unreadable: list[Path] | None = None,
) -> Iterator[Path]:
    """Yield live files of the given kinds under a Journals directory.

    Default is fragments only; callers wanting another kind must ask for it
    by name. Order is stable (sorted by path).

    ``unreadable`` (when supplied) collects every path the underlying walk
    could not list (a directory) or inspect (an entry). It is filled before
    the first path is yielded, and a caller must never treat a collected path
    as gone: a day whose folder could not be listed is unknown, not empty.
    """
    wanted = _normalize_kinds(kinds)
    for path in sorted(_iter_live_markdown(journals_dir, unreadable)):
        kind = classify_journal_path(path)
        if kind not in wanted:
            continue
        if kind is JournalFileKind.FRAGMENT and not is_live_fragment_target(path):
            # Zero leakage: a fragment-named symbolic link whose target is a
            # digest or a derived index is not a live fragment.
            continue
        yield path


def iter_journal_files(journals_dir: Path) -> Iterator[Path]:
    """Yield canonical journal (fragment) files under a Journals directory in stable order."""
    yield from iter_journal_files_of_kind(journals_dir)


def iter_year_journal_files(
    year_dir: Path,
    kinds: Iterable[JournalFileKind] = (JournalFileKind.FRAGMENT,),
    unreadable: list[Path] | None = None,
) -> Iterator[Path]:
    """Yield live files of the given kinds under one year directory, sorted."""
    yield from iter_journal_files_of_kind(year_dir, kinds, unreadable)


def iter_month_journal_files(
    month_dir: Path,
    kinds: Iterable[JournalFileKind] = (JournalFileKind.FRAGMENT,),
    unreadable: list[Path] | None = None,
) -> Iterator[Path]:
    """Yield live files of the given kinds under one month directory, sorted."""
    yield from iter_journal_files_of_kind(month_dir, kinds, unreadable)


def has_journal_files(
    directory: Path,
    kinds: Iterable[JournalFileKind] = (JournalFileKind.FRAGMENT,),
) -> bool:
    """Return whether the directory tree holds at least one file of the given kinds."""
    for _path in iter_journal_files_of_kind(directory, kinds):
        return True
    return False


def count_journal_files(journals_dir: Path) -> int:
    """Count canonical journal files under a Journals directory."""
    return sum(1 for _path in iter_journal_files(journals_dir))


# The one display-label rule (docs/ARCHITECTURE.md, *Entry display label*).
_LABEL_TERMINATORS = "。！？!?"
_LABEL_MAX_CHARS = 30
_LABEL_STRUCTURE_ONLY = "#-=*_>`~ \t"


def display_label(title: str, body: str, path: Path) -> str:
    """Return the one display label for a journal entry.

    Deterministic and pure (no I/O). The rule, in order:

    1. ``title`` stripped, when non-empty: that text, unchanged.
    2. Otherwise the first line of ``body`` that carries text (a blank line,
       and a line made only of Markdown structure such as ``---``, ``***`` or
       ``##``, do not), with leading ``#`` characters and surrounding
       whitespace removed, cut at the first of ``。！？!?`` that follows some
       text (the terminator is kept) or at 30 characters, whichever comes
       first; when the cut was made by the length limit and text remains on
       that line, ``…`` is appended.
    3. Otherwise the file name without its extension. This is also the label
       when the first non-blank line of ``body`` is a ``---`` fence: that body
       is a frontmatter block that could not be read, kept as raw text, and
       its first lines are YAML, not what the user said.

    The label is a presentation aid only: it never replaces ``title``, which
    stays exactly what the file says (empty when there is none).
    """
    title_text = title.strip()
    if title_text:
        return title_text

    opening = True
    for line in body.splitlines():
        stripped = line.strip().lstrip("﻿")
        if not stripped:
            continue
        if opening and stripped == "---":
            break
        opening = False
        text = stripped.lstrip("#").strip()
        if not text.strip(_LABEL_STRUCTURE_ONLY):
            continue
        cut = None
        has_text = False
        for index, char in enumerate(text):
            if char not in _LABEL_TERMINATORS:
                has_text = True
            elif has_text:
                # A terminator ends the label only after some text: a line
                # that opens with one (``![image](a.jpg)``) is not cut there.
                cut = index + 1
                break
        if cut is not None and cut <= _LABEL_MAX_CHARS:
            return text[:cut]
        if len(text) > _LABEL_MAX_CHARS:
            return text[:_LABEL_MAX_CHARS] + "…"
        return text

    return Path(path).stem
