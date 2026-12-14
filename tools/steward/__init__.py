"""Life Index - Steward tool (``life-index steward ...``).

The **steward file** ``alfred.md`` is a user-owned standing document at the
user-data-directory root (Charter C8): five fixed sections holding the
persona, standing context, things to watch, standing instructions and open
threads. Item lines cite the user's own words verbatim and point back at the
fragment that carries them. The user owns the content and may edit the file by
hand; the tool guards the shape and the quotes, never the prose.

``steward show`` is read-only (no lock, no writes, no directories created);
``steward write`` replaces the whole file inside the journals lock under a
sha precondition. The stored form is owned by ``docs/ARCHITECTURE.md``
(*Steward stored form*); the command contract is owned by ``docs/API.md``.
"""

from ..lib.c8_documents import STEWARD

STEWARD_SCHEMA_VERSION = 1
"""The steward front-matter ``schema_version`` (not the journal one)."""

STEWARD_ENVELOPE_SCHEMA_VERSION = STEWARD.schema_version
"""The envelope schema version of every steward command response."""

__all__ = [
    "STEWARD_ENVELOPE_SCHEMA_VERSION",
    "STEWARD_SCHEMA_VERSION",
]
