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
# reference ``(../)*attachments/...``. The negative lookbehind keeps a URL (or
# a longer relative path) from being read as a reference.
ATTACHMENT_REF_PATTERN = re.compile(
    r"!\[[^\]]*\]\((?P<path>(?:[^()\r\n]|\([^()\r\n]*\))+)\)"
    r"|\[[^\]]*\]\((?P<link>(?:\.\./)*attachments/(?:[^()\r\n]|\([^()\r\n]*\))+)\)"
    r"|(?<![/:])(?P<plain>(?:\.\./)*attachments/[\w\-./]+)",
    re.IGNORECASE,
)

# One level of balanced parentheses inside a Markdown link target, so
# ``photo (1).png`` is one target and not ``photo `` plus a stray ``)``.
MARKDOWN_INLINE_LINK_PATTERN = re.compile(
    r"!?\[[^\]]*\]\((?P<target>(?:[^()\r\n]|\([^()\r\n]*\))+)\)"
)

# A target carrying one of these schemes addresses something outside the
# archive; its fragment/query part is never a local file name.
_EXTERNAL_LINK_PREFIXES = ("http://", "https://", "mailto:")

_FRAGMENT_OR_QUERY_RE = re.compile(r"[#?]")


def extract_body_attachment_refs(body: str) -> list[str]:
    """Every body attachment reference, clean and untruncated.

    Returns the raw reference text of each ``ATTACHMENT_REF_PATTERN`` match in
    body order (image links, ``attachments/`` Markdown links, and bare
    ``(../)*attachments/...`` references). Local attachment paths are never
    cut at ``#`` or at the first ``)``: ``photo (1).png`` and
    ``deck_#2_final.pptx`` come back whole.
    """
    refs: list[str] = []
    for match in ATTACHMENT_REF_PATTERN.finditer(body):
        raw_path = match.group("path") or match.group("link") or match.group("plain") or ""
        if raw_path:
            refs.append(raw_path)
    return refs


def clean_markdown_link_target(target: str) -> str:
    """The file a Markdown link target addresses, whitespace stripped.

    For external URLs (``http:``, ``https:``, ``mailto:``) the fragment/query
    part is stripped. For local ``.md`` page targets an in-document anchor or
    query (``notes.md#heading``, ``notes.md?x=1``) is stripped. For every
    other local relative path the text is kept whole: a literal ``#`` or ``?``
    inside a file name segment (``deck_#2_final.pptx``) is part of the name,
    and truncating it would invent a missing file.
    """
    cleaned = target.strip()
    if not cleaned:
        return ""
    if cleaned.lower().startswith(_EXTERNAL_LINK_PREFIXES):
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
]
