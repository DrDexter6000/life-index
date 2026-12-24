"""Where a deleted entry goes, and the one rule that says a path was deleted.

``journal delete`` never erases anything: it moves the entry, and the
attachments only that entry used, to ``.trash/maintenance/deleted-entries/``
in the data directory, each under its own data-relative path. Everything else
that must know about deletions — numbering, retries, link checks — asks here.

The files themselves are the record. Nothing in this module writes.
"""

from __future__ import annotations

import re
from pathlib import Path

# Inside `.trash/maintenance/`, so full backups carry deleted entries and
# `maintenance restore` can read the same archive manifests.
DELETED_ENTRIES_ROOT = ".trash/maintenance/deleted-entries"


def deleted_counterpart(path: Path, data_dir: Path) -> Path:
    """Where a file or folder of the data directory lands when it is deleted."""
    return data_dir / DELETED_ENTRIES_ROOT / Path(path).relative_to(data_dir)


def is_deleted(rel_path: str, data_dir: Path) -> bool:
    """Whether ``rel_path`` was deleted and has not come back since."""
    return (data_dir / DELETED_ENTRIES_ROOT / rel_path).is_file() and not (
        data_dir / rel_path
    ).exists()


def highest_deleted_sequence(date: str, data_dir: Path) -> int:
    """The highest entry number of ``date`` (YYYY-MM-DD) ever deleted, else 0.

    A deleted entry keeps its number: links that still name it must never lead
    to a different entry. The archive manifest beside the file counts too, so
    the number stays taken after a restore or after the file was purged.
    """
    month_dir = data_dir / DELETED_ENTRIES_ROOT / "Journals" / date[:4] / date[5:7]
    numbered = re.compile(rf"life-index_{re.escape(date)}_(\d+)\.")
    try:
        names = [entry.name for entry in month_dir.iterdir()]
    except FileNotFoundError:
        return 0
    return max((int(m.group(1)) for m in map(numbered.match, names) if m), default=0)
