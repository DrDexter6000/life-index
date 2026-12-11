"""The digest quote grammar and the claimed-quote check.

Rows 26-35 of the digest test matrix. The grammar is stated in
``docs/ARCHITECTURE.md`` (*Digest quote grammar*); "a claim that is not
exactly 8-32 lowercase hex is ordinary Markdown" is the LEAD ruling that
replaces the draft contract's ``marker_invalid`` refusal.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    FRAGMENT_B_ID,
    fragment_content,
    marker,
    rel_path,
    write_fragment,
    write_payload,
)
from tools.digest.files import digest_path
from tools.digest.prepare import prepare_day
from tools.digest.quotes import parse_quotes
from tools.digest.write import write_digest
from tools.fragment.note import add_note_to_fragment

DAY = "2026-03-07"
MARK = "5bad8594"

# (label, body, expected blocks as (body_line, marker, quote), unchecked lines)
GRID = [
    (
        "single line",
        f"> some words 〔{MARK}〕",
        [(1, MARK, "some words")],
        [],
    ),
    (
        "two lines",
        f"> first line\n> second line 〔{MARK}〕",
        [(1, MARK, "first line\nsecond line")],
        [],
    ),
    (
        "no space after the marker",
        f">no space 〔{MARK}〕",
        [(1, MARK, "no space")],
        [],
    ),
    (
        "only the trailing marker is removed",
        f"> said 〔{MARK}〕 〔{MARK}〕",
        [(1, MARK, f"said 〔{MARK}〕")],
        [],
    ),
    (
        "empty quote",
        f"> 〔{MARK}〕",
        [(1, MARK, "")],
        [],
    ),
    (
        "uppercase marker is ordinary Markdown",
        f"> said 〔{MARK.upper()}〕",
        [(1, None, f"said 〔{MARK.upper()}〕")],
        [1],
    ),
    (
        "short marker is ordinary Markdown",
        "> said 〔5bad85〕",
        [(1, None, "said 〔5bad85〕")],
        [1],
    ),
    (
        "words in the brackets are ordinary Markdown",
        "> said 〔see appendix〕",
        [(1, None, "said 〔see appendix〕")],
        [1],
    ),
    (
        "padded marker is ordinary Markdown",
        f"> said 〔 {MARK}〕",
        [(1, None, f"said 〔 {MARK}〕")],
        [1],
    ),
    (
        "two blocks, one claim",
        f"> line one\n\n> line two 〔{MARK}〕",
        [(1, None, "line one"), (3, MARK, "line two")],
        [1],
    ),
    ("nested quote removes one level", f"> > inner 〔{MARK}〕", [(1, MARK, "> inner")], []),
    (
        "a fence hides blockquote syntax",
        f"```text\n> x 〔{MARK}〕\n```",
        [],
        [],
    ),
    ("four leading spaces is not a blockquote", f"    > x 〔{MARK}〕", [], []),
    (
        "trailing spaces are removed before marker detection",
        f"> x 〔{MARK}〕  ",
        [(1, MARK, "x")],
        [],
    ),
    (
        "a plain line ends the block",
        f"> a\n> b 〔{MARK}〕\nplain continuation",
        [(1, MARK, "a\nb")],
        [],
    ),
    (
        "CRLF is normalised first",
        f"> a\r\n> b 〔{MARK}〕\r\n",
        [(1, MARK, "a\nb")],
        [],
    ),
    (
        "marker alone on its own last line",
        f"> 跑了五公里\n> 〔{MARK}〕",
        [(1, MARK, "跑了五公里")],
        [],
    ),
    (
        "marker alone after a multi-line quote",
        f"> first line\n> second line\n> 〔{MARK}〕",
        [(1, MARK, "first line\nsecond line")],
        [],
    ),
    (
        "marker alone after an indented line",
        f">   indented text\n> 〔{MARK}〕",
        [(1, MARK, "indented text")],
        [],
    ),
    (
        # CommonMark: a backtick fence's info string may not contain a backtick,
        # so this line is a paragraph, not a fence — the blockquote after it is
        # a real claim (before the fix the parser went opaque to the end).
        "backtick info string with a backtick is not a fence",
        f"``` a`b\n> the words 〔{MARK}〕",
        [(2, MARK, "the words")],
        [],
    ),
    (
        # A tilde fence's info string may carry a backtick: it stays opaque.
        "tilde fence info string may contain a backtick",
        f"~~~ a`b\n> the words 〔{MARK}〕\n~~~",
        [],
        [],
    ),
    (
        "a longer closing fence closes a shorter opener",
        f"```\n> hidden 〔{MARK}〕\n````\n\n> the words 〔{MARK}〕",
        [(5, MARK, "the words")],
        [],
    ),
    (
        "a short closing fence does not close a longer opener",
        f"````\n> hidden 〔{MARK}〕\n```\n> still hidden 〔{MARK}〕",
        [],
        [],
    ),
    (
        "a closing fence indented four spaces does not close",
        f"```\n> hidden 〔{MARK}〕\n    ```\n> still hidden 〔{MARK}〕",
        [],
        [],
    ),
    (
        "a closing fence followed by text does not close",
        f"```\n> hidden 〔{MARK}〕\n``` text\n> still hidden 〔{MARK}〕",
        [],
        [],
    ),
    (
        "a tab after the marker is container syntax",
        f">\tfoo\n>\tbar 〔{MARK}〕",
        [(1, MARK, "foo\nbar")],
        [],
    ),
]


@pytest.mark.parametrize(
    "label, body, expected_blocks, unchecked_lines",
    GRID,
    ids=[case[0] for case in GRID],
)
def test_table(label: str, body: str, expected_blocks, unchecked_lines):
    """The grammar table, row by row (contract §3.4.7, rows 1-16)."""
    parse = parse_quotes(body)
    assert [(block.body_line, block.marker, block.quote) for block in parse.blocks] == (
        expected_blocks
    )
    assert parse.unchecked_blockquotes == [{"body_line": line} for line in unchecked_lines]


# ---------------------------------------------------------------------------
# C1b: a valid marker that is not the last line of a claim
# ---------------------------------------------------------------------------

MARKER_PLACEMENT = [
    (
        "prose marker is accepted and listed",
        f"see the note 〔{MARK}〕",
        [],
        [(1, MARK)],
    ),
    (
        "trailing spaces after a prose marker",
        f"see the note 〔{MARK}〕  ",
        [],
        [(1, MARK)],
    ),
    (
        "blockquote inside a bullet item is refused",
        f"- > the words 〔{MARK}〕",
        [(1, MARK)],
        [],
    ),
    (
        "blockquote inside an ordered item is refused",
        f"1. > the words 〔{MARK}〕",
        [(1, MARK)],
        [],
    ),
    (
        "lazy continuation is refused",
        f"> the words 〔{MARK}〕\nand the rest 〔{MARK}〕",
        [(2, MARK)],
        [],
    ),
    (
        "list item text is a new block, not a lazy continuation",
        f"> the words 〔{MARK}〕\n- item 〔{MARK}〕",
        [],
        [(2, MARK)],
    ),
    (
        "heading is a new block, not a lazy continuation",
        f"> the words 〔{MARK}〕\n# title 〔{MARK}〕",
        [],
        [(2, MARK)],
    ),
    (
        "thematic break ends the quote",
        f"> the words 〔{MARK}〕\n---\ntext 〔{MARK}〕",
        [],
        [(3, MARK)],
    ),
    (
        "an extra marker inside a claim is listed",
        f"> first 〔{MARK}〕\n> second 〔{MARK}〕",
        [],
        [(1, MARK)],
    ),
    (
        "a marker inside a fence is neither claimed nor listed",
        f"```\nsee 〔{MARK}〕\n```",
        [],
        [],
    ),
]


@pytest.mark.parametrize(
    "label, body, misplaced, unchecked",
    MARKER_PLACEMENT,
    ids=[case[0] for case in MARKER_PLACEMENT],
)
def test_marker_outside_a_claim(label: str, body: str, misplaced, unchecked):
    """Only the last line of a claim is checked; every other valid marker is classified."""
    parse = parse_quotes(body)
    assert [(line.body_line, line.marker) for line in parse.misplaced_markers] == misplaced
    assert [(line.body_line, line.marker) for line in parse.unchecked_markers] == unchecked


# ---------------------------------------------------------------------------
# The claimed-quote check (write path)
# ---------------------------------------------------------------------------


def _write_default_fragment(data_dir: Path, *, seq: int = 1) -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=seq,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID,
            wall=f"{DAY}T09:15:00",
            text="The meeting moved to Tuesday.\nI told them I would bring the notes.",
        ),
    )


def _refusal(result: dict) -> dict:
    assert result["success"] is False, result
    assert result["error"]["code"] == "E0904", result["error"]
    return result["error"]["details"]


def test_multiline_quote_matches_original(isolated_data_dir: Path):
    """A two-line quote across the newline of the original text passes."""
    _write_default_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    body = (
        "> The meeting moved to Tuesday.\n"
        f"> I told them I would bring the notes. {marker(FRAGMENT_A_ID)}"
    )
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    assert result["quoted_ids"] == [FRAGMENT_A_ID]
    assert result["unchecked_blockquotes"] == []


def test_crlf_body_is_normalised_before_check(isolated_data_dir: Path):
    """A CRLF body quotes exactly like an LF body."""
    _write_default_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    body = (
        "> The meeting moved to Tuesday.\r\n"
        f"> I told them I would bring the notes. {marker(FRAGMENT_A_ID)}\r\n"
    )
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    stored = digest_path(DAY).read_bytes()
    assert b"\r" not in stored


def _fragment_with_text(data_dir: Path, text: str) -> None:
    write_fragment(
        data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text=text),
    )


@pytest.mark.parametrize(
    "label, body",
    [
        (
            "blockquote inside a list item",
            f"- > the words 〔{FRAGMENT_A_ID[:8]}〕",
        ),
        (
            "lazy continuation after a blockquote",
            f"> The meeting moved to Tuesday.\nand more 〔{FRAGMENT_A_ID[:8]}〕",
        ),
        (
            "blockquote inside an ordered list item",
            f"1. > the words 〔{FRAGMENT_A_ID[:8]}〕",
        ),
    ],
    ids=["list-item-quote", "lazy-continuation", "ordered-list-quote"],
)
def test_marker_a_reader_sees_in_a_quote_is_refused(isolated_data_dir: Path, label: str, body: str):
    """A valid marker a reader sees inside a quote the parser cannot check is E0904."""
    _fragment_with_text(isolated_data_dir, "The meeting moved to Tuesday.")
    prepared = prepare_day(DAY)
    result = write_digest(write_payload(prepared, body))
    details = _refusal(result)
    assert details["reason"] == "marker_outside_quote", (label, details)
    assert details["marker"] == FRAGMENT_A_ID[:8]
    assert details["body_line"] >= 1
    assert not digest_path(DAY).exists()


def test_prose_marker_is_listed_not_refused(isolated_data_dir: Path):
    """A marker in ordinary prose is accepted and reported in ``unchecked_markers``."""
    _fragment_with_text(isolated_data_dir, "The meeting moved to Tuesday.")
    prepared = prepare_day(DAY)
    body = f"## The day\n\nA reference for later: see the note 〔{FRAGMENT_A_ID[:8]}〕\n"
    payload = write_payload(prepared, body)
    result = write_digest(payload)
    assert result["success"] is True, result
    assert result["unchecked_markers"] == [{"body_line": 3, "marker": FRAGMENT_A_ID[:8]}]
    assert result["quoted_ids"] == []

    replay = write_digest(payload)
    assert replay["deduplicated"] is True
    assert replay["unchecked_markers"] == [{"body_line": 3, "marker": FRAGMENT_A_ID[:8]}]


def test_tab_after_the_blockquote_marker_is_container_syntax(isolated_data_dir: Path):
    """``>\\tfoo`` quotes ``foo``: a tab-typed multi-line quote is accepted verbatim."""
    _fragment_with_text(isolated_data_dir, "foo\nbar")
    prepared = prepare_day(DAY)
    body = f">\tfoo\n>\tbar {marker(FRAGMENT_A_ID)}"
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    assert result["quoted_ids"] == [FRAGMENT_A_ID]
    assert result["unchecked_markers"] == []


@pytest.mark.parametrize(
    "label, fragment_text, body",
    [
        (
            "marker alone on the last line, one-line quote",
            "跑了五公里",
            f"> 跑了五公里\n> {marker(FRAGMENT_A_ID)}",
        ),
        (
            "marker alone on the last line, multi-line quote",
            "The meeting moved to Tuesday.\nI told them I would bring the notes.",
            "> The meeting moved to Tuesday.\n"
            "> I told them I would bring the notes.\n"
            f"> {marker(FRAGMENT_A_ID)}",
        ),
        (
            "marker on the same line after one space",
            "跑了五公里",
            f"> 跑了五公里 {marker(FRAGMENT_A_ID)}",
        ),
        (
            "marker on the same line with no space",
            "跑了五公里",
            f"> 跑了五公里{marker(FRAGMENT_A_ID)}",
        ),
    ],
    ids=[
        "marker-alone-one-line",
        "marker-alone-multi-line",
        "marker-same-line-space",
        "marker-same-line-no-space",
    ],
)
def test_marker_placement_is_equivalent(
    isolated_data_dir: Path, label: str, fragment_text: str, body: str
):
    """All four marker placements quote the same verbatim text."""
    _fragment_with_text(isolated_data_dir, fragment_text)
    prepared = prepare_day(DAY)
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, (label, result)
    assert result["quoted_ids"] == [FRAGMENT_A_ID]
    assert result["unchecked_blockquotes"] == []


def test_note_text_cannot_be_quoted(isolated_data_dir: Path):
    """Text that exists only in a note is never quotable; nothing is written."""
    path = _write_default_fragment(isolated_data_dir)
    rel = rel_path(isolated_data_dir, path)
    note = add_note_to_fragment(
        {
            "path": rel,
            "expect_id": FRAGMENT_A_ID,
            "text": "It was Tuesday, not Monday - I checked the invite.",
            "by": "host-agent",
            "based_on": [
                {"path": rel, "id": FRAGMENT_A_ID, "quote": "The meeting moved to Tuesday."}
            ],
        }
    )
    assert note["success"] is True, note

    prepared = prepare_day(DAY)
    item = prepared["fragments"][0]
    assert [stored["text"] for stored in item["notes"]] == [
        "It was Tuesday, not Monday - I checked the invite."
    ]
    assert "checked the invite" not in item["text"]

    body = f"> It was Tuesday, not Monday - I checked the invite. {marker(FRAGMENT_A_ID)}"
    result = write_digest(write_payload(prepared, body))
    details = _refusal(result)
    assert details["reason"] == "quote_not_found"
    assert details["path"] == rel
    assert not digest_path(DAY).exists()
    revisions = digest_path(DAY).parent / ".revisions"
    assert not revisions.exists()


def test_empty_quote_refused(isolated_data_dir: Path):
    """A block that claims a source but carries no text is refused."""
    _write_default_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    details = _refusal(write_digest(write_payload(prepared, f"> {marker(FRAGMENT_A_ID)}")))
    assert details["reason"] == "quote_empty"
    assert details["body_line"] == 1
    assert not digest_path(DAY).exists()


def test_prefix_collision_refused(isolated_data_dir: Path):
    """A marker matching two inputs is refused with both full ids."""
    shared = "5bad8594"
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=f"{shared}aaaaaaaaaaaaaaaaaaaaaaaa",
            wall=f"{DAY}T09:00:00",
            text="first",
        ),
    )
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=2,
        content=fragment_content(
            fragment_id=f"{shared}bbbbbbbbbbbbbbbbbbbbbbbb",
            wall=f"{DAY}T10:00:00",
            text="second",
        ),
    )
    prepared = prepare_day(DAY)
    details = _refusal(write_digest(write_payload(prepared, f"> first 〔{shared}〕")))
    assert details["reason"] == "source_ambiguous"
    assert details["candidates"] == [
        f"{shared}aaaaaaaaaaaaaaaaaaaaaaaa",
        f"{shared}bbbbbbbbbbbbbbbbbbbbbbbb",
    ]
    assert not digest_path(DAY).exists()


def test_prefix_not_in_inputs_refused(isolated_data_dir: Path):
    """A marker naming another day's fragment is refused with every input id."""
    _write_default_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    details = _refusal(write_digest(write_payload(prepared, "> whatever 〔deadbeef〕")))
    assert details["reason"] == "source_unknown"
    assert details["input_ids"] == [FRAGMENT_A_ID]
    assert not digest_path(DAY).exists()


def test_unmarked_blockquote_and_fence_are_not_checked(isolated_data_dir: Path):
    """An unmarked blockquote and a fenced ``>`` never claim anything."""
    _write_default_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    body = (
        "> This block has no source marker, so it is ordinary Markdown.\n"
        "\n"
        "```text\n"
        f"> this line is inside a fence 〔{FRAGMENT_A_ID[:8]}〕\n"
        "```\n"
    )
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    assert result["quoted_ids"] == []
    assert result["unchecked_blockquotes"] == [{"body_line": 1}]


def test_original_text_ending_with_marker_chars(isolated_data_dir: Path):
    """Text ending with a marker-like bracket is quotable with a doubled marker."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID,
            wall=f"{DAY}T09:15:00",
            text=f"said 〔{FRAGMENT_A_ID[:8]}〕",
        ),
    )
    prepared = prepare_day(DAY)
    body = f"> said 〔{FRAGMENT_A_ID[:8]}〕 {marker(FRAGMENT_A_ID)}"
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    assert result["quoted_ids"] == [FRAGMENT_A_ID]


def test_fragments_not_quoted_reported(isolated_data_dir: Path):
    """An unquoted fragment is reported, never a refusal."""
    _write_default_fragment(isolated_data_dir, seq=1)
    second = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=2,
        content=fragment_content(
            fragment_id=FRAGMENT_B_ID, wall=f"{DAY}T10:00:00", text="second fragment"
        ),
    )
    prepared = prepare_day(DAY)
    body = f"> The meeting moved to Tuesday. {marker(FRAGMENT_A_ID)}"
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    assert result["quoted_ids"] == [FRAGMENT_A_ID]
    assert result["fragments_not_quoted"] == [
        {"id": FRAGMENT_B_ID, "path": rel_path(isolated_data_dir, second)}
    ]
