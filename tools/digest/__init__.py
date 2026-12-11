"""Life Index - Digest tool (``life-index digest ...``).

A **day digest** is the Host-Agent-authored narrative for one attributed day:
a Markdown body that quotes the user's fragments verbatim and carries one stored
front-matter block (``kind: "digest"``, ``level: "day"``) naming the exact
fragment bytes it was written from. The stored form is owned by
``docs/ARCHITECTURE.md``; this package implements it.

B2a implements ``digest prepare`` and ``digest write``. ``digest show`` and
``digest pending`` are not implemented yet; they share the modules here
(``attribution``, ``quotes``, ``files``, ``prepare``) so they can be added
without moving anything.
"""

DIGEST_SCHEMA_VERSION = "m16.digest.v1"
