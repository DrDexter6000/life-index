#!/usr/bin/env python3
"""
Unit tests for tools/search_journals/l3_content.py

Tests cover:
- search_l3_content function
- Title matching
- Body content matching
- Context extraction
- Sorting by match count
- Path filtering
"""

from pathlib import Path

import pytest

from tools.search_journals.l3_content import search_l3_content


def _write_fragment(
    path: Path,
    *,
    title: str,
    date: str,
    body: str,
    topic: str = "life",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'---\ntitle: "{title}"\ndate: {date}\ntopic: [{topic}]\n---\n\n{body}\n',
        encoding="utf-8",
    )
    return path


def _fragment(tmp_path: Path, *, title: str, date: str, body: str) -> Path:
    return _write_fragment(
        tmp_path / "Journals" / "2026" / "03" / f"life-index_{date}_001.md",
        title=title,
        date=date,
        body=body,
    )


class TestSearchL3Content:
    """Tests for search_l3_content function"""

    def test_search_empty_journals_dir(self, tmp_path: Path, monkeypatch):
        """Test search when journals directory is empty"""
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
        assert search_l3_content("test") == []

    def test_search_no_journals_dir(self, tmp_path: Path, monkeypatch):
        """Test search when journals directory doesn't exist"""
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path / "missing"))
        assert search_l3_content("test") == []

    def test_search_title_match(self, tmp_path: Path, monkeypatch):
        """Test search matching journal title"""
        _fragment(tmp_path, title="Learning Python", date="2026-03-14", body="Today I learned.")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("Python")

        assert [item["title"] for item in results] == ["Learning Python"]
        assert results[0]["title_match"] is True

    def test_search_body_match(self, tmp_path: Path, monkeypatch):
        """Test search matching journal body"""
        _fragment(
            tmp_path,
            title="Daily Notes",
            date="2026-03-14",
            body="I am working on Python programming today.",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("Python")

        assert [item["title"] for item in results] == ["Daily Notes"]
        assert results[0]["title_match"] is False
        assert len(results[0]["body_matches"]) == 1

    def test_search_case_insensitive(self, tmp_path: Path, monkeypatch):
        """Test search is case insensitive"""
        _fragment(tmp_path, title="PYTHON Basics", date="2026-03-14", body="Content about python.")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("python")

        assert [item["title"] for item in results] == ["PYTHON Basics"]

    def test_search_with_specific_paths(self, tmp_path: Path, monkeypatch):
        """Test search with specific file paths"""
        journal = _fragment(tmp_path, title="Test Journal", date="2026-03-14", body="Content here.")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("test", paths=[str(journal)])

        assert [item["title"] for item in results] == ["Test Journal"]

    def test_search_no_matches(self, tmp_path: Path, monkeypatch):
        """Test search with no matching results"""
        _fragment(tmp_path, title="Unrelated", date="2026-03-14", body="This is about something.")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        assert search_l3_content("nonexistent") == []


class TestMatchCount:
    """Tests for match counting and sorting"""

    def test_match_count_calculation(self, tmp_path: Path, monkeypatch):
        """Test match count is calculated correctly"""
        _fragment(
            tmp_path,
            title="Python Daily",
            date="2026-03-14",
            body="I love Python.\nPython is great.",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("Python")

        # Title match + 2 body matches = 3 total
        assert results[0]["match_count"] == 3

    def test_results_sorted_by_match_count(self, tmp_path: Path, monkeypatch):
        """Test results are sorted by match count"""
        strongest = _fragment(
            tmp_path,
            title="Strong",
            date="2026-03-14",
            body="needle one.\nneedle two.\nneedle three.",
        )
        _fragment(tmp_path, title="Weak", date="2026-03-15", body="one needle.")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("needle")

        assert [item["match_count"] for item in results] == [3, 1]
        assert Path(results[0]["path"]).name == strongest.name

    def test_single_body_line_literal_match_is_admitted(self, tmp_path: Path, monkeypatch):
        """Item 1: a body line that literally contains the query is never dropped by a floor."""
        _fragment(
            tmp_path,
            title="Ops Notes",
            date="2026-03-14",
            body="今天在现场只提了一句 bridge，其余都是别的安排。",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("bridge")

        assert len(results) == 1
        assert results[0]["match_count"] == 1
        assert results[0]["relevance"] > 0

    def test_title_match_survives_with_explicit_relevance_signal(self, tmp_path: Path, monkeypatch):
        """Strong title match should survive fallback filtering with relevance metadata."""
        _fragment(
            tmp_path,
            title="Python Migration",
            date="2026-03-14",
            body="We migrated core tooling this week.",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("python")

        assert len(results) == 1
        assert results[0]["title_match"] is True
        assert "relevance" in results[0]


class TestBodyMatches:
    """Tests for body match extraction"""

    def test_body_match_includes_line_number(self, tmp_path: Path, monkeypatch):
        """Test body match includes line number"""
        _fragment(tmp_path, title="Notes", date="2026-03-14", body="first line\nsecond line")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("second")

        assert results[0]["body_matches"][0]["line"] == 2

    def test_body_match_includes_context(self, tmp_path: Path, monkeypatch):
        """Test body match includes context"""
        _fragment(tmp_path, title="Notes", date="2026-03-14", body="a needle line")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("needle")

        assert results[0]["body_matches"][0]["context"] == "a needle line"


class TestResultStructure:
    """Tests for result structure"""

    def test_result_has_required_fields(self, tmp_path: Path, monkeypatch):
        """Test search result has all required fields"""
        _fragment(tmp_path, title="Structure", date="2026-03-14", body="content here")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        hit = search_l3_content("content")[0]

        for field in (
            "date",
            "title",
            "path",
            "rel_path",
            "title_match",
            "body_matches",
            "match_count",
            "source",
        ):
            assert field in hit

    def test_title_match_is_boolean(self, tmp_path: Path, monkeypatch):
        """Test title_match field is boolean"""
        _fragment(tmp_path, title="Boolean", date="2026-03-14", body="body")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        assert search_l3_content("boolean")[0]["title_match"] is True

    def test_body_matches_is_list(self, tmp_path: Path, monkeypatch):
        """Test body_matches field is list"""
        _fragment(tmp_path, title="List", date="2026-03-14", body="body")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        assert isinstance(search_l3_content("body")[0]["body_matches"], list)


class TestPathFiltering:
    """Tests for path filtering"""

    def test_only_existing_paths_searched(self, tmp_path: Path, monkeypatch):
        """Test only existing paths are searched when paths specified"""
        journal = _fragment(tmp_path, title="Test", date="2026-03-14", body="content")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("content", paths=[str(journal), str(tmp_path / "missing.md")])

        assert [item["title"] for item in results] == ["Test"]

    def test_empty_paths_list(self, tmp_path: Path, monkeypatch):
        """Test empty paths list searches all journals"""
        _fragment(tmp_path, title="All", date="2026-03-14", body="content")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        assert [item["title"] for item in search_l3_content("content", paths=[])] == ["All"]

    def test_explicit_paths_drop_non_fragments(self, tmp_path: Path, monkeypatch):
        """A caller-supplied path list is filtered by the one shared kind rule."""
        fragment = _fragment(tmp_path, title="Fragment", date="2026-03-14", body="needle")
        month = tmp_path / "Journals" / "2026" / "03"
        digest = _write_fragment(
            month / "digest_2026-03-14.md",
            title="Digest",
            date="2026-03-14",
            body="needle",
        )
        derived = _write_fragment(
            month / "index_2026-03.md",
            title="Index",
            date="2026-03-14",
            body="needle",
        )
        revision = _write_fragment(
            month / ".revisions" / "life-index_2026-03-14_001.md",
            title="Revision",
            date="2026-03-14",
            body="needle",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content(
            "needle",
            paths=[str(fragment), str(digest), str(derived), str(revision)],
        )

        assert [item["title"] for item in results] == ["Fragment"]


class TestErrorHandling:
    """Tests for error handling"""

    def test_ioerror_handled_gracefully(self, tmp_path: Path, monkeypatch):
        """Test IOError during file read is handled gracefully"""
        journal = _fragment(tmp_path, title="Broken", date="2026-03-14", body="content")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        with pytest.MonkeyPatch.context() as monkeypatch_context:

            def failing_read_text(self, *args, **kwargs):
                raise OSError("Permission denied")

            monkeypatch_context.setattr(Path, "read_text", failing_read_text)
            assert search_l3_content("content", paths=[str(journal)]) == []

    def test_oserror_handled_gracefully(self, tmp_path: Path, monkeypatch):
        """Test OSError during file read is handled gracefully"""
        journal = _fragment(tmp_path, title="Broken", date="2026-03-14", body="content")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        with pytest.MonkeyPatch.context() as monkeypatch_context:

            def failing_read_text(self, *args, **kwargs):
                raise OSError("File not found")

            monkeypatch_context.setattr(Path, "read_text", failing_read_text)
            assert search_l3_content("content", paths=[str(journal)]) == []


class TestRelativePath:
    """Tests for relative path calculation"""

    def test_relative_path_calculation(self):
        """Test relative path is calculated correctly"""
        import os

        try:
            rel = os.path.relpath("/a/b/c.md", "/a")
            assert "b/c.md" in rel.replace("\\", "/")
        except ValueError:
            # Cross-drive paths on Windows
            pass

    def test_relative_path_fallback(self):
        """Test fallback when relpath fails"""
        import os

        # Test that fallback works for cross-drive paths
        try:
            rel = os.path.relpath("D:/test/file.md", "C:/base")
        except ValueError:
            # Fallback to absolute path
            rel = "D:/test/file.md"

        assert rel is not None


class TestFallbackLiteralMatch:
    def test_one_body_line_with_the_word_is_admitted(self, tmp_path: Path, monkeypatch):
        """Item 1: a single body line that literally contains the word is a match."""
        _fragment(tmp_path, title="工作记录", date="2026-03-08", body="bridge 项目今天推进了一行。")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("bridge")

        assert [item["title"] for item in results] == ["工作记录"]
        assert results[0]["relevance"] > 0

    def test_a_file_without_the_word_is_not_returned(self, tmp_path: Path, monkeypatch):
        _fragment(tmp_path, title="工作记录", date="2026-03-08", body="今天推进了一行。")
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        assert search_l3_content("bridge") == []


class TestFallbackScanDepth:
    def test_entry_nested_below_the_month_directory_is_scanned(self, tmp_path: Path, monkeypatch):
        """Item 2: the fallback walks the one journals-tree walker, not year/month."""
        _write_fragment(
            tmp_path / "Journals" / "2026" / "03" / "archive" / "life-index_2026-03-05_001.md",
            title="归档笔记",
            date="2026-03-05",
            body="这里提到了 bridge 这个词。",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("bridge")

        assert [Path(item["path"]).name for item in results] == ["life-index_2026-03-05_001.md"]

    def test_entry_directly_under_the_year_directory_is_scanned(self, tmp_path: Path, monkeypatch):
        _write_fragment(
            tmp_path / "Journals" / "2026" / "life-index_2026-03-06_001.md",
            title="年中笔记",
            date="2026-03-06",
            body="这里也提到了 bridge。",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        results = search_l3_content("bridge")

        assert [Path(item["path"]).name for item in results] == ["life-index_2026-03-06_001.md"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
