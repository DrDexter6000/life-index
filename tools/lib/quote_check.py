"""The one rule for "does this quoted text appear in the fragment's words?".

A claimed quote (``fragment note``'s ``based_on[].quote``, a digest body's
blockquote marker) is checked the same way everywhere: the quote, with CRLF
and lone CR normalised to LF, must be a **verbatim substring** of the
fragment's *original text* — the body with the notes region removed. There is
no whitespace folding, no case folding, no Unicode normalisation and no fuzzy
matching, and text that exists only in a note can therefore never be quoted.

The rule lives here so ``fragment note`` and the digest quote check cannot
drift apart. The Markdown extraction (which lines form a blockquote, where the
source marker is) is a different rule and lives in ``tools/digest/quotes.py``.
"""

from __future__ import annotations

from typing import Any, Mapping

from .fragment_notes import split_fragment_notes
from .journal_rewrite import normalize_lf


def quote_in_original(quote: str, metadata: Mapping[str, Any] | Any, body: str) -> bool:
    """Whether ``quote`` occurs verbatim in the fragment's original text.

    ``metadata`` and ``body`` are what ``frontmatter.parse_frontmatter``
    returned for the fragment file. An empty quote is never contained: the
    "a quote must carry text" refusal stays with each caller, which reports it
    in its own vocabulary.
    """
    normalised = normalize_lf(quote)
    if not normalised:
        return False
    original = split_fragment_notes(metadata, body).original_text
    return normalised in normalize_lf(original)


__all__ = ["quote_in_original"]
