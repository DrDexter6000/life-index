"""The one same-directory staging primitive for journal-tree writers.

A writer that must publish bytes without ever replacing what is already there
(or must replace it atomically) first writes the complete bytes to an exclusive
temporary file in the **destination directory**, fsyncs it, and then publishes
it — create-only via ``os.link`` for a new name, or ``os.replace`` for a
rewrite. The temp name starts with ``.`` and never ends in ``.md``, so no shared
journals enumerator and no filename rule ever sees a half-written file.

The three helpers here are the only implementation of that staging step in
``tools/lib``:

- :func:`stage_bytes` — exclusive create, write, flush, fsync, read back;
- :func:`unlink_quietly` — remove a staging file on any failure path without
  masking the error that got us there (the temp may carry a read-only mode);
- :func:`fsync_directory` — fsync the destination directory where the platform
  supports it (POSIX only).

Consumers: ``tools/lib/journal_rewrite.py`` (rewrite of an existing journal),
``tools/lib/revisions.py`` (stored digest revisions) and
``tools/digest/files.py`` (digest publication). ``tools/fragment/core.py`` keeps
its own older copy for the fragment create-only path; see that module.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

# Attempts to allocate a unique staging name in the destination directory.
MAX_TEMP_NAME_ATTEMPTS = 8

_DEFAULT_TEMP_PREFIX = ".staged-"


def stage_bytes(directory: Path, content: bytes, *, prefix: str = _DEFAULT_TEMP_PREFIX) -> Path:
    """Write ``content`` to an exclusive, fsynced temp file in ``directory``.

    The directory is created when missing. The staged bytes are read back and
    compared with ``content`` before the path is returned: a caller that
    publishes the file immediately never publishes bytes it did not write. The
    caller owns removing the temp (normally with :func:`unlink_quietly`).
    """
    directory.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    temp_path: Path | None = None
    handle = None
    for _ in range(MAX_TEMP_NAME_ATTEMPTS):
        candidate = directory / f"{prefix}{os.urandom(8).hex()}.tmp"
        try:
            fd = os.open(candidate, flags, 0o666)
        except FileExistsError:
            continue
        temp_path = candidate
        handle = os.fdopen(fd, "wb")
        break
    if handle is None or temp_path is None:
        raise FileExistsError("could not allocate a unique staging temp path")
    try:
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        unlink_quietly(temp_path)
        raise
    if temp_path.read_bytes() != content:
        unlink_quietly(temp_path)
        raise OSError("the staged bytes did not read back unchanged")
    return temp_path


def unlink_quietly(path: Path) -> None:
    """Remove a staging file on a failure path; never mask the original error.

    The file may carry a read-only mode, so the write bit is restored first;
    otherwise a failure path would leave the temp behind.
    """
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def fsync_directory(directory: Path) -> None:
    """fsync a directory where the platform supports it (POSIX only)."""
    if os.name != "posix":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


__all__ = [
    "MAX_TEMP_NAME_ATTEMPTS",
    "fsync_directory",
    "stage_bytes",
    "unlink_quietly",
]
