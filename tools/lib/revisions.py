#!/usr/bin/env python3
"""Journal revision copies.

Two families live here and never mix:

- the ``edit`` family (``save_revision_bytes`` / ``list_revisions``): a
  timestamp-named copy of the file an edit replaced;
- the digest family (:func:`digest_revision_path`,
  :func:`publish_digest_revision`, :func:`list_digest_revisions`): one stored
  copy per digest revision, named by that revision, published create-only and
  discovered by the ``revision`` its own frontmatter carries.

The digest family exists because "the previous revision is first written out
completely before the current file is replaced" cannot be met by a possibly
truncated write under the final name. ``save_revision_bytes`` is left exactly
as it is for ``edit``; switching ``edit`` to the atomic publisher is a separate
change with its own tests.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .frontmatter import parse_frontmatter
from .journal_files import digest_date_from_filename
from .staging import fsync_directory, stage_bytes, unlink_quietly


def _revision_dir_for(journal_path: Path) -> Path:
    return journal_path.parent / ".revisions"


def save_revision_bytes(original_path: Path, content: bytes) -> Path:
    """Store the original file's exact bytes as a revision copy.

    The revision is byte-identical to the file it preserves: mixed line
    endings and any other byte-level detail survive. A rewriter calls this
    with the bytes it read inside the journals lock, before replacing the
    journal; if this raises, the journal is not replaced.
    """
    revision_dir = _revision_dir_for(original_path)
    revision_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    revision_path = revision_dir / f"{original_path.stem}_{timestamp}.md"
    collision_index = 1
    while revision_path.exists():
        revision_path = revision_dir / f"{original_path.stem}_{timestamp}_{collision_index}.md"
        collision_index += 1
    revision_path.write_bytes(content)
    return revision_path


def list_revisions(journal_path: Path) -> list[Path]:
    revision_dir = _revision_dir_for(journal_path)
    if not revision_dir.exists():
        return []
    return sorted(revision_dir.glob(f"{journal_path.stem}_*.md"))


# ---------------------------------------------------------------------------
# Digest revisions
# ---------------------------------------------------------------------------


class DigestRevisionConflict(RuntimeError):
    """A stored digest revision already exists with different bytes.

    Nothing is overwritten: the caller reports the conflict and leaves both
    the digest file and the stored revision untouched.
    """

    def __init__(self, revision_path: Path, revision: int):
        super().__init__(
            f"stored digest revision {revision} already exists with different bytes:"
            f" {revision_path}"
        )
        self.revision_path = revision_path
        self.revision = revision


def digest_revision_path(digest_path: Path, revision: int) -> Path:
    """The path holding digest revision ``revision`` of ``digest_path``.

    ``Journals/YYYY/MM/.revisions/<stem>.rev<N>.md``. The name exists only to
    give create-only publication a target; discovery is by the ``revision``
    the file's own frontmatter carries (:func:`list_digest_revisions`). A
    ``.rev<N>.md`` stem can never be mistaken for an ``edit`` timestamp copy
    (``<stem>_*.md``) and every shared journals enumerator skips the
    ``.revisions/`` dot-directory.
    """
    return _revision_dir_for(Path(digest_path)) / f"{Path(digest_path).stem}.rev{revision}.md"


def publish_digest_revision(digest_path: Path, revision: int, previous_bytes: bytes) -> Path:
    """Publish ``previous_bytes`` as revision ``revision``, create-only.

    The bytes go to an exclusive temp in the revision directory, are flushed
    and fsynced, then published with ``os.link`` so nothing can overwrite an
    already stored revision. A byte-identical existing target (a crash after
    the publish but before the digest replace) is reused, which makes the
    retry idempotent; a target with any other bytes raises
    :class:`DigestRevisionConflict`.

    The digest file itself is never touched here, so a failure leaves it
    exactly as it was.
    """
    revision_path = digest_revision_path(digest_path, revision)
    if revision_path.exists():
        if revision_path.read_bytes() == previous_bytes:
            return revision_path
        raise DigestRevisionConflict(revision_path, revision)

    revision_dir = revision_path.parent
    temp_path = stage_bytes(revision_dir, previous_bytes, prefix=".digest-revision-")
    try:
        try:
            os.link(temp_path, revision_path)
        except FileExistsError:
            # Another writer won the create-only race between our existence
            # check and the link; accept it only when it stored the same bytes.
            if revision_path.read_bytes() != previous_bytes:
                raise DigestRevisionConflict(revision_path, revision) from None
    finally:
        unlink_quietly(temp_path)
    fsync_directory(revision_dir)
    return revision_path


@dataclass(frozen=True)
class StoredDigestRevision:
    """One stored digest revision file, read once.

    ``raw`` is exactly the file's bytes, so a caller that must serve the
    revision never opens the file a second time.
    """

    revision: int
    path: Path
    raw: bytes


def read_digest_revisions(digest_path: Path) -> list[StoredDigestRevision]:
    """Every stored digest revision of ``digest_path``, each file read once.

    Only ``<stem>.rev*.md`` files whose own frontmatter reads as a day digest
    for this day with an integer ``revision >= 1`` are returned; the name's
    ``rev<N>`` is never trusted. Ordered by (stored revision, file name) — two
    files may carry the same revision number, and the caller decides what to do
    with that instead of this function picking one.
    """
    digest_path = Path(digest_path)
    digest_date = digest_date_from_filename(digest_path)
    revision_dir = _revision_dir_for(digest_path)
    if not revision_dir.is_dir():
        return []
    try:
        candidates = sorted(revision_dir.glob(f"{digest_path.stem}.rev*.md"))
    except OSError:
        return []
    found: list[StoredDigestRevision] = []
    for candidate in candidates:
        try:
            raw = candidate.read_bytes()
        except OSError:
            continue
        revision = _stored_digest_revision(raw, digest_date)
        if revision is not None:
            found.append(StoredDigestRevision(revision=revision, path=candidate, raw=raw))
    return sorted(found, key=lambda item: (item.revision, item.path.name))


def list_digest_revisions(digest_path: Path) -> list[tuple[int, Path]]:
    """Stored digest revisions of ``digest_path`` as ``(revision, path)`` pairs."""
    return [(item.revision, item.path) for item in read_digest_revisions(digest_path)]


def _stored_digest_revision(raw: bytes, digest_date: str | None) -> int | None:
    """The ``revision`` a stored digest revision's bytes carry, or ``None``."""
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    metadata, _body = parse_frontmatter(content)
    if metadata.get("kind") != "digest" or metadata.get("level") != "day":
        return None
    if digest_date is not None and str(metadata.get("date")) != digest_date:
        return None
    revision = metadata.get("revision")
    if type(revision) is not int or revision < 1:
        return None
    return revision


__all__ = [
    "DigestRevisionConflict",
    "StoredDigestRevision",
    "digest_revision_path",
    "list_digest_revisions",
    "list_revisions",
    "publish_digest_revision",
    "read_digest_revisions",
    "save_revision_bytes",
]
