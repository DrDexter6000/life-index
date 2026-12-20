#!/usr/bin/env python3
"""
Unit tests for tools/search_journals/l1_index.py

Tests cover:
- L1 index scanning (live fragments + legacy by-topic fallback merge)
- Topic/project/tag search
"""

from pathlib import Path

import pytest
from unittest.mock import patch


def _write_fragment(
    journals_dir: Path,
    *,
    seq: int = 1,
    day: str = "2026-03-14",
    title: str = "Live Fragment",
    topic: list[str] | None = None,
    project: str | None = None,
    tags: list[str] | None = None,
) -> Path:
    """Write one minimal live fragment with the given metadata fields."""
    month_dir = journals_dir / "2026" / "03"
    month_dir.mkdir(parents=True, exist_ok=True)
    fields = [f'title: "{title}"', f"date: {day}"]
    if topic is not None:
        fields.append("topic: [" + ", ".join(topic) + "]")
    if project is not None:
        fields.append(f"project: {project}")
    if tags is not None:
        fields.append("tags: [" + ", ".join(tags) + "]")
    path = month_dir / f"life-index_{day}_{seq:03d}.md"
    path.write_text(
        "---\n" + "\n".join(fields) + "\n---\n\n" + f"# {title}\n\nBody words.\n",
        encoding="utf-8",
    )
    return path


class TestSearchL1Index:
    """Tests for search_l1_index function"""

    def test_search_topic(self, tmp_path):
        """Search by topic"""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        index_file = index_dir / "主题_work.md"
        index_file.write_text(
            """# 主题: work

- [2026-03-14] [Test Journal](Journals/2026/03/life-index_2026-03-14_001.md)
""",
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.search_l1_index("topic", "work")

        assert len(results) >= 1

    def test_search_project(self, tmp_path):
        """Search by project"""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        index_file = index_dir / "项目_Life-Index.md"
        index_file.write_text(
            """# 项目: Life-Index

- [2026-03-14] [Project Update](Journals/2026/03/life-index_2026-03-14_001.md)
""",
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.search_l1_index("project", "Life-Index")

        assert len(results) >= 1

    def test_search_tag(self, tmp_path):
        """Search by tag"""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        index_file = index_dir / "标签_python.md"
        index_file.write_text(
            """# 标签: python

- [2026-03-14] [Python Tips](Journals/2026/03/life-index_2026-03-14_001.md)
""",
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.search_l1_index("tag", "python")

        assert len(results) >= 1

    def test_search_tag_uses_sanitized_filename(self, tmp_path):
        """Tag search should use the same sanitized filename logic as write-time index updates."""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        index_file = index_dir / "标签_UI_UX设计.md"
        index_file.write_text(
            """# 标签: UI/UX设计

- [2026-03-14] [Design Notes](Journals/2026/03/life-index_2026-03-14_001.md)
""",
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.search_l1_index("tag", "UI/UX设计")

        assert len(results) >= 1

    def test_search_nonexistent(self, tmp_path):
        """Search for nonexistent returns empty"""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.search_l1_index("topic", "nonexistent")

        assert results == []

    def test_live_fragment_matches_without_by_topic_dir(self, tmp_path):
        """Phase 2B-2: a live fragment matches even with no by-topic directory at all."""
        from tools.search_journals import l1_index

        journals_dir = tmp_path / "Journals"
        _write_fragment(journals_dir, topic=["work"], tags=["python"], project="Life-Index")

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=tmp_path / "by-topic"),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=journals_dir),
        ):
            by_topic = l1_index.search_l1_index("topic", "work")
            by_project = l1_index.search_l1_index("project", "Life-Index")
            by_tag = l1_index.search_l1_index("tag", "python")
            other_topic = l1_index.search_l1_index("topic", "learn")

        assert len(by_topic) == 1
        assert by_topic[0]["source"] == "index:topic=work"
        assert by_topic[0]["title"] == "Live Fragment"
        assert by_topic[0]["date"] == "2026-03-14"
        assert Path(by_topic[0]["path"]).name == "life-index_2026-03-14_001.md"
        assert by_project[0]["source"] == "index:project=Life-Index"
        assert by_tag[0]["source"] == "index:tag=python"
        assert other_topic == []

    def test_live_fragment_merge_deduplicates_by_topic_pointer(self, tmp_path):
        """A path present in both sources appears once, from the live scan first."""
        from tools.search_journals import l1_index

        journals_dir = tmp_path / "Journals"
        _write_fragment(journals_dir, topic=["work"])
        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)
        (index_dir / "主题_work.md").write_text(
            "# 主题: work\n\n"
            "- [2026-03-14] [Stale Title](Journals/2026/03/life-index_2026-03-14_001.md)\n"
            "- [2026-03-14] [Old Entry](Journals/2026/03/life-index_2026-03-01_002.md)\n",
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=journals_dir),
        ):
            results = l1_index.search_l1_index("topic", "work")

        names = [Path(item["path"]).name for item in results]
        assert names == ["life-index_2026-03-14_001.md", "life-index_2026-03-01_002.md"]
        # The live entry wins for the duplicated path (fresh title, live source).
        assert results[0]["title"] == "Live Fragment"

    def test_live_scan_skips_digests_and_revisions(self, tmp_path):
        """Digests, derived indexes, and .revisions/ never enter the live scan."""
        from tools.search_journals import l1_index

        journals_dir = tmp_path / "Journals"
        month_dir = journals_dir / "2026" / "03"
        month_dir.mkdir(parents=True)
        _write_fragment(journals_dir, topic=["work"])
        (month_dir / "digest_2026-03-14.md").write_text(
            "---\ntitle: D\n---\n\nD\n", encoding="utf-8"
        )
        (month_dir / "index_2026-03.md").write_text("---\ntitle: I\n---\n\nI\n", encoding="utf-8")
        revisions = month_dir / ".revisions"
        revisions.mkdir()
        (revisions / "life-index_2026-03-14_001.md").write_text(
            "---\ntitle: R\n---\n\nR\n", encoding="utf-8"
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=tmp_path / "by-topic"),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=journals_dir),
        ):
            results = l1_index.scan_all_indices()

        assert [Path(item["path"]).name for item in results] == ["life-index_2026-03-14_001.md"]


class TestScanAllIndices:
    """Tests for scan_all_indices function"""

    def test_scan_multiple(self, tmp_path):
        """Scan multiple index files"""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        (index_dir / "主题_work.md").write_text(
            "- [2026-03-14] [A](Journals/2026/03/life-index_2026-03-14_001.md)",
            encoding="utf-8",
        )
        (index_dir / "主题_learn.md").write_text(
            "- [2026-03-14] [B](Journals/2026/03/life-index_2026-03-14_002.md)",
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.scan_all_indices()

        assert len(results) >= 1

    def test_scan_includes_live_fragments_without_by_topic(self, tmp_path):
        """Phase 2B-2: the live tree alone feeds the L1 scan."""
        from tools.search_journals import l1_index

        journals_dir = tmp_path / "Journals"
        _write_fragment(journals_dir, seq=1, topic=["work"])
        _write_fragment(journals_dir, seq=2, day="2026-03-15", topic=["learn"])

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=tmp_path / "by-topic"),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=journals_dir),
        ):
            results = l1_index.scan_all_indices()

        assert sorted(item["date"] for item in results) == ["2026-03-14", "2026-03-15"]
        assert all(item["source"] == "index:all" for item in results)
        assert all(item["kind"] == "fragment" for item in results)

    def test_non_fragment_pointer_is_dropped(self, tmp_path):
        """A digest or derived-index pointer is not a fragment search result."""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)
        (index_dir / "主题_work.md").write_text(
            "\n".join(
                [
                    "- [2026-03-14] [Fragment](Journals/2026/03/life-index_2026-03-14_001.md)",
                    "- [2026-03-14] [Digest](Journals/2026/03/digest_2026-03-14.md)",
                    "- [2026-03-14] [Index](Journals/2026/03/index_2026-03.md)",
                    "- [2026-03-14] [Note](Journals/2026/03/notes.md)",
                    "- [2026-03-14] [Revision]"
                    "(Journals/2026/03/.revisions/life-index_2026-03-14_001.md)",
                ]
            ),
            encoding="utf-8",
        )

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_user_data_dir", return_value=tmp_path),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.scan_all_indices()
            by_topic = l1_index.search_l1_index("topic", "work")

        assert [Path(item["path"]).name for item in results] == ["life-index_2026-03-14_001.md"]
        assert [Path(item["path"]).name for item in by_topic] == ["life-index_2026-03-14_001.md"]
        assert all(item["kind"] == "fragment" for item in results + by_topic)

    def test_scan_empty(self, tmp_path):
        """Scan empty directory returns empty"""
        from tools.search_journals import l1_index

        index_dir = tmp_path / "by-topic"
        index_dir.mkdir(parents=True)

        with (
            patch.object(l1_index, "get_by_topic_dir", return_value=index_dir),
            patch.object(l1_index, "get_journals_dir", return_value=tmp_path / "Journals"),
        ):
            results = l1_index.scan_all_indices()

        assert results == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
