"""Metadata matching of several words."""

from tools.search_journals.l2_metadata import _matches_filters


class TestL2MetadataMultiTokenOr:
    """L2 metadata query matching uses OR semantics for multi-token queries."""

    def test_multi_token_or_matches_any_token_in_title(self) -> None:
        metadata = {"title": "计划去海边给朋友过生日与生活反思", "tags": []}
        assert _matches_filters(metadata, query="晴岚 birthday 生日")

    def test_multi_token_or_matches_any_token_in_tags(self) -> None:
        metadata = {"title": "无关", "tags": ["生日"]}
        assert _matches_filters(metadata, query="晴岚 birthday 生日")

    def test_multi_token_or_no_match(self) -> None:
        metadata = {"title": "完全无关", "tags": ["工作"]}
        assert not _matches_filters(metadata, query="晴岚 birthday 生日")

    def test_single_token_still_exact(self) -> None:
        metadata = {"title": "晴岚", "tags": []}
        assert _matches_filters(metadata, query="晴岚")
