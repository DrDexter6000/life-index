"""The passage shown for a result."""

import time

from tools.lib.search_constants import SNIPPET_CHARS
from tools.lib.snippet import make_snippet


def _plain(snippet: str) -> str:
    return snippet.replace("<mark>", "").replace("</mark>", "")


def test_a_short_text_is_shown_whole_with_every_hit_marked() -> None:
    text = "和 Claude Code 一起\n重构《检索》。重构完了。"

    assert make_snippet(text, ["重构", "claude"]) == (
        "和 <mark>Claude</mark> Code 一起\n<mark>重构</mark>《检索》。<mark>重构</mark>完了。"
    )


def test_touching_and_overlapping_hits_are_one_mark() -> None:
    assert make_snippet("在海边花园散步", ["海边", "边花", "花园"]) == "在<mark>海边花园</mark>散步"


def test_the_window_shows_the_place_with_most_different_words() -> None:
    text = "海边。" + "无关文字" * 100 + "在海边的花园里喝茶。" + "无关文字" * 100

    snippet = make_snippet(text, ["海边", "花园", "喝茶"])

    assert "<mark>海边</mark>的<mark>花园</mark>里<mark>喝茶</mark>" in snippet
    assert snippet.startswith("...") and snippet.endswith("...")
    assert len(_plain(snippet)) <= SNIPPET_CHARS + 6
    assert _plain(snippet).strip(".") in text


def test_a_hit_outside_the_body_shows_the_beginning() -> None:
    text = "正文" * 200

    assert make_snippet(text, ["标题"]) == text[:SNIPPET_CHARS] + "..."
    assert make_snippet("", ["标题"]) == ""


def test_a_long_question_on_a_long_entry_is_fast() -> None:
    words = [chr(0x4E00 + n) + chr(0x4E00 + n + 1) for n in range(250)]
    text = "".join(words) * 400

    start = time.perf_counter()
    make_snippet(text, words)

    assert time.perf_counter() - start < 2
