#!/usr/bin/env python3
"""Full-body match level, lossless FTS text and the write H1 rule.

Every test runs on a real FTS5 index built inside ``tmp_path``.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from tools.lib.chinese_tokenizer import is_cjk, segment_for_fts, segment_for_fts_lossless
from tools.lib.frontmatter import format_journal_content

BOUNDARY = "\x1f"
INTERNAL_FIELD = "_indexed_content"


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    return tmp_path


def _journal(root: Path, seq: int, body: str, *, title: str = "记录") -> str:
    rel_path = f"Journals/2026/03/life-index_2026-03-01_{seq:03d}.md"
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\ndate: 2026-03-01\ntitle: {json.dumps(title, ensure_ascii=False)}\n---\n\n{body}\n",
        encoding="utf-8",
        newline="\n",
    )
    return rel_path


def _build_index() -> None:
    from tools.build_index import build_all

    assert build_all(incremental=False)["success"] is True


def _stored_content(rel_path: str) -> str:
    from tools.lib.paths import get_fts_db_path

    conn = sqlite3.connect(str(get_fts_db_path()))
    try:
        row = conn.execute("SELECT content FROM journals WHERE path = ?", (rel_path,)).fetchone()
    finally:
        conn.close()
    assert row is not None, rel_path
    return str(row[0])


def _unmarked(snippet: str) -> str:
    return snippet.replace("<mark>", "").replace("</mark>", "")


def _search(query: str, **kwargs: Any) -> dict[str, Any]:
    from tools.search_journals.__main__ import run_search

    result = run_search(query=query, limit=0, include_events=False, **kwargs)
    assert result["success"] is True
    return result


def _paths(result: dict[str, Any]) -> list[str]:
    return [item["rel_path"] for item in result["merged_results"]]


def _fts_snippets(query: str) -> dict[str, str]:
    from tools.lib.search_index import search_fts

    return {item["path"]: item["snippet"] for item in search_fts(query, min_relevance=0)}


# ── match level is judged over the whole indexed body ────────────────────────

_FILLER = "清晨沿着江边慢慢散步，看见很多老人在树下打太极，孩子们追着风筝跑来跑去。" * 4


def test_far_apart_words_are_judged_over_the_full_body(sandbox: Path) -> None:
    both = _journal(sandbox, 1, f"这次回重庆探亲。{_FILLER}晚上一家人去吃火锅。")
    one = _journal(sandbox, 2, f"这次回重庆探亲。{_FILLER}晚上一家人早早睡了。")
    _build_index()

    rows = _search("重庆火锅")["merged_results"]

    assert [(row["rel_path"], row["match_level"]) for row in rows] == [
        (both, "all_terms"),
        (one, "partial"),
    ]


@pytest.mark.parametrize(
    "query, kwargs",
    [
        ("重庆火锅", {}),  # several words
        ("重庆", {}),  # one word
        ("重庆火锅", {"date_from": "2026-03-01", "date_to": "2026-03-31"}),  # date filter
    ],
)
def test_internal_body_field_never_reaches_output(sandbox: Path, query: str, kwargs: dict) -> None:
    from tools.search_journals.__main__ import _project_compact_search_result
    from tools.search_journals.core import hierarchical_search

    _journal(sandbox, 1, f"这次回重庆探亲。{_FILLER}晚上一家人去吃火锅。")
    _build_index()

    app_result = _search(query, **kwargs)
    core_result = hierarchical_search(query=query, level=3, emit_metrics=False, **kwargs)

    assert app_result["l3_results"] and core_result["l3_results"]
    for payload in (app_result, core_result, _project_compact_search_result(app_result)):
        assert INTERNAL_FIELD not in json.dumps(payload, ensure_ascii=False, default=str)


# ── lossless body column ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "秋分书评：《重构》、！？（完）“小步”「坏味道」。",
        "第一行\n第二行\n\n第四行\t缩进  两个空格",
        "协议2026启动，用Python3写代码。",
        "日本語のテキストと한글、ＡＢＣ１２３混排",
        "（重庆+火锅）~ 100% 😊好吃",
        "开心\U0001fae0今天",
        "Plain English only, no CJK at all.",
    ],
)
def test_index_text_keeps_every_character_and_separates_chinese_ones(text: str) -> None:
    stored = segment_for_fts_lossless(text)

    assert stored.replace(BOUNDARY, "") == text

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(content)")
        conn.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, instance)")
        conn.execute("INSERT INTO t VALUES (?)", (stored,))
        tokens = [row[0] for row in conn.execute("SELECT term FROM v ORDER BY offset")]
    finally:
        conn.close()
    assert [token for token in tokens if any(map(is_cjk, token))] == [c for c in text if is_cjk(c)]


_PUNCTUATED_BODY = (
    "秋分书评：《重构》、好！真的？（完）\n"
    "他说：“小步”「坏味道」。\n\n"
    "和 Claude Code 2026 一起调试\n"
    "协议2026启动"
)


@pytest.mark.parametrize("query", ["重构", "调试", "协议", "2026", "启动", "味道"])
def test_snippet_restores_the_original_text(sandbox: Path, query: str) -> None:
    rel_path = _journal(sandbox, 1, _PUNCTUATED_BODY)
    _build_index()

    stored = _stored_content(rel_path)
    assert BOUNDARY in stored
    assert stored.replace(BOUNDARY, "") == _PUNCTUATED_BODY

    snippet = _fts_snippets(query)[rel_path]
    assert f"<mark>{query}</mark>" in snippet
    assert BOUNDARY not in snippet
    assert _unmarked(snippet) == _PUNCTUATED_BODY


def test_fragment_and_its_note_keep_punctuation_and_newlines(sandbox: Path) -> None:
    from tools.fragment.core import add_fragment
    from tools.fragment.note import add_note_to_fragment

    original = "会议定在周一（待定）：《议程》！\n记得带电脑。"
    note_text = "更正：是周二，不是周一。"
    target = add_fragment({"text": original, "expressed_at": "2026-03-02T09:00:00+08:00"})
    basis = add_fragment({"text": "他说周二。", "expressed_at": "2026-03-03T09:00:00+08:00"})
    assert target["success"] and basis["success"]
    noted = add_note_to_fragment(
        {
            "path": target["rel_path"],
            "expect_id": target["id"],
            "text": note_text,
            "by": "host-agent",
            "based_on": [{"path": basis["rel_path"], "quote": "他说周二"}],
        }
    )
    assert noted["success"], noted
    _build_index()

    snippet = _fts_snippets("议程")[target["rel_path"]]

    assert BOUNDARY not in snippet
    assert _unmarked(snippet) == f"{original}\n{note_text}"


def test_unparsable_fragment_is_indexed_losslessly(sandbox: Path) -> None:
    text = "没有元数据的片段：《草稿》！\n第二行。"
    rel_path = "Journals/2026/03/life-index_2026-03-01_001.md"
    path = sandbox / rel_path
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    _build_index()

    assert _stored_content(rel_path).replace(BOUNDARY, "") == text
    assert _unmarked(_fts_snippets("草稿")[rel_path]) == text


# ── an index of an older form ────────────────────────────────────────────────


def test_old_index_is_rebuilt_by_the_next_search(sandbox: Path) -> None:
    from tools.lib.paths import get_fts_db_path

    rel_path = _journal(sandbox, 1, _PUNCTUATED_BODY)
    _build_index()
    conn = sqlite3.connect(str(get_fts_db_path()))
    try:
        conn.execute("UPDATE journals SET content = ?", (segment_for_fts(_PUNCTUATED_BODY),))
        conn.execute("UPDATE index_meta SET value = '2' WHERE key = 'tokenizer_version'")
        conn.commit()
    finally:
        conn.close()

    result = _search("坏味道")

    assert _paths(result) == [rel_path]
    assert _stored_content(rel_path).replace(BOUNDARY, "") == _PUNCTUATED_BODY
    assert _unmarked(result["l3_results"][0]["snippet"]) == _PUNCTUATED_BODY


# ── write: no doubled first heading ──────────────────────────────────────────


def _rendered_body(title: str, content: str) -> str:
    rendered = format_journal_content({"date": "2026-03-01", "title": title, "content": content})
    return rendered.split("---\n\n\n", 1)[1]


@pytest.mark.parametrize(
    "content",
    [
        "# 秋分\n\n正文",
        "# 秋分\r\n\r\n正文",
        "\n  \n# 秋分\n正文",
        "# 秋分",
    ],
)
def test_exact_first_heading_is_not_repeated(content: str) -> None:
    assert _rendered_body("秋分", content) == f"{content}\n"


@pytest.mark.parametrize(
    "content",
    [
        "## 秋分\n正文",
        "# 秋分（副标题）\n正文",
        "秋分\n正文",
        "# 另一个标题\n正文",
        "# 秋分 \n正文",
        "  # 秋分\n正文",
        "#  秋分\n正文",
        "开头\n# 秋分\n正文",
    ],
)
def test_inexact_first_line_keeps_the_generated_heading(content: str) -> None:
    assert _rendered_body("秋分", content) == f"# 秋分\n\n{content}\n"
