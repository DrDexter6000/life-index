"""Shared helper for reading the split API documentation surface.

``docs/API.md`` is the lean authoritative root entry (通用规范, error
contracts, observability contract, shared response fields, and the domain
directory); the per-command contract sections live in the ``docs/api/*.md``
domain subpages. Contract tests must assert against the concatenated
surface returned by :func:`read_api_docs` so the file split never weakens
or narrows assertion coverage.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
API_MD = REPO_ROOT / "docs" / "API.md"
API_SUBPAGES_DIR = REPO_ROOT / "docs" / "api"


def api_doc_paths() -> list[Path]:
    """``docs/API.md`` plus every one-level ``docs/api/*.md`` subpage, sorted."""
    return [API_MD, *sorted(API_SUBPAGES_DIR.glob("*.md"))]


def read_api_docs() -> str:
    """Concatenated UTF-8 text of the root entry and all ``docs/api/*.md`` subpages.

    Files are joined by a blank-line separator, so ``"\\n## heading"`` and
    ``str.index``-style section extraction keeps working across file
    boundaries exactly as it did on the pre-split monolith.
    """
    return "\n\n".join(path.read_text(encoding="utf-8") for path in api_doc_paths())
