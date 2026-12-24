"""Ranking: text strength (BM25) decides; a named time adds evidence; nothing is dropped."""

from tools.lib.search_constants import BM25_RELEVANCE_MIDPOINT, TIME_MATCH_WEIGHT
from tools.search_journals.ranking import merge_and_rank_results


def _text(name: str, relevance: float, **fields) -> dict:
    return {"path": name, "title": name, "relevance": relevance, **fields}


def _meta(name: str, **fields) -> dict:
    return {"path": name, "title": name, "metadata": {}, **fields}


def _paths(rows: list[dict]) -> list[str]:
    return [row["path"] for row in rows]


def test_empty_results() -> None:
    assert merge_and_rank_results([], [], [], query="test") == []


def test_text_matches_are_ordered_by_strength_whatever_the_metadata_says() -> None:
    rows = merge_and_rank_results(
        [],
        [_meta("b.md", title="test", metadata={"abstract": "test", "tags": ["test"]})],
        [_text("a.md", 60), _text("b.md", 40), _text("c.md", 80)],
        query="test",
    )

    assert _paths(rows) == ["c.md", "a.md", "b.md"]
    assert [row["search_rank"] for row in rows] == [1, 2, 3]
    assert [row["final_score"] for row in rows] == [80.0, 60.0, 40.0]


def test_rows_without_a_text_match_follow_and_are_kept() -> None:
    rows = merge_and_rank_results(
        [{"path": "index.md", "date": "2026-03-14"}],
        [_meta("meta.md")],
        [_text("weak.md", 0.01)],
        query="test",
    )

    assert _paths(rows) == ["weak.md", "meta.md", "index.md"]
    assert [row["source"] for row in rows] == ["fts", "none", "none"]
    assert [row["confidence"] for row in rows] == ["high", "low", "low"]


def test_one_entry_seen_by_several_layers_is_one_row() -> None:
    rows = merge_and_rank_results(
        [{"path": "a.md"}], [_meta("a.md")], [_text("a.md", 50, snippet="x")], query="test"
    )

    assert len(rows) == 1
    assert rows[0]["snippet"] == "x"


def test_equal_rows_of_a_day_are_ordered_by_path_so_pages_never_overlap() -> None:
    names = ["b.md", "a.md", "c.md"]
    expected = sorted(names, reverse=True)

    assert _paths(merge_and_rank_results([], [_meta(n) for n in names], [])) == expected
    assert _paths(merge_and_rank_results([], [], [_text(n, 50) for n in names])) == expected


def test_a_large_result_set_is_returned_whole() -> None:
    rows = merge_and_rank_results([], [], [_text(f"{i:03d}.md", 90 - i / 10) for i in range(300)])

    assert len(rows) == 300


def test_only_an_explicit_threshold_drops_rows() -> None:
    texts = [_text("strong.md", 90), _text("weak.md", 5)]

    assert len(merge_and_rank_results([], [], texts)) == 2
    assert _paths(merge_and_rank_results([], [], texts, min_score=25)) == ["strong.md"]


class TestNamedTime:
    MARCH = {"since": "2026-03-01", "until": "2026-03-31"}

    def test_it_lifts_entries_of_that_time_among_similar_matches(self) -> None:
        texts = [
            _text("april.md", 50, date="2026-04-02"),
            _text("march.md", 45, date="2026-03-31T23:00:00"),
        ]

        assert _paths(merge_and_rank_results([], [], texts)) == ["april.md", "march.md"]
        rows = merge_and_rank_results([], [], texts, date_range=self.MARCH)
        assert _paths(rows) == ["march.md", "april.md"]

    def test_it_does_not_bury_a_much_better_match(self) -> None:
        texts = [
            _text("later.md", 80, date="2026-06-01"),
            _text("march.md", 20, date="2026-03-02"),
        ]

        rows = merge_and_rank_results([], [], texts, date_range=self.MARCH)

        assert _paths(rows) == ["later.md", "march.md"]

    def test_entries_known_only_by_their_time_get_that_evidence_alone(self) -> None:
        rows = merge_and_rank_results(
            [],
            [_meta("march.md", date="2026-03-02"), _meta("may.md", date="2026-05-02")],
            [_text("later.md", 50, date="2026-06-01")],
            date_range=self.MARCH,
        )

        assert _paths(rows) == ["later.md", "march.md", "may.md"]
        evidence = TIME_MATCH_WEIGHT * BM25_RELEVANCE_MIDPOINT
        expected = 100 * evidence / (evidence + BM25_RELEVANCE_MIDPOINT)
        assert rows[1]["final_score"] == round(expected, 4)
        assert rows[2]["final_score"] == 0
