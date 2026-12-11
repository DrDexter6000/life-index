"""Read a piped JSON payload as UTF-8 bytes.

``sys.stdin`` is a *text* stream decoded with the console code page (GBK on a
Chinese Windows console). A payload piped in from another process is UTF-8, so
reading through ``sys.stdin.read()`` turns it into mojibake. The one correct
reader reads the raw buffer and decodes UTF-8 itself.

Callers turn a :class:`UnicodeDecodeError` into their own invalid-input refusal;
this module never guesses an encoding and never replaces characters.
"""

from __future__ import annotations

import sys


def read_stdin_utf8() -> str:
    """Read everything on stdin and decode it as UTF-8 (strict).

    Raises :class:`UnicodeDecodeError` when the bytes are not UTF-8. When the
    process has no byte buffer behind stdin (a replaced ``sys.stdin`` in an
    in-process test), the text stream is read as it is.
    """
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:
        return str(sys.stdin.read())
    raw: bytes = buffer.read()
    return raw.decode("utf-8")


__all__ = ["read_stdin_utf8"]
