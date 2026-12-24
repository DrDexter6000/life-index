"""Shared read-only ``related_entries`` relation-target audit.

One source-aware audit for every ``related_entries`` list stored in a live
journal-tree file — the user's fragments *and* the Host-Agent-authored day
digests — shared by ``verify`` and the maintenance
``check_orphan_related_entries`` check so the two can never disagree about
what a broken reference is.

A relation target names a canonical live file (``tools.lib.schema.validate_
canonical_relation_target`` is the one shape rule); this audit adds the
existence and containment facts the shape rule cannot know: does the target
exist, is it a regular file inside the user data directory, and is it not the
source linking to itself.

The audit is strictly read-only: it opens files for reading and never
creates, modifies, or deletes anything. It enumerates through the shared
``iter_journal_files_of_kind`` walker, so ``.revisions/`` and every other
dot-directory are never scanned, and it never consults ``entity_graph.yaml``
— ``related_entries`` carry journal/digest file paths, never entity names.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.lib.deleted_entries import is_deleted
from tools.lib.frontmatter import parse_frontmatter
from tools.lib.journal_files import (
    JournalFileKind,
    classify_entry_kind,
    classify_journal_path,
    iter_journal_files_of_kind,
)
from tools.lib.path_contract import safe_relative_path
from tools.lib.paths import get_user_data_dir
from tools.lib.schema import validate_canonical_relation_target

# Why one source's ``related_entries`` item fails the audit. Reported as the
# ``reason`` of a RelationAuditIssue; callers match on these exact strings.
#
# - ``invalid_target``: the target is not a canonical live path at all —
#   empty/non-string items, backslash separators, ``..`` segments, paths
#   outside ``Journals/``, ``.revisions/`` copies, derived-index names,
#   impossible dates, folder/filename mismatch — or a canonical string whose
#   resolution escapes the user data directory (a symlink out of the archive).
# - ``self_link``: the target equals the source's own canonical rel_path.
# - ``missing_target``: a canonical, contained path whose file does not exist
#   on disk (or is not a regular file). An entry removed with ``journal
#   delete`` is not missing: its links are kept and are no issue.
# - ``invalid_shape``: the whole ``related_entries`` value is not a list (a
#   malformed scalar), so its items cannot be audited individually.
REASON_INVALID_TARGET = "invalid_target"
REASON_SELF_LINK = "self_link"
REASON_MISSING_TARGET = "missing_target"
REASON_INVALID_SHAPE = "invalid_shape"


@dataclass(frozen=True, slots=True)
class RelationAuditIssue:
    """One broken or invalid ``related_entries`` reference, ready to report.

    ``source_path`` is the source file's user-data-relative POSIX path
    (``Journals/...``); ``source_kind`` is its entry identity (``fragment``,
    ``journal`` or ``digest``); ``target`` is the referenced path verbatim
    (the value's type name for a non-string item, e.g. ``int``); ``reason``
    is one of the module's ``REASON_*`` codes.
    """

    source_path: str
    source_kind: str
    target: str
    reason: str


@dataclass(frozen=True, slots=True)
class RelationAuditReport:
    """What one audit pass saw, and every problem it found.

    ``complete`` is ``False`` exactly when the scan could not see the whole
    archive (a directory that could not be listed, a file that could not be
    read): an incomplete report must never be reported as clean, because the
    unreadable files may carry unseen broken references.
    """

    files_scanned: int = 0
    journals_scanned: int = 0
    digests_scanned: int = 0
    unreadable_directories: tuple[str, ...] = ()
    unreadable_files: tuple[str, ...] = ()
    issues: tuple[RelationAuditIssue, ...] = ()

    @property
    def complete(self) -> bool:
        """Whether every live fragment and digest was opened and read."""
        return not self.unreadable_directories and not self.unreadable_files


def _display(path: Path, user_data_dir: Path) -> str:
    """User-data-relative POSIX display form (absolute only when outside)."""
    return safe_relative_path(path, user_data_dir)


def _target_label(item: Any) -> str:
    """The audit's deterministic label for one ``related_entries`` item."""
    return item if isinstance(item, str) else type(item).__name__


def _contained(candidate: Path, user_data_dir: Path) -> bool:
    """Whether ``candidate`` resolves inside ``user_data_dir`` (fail closed).

    The canonical shape rule already forbids ``..`` segments, so only a
    symbolic link can move the resolution outside the archive; a resolution
    that fails outright is treated as an escape for the same reason the rest
    of the package refuses links it cannot resolve.
    """
    try:
        resolved = candidate.resolve(strict=False)
        root = user_data_dir.resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    return resolved == root or root in resolved.parents


def _audit_target(
    item: Any,
    *,
    source_path: str,
    source_kind: str,
    user_data_dir: Path,
) -> RelationAuditIssue | None:
    """Audit one ``related_entries`` item; ``None`` when it is sound."""
    problem = validate_canonical_relation_target(item)
    if problem is not None:
        return RelationAuditIssue(
            source_path=source_path,
            source_kind=source_kind,
            target=_target_label(item),
            reason=REASON_INVALID_TARGET,
        )
    # Canonical targets are always non-empty path strings.
    target = str(item)
    if target == source_path:
        return RelationAuditIssue(
            source_path=source_path,
            source_kind=source_kind,
            target=target,
            reason=REASON_SELF_LINK,
        )
    candidate = user_data_dir / target
    if not _contained(candidate, user_data_dir):
        return RelationAuditIssue(
            source_path=source_path,
            source_kind=source_kind,
            target=target,
            reason=REASON_INVALID_TARGET,
        )
    if not candidate.is_file():
        if is_deleted(target, user_data_dir):
            # The user deleted that entry; the link is kept so that restoring
            # the entry restores the link.
            return None
        return RelationAuditIssue(
            source_path=source_path,
            source_kind=source_kind,
            target=target,
            reason=REASON_MISSING_TARGET,
        )
    return None


def _audit_file(
    path: Path,
    content: str,
    *,
    user_data_dir: Path,
) -> list[RelationAuditIssue]:
    """Audit one file's ``related_entries`` list; corrupt shapes never raise."""
    metadata, _body = parse_frontmatter(content)
    related = metadata.get("related_entries")
    if related is None:
        return []
    source_path = _display(path, user_data_dir)
    source_kind = classify_entry_kind(path, metadata)
    if not isinstance(related, list):
        return [
            RelationAuditIssue(
                source_path=source_path,
                source_kind=source_kind,
                target=type(related).__name__,
                reason=REASON_INVALID_SHAPE,
            )
        ]
    issues: list[RelationAuditIssue] = []
    for item in related:
        issue = _audit_target(
            item,
            source_path=source_path,
            source_kind=source_kind,
            user_data_dir=user_data_dir,
        )
        if issue is not None:
            issues.append(issue)
    return issues


def audit_related_entries(
    user_data_dir: Path | None = None,
    journals_dir: Path | None = None,
) -> RelationAuditReport:
    """Audit every live fragment and digest ``related_entries`` list.

    Read-only: the walk opens nothing, each file is opened once for reading,
    and no directory or database is ever created. ``user_data_dir`` defaults
    to the resolved user data directory and ``journals_dir`` to its
    ``Journals/`` subdirectory; both parameters exist so callers with their
    own sandbox can pass them explicitly.

    Fragment files and day digests are enumerated together through the shared
    walker (which skips ``.revisions/`` and every other dot-directory) and
    counted separately in ``journals_scanned`` / ``digests_scanned``. Every
    issue carries its source file and entry kind, so a digest's broken link
    and a fragment's broken link are distinguishable in one report. Issues
    are deduplicated and sorted by ``(source_path, target, reason)``; files
    whose bytes cannot be read (OS or UTF-8 errors) and files a corrupt
    frontmatter crashes on are recorded in ``unreadable_files`` instead of
    crashing the audit, and an unlistable directory in
    ``unreadable_directories`` — either one makes ``complete`` ``False``.
    """
    data_dir = user_data_dir if user_data_dir is not None else get_user_data_dir()
    root = journals_dir if journals_dir is not None else data_dir / "Journals"

    walk_unreadable: list[Path] = []
    unreadable_files: list[str] = []
    issues: list[RelationAuditIssue] = []
    files_scanned = 0
    journals_scanned = 0
    digests_scanned = 0

    for path in iter_journal_files_of_kind(
        root,
        (JournalFileKind.FRAGMENT, JournalFileKind.DIGEST),
        walk_unreadable,
    ):
        files_scanned += 1
        if classify_journal_path(path) is JournalFileKind.DIGEST:
            digests_scanned += 1
        else:
            journals_scanned += 1
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable_files.append(_display(path, data_dir))
            continue
        try:
            issues.extend(_audit_file(path, content, user_data_dir=data_dir))
        except Exception:  # noqa: BLE001 - a corrupt file is a fact, never a crash
            unreadable_files.append(_display(path, data_dir))

    unreadable_directories: list[str] = []
    for raw in walk_unreadable:
        try:
            is_directory = raw.is_dir()
        except OSError:
            is_directory = False
        if is_directory:
            unreadable_directories.append(_display(raw, data_dir))
        else:
            # The walk could not even inspect this entry; record it as an
            # unreadable file so an incomplete scan is never reported clean.
            unreadable_files.append(_display(raw, data_dir))

    return RelationAuditReport(
        files_scanned=files_scanned,
        journals_scanned=journals_scanned,
        digests_scanned=digests_scanned,
        unreadable_directories=tuple(sorted(set(unreadable_directories))),
        unreadable_files=tuple(sorted(set(unreadable_files))),
        issues=tuple(
            sorted(set(issues), key=lambda item: (item.source_path, item.target, item.reason))
        ),
    )


__all__ = [
    "RelationAuditIssue",
    "RelationAuditReport",
    "REASON_INVALID_SHAPE",
    "REASON_INVALID_TARGET",
    "REASON_MISSING_TARGET",
    "REASON_SELF_LINK",
    "audit_related_entries",
]
