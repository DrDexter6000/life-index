"""The one same-directory staging primitive for journal-tree writers.

A writer that must publish bytes without ever replacing what is already there
(or must replace it atomically) first writes the complete bytes to an exclusive
temporary file in the **destination directory**, fsyncs it, and then publishes
it — create-only via ``os.link`` for a new name, or ``os.replace`` for a
rewrite. The temp name starts with ``.`` and never ends in ``.md``, so no shared
journals enumerator and no filename rule ever sees a half-written file.

The helpers here are the only implementation of that staging step in
``tools/lib``:

- :func:`stage_bytes` — exclusive create, write, flush, fsync, read back;
- :func:`unlink_quietly` — remove a staging file on any failure path without
  masking the error that got us there (the temp may carry a read-only mode);
- :func:`fsync_directory` — fsync the destination directory where the platform
  supports it (POSIX only);
- :func:`is_windows_transient_replace_error` / :func:`replace_with_retry` —
  the one bounded ``os.replace`` retry for the Windows transient share/access
  errors (WinError 5 / 32).

Consumers: ``tools/lib/journal_rewrite.py`` (rewrite of an existing journal),
``tools/lib/revisions.py`` (stored digest revisions), ``tools/digest/files.py``
(digest publication), ``tools/fragment/core.py`` (fragment staging temp),
``tools/ingest/runner.py`` (ledger / rollback-manifest replaces),
``tools/ingest/review.py`` (review-plan persistence) and
``tools/sync_skill/__init__.py`` (delivered skill artifacts).
"""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path
from typing import Callable

# Attempts to allocate a unique staging name in the destination directory.
MAX_TEMP_NAME_ATTEMPTS = 8

_DEFAULT_TEMP_PREFIX = ".staged-"

# Windows transient os.replace errors worth a bounded retry. WinError 5
# (ERROR_ACCESS_DENIED) and 32 (ERROR_SHARING_VIOLATION) can race a
# same-directory atomic replace on Windows and typically clear within
# milliseconds, so a tiny bounded retry absorbs them internally. Every other
# failure does not qualify and propagates unchanged.
_WINDOWS_TRANSIENT_REPLACE_WINERRORS = (5, 32)
_REPLACE_MAX_ATTEMPTS = 3
# Backoff slept BETWEEN attempts, never after the final attempt. Two sleeps
# span the three attempts: 0.01s after the first, 0.05s after the second.
_REPLACE_RETRY_BACKOFFS = (0.01, 0.05)


def stage_bytes(directory: Path, content: bytes, *, prefix: str = _DEFAULT_TEMP_PREFIX) -> Path:
    """Write ``content`` to an exclusive, fsynced temp file in ``directory``.

    The directory is created when missing. The staged bytes are read back and
    compared with ``content`` before the path is returned: a caller that
    publishes the file immediately never publishes bytes it did not write. The
    caller owns removing the temp (normally with :func:`unlink_quietly`).
    """
    directory.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd: int | None = None
    temp_path: Path | None = None
    for _ in range(MAX_TEMP_NAME_ATTEMPTS):
        candidate = directory / f"{prefix}{os.urandom(8).hex()}.tmp"
        try:
            fd = os.open(candidate, flags, 0o666)
        except FileExistsError:
            continue
        temp_path = candidate
        break
    if fd is None or temp_path is None:
        raise FileExistsError("could not allocate a unique staging temp path")
    try:
        try:
            handle = os.fdopen(fd, "wb")
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if temp_path.read_bytes() != content:
            raise OSError("the staged bytes did not read back unchanged")
    except BaseException:
        unlink_quietly(temp_path)
        raise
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


def is_windows_transient_replace_error(exc: BaseException) -> bool:
    """True only for the Windows transient share/access os.replace errors.

    Requires BOTH ``os.name == "nt"`` AND ``winerror`` in
    ``{5, 32}``. Any other OSError (any other winerror, or any error
    off-Windows — even ``winerror`` 32) and any non-OSError is False, so those
    do not qualify for the bounded retry and propagate after a single attempt.
    """
    return (
        isinstance(exc, OSError)
        and os.name == "nt"
        and getattr(exc, "winerror", None) in _WINDOWS_TRANSIENT_REPLACE_WINERRORS
    )


def replace_with_retry(
    temp_path: Path,
    path: Path,
    *,
    is_transient: Callable[[BaseException], bool] | None = None,
) -> None:
    """``os.replace`` with a bounded retry for Windows transient locks.

    The one shared retry loop for every same-directory temp-then-replace
    writer in the journal tree (journal rewrites, the pending-writes queue,
    the import ledger / manifests, review plans, delivered skill artifacts):
    on Windows a reader or a scanner holding the file for an instant makes
    ``os.replace`` fail with WinError 5 or 32, and a short retry gets through.

    Only an ``os.replace`` OSError that ``is_transient`` accepts is retried,
    up to ``_REPLACE_MAX_ATTEMPTS`` attempts sleeping
    ``_REPLACE_RETRY_BACKOFFS[attempt]`` between attempts. Every other
    failure propagates on the first attempt; on exhaustion the last
    ``OSError`` is re-raised as-is, so the caller's failure path runs against
    the unchanged failure semantics.
    """
    if is_transient is None:
        is_transient = is_windows_transient_replace_error
    last_exc: OSError | None = None
    for attempt in range(_REPLACE_MAX_ATTEMPTS):
        try:
            os.replace(temp_path, path)
            return
        except OSError as exc:
            if not is_transient(exc):
                raise
            last_exc = exc
            if attempt + 1 < _REPLACE_MAX_ATTEMPTS:
                time.sleep(_REPLACE_RETRY_BACKOFFS[attempt])
    assert last_exc is not None  # loop ran >= 1 iteration; invariant for type checkers
    raise last_exc


__all__ = [
    "MAX_TEMP_NAME_ATTEMPTS",
    "fsync_directory",
    "is_windows_transient_replace_error",
    "replace_with_retry",
    "stage_bytes",
    "unlink_quietly",
]
