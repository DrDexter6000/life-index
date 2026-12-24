"""The one canonical body-attachment and Markdown-link extraction grammar.

``tools.verify.core`` (the ``verify`` command) and ``tools.maintenance.audit``
(the Data Doctor ``links`` / ``attachments`` detectors) must agree on what a
body attachment reference is. Two pattern sets that disagree turn a real
``deck_#2_final.pptx`` reference into a false ``missing_attachment`` alert —
or worse, a referenced-but-unrecognized file into a false
``orphan_attachment_candidate`` (archive-to-trash) finding. This module owns
the single pattern set both surfaces import.
"""

from __future__ import annotations

import re

# A Markdown image link, a Markdown attachment link (allowing spaces, `#`, and
# one level of balanced parentheses such as ``img (1).png``), or a bare body
# reference ``(../)*attachments/...`` (also allowing `#` and balanced
# ``(1)`` segments like ``photo (1).png``). The negative lookbehind keeps URLs
# and query parameters (e.g. ``?u=attachments/x``) from being read as refs.
ATTACHMENT_REF_PATTERN = re.compile(
    r"!\[[^\]]*\]\((?P<path>(?:[^()\r\n]|\([^()\r\n]*\))+)\)"
    r"|\[[^\]]*\]\((?P<link><?(?:\.\./)*attachments/(?:[^()\r\n]|\([^()\r\n]*\))+)\)"
    r"|(?<![/:=?&])(?P<plain>(?:\.\./)*attachments/"
    r"(?:[^\s()<>\"'`,;]|(?:\s?\([^()\r\n]*\)))+)",
    re.IGNORECASE,
)

# One level of balanced parentheses inside a Markdown link target, so
# ``photo (1).png`` is one target and not ``photo `` plus a stray ``)``.
MARKDOWN_INLINE_LINK_PATTERN = re.compile(
    r"!?\[[^\]]*\]\((?P<target>(?:[^()\r\n]|\([^()\r\n]*\))+)\)"
)

# Any URI scheme (http:, https:, mailto:, ftp:, data:, ...) addresses a
# non-local target; its fragment/query is never a local archive file name.
_EXTERNAL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

_FRAGMENT_OR_QUERY_RE = re.compile(r"[#?]")

# The two other standard ways to write a target: ``<a b.png>``, needed when a
# path has spaces, and a title after it: ``a.png "title"``.
_BRACKETED_OR_TITLED_RE = re.compile(
    r"(?:<(?P<bracketed>[^<>]+)>|(?P<path>[^\"]+?))(?:\s+\"[^\"]*\")?"
)


def is_external_link_target(target: str) -> bool:
    """Return True for external URI schemes or pure in-page anchors."""
    cleaned = target.strip()
    if not cleaned:
        return False
    return cleaned.startswith("#") or bool(_EXTERNAL_SCHEME_RE.match(cleaned))


def extract_body_attachment_refs(body: str) -> list[str]:
    """Every body attachment reference, normalized identically for all consumers.

    Returns the cleaned target of each ``ATTACHMENT_REF_PATTERN`` match in body
    order (image links, ``attachments/`` Markdown links, and bare
    ``(../)*attachments/...`` references). Local attachment paths are never
    cut at ``#`` or at the first ``)``: ``photo (1).png`` and
    ``deck_#2_final.pptx`` come back whole, while ``.md#anchor`` / ``.md?query``
    targets are normalized the same way for both ``verify`` and
    ``maintenance audit``.
    """
    refs: list[str] = []
    for match in ATTACHMENT_REF_PATTERN.finditer(body):
        raw_path = match.group("path") or match.group("link") or match.group("plain") or ""
        cleaned = clean_markdown_link_target(raw_path)
        if cleaned:
            refs.append(cleaned)
    return refs


def clean_markdown_link_target(target: str) -> str:
    """The file a Markdown link target addresses, without brackets or title.

    For external URLs (``http:``, ``https:``, ``mailto:``, ``ftp:``, ``data:``)
    the fragment/query part is stripped. For local ``.md`` page targets an
    in-document anchor or query (``notes.md#heading``, ``notes.md?x=1``) is
    stripped. For every other local relative path the text is kept whole: a
    literal ``#`` or ``?`` inside a file name segment (``deck_#2_final.pptx``)
    is part of the name, and truncating it would invent a missing file.
    """
    cleaned = target.strip()
    if not cleaned:
        return ""
    written = _BRACKETED_OR_TITLED_RE.fullmatch(cleaned)
    if written is not None:
        cleaned = (written["bracketed"] or written["path"]).strip()
    if _EXTERNAL_SCHEME_RE.match(cleaned):
        return _FRAGMENT_OR_QUERY_RE.split(cleaned, maxsplit=1)[0]
    match = _FRAGMENT_OR_QUERY_RE.search(cleaned)
    if match is not None and cleaned[: match.start()].lower().endswith(".md"):
        return cleaned[: match.start()]
    return cleaned


__all__ = [
    "ATTACHMENT_REF_PATTERN",
    "MARKDOWN_INLINE_LINK_PATTERN",
    "clean_markdown_link_target",
    "extract_body_attachment_refs",
    "is_external_link_target",
]
