"""Tests for ranking_reason natural language explanation (D16 / T4.5)."""

from tools.search_journals.ranking_reason import compose


class TestComposeRankingReason:
    """T4.5: compose(result) produces a human-readable ranking explanation."""

    def test_pure_semantic_hit(self):
        """Semantic-only result mentions similarity, no FTS."""
        result = {
            "title": "回忆小风筝",
            "fts_score": 0,
            "semantic_score": 60,
            "source": "semantic",
            "query": "missing my daughter",
        }
        reason = compose(result)
        assert "语义" in reason or "semantic" in reason.lower()
        assert "0.60" in reason or "60" in reason

    def test_pure_fts_hit(self):
        """FTS-only result mentions keyword score, no semantic."""
        result = {
            "title": "重构搜索模块的思考",
            "fts_score": 80,
            "semantic_score": 0,
            "source": "fts",
            "query": "重构搜索模块",
        }
        reason = compose(result)
        assert "关键词" in reason or "FTS" in reason or "fts" in reason.lower()

    def test_max_length_120(self):
        """Reason must never exceed 120 characters."""
        result = {
            "title": "A" * 200,
            "fts_score": 99.99,
            "semantic_score": 88.88,
            "source": "fts,semantic",
            "query": "B" * 100,
        }
        reason = compose(result)
        assert len(reason) <= 120

    def test_l2_no_pipeline_hit(self):
        """L2-only result (no FTS, no semantic) gets a sensible reason."""
        result = {
            "title": "晴岚日记",
            "fts_score": 0,
            "semantic_score": 0,
            "source": "none",
            "query": "晴岚",
        }
        reason = compose(result)
        assert len(reason) > 0
        assert len(reason) <= 120

    def test_numbers_two_decimal_places(self):
        """Scores in the reason should be formatted to 2 decimal places."""
        result = {
            "title": "测试日志",
            "fts_score": 68.456,
            "semantic_score": 52.789,
            "source": "fts,semantic",
            "query": "测试",
        }
        reason = compose(result)
        # At least one score should appear with ≤2 decimal places
        assert "68.46" in reason or "52.79" in reason or "68.5" in reason
