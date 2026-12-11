"""The one Markdown quote parser for digest bodies.

A digest body claims a fragment by ending a blockquote's last line with a
source marker::

    > The meeting moved to Tuesday.
    > I told them I would bring the notes. 〔5bad8594〕

The grammar is stated once in ``docs/ARCHITECTURE.md`` (*Digest quote
grammar*); this module is its only implementation. ``digest write`` checks what
it claims and ``digest show`` reports the same parse of the served body, so the
two can never disagree about which blocks are claims.

Only the trailing bracketed token decides a claim. A blockquote ending in a
token that is not exactly 8-32 lowercase hexadecimal characters is **ordinary
Markdown**: it is not checked, it is never refused, and it is reported in
``unchecked_blockquotes`` so the author can see the tool did not read it as a
claim.

A *valid* marker that is not the last line of a recognised claim is never
silently ignored. If the line could be read as a quote by a Markdown reader — a
blockquote nested in a list item, or a lazy continuation line directly after a
blockquote — the write is refused (``marker_outside_quote``): a reader would
see a sourced quote the tool never checked. Otherwise the marker is prose (a
reference, not a quote) and it is reported in ``unchecked_markers``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..lib.journal_rewrite import normalize_lf

# A top-level fence opener: at most 3 spaces, then a run of >= 3 backticks or
# tildes; the rest of the line is the info string.
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# A line whose blockquote marker is at most 3 columns in.
_QUOTE_LINE_RE = re.compile(r"^ {0,3}>")
# The one claimed-marker rule: exactly the inner text of 〔…〕.
_MARKER_INNER_RE = re.compile(r"^[0-9a-f]{8,32}$")
# A list item marker (`- `, `* `, `+ `, `1. `, `1) `) as a container prefix.
_LIST_MARKER_RE = re.compile(r"^(?:[-*+]|[0-9]{1,9}[.)])[ \t]+")
# Block starts that end a blockquote paragraph (so the next line cannot be a
# lazy continuation of it).
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_THEMATIC_BREAK_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")

_FENCE_MIN_LENGTH = 3
_MAX_QUOTE_INDENT = 3
_TRAILING_WHITESPACE = " \t"


@dataclass(frozen=True)
class QuoteBlock:
    """One blockquote block of a body.

    ``body_line`` is the 1-based line of the block's first line in the body,
    ``marker`` the claimed source prefix (``None`` for ordinary Markdown), and
    ``quote`` the block's text with the marker removed and the whole text
    stripped of leading/trailing whitespace.
    """

    body_line: int
    marker: str | None
    quote: str

    @property
    def claimed(self) -> bool:
        return self.marker is not None


@dataclass(frozen=True)
class MarkerLine:
    """One line carrying a valid source marker that is not a claim."""

    body_line: int
    marker: str

    def to_dict(self) -> dict[str, object]:
        return {"body_line": self.body_line, "marker": self.marker}


@dataclass(frozen=True)
class QuoteParse:
    """Every blockquote block of a body, in body order.

    ``unchecked_markers`` are valid markers on lines a reader sees as prose (a
    reference rather than a quote) — accepted, and reported so the author can
    see they were not checked. ``misplaced_markers`` are valid markers a reader
    would see as a sourced quote that the tool cannot check (a blockquote
    nested in a list item, or a lazy continuation); a write refuses those.
    """

    blocks: tuple[QuoteBlock, ...]
    unchecked_markers: tuple[MarkerLine, ...] = ()
    misplaced_markers: tuple[MarkerLine, ...] = ()

    @property
    def quotes(self) -> tuple[QuoteBlock, ...]:
        """Only the claimed blocks."""
        return tuple(block for block in self.blocks if block.claimed)

    @property
    def unchecked_blockquotes(self) -> list[dict[str, int]]:
        """The blocks the tool did not read as a claim, as reported to the author."""
        return [{"body_line": block.body_line} for block in self.blocks if not block.claimed]

    def unchecked_markers_report(self) -> list[dict[str, object]]:
        """The ``unchecked_markers`` report of one parse."""
        return [line.to_dict() for line in self.unchecked_markers]


def _fence_open(line: str) -> tuple[str, int] | None:
    """``(character, run length)`` when this line opens a fenced code block.

    CommonMark: at most three spaces of indentation, then a run of at least
    three backticks or tildes. A **backtick** fence's info string may not
    contain a backtick, so ````` a`b`` does not open a fence (a tilde fence's
    info string may contain anything).
    """
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    run = match.group(1)
    if run[0] == "`" and "`" in match.group(2):
        return None
    return (run[0], len(run))


def _fence_closes(line: str, fence: tuple[str, int]) -> bool:
    """Whether this line closes ``fence``.

    CommonMark: at most three spaces of indentation, the same character, at
    least as long as the opener, and followed only by spaces or tabs.
    """
    character, length = fence
    leading = len(line) - len(line.lstrip(" "))
    if leading > _MAX_QUOTE_INDENT:
        return False
    rest = line[leading:]
    run = len(rest) - len(rest.lstrip(character))
    if run < length or run < _FENCE_MIN_LENGTH:
        return False
    return rest[run:].strip(_TRAILING_WHITESPACE) == ""


def _quote_content(line: str) -> str:
    """The line's blockquote content.

    One ``>`` is removed, then at most one following space **or tab** — both
    are container syntax (``>\\tfoo`` quotes ``foo``) — and the rest is the
    content with trailing spaces/tabs removed.
    """
    index = 0
    while index < _MAX_QUOTE_INDENT and index < len(line) and line[index] == " ":
        index += 1
    index += 1  # the ">" the caller matched
    if index < len(line) and line[index] in _TRAILING_WHITESPACE:
        index += 1
    return line[index:].rstrip(_TRAILING_WHITESPACE)


def _trailing_marker(text: str) -> tuple[str, str] | None:
    """Split a valid source marker off the end of one line: ``(before, prefix)``.

    A valid marker is ``〔`` + 8-32 lowercase hexadecimal characters + ``〕`` at
    the end of the line, optionally followed by spaces/tabs, with no other
    bracket inside it. ``None`` means the line does not end with one; the text
    before the marker keeps whatever whitespace preceded it.
    """
    stripped = text.rstrip(_TRAILING_WHITESPACE)
    if not stripped.endswith("〕"):
        return None
    start = stripped.rfind("〔")
    if start == -1:
        return None
    inner = stripped[start + 1 : -1]
    if "〔" in inner or "〕" in inner:
        return None
    if _MARKER_INNER_RE.fullmatch(inner) is None:
        return None
    return stripped[:start], inner


def _split_trailing_marker(last_content_line: str) -> tuple[str, str] | None:
    """Split a claimed marker off one blockquote content line: ``(text, prefix)``.

    ``None`` means "not a claim". The marker and the spaces/tabs immediately
    before it are removed from the returned text.
    """
    found = _trailing_marker(last_content_line)
    if found is None:
        return None
    text, marker = found
    return text.rstrip(_TRAILING_WHITESPACE), marker


def _make_block(body_line: int, content_lines: list[str]) -> QuoteBlock:
    """Build one block from its content lines (marker on the last one).

    The block's text is the content lines joined with ``\\n``; after a marker is
    removed, leading and trailing whitespace (including line breaks) is stripped
    from the whole text, so a marker alone on its own last line quotes the text
    above it. Interior text is kept byte-for-byte.
    """
    split = _split_trailing_marker(content_lines[-1])
    if split is None:
        return QuoteBlock(body_line=body_line, marker=None, quote="\n".join(content_lines).strip())
    text, marker = split
    return QuoteBlock(
        body_line=body_line,
        marker=marker,
        quote="\n".join([*content_lines[:-1], text]).strip(),
    )


def _blockquote_shaped_in_container(line: str) -> bool:
    """Whether a reader sees this line as a blockquote nested in a container.

    After optional indentation and one or more list markers, the next character
    is ``>``. A top-level ``>`` line is *not* "inside another container"; it is
    a blockquote line the parser already models.
    """
    rest = line.lstrip(_TRAILING_WHITESPACE)
    found_list_marker = False
    while True:
        match = _LIST_MARKER_RE.match(rest)
        if match is None:
            break
        found_list_marker = True
        rest = rest[match.end() :].lstrip(_TRAILING_WHITESPACE)
    return found_list_marker and rest.startswith(">")


def _starts_new_block(line: str) -> bool:
    """Whether this line starts a block a blockquote paragraph cannot continue."""
    return bool(
        _QUOTE_LINE_RE.match(line)
        or _fence_open(line) is not None
        or _LIST_MARKER_RE.match(line.lstrip(_TRAILING_WHITESPACE))
        or _ATX_HEADING_RE.match(line)
        or _THEMATIC_BREAK_RE.match(line)
    )


def _is_lazy_continuation(
    index: int, lines: list[str], fenced: list[bool], blockquote_line: list[bool]
) -> bool:
    """Whether ``lines[index]`` is a lazy continuation of a blockquote line.

    A non-blank line directly after a blockquote line, not itself starting a
    block the parser recognises, continues that blockquote's paragraph in
    CommonMark — so a marker on it belongs to a quote the parser did not model.
    """
    if index == 0 or not blockquote_line[index - 1] or fenced[index - 1]:
        return False
    line = lines[index]
    if not line.strip() or fenced[index]:
        return False
    return not _starts_new_block(line)


def parse_quotes(body: str) -> QuoteParse:
    """Parse a digest body into its blockquote blocks (LF-normalised first).

    Line classes are decided in this order: a top-level fenced code block is
    opaque text (a ``> ``` `` inside a blockquote is plain quote text, never a
    fence); a line matching ``^ {0,3}>`` is a blockquote line; anything else
    ends the open block. There is no lazy continuation and exactly one marker
    level is removed, so ``> > inner`` quotes ``> inner``.

    A valid marker that is not the last line of a recognised claim is then
    classified: refused as ``marker_outside_quote`` when a reader would see it
    inside a quote (nested in a list item, or a lazy continuation), otherwise
    reported in ``unchecked_markers``.
    """
    lines = normalize_lf(body).split("\n")
    blocks: list[QuoteBlock] = []
    content_lines: list[str] = []
    block_start = 0
    fence: tuple[str, int] | None = None
    fenced = [False] * len(lines)
    blockquote_line = [False] * len(lines)
    claim_last_lines: set[int] = set()

    def finish() -> None:
        nonlocal content_lines
        if content_lines:
            block = _make_block(block_start, content_lines)
            blocks.append(block)
            if block.claimed:
                claim_last_lines.add(block_start + len(content_lines) - 1)
            content_lines = []

    for position, line in enumerate(lines):
        line_number = position + 1
        if fence is not None:
            fenced[position] = True
            if _fence_closes(line, fence):
                fence = None
            continue
        opened = _fence_open(line)
        if opened is not None:
            finish()
            fence = opened
            fenced[position] = True
            continue
        if _QUOTE_LINE_RE.match(line):
            blockquote_line[position] = True
            if not content_lines:
                block_start = line_number
            content_lines.append(_quote_content(line))
        else:
            finish()
    finish()

    unchecked_markers: list[MarkerLine] = []
    misplaced_markers: list[MarkerLine] = []
    for position, line in enumerate(lines):
        line_number = position + 1
        if fenced[position] or line_number in claim_last_lines:
            continue
        found = _trailing_marker(line)
        if found is None:
            continue
        marker = MarkerLine(body_line=line_number, marker=found[1])
        if _blockquote_shaped_in_container(line) or _is_lazy_continuation(
            position, lines, fenced, blockquote_line
        ):
            misplaced_markers.append(marker)
        else:
            unchecked_markers.append(marker)

    return QuoteParse(
        blocks=tuple(blocks),
        unchecked_markers=tuple(unchecked_markers),
        misplaced_markers=tuple(misplaced_markers),
    )


def resolve_marker(marker: str, input_ids: list[str]) -> list[str]:
    """Every input id starting with ``marker`` (0, 1 or several)."""
    return [digest_id for digest_id in input_ids if digest_id.startswith(marker)]


__all__ = [
    "MarkerLine",
    "QuoteBlock",
    "QuoteParse",
    "parse_quotes",
    "resolve_marker",
]
