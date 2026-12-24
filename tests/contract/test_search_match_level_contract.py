"""Contract: fuller matches of a multi-word Chinese query are listed first.

Ordering only (CHARTER §1.11): every token match stays in the result set, and
``match_level`` tells the caller why an entry stands where it does.
"""

import json
from pathlib import Path

import pytest

from tools.build_index import build_all
from tools.search_journals.__main__ import _compact_search_item
from tools.search_journals.core import hierarchical_search
from tools.search_journals.orchestrator import SmartSearchOrchestrator
from tools.search_journals.ranking import order_by_match_level

QUERY = "量子香蕉协议2026"

# Shares only the generic "协议" + "2026" with the query, but its title does so
# loudly enough to win the title promotion.
DECOY = ("星际菠萝协议2026", "星际菠萝协议2026签了，协议条款很多。")
SCATTERED = ("桌上的东西", "香蕉旁边放着讲量子的书，2026年的协议还没签。")
LITERAL = ("和同事聊方案", "下午聊到量子香蕉协议2026的落地时间。")
PUNCTUATED = ("评审", "《量子香蕉》协议 2026 今天过审。")


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))

    def build(*entries: tuple[str, str], extra: str = "") -> None:
        month = data_dir / "Journals" / "2026" / "03"
        month.mkdir(parents=True, exist_ok=True)
        for day, (title, body) in enumerate(entries, 1):
            (month / f"life-index_2026-03-{day:02d}_001.md").write_text(
                f"---\ntitle: {json.dumps(title, ensure_ascii=False)}\n"
                f"date: 2026-03-{day:02d}\ntopic: [work]\n{extra}---\n\n# {title}\n\n{body}\n",
                encoding="utf-8",
            )
        build_all(incremental=False)

    return build


def _rows(**kwargs) -> list[dict]:
    return hierarchical_search(**kwargs)["merged_results"]


def test_fuller_matches_come_first_and_nothing_is_dropped(archive) -> None:
    archive(DECOY, SCATTERED, LITERAL, PUNCTUATED)

    rows = _rows(query=QUERY)

    assert [row["match_level"] for row in rows] == ["literal", "literal", "all_terms", "partial"]
    assert {row["title"] for row in rows[:2]} == {LITERAL[0], PUNCTUATED[0]}
    assert [row["title"] for row in rows[2:]] == [SCATTERED[0], DECOY[0]]
    assert [row["search_rank"] for row in rows] == [1, 2, 3, 4]


def test_date_filtered_search_uses_the_same_order(archive) -> None:
    archive(DECOY, SCATTERED, LITERAL)

    rows = _rows(query=QUERY, date_from="2026-03-01", date_to="2026-03-31")

    assert [row["title"] for row in rows] == [LITERAL[0], SCATTERED[0], DECOY[0]]


def test_words_in_neighbouring_fields_are_not_a_literal_match(archive) -> None:
    archive(("随手记", "量子和香蕉，都写在协议里。"), extra="tags: [量子, 香蕉协议]\n")

    [row] = _rows(query="量子香蕉协议")

    assert row["match_level"] == "all_terms"


@pytest.mark.parametrize("query", ["协议", "量子 OR 协议", '"协议"'])
def test_queries_with_one_term_or_their_own_rule_are_left_alone(archive, query: str) -> None:
    archive(DECOY, LITERAL)

    rows = _rows(query=query)

    assert rows
    assert all("match_level" not in row for row in rows)


def test_smart_search_window_follows_search_rank_not_file_path(archive) -> None:
    """The newest of 21 matches is the exact one; path order would cut it off."""
    decoys = [(f"协议2026归档{day}", "2026年的协议都归档了。") for day in range(1, 21)]
    archive(*decoys, LITERAL)

    window = SmartSearchOrchestrator().search(QUERY)["filtered_results"]

    assert len(window) == 15
    # One of at most three sub-queries ranks it first.
    assert LITERAL[0] in [row["title"] for row in window[:3]]


def test_explain_and_compact_output_carry_the_level(archive) -> None:
    archive(LITERAL)

    [row] = _rows(query=QUERY, explain=True)

    assert row["ranking_reason"].startswith("原文完整命中")
    assert _compact_search_item(row)["match_level"] == "literal"


def test_order_keeps_score_order_inside_a_level_and_without_levels() -> None:
    rows = [
        {"id": 1, "match_level": "partial"},
        {"id": 2, "match_level": "literal"},
        {"id": 3, "match_level": "partial"},
        {"id": 4, "match_level": "all_terms"},
    ]
    assert [row["id"] for row in order_by_match_level(rows)] == [2, 4, 1, 3]
    assert [row["id"] for row in order_by_match_level([{"id": 1}, {"id": 2}])] == [1, 2]
