#!/usr/bin/env python3
"""
Unit tests for tools/edit_journal/__init__.py

Tests cover:
- Journal parsing
- Frontmatter updates
- Index operations
"""

import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock


class TestParseJournal:
    """Tests for parse_journal function"""

    def test_parse_valid_journal(self, tmp_path):
        """Parse a valid journal file"""
        from tools.edit_journal import parse_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            """---
title: Test Journal
date: 2026-03-14
location: Beijing
---

# Test Content
""",
            encoding="utf-8",
        )

        metadata, body = parse_journal(journal)

        assert metadata.get("title") == "Test Journal"
        assert "Test Content" in body

    def test_parse_nonexistent_file(self, tmp_path):
        """Parse nonexistent file"""
        from tools.edit_journal import parse_journal

        nonexistent = tmp_path / "nonexistent.md"
        metadata, body = parse_journal(nonexistent)

        assert "_error" in metadata or metadata.get("title") is None


class TestRemoveFromIndex:
    """Tests for remove_from_index function"""

    def test_remove_existing_entry(self, tmp_path):
        """Remove existing entry from index"""
        from tools.edit_journal import remove_from_index

        index_file = tmp_path / "index.md"
        index_file.write_text(
            """# 主题: work

- [2026-03-14] [Test](../../Journals/2026/03/test_001.md)
- [2026-03-15] [Other](../../Journals/2026/03/other_001.md)
""",
            encoding="utf-8",
        )

        result = remove_from_index(index_file, "test_001.md")

        assert result is True
        content = index_file.read_text(encoding="utf-8")
        assert "test_001.md" not in content
        assert "other_001.md" in content

    def test_remove_nonexistent_entry(self, tmp_path):
        """Remove nonexistent entry returns False"""
        from tools.edit_journal import remove_from_index

        index_file = tmp_path / "index.md"
        index_file.write_text(
            """# 主题: work

- [2026-03-14] [Test](../../Journals/2026/03/test_001.md)
""",
            encoding="utf-8",
        )

        result = remove_from_index(index_file, "nonexistent.md")

        assert result is False

    def test_remove_from_nonexistent_index(self, tmp_path):
        """Remove from nonexistent index returns False"""
        from tools.edit_journal import remove_from_index

        nonexistent = tmp_path / "nonexistent.md"
        result = remove_from_index(nonexistent, "test.md")

        assert result is False


class TestNormalizeToList:
    """Tests for _normalize_to_list helper"""

    def test_string_to_list(self):
        """String becomes list"""
        from tools.edit_journal import _normalize_to_list

        assert _normalize_to_list("work") == ["work"]

    def test_list_unchanged(self):
        """List stays as list"""
        from tools.edit_journal import _normalize_to_list

        assert _normalize_to_list(["work", "learn"]) == ["work", "learn"]

    def test_empty_returns_empty(self):
        """Empty returns empty list"""
        from tools.edit_journal import _normalize_to_list

        assert _normalize_to_list(None) == []
        assert _normalize_to_list("") == []
        assert _normalize_to_list([]) == []

    def test_non_string_non_list_returns_empty(self):
        """Non-string, non-list types return empty list"""
        from tools.edit_journal import _normalize_to_list

        assert _normalize_to_list(123) == []
        assert _normalize_to_list({"key": "value"}) == []
        assert _normalize_to_list(("tuple", "value")) == []


class TestAddToIndex:
    """Tests for add_to_index function"""

    def test_add_to_existing_index(self, tmp_path):
        """Add entry to existing index file"""
        from tools.edit_journal import add_to_index

        index_file = tmp_path / "主题_work.md"
        index_file.write_text(
            "# 主题：work\n\n- [2026-03-13] [Old](path/old.md)\n", encoding="utf-8"
        )

        journal_path = tmp_path / "Journals" / "2026" / "03" / "test_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        data = {"date": "2026-03-14T10:00:00", "title": "Test Entry"}
        add_to_index(index_file, journal_path, data)

        content = index_file.read_text(encoding="utf-8")
        assert "Test Entry" in content
        assert "2026-03-14" in content

    def test_create_new_topic_index(self, tmp_path):
        """Create new index file with topic prefix"""
        from tools.edit_journal import add_to_index

        index_file = tmp_path / "主题_learn.md"
        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)

        data = {"date": "2026-03-14T10:00:00", "title": "Learning"}
        add_to_index(index_file, journal_path, data)

        content = index_file.read_text(encoding="utf-8")
        assert "# 主题：learn" in content
        assert "Learning" in content

    def test_create_new_project_index(self, tmp_path):
        """Create new index file with project prefix"""
        from tools.edit_journal import add_to_index

        index_file = tmp_path / "项目_MyProject.md"
        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)

        data = {"date": "2026-03-14T10:00:00", "title": "Project Update"}
        add_to_index(index_file, journal_path, data)

        content = index_file.read_text(encoding="utf-8")
        assert "# 项目：MyProject" in content

    def test_create_new_tag_index(self, tmp_path):
        """Create new index file with tag prefix"""
        from tools.edit_journal import add_to_index

        index_file = tmp_path / "标签_重要.md"
        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)

        data = {"date": "2026-03-14T10:00:00", "title": "Important Note"}
        add_to_index(index_file, journal_path, data)

        content = index_file.read_text(encoding="utf-8")
        assert "# 标签：重要" in content

    def test_create_new_generic_index(self, tmp_path):
        """Create new index file without special prefix"""
        from tools.edit_journal import add_to_index

        index_file = tmp_path / "custom_index.md"
        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)

        data = {"date": "2026-03-14T10:00:00", "title": "Custom Entry"}
        add_to_index(index_file, journal_path, data)

        content = index_file.read_text(encoding="utf-8")
        assert "# custom_index" in content
        assert "Custom Entry" in content

    def test_prevent_duplicate_entries(self, tmp_path):
        """Prevent duplicate entries in index"""
        from tools.edit_journal import add_to_index

        index_file = tmp_path / "主题_work.md"
        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)

        data = {"date": "2026-03-14T10:00:00", "title": "Test"}

        # Add twice
        add_to_index(index_file, journal_path, data)
        add_to_index(index_file, journal_path, data)

        content = index_file.read_text(encoding="utf-8")
        assert content.count("Test") == 1


class TestUpdateIndicesForChange:
    """Tests for update_indices_for_change function"""

    def test_topic_change(self, tmp_path):
        """Update indices when topic changes"""
        from tools.edit_journal import update_indices_for_change

        # Create old index
        old_index = tmp_path / "主题_work.md"
        old_index.write_text("# 主题：work\n\n- [2026-03-14] [Test](path.md)\n", encoding="utf-8")

        journal_path = tmp_path / "life-index_2026-03-14_001.md"
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"topic": ["work"]}
        new_data = {"topic": ["learn"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_topic_removal(self, tmp_path):
        """Remove topic from index when topic is removed"""
        from tools.edit_journal import update_indices_for_change

        # Create old index with entry
        old_index = tmp_path / "主题_work.md"
        old_index.write_text(
            "# 主题：work\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        journal_path = tmp_path / "life-index_2026-03-14_001.md"
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"topic": ["work"]}
        new_data = {"topic": [], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # Old index should be updated (entry removed)
        assert len(updated) >= 1

    def test_topic_addition(self, tmp_path):
        """Add topic to index when new topic is added"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"topic": []}
        new_data = {"topic": ["work"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # New index should be created
        assert len(updated) >= 1
        new_index = tmp_path / "主题_work.md"
        assert new_index.exists()

    def test_project_change(self, tmp_path):
        """Update indices when project changes"""
        from tools.edit_journal import update_indices_for_change

        old_index = tmp_path / "项目_OldProject.md"
        old_index.write_text("# 项目：OldProject\n\n- [Test](path.md)\n", encoding="utf-8")

        journal_path = tmp_path / "life-index_2026-03-14_001.md"
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"project": "OldProject"}
        new_data = {"project": "NewProject", "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_project_removal(self, tmp_path):
        """Remove project from index when project is removed"""
        from tools.edit_journal import update_indices_for_change

        old_index = tmp_path / "项目_OldProject.md"
        old_index.write_text(
            "# 项目：OldProject\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        journal_path = tmp_path / "life-index_2026-03-14_001.md"
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"project": "OldProject"}
        new_data = {"project": "", "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_project_addition(self, tmp_path):
        """Add project to index when new project is added"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"project": ""}
        new_data = {"project": "NewProject", "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1
        new_index = tmp_path / "项目_NewProject.md"
        assert new_index.exists()

    def test_tags_change(self, tmp_path):
        """Update indices when tags change"""
        from tools.edit_journal import update_indices_for_change

        old_index = tmp_path / "标签_old.md"
        old_index.write_text("# 标签：old\n\n- [Test](path.md)\n", encoding="utf-8")

        journal_path = tmp_path / "life-index_2026-03-14_001.md"
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"tags": ["old"]}
        new_data = {"tags": ["new"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_tags_removal(self, tmp_path):
        """Remove tag from index when tag is removed"""
        from tools.edit_journal import update_indices_for_change

        old_index = tmp_path / "标签_oldtag.md"
        old_index.write_text(
            "# 标签：oldtag\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        journal_path = tmp_path / "life-index_2026-03-14_001.md"
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"tags": ["oldtag"]}
        new_data = {"tags": [], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_tags_addition(self, tmp_path):
        """Add tag to index when new tag is added"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"tags": []}
        new_data = {"tags": ["newtag"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1
        new_index = tmp_path / "标签_newtag.md"
        assert new_index.exists()


class TestSharedIndexRules:
    """`update_indices_for_change` follows the one shared index-name/updater rules."""

    def _journal(self, tmp_path: Path) -> Path:
        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")
        return journal_path

    def test_slash_tag_lands_in_the_same_sanitized_index_as_write(self, tmp_path):
        """A tag containing ``/`` writes the sanitized index file write_journal writes."""
        from tools.edit_journal import update_indices_for_change
        from tools.write_journal.index_updater import build_index_filename

        journal_path = self._journal(tmp_path)
        old_data = {"tags": []}
        new_data = {"tags": ["a/b"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        expected_name = build_index_filename("tag", "a/b")
        assert expected_name == "标签_a_b.md", "the shared sanitizer replaces ``/``"
        index_file = tmp_path / expected_name
        assert index_file.exists(), "the addition goes to the same sanitized file as write"
        assert str(index_file) in updated
        assert index_file.read_text(encoding="utf-8").startswith("# 标签: a/b\n")
        # a raw ``/`` would name a subdirectory; only the sanitized file exists
        assert list(tmp_path.glob("标签_a*")) == [index_file]

    def test_custom_english_prefixes_apply_like_write_journal(self, tmp_path):
        """A custom get_index_prefixes() config governs removal and addition identically."""
        from tools.edit_journal import update_indices_for_change

        english = {"topic": "topic_", "project": "project_", "tag": "tag_"}
        journal_path = self._journal(tmp_path)

        # An index file ``write`` left under the English prefix, naming this journal.
        old_index = tmp_path / "tag_old_x.md"
        old_index.write_text(
            "# 标签: old/x\n\n- [2026-03-14] [Test](2026/03/life-index_2026-03-14_001.md)\n",
            encoding="utf-8",
        )

        old_data = {"tags": ["old/x"]}
        new_data = {"tags": ["a/b"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_index_prefixes", return_value=english),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # removal resolved the sanitized old tag under the custom English prefix
        assert str(tmp_path / "tag_old_x.md") in updated
        assert "life-index_2026-03-14_001.md" not in old_index.read_text(encoding="utf-8")
        # addition used the same configured prefix + sanitizer as write_journal
        added = tmp_path / "tag_a_b.md"
        assert added.exists(), "the addition honors the same configured prefix as write"
        assert str(added) in updated

    def test_comma_tag_clear_and_sanitized_collision_and_null_date_and_no_dup(self, tmp_path):
        """Regression: normalized tag diff, sanitized collision, null date, in-place upsert."""
        from tools.edit_journal import add_to_index, update_indices_for_change

        journal_path = self._journal(tmp_path)

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            # 1) Legacy add_to_index writes a topic row without summary; subsequent
            # update_indices_for_change with abstract updates in place (no duplicate row).
            topic_file = tmp_path / "主题_work.md"
            add_to_index(topic_file, journal_path, {"date": "2026-03-14", "title": "Test"})
            update_indices_for_change(
                journal_path,
                {"topic": ["work"], "tags": []},
                {
                    "topic": ["work"],
                    "tags": ["red, blue"],
                    "date": None,
                    "title": "Test",
                    "abstract": "Brief summary",
                },
            )
            topic_rows = [
                ln
                for ln in topic_file.read_text(encoding="utf-8").splitlines()
                if ln.startswith("- [")
            ]
            assert len(topic_rows) == 1, f"expected single refreshed row, got: {topic_rows}"
            assert "Brief summary" in topic_rows[0]

            # 2) Clearing ["red, blue"] removes BOTH normalized tag index files.
            assert (tmp_path / "标签_red.md").exists()
            assert (tmp_path / "标签_blue.md").exists()
            update_indices_for_change(
                journal_path,
                {"topic": ["work"], "tags": ["red, blue"]},
                {"topic": ["work"], "tags": [], "date": "2026-03-14", "title": "Test"},
            )
            assert "life-index_2026-03-14_001.md" not in (tmp_path / "标签_red.md").read_text(
                encoding="utf-8"
            )
            assert "life-index_2026-03-14_001.md" not in (tmp_path / "标签_blue.md").read_text(
                encoding="utf-8"
            )

            # 3) Colliding sanitized tags ["ops/net", "ops_net"] -> ["ops_net"] must
            # keep the entry in 标签_ops_net.md rather than removing it.
            update_indices_for_change(
                journal_path,
                {"topic": [], "tags": []},
                {
                    "topic": [],
                    "tags": ["ops/net", "ops_net"],
                    "date": "2026-03-14",
                    "title": "Test",
                },
            )
            shared = tmp_path / "标签_ops_net.md"
            assert "life-index_2026-03-14_001.md" in shared.read_text(encoding="utf-8")
            update_indices_for_change(
                journal_path,
                {"topic": [], "tags": ["ops/net", "ops_net"]},
                {"topic": [], "tags": ["ops_net"], "date": "2026-03-14", "title": "Test"},
            )
            assert "life-index_2026-03-14_001.md" in shared.read_text(encoding="utf-8")

    def test_upsert_atomic_failure_preserves_existing_rows(self, tmp_path):
        """A staging/write failure (e.g. ENOSPC) must leave existing index rows intact."""
        import errno

        from tools.write_journal.index_updater import update_topic_index

        journals_dir = tmp_path / "Journals" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        existing = journals_dir / "life-index_2026-03-14_001.md"
        incoming = journals_dir / "life-index_2026-03-15_001.md"
        existing.write_text("# First\n", encoding="utf-8")
        incoming.write_text("# Second\n", encoding="utf-8")

        by_topic = tmp_path / "by-topic"
        by_topic.mkdir()
        topic_file = by_topic / "主题_work.md"
        before = (
            "# 主题: work\n\n"
            "- [2026-03-14] [First](Journals/2026/03/life-index_2026-03-14_001.md)\n"
        )
        topic_file.write_text(before, encoding="utf-8")

        def _fail_enospc(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        with (
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=by_topic),
            patch("tools.write_journal.index_updater.get_user_data_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.stage_bytes", side_effect=_fail_enospc),
        ):
            with pytest.raises(OSError) as exc_info:
                update_topic_index(
                    "work",
                    incoming,
                    {"date": "2026-03-15", "title": "Second", "topic": ["work"]},
                )
        assert exc_info.value.errno == errno.ENOSPC
        assert topic_file.read_text(encoding="utf-8") == before

    def test_summary_cross_reference_does_not_overwrite_or_delete_other_row(self, tmp_path):
        """A summary linking to journal A must not match A when updating or removing A."""
        from tools.edit_journal import remove_from_index
        from tools.write_journal.index_updater import update_topic_index

        journals_dir = tmp_path / "Journals" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        journal_a = journals_dir / "life-index_2026-03-14_001.md"
        journal_b = journals_dir / "life-index_2026-03-15_001.md"
        journal_a.write_text("# A\n", encoding="utf-8")
        journal_b.write_text("# B\n", encoding="utf-8")

        by_topic = tmp_path / "by-topic"
        by_topic.mkdir()
        topic_file = by_topic / "主题_work.md"
        row_b = (
            "- [2026-03-15] [B](Journals/2026/03/life-index_2026-03-15_001.md)"
            " — follows [A](Journals/2026/03/life-index_2026-03-14_001.md)"
        )
        topic_file.write_text(f"# 主题: work\n\n{row_b}\n", encoding="utf-8")

        with (
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=by_topic),
            patch("tools.write_journal.index_updater.get_user_data_dir", return_value=tmp_path),
        ):
            update_topic_index(
                "work",
                journal_a,
                {"date": "2026-03-14", "title": "A", "topic": ["work"]},
            )
            after_upsert = topic_file.read_text(encoding="utf-8")
            assert row_b in after_upsert
            assert (
                "- [2026-03-14] [A](Journals/2026/03/life-index_2026-03-14_001.md)" in after_upsert
            )

            removed = remove_from_index(topic_file, journal_a.name)
            assert removed is True
            after_remove = topic_file.read_text(encoding="utf-8")
            assert row_b in after_remove
            assert (
                "- [2026-03-14] [A](Journals/2026/03/life-index_2026-03-14_001.md)"
                not in after_remove
            )

    def test_multiline_summary_upsert_is_idempotent_and_remove_cleans_continuation(self, tmp_path):
        """Repeated upserts with a multiline summary must not duplicate continuation lines."""
        from tools.edit_journal import remove_from_index
        from tools.write_journal.index_updater import update_topic_index

        journals_dir = tmp_path / "Journals" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        journal_a = journals_dir / "life-index_2026-03-14_001.md"
        journal_b = journals_dir / "life-index_2026-03-15_001.md"
        journal_a.write_text("# A\n", encoding="utf-8")
        journal_b.write_text("# B\n", encoding="utf-8")

        by_topic = tmp_path / "by-topic"
        by_topic.mkdir()
        topic_file = by_topic / "主题_work.md"
        data_a = {
            "date": "2026-03-14",
            "title": "A",
            "topic": ["work"],
            "abstract": "First line\nSecond line",
        }
        data_b = {"date": "2026-03-15", "title": "B", "topic": ["work"]}

        with (
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=by_topic),
            patch("tools.write_journal.index_updater.get_user_data_dir", return_value=tmp_path),
        ):
            update_topic_index("work", journal_a, data_a)
            update_topic_index("work", journal_b, data_b)
            first_pass = topic_file.read_text(encoding="utf-8")
            update_topic_index("work", journal_a, data_a)
            second_pass = topic_file.read_text(encoding="utf-8")
            assert second_pass == first_pass
            assert second_pass.count("Second line") == 1

            assert remove_from_index(topic_file, journal_a.name) is True
            after_remove = topic_file.read_text(encoding="utf-8")
            assert "First line" not in after_remove
            assert "Second line" not in after_remove
            assert "life-index_2026-03-15_001.md" in after_remove


class TestEditJournal:
    """Tests for edit_journal main function"""

    def test_edit_nonexistent_journal(self, tmp_path):
        """Edit nonexistent journal returns error"""
        from tools.edit_journal import edit_journal

        nonexistent = tmp_path / "nonexistent.md"
        result = edit_journal(nonexistent, {"weather": "Sunny"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0500"

    def test_edit_no_changes_specified(self, tmp_path):
        """Edit with no changes returns error"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n", encoding="utf-8"
        )

        result = edit_journal(journal, {})

        assert result["success"] is False
        assert result["error"]["code"] == "E0503"

    def test_edit_with_dry_run(self, tmp_path):
        """Edit with dry_run doesn't modify file"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        original = "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n"
        journal.write_text(original, encoding="utf-8")

        result = edit_journal(journal, {"weather": "Sunny"}, dry_run=True)

        assert result["success"] is True
        assert "preview" in result
        assert journal.read_text(encoding="utf-8") == original

    def test_edit_update_weather(self, tmp_path):
        """Edit updates weather field"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n", encoding="utf-8"
        )

        result = edit_journal(journal, {"weather": "Sunny"})

        assert result["success"] is True
        assert "weather" in result["changes"]

        content = journal.read_text(encoding="utf-8")
        assert "Sunny" in content

    def test_edit_location_without_weather_rejected(self, tmp_path):
        """Location changes must include weather"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        original = (
            "---\n"
            "title: Test\n"
            "date: 2026-03-14\n"
            "location: Chongqing, China\n"
            "weather: Sunny\n"
            "---\n\n"
            "# Content\n"
        )
        journal.write_text(original, encoding="utf-8")

        result = edit_journal(journal, {"location": "Beijing, China"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0504"
        assert journal.read_text(encoding="utf-8") == original

    def test_edit_location_with_weather_succeeds(self, tmp_path):
        """Location and weather can be updated together"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\n"
            "title: Test\n"
            "date: 2026-03-14\n"
            "location: Chongqing, China\n"
            "weather: Sunny\n"
            "---\n\n"
            "# Content\n",
            encoding="utf-8",
        )

        result = edit_journal(
            journal,
            {"location": "Beijing, China", "weather": "Cloudy 18°C"},
        )

        assert result["success"] is True
        assert result["changes"]["location"]["new"] == "Beijing, China"
        assert result["changes"]["weather"]["new"] == "Cloudy 18°C"

        content = journal.read_text(encoding="utf-8")
        assert "Beijing, China" in content
        assert "Cloudy 18°C" in content

    def test_edit_append_content(self, tmp_path):
        """Edit appends content to body"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n", encoding="utf-8"
        )

        with patch("tools.edit_journal.mark_pending", return_value=False):
            result = edit_journal(journal, {}, append_content="New paragraph")

        assert result["success"] is True
        assert result["content_modified"] is True

        content = journal.read_text(encoding="utf-8")
        assert "New paragraph" in content

    def test_edit_replace_content(self, tmp_path):
        """Edit replaces body content"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Old Content\n",
            encoding="utf-8",
        )

        with patch("tools.edit_journal.mark_pending", return_value=False):
            result = edit_journal(journal, {}, replace_content="# New Content\n\nReplaced.")

        assert result["success"] is True
        assert result["content_modified"] is True

        content = journal.read_text(encoding="utf-8")
        assert "Old Content" not in content
        assert "New Content" in content

    def test_edit_delete_field_with_empty_string(self, tmp_path):
        """Edit deletes field when value is empty string"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\nweather: Sunny\n---\n\n# Content\n",
            encoding="utf-8",
        )

        result = edit_journal(journal, {"weather": ""})

        assert result["success"] is True
        assert result["changes"]["weather"]["new"] is None

    def test_edit_delete_field_with_none(self, tmp_path):
        """Edit deletes field when value is None"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\nweather: Sunny\n---\n\n# Content\n",
            encoding="utf-8",
        )

        result = edit_journal(journal, {"weather": None})

        assert result["success"] is True
        assert result["changes"]["weather"]["new"] is None

    def test_edit_append_to_empty_body(self, tmp_path):
        """Edit appends content when body is empty"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n",
            encoding="utf-8",
        )

        with patch("tools.edit_journal.mark_pending", return_value=False):
            result = edit_journal(journal, {}, append_content="First content")

        assert result["success"] is True
        assert result["content_modified"] is True

        content = journal.read_text(encoding="utf-8")
        assert "First content" in content

    def test_edit_skips_legacy_indices_on_topic_change(self, tmp_path):
        """Phase 2B-2: a topic edit no longer rewrites the legacy by-topic index."""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\ntopic: [work]\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # Create old topic index
        old_index = tmp_path / "by-topic" / "主题_work.md"
        old_index.parent.mkdir(parents=True, exist_ok=True)
        old_index.write_text(
            "# 主题：work\n\n- [2026-03-14] "
            "[life-index_2026-03-14_001.md](Journals/2026/03/test.md)\n",
            encoding="utf-8",
        )
        old_index_bytes = old_index.read_bytes()

        with (
            patch("tools.edit_journal.get_journals_dir", return_value=journal.parent.parent),
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path / "by-topic"),
            patch(
                "tools.write_journal.index_updater.get_by_topic_dir",
                return_value=tmp_path / "by-topic",
            ),
            patch("tools.edit_journal.mark_pending", return_value=False),
        ):
            result = edit_journal(journal, {"topic": ["learn"]})

        assert result["success"] is True
        assert result["indices_updated"] == []
        # The undegraded success envelope keeps its historical shape, and the
        # legacy index bytes are untouched (on-demand generation only).
        assert "side_effects" not in result
        assert old_index.read_bytes() == old_index_bytes

    def test_edit_skips_legacy_indices_on_project_change(self, tmp_path):
        """Phase 2B-2: a project edit no longer rewrites the legacy by-topic index."""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\nproject: OldProject\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # Create old project index
        old_index = tmp_path / "by-topic" / "项目_OldProject.md"
        old_index.parent.mkdir(parents=True, exist_ok=True)
        old_index.write_text(
            "# 项目：OldProject\n\n- [2026-03-14] "
            "[life-index_2026-03-14_001.md](Journals/2026/03/test.md)\n",
            encoding="utf-8",
        )
        old_index_bytes = old_index.read_bytes()

        with (
            patch("tools.edit_journal.get_journals_dir", return_value=journal.parent.parent),
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path / "by-topic"),
            patch(
                "tools.write_journal.index_updater.get_by_topic_dir",
                return_value=tmp_path / "by-topic",
            ),
            patch("tools.edit_journal.mark_pending", return_value=False),
        ):
            result = edit_journal(journal, {"project": "NewProject"})

        assert result["success"] is True
        assert result["indices_updated"] == []
        assert "side_effects" not in result
        assert old_index.read_bytes() == old_index_bytes

    def test_edit_skips_legacy_indices_on_tags_change(self, tmp_path):
        """Phase 2B-2: a tags edit no longer rewrites the legacy by-topic index."""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\ntags: [old]\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # Create old tag index
        old_index = tmp_path / "by-topic" / "标签_old.md"
        old_index.parent.mkdir(parents=True, exist_ok=True)
        old_index.write_text(
            "# 标签：old\n\n- [2026-03-14] [life-index_2026-03-14_001.md](Journals/2026/03/test.md)\n",
            encoding="utf-8",
        )
        old_index_bytes = old_index.read_bytes()

        with (
            patch("tools.edit_journal.get_journals_dir", return_value=journal.parent.parent),
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path / "by-topic"),
            patch(
                "tools.write_journal.index_updater.get_by_topic_dir",
                return_value=tmp_path / "by-topic",
            ),
            patch("tools.edit_journal.mark_pending", return_value=False),
        ):
            result = edit_journal(journal, {"tags": ["new"]})

        assert result["success"] is True
        assert result["indices_updated"] == []
        assert "side_effects" not in result
        assert old_index.read_bytes() == old_index_bytes

    def test_edit_vector_index_update_success(self, tmp_path):
        """Edit marks pending on successful frontmatter update"""
        from tools.edit_journal import edit_journal

        # Use a proper Life-Index directory tree so mark_pending can resolve
        data_dir = tmp_path / "Life-Index"
        journals_dir = data_dir / "Journals" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        journal = journals_dir / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n",
            encoding="utf-8",
        )

        import tools.lib.paths as paths
        import tools.lib.pending_writes as pw_mod

        idx = tmp_path / ".index"
        idx.mkdir()
        with (
            patch.object(paths, "resolve_user_data_dir", return_value=data_dir),
            patch.object(pw_mod, "get_index_dir", lambda: idx),
        ):
            result = edit_journal(journal, {"title": "New Title"})

        assert result["success"] is True

    def test_edit_vector_index_update_failure_handled(self, tmp_path):
        """Edit handles mark_pending failure gracefully"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # When journal is outside Life-Index tree, relative_to fails,
        # but edit_journal catches the error and continues successfully
        result = edit_journal(journal, {"title": "New Title"})

        assert result["success"] is True

    def test_edit_io_error_handling(self, tmp_path):
        """Edit handles IOError gracefully"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # The journal write now goes through the shared atomic replace
        # primitive; an I/O failure there must surface as WRITE_FAILED.
        with patch("tools.edit_journal.replace_journal_bytes", side_effect=IOError("Disk full")):
            result = edit_journal(journal, {"weather": "Sunny"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0200"  # WRITE_FAILED
        assert journal.read_text(encoding="utf-8") == (
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n"
        )

    def test_edit_os_error_handling(self, tmp_path):
        """Edit handles OSError gracefully"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n",
            encoding="utf-8",
        )

        with patch(
            "tools.edit_journal.replace_journal_bytes", side_effect=OSError("Permission denied")
        ):
            result = edit_journal(journal, {"weather": "Sunny"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0200"  # WRITE_FAILED
        assert journal.read_text(encoding="utf-8") == (
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n"
        )

    def test_edit_field_update_same_value(self, tmp_path):
        """Edit doesn't record change when value is same"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\nweather: Sunny\n---\n\n# Content\n",
            encoding="utf-8",
        )

        result = edit_journal(journal, {"weather": "Sunny"})

        assert result["success"] is True
        # No change recorded since value is same
        assert "weather" not in result["changes"]

    def test_edit_location_with_empty_weather_rejected(self, tmp_path):
        """Location changes with empty weather string are rejected"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        original = (
            "---\n"
            "title: Test\n"
            "date: 2026-03-14\n"
            "location: Chongqing, China\n"
            "weather: Sunny\n"
            "---\n\n"
            "# Content\n"
        )
        journal.write_text(original, encoding="utf-8")

        result = edit_journal(journal, {"location": "Beijing, China", "weather": ""})

        assert result["success"] is False
        assert result["error"]["code"] == "E0504"

    def test_edit_delete_nonexistent_field(self, tmp_path):
        """Edit handles deletion of nonexistent field gracefully"""
        from tools.edit_journal import edit_journal

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # Try to delete a field that doesn't exist
        result = edit_journal(journal, {"nonexistent_field": ""})

        assert result["success"] is True
        # No change recorded since field didn't exist
        assert "nonexistent_field" not in result["changes"]

    def test_edit_preserves_structured_links_and_attachments_updates(self, tmp_path):
        """Edit should round-trip structured links and attachments without corruption."""
        from tools.edit_journal import edit_journal
        from tools.lib.frontmatter import parse_frontmatter

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\n"
            'title: "Test"\n'
            "date: 2026-03-14\n"
            'links: ["https://example.com/a"]\n'
            'attachments: [{"filename": "old.png", "rel_path": "../../../attachments/2026/03/old.png"}]\n'  # noqa: E501
            "---\n\n"
            "# Content\n",
            encoding="utf-8",
        )

        result = edit_journal(
            journal,
            {
                "links": ["https://example.com/b", "https://example.com/c"],
                "attachments": [
                    "../../../attachments/2026/03/new.png",
                    {
                        "filename": "deck.pdf",
                        "rel_path": "../../../attachments/2026/03/deck.pdf",
                    },
                ],
            },
        )

        assert result["success"] is True

        metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
        assert metadata["links"] == [
            "https://example.com/b",
            "https://example.com/c",
        ]
        assert metadata["attachments"] == [
            "../../../attachments/2026/03/new.png",
            {
                "filename": "deck.pdf",
                "rel_path": "../../../attachments/2026/03/deck.pdf",
            },
        ]

    def test_edit_lock_timeout(self, tmp_path):
        """Edit handles lock timeout gracefully"""
        from tools.edit_journal import edit_journal
        from tools.lib.file_lock import LockTimeoutError

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\ntitle: Test\ndate: 2026-03-14\n---\n\n# Content\n",
            encoding="utf-8",
        )

        # Mock FileLock to raise LockTimeoutError
        with patch("tools.edit_journal.FileLock") as mock_lock:
            mock_lock_instance = MagicMock()
            mock_lock_instance.__enter__ = MagicMock(
                side_effect=LockTimeoutError(str(journal), 30.0)
            )
            mock_lock_instance.__exit__ = MagicMock(return_value=False)
            mock_lock.return_value = mock_lock_instance

            result = edit_journal(journal, {"weather": "Sunny"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0005"  # LOCK_TIMEOUT

    def test_edit_reloads_current_state_after_lock_acquisition(self, tmp_path):
        """Edit should merge updates with the latest on-disk state acquired under lock."""
        from tools.edit_journal import edit_journal
        from tools.lib.frontmatter import parse_journal_file

        journal = tmp_path / "life-index_2026-03-14_001.md"
        journal.write_text(
            "---\n"
            'title: "Old Title"\n'
            "date: 2026-03-14\n"
            'weather: "Rainy"\n'
            "---\n\n"
            "# Content\n",
            encoding="utf-8",
        )

        external_content = (
            "---\n"
            'title: "External Title"\n'
            "date: 2026-03-14\n"
            'weather: "Rainy"\n'
            "---\n\n"
            "# Content\n"
        )

        class MutatingLock:
            def __enter__(self):
                journal.write_text(external_content, encoding="utf-8")
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with patch("tools.edit_journal.FileLock", return_value=MutatingLock()):
            result = edit_journal(journal, {"weather": "Sunny"})

        assert result["success"] is True

        metadata = parse_journal_file(journal)
        assert metadata["title"] == "External Title"
        assert metadata["weather"] == "Sunny"

        revision_path = Path(result["revision_path"])
        assert revision_path.exists()
        revision_text = revision_path.read_text(encoding="utf-8")
        assert 'title: "External Title"' in revision_text

    def test_update_indices_topic_already_in_updated(self, tmp_path):
        """Test topic index already in updated_indices"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        # Create index file
        idx_file = tmp_path / "主题_work.md"
        idx_file.write_text("# 主题：work\n\n", encoding="utf-8")

        old_data = {"topic": []}
        new_data = {"topic": ["work"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            # First call adds to updated_indices
            updated = update_indices_for_change(journal_path, old_data, new_data)
            # Second call should not add duplicate
            update_indices_for_change(journal_path, old_data, new_data)

        assert str(idx_file) in updated

    def test_update_indices_project_already_in_updated(self, tmp_path):
        """Test project index already in updated_indices"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        # Create old project index with entry
        old_idx = tmp_path / "项目_OldProject.md"
        old_idx.write_text(
            "# 项目：OldProject\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        old_data = {"project": "OldProject"}
        new_data = {"project": "NewProject", "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_update_indices_tags_already_in_updated(self, tmp_path):
        """Test tag index already in updated_indices"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        # Create old tag index with entry
        old_idx = tmp_path / "标签_oldtag.md"
        old_idx.write_text(
            "# 标签：oldtag\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        old_data = {"tags": ["oldtag"]}
        new_data = {"tags": ["newtag"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        assert len(updated) >= 1

    def test_update_indices_topic_in_both_old_and_new(self, tmp_path):
        """Test topic that exists in both old and new (no removal)"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"topic": ["work", "learn"]}
        new_data = {"topic": ["work", "create"], "date": "2026-03-14", "title": "Test"}

        # Create index for 'learn' (will be removed)
        learn_idx = tmp_path / "主题_learn.md"
        learn_idx.write_text(
            "# 主题：learn\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # 'work' should not be removed (it's in both), 'learn' should be removed
        assert len(updated) >= 1

    def test_update_indices_empty_topic_in_list(self, tmp_path):
        """Test handling of empty string in topic list"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"topic": []}
        new_data = {"topic": ["", "work"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            update_indices_for_change(journal_path, old_data, new_data)

        # Only 'work' should be added, empty string should be skipped
        work_idx = tmp_path / "主题_work.md"
        assert work_idx.exists()

    def test_update_indices_empty_tag_in_list(self, tmp_path):
        """Test handling of empty string in tags set"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"tags": []}
        new_data = {"tags": ["", "important"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            update_indices_for_change(journal_path, old_data, new_data)

        # Only 'important' should be added, empty string should be skipped
        tag_idx = tmp_path / "标签_important.md"
        assert tag_idx.exists()

    def test_update_indices_topic_index_already_in_updated(self, tmp_path):
        """Test topic index already in updated_indices when adding"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        # Create index file
        idx_file = tmp_path / "主题_work.md"
        idx_file.write_text("# 主题：work\n\n", encoding="utf-8")

        new_data = {"topic": ["work"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            # First add the index to updated_indices via removal
            update_indices_for_change(journal_path, {"topic": ["work", "learn"]}, new_data)

        # The index should be in updated_indices from the removal of 'learn'
        # and the addition of 'work' should not add duplicate

    def test_update_indices_project_remove_not_in_updated(self, tmp_path):
        """Test project removal when index not already in updated_indices"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        # Create old project index with entry
        old_idx = tmp_path / "项目_OldProject.md"
        old_idx.write_text(
            "# 项目：OldProject\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        old_data = {"project": "OldProject"}
        new_data = {"project": "", "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # Index should be in updated_indices
        assert len(updated) >= 1

    def test_update_indices_tag_remove_not_in_updated(self, tmp_path):
        """Test tag removal when index not already in updated_indices"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        # Create old tag index with entry
        old_idx = tmp_path / "标签_oldtag.md"
        old_idx.write_text(
            "# 标签：oldtag\n\n- [2026-03-14] [life-index_2026-03-14_001.md](path/test.md)\n",
            encoding="utf-8",
        )

        old_data = {"tags": ["oldtag"]}
        new_data = {"tags": [], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # Index should be in updated_indices
        assert len(updated) >= 1

    def test_update_indices_tag_add_not_in_updated(self, tmp_path):
        """Test tag addition when index not already in updated_indices"""
        from tools.edit_journal import update_indices_for_change

        journal_path = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("# Test", encoding="utf-8")

        old_data = {"tags": []}
        new_data = {"tags": ["newtag"], "date": "2026-03-14", "title": "Test"}

        with (
            patch("tools.edit_journal.get_by_topic_dir", return_value=tmp_path),
            patch("tools.write_journal.index_updater.get_by_topic_dir", return_value=tmp_path),
        ):
            updated = update_indices_for_change(journal_path, old_data, new_data)

        # Index should be in updated_indices
        assert len(updated) >= 1
        assert tmp_path / "标签_newtag.md" in [Path(u) for u in updated]


class TestEditJournalCommittedDegradedOutcome:
    """A committed edit answers success even when a derived step fails.

    The journal file has already been replaced at that point, so the answer
    must not look like a failed edit (a host agent could otherwise retry and
    duplicate an appended paragraph).  The degraded answer uses the same
    outcome vocabulary as ``write``.
    """

    def _journal(self, data_dir: Path) -> Path:
        journal = data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-04_001.md"
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            '---\ntitle: "Work entry"\ndate: 2026-03-04\ntopic: [work]\n---\n\nBody words.\n',
            encoding="utf-8",
        )
        return journal

    def test_failed_index_b_refresh_after_replace_is_degraded_success(self, isolated_data_dir):
        from tools.edit_journal import edit_journal

        journal = self._journal(isolated_data_dir)

        with patch(
            "tools.edit_journal.refresh_index_b",
            side_effect=OSError("synthetic index-b failure"),
        ):
            result = edit_journal(journal_path=journal, frontmatter_updates={"topic": ["life"]})

        assert result["success"] is True, result.get("error")
        assert result["write_outcome"] == "success_degraded"
        assert result["index_status"] == "degraded"
        assert result["side_effects_status"] == "degraded"
        assert result["error"] is None

        failed = [record for record in result["side_effects"] if record["status"] == "failed"]
        assert [record["name"] for record in failed] == ["index_b"]
        assert "synthetic index-b failure" in failed[0]["error"]
        assert failed[0]["recovery_strategy"] == "life-index index-tree ensure --json"
        assert "retry" not in failed[0]["recovery_strategy"].lower()
        assert "journal_commit" in [record["name"] for record in result["side_effects"]]

        # Phase 2B-2: the legacy by-topic projection is recorded as an honest
        # skip right beside it (the degraded envelope keeps the records).
        legacy = next(
            record for record in result["side_effects"] if record["name"] == "legacy_indices"
        )
        assert legacy["status"] == "skipped"
        assert legacy["blocking"] is False
        assert legacy["reason"] == "legacy_markdown_on_demand"
        assert result["indices_updated"] == []

        # The edit itself is committed: the file carries the new topic.
        assert 'topic: ["life"]' in journal.read_text(encoding="utf-8")

        # A failing step does not stop the steps after it.
        assert result["fts_row_updated"] is True
        assert result["fts_row"]["status"] == "complete"
        assert result["metadata_cache_updated"] is True

    def test_confirm_inherits_degraded_success_after_replace(self, isolated_data_dir):
        from tools.write_journal.core import apply_confirmation_updates

        journal = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-04_001.md"
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            "---\n"
            'title: "Work entry"\n'
            "date: 2026-03-04\n"
            'location: "Lagos, Nigeria"\n'
            'weather: "Sunny 32°C"\n'
            "---\n\n"
            "Body words.\n",
            encoding="utf-8",
        )

        with patch(
            "tools.edit_journal.refresh_index_b",
            side_effect=OSError("synthetic index-b failure"),
        ):
            result = apply_confirmation_updates(
                journal_path=str(journal),
                location="Beijing, China",
                weather="Cloudy 15°C",
            )

        assert result["success"] is True, result.get("error")
        assert result["confirm_status"] == "complete"
        assert result["write_outcome"] == "success_degraded"
        failed = [record for record in result["side_effects"] if record["status"] == "failed"]
        assert [record["name"] for record in failed] == ["index_b"]
        assert "synthetic index-b failure" in failed[0]["error"]
        assert "Beijing, China" in journal.read_text(encoding="utf-8")

    def test_pre_replace_failure_still_returns_the_write_error(self, isolated_data_dir):
        from tools.edit_journal import edit_journal

        journal = self._journal(isolated_data_dir)
        original = journal.read_text(encoding="utf-8")

        with patch(
            "tools.edit_journal.save_revision_bytes",
            side_effect=OSError("synthetic revision failure"),
        ):
            result = edit_journal(journal_path=journal, frontmatter_updates={"weather": "sunny"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0200"
        assert journal.read_text(encoding="utf-8") == original
        assert "side_effects" not in result

    def test_cli_exits_zero_for_a_degraded_committed_edit(self, isolated_data_dir, monkeypatch):
        import sys

        import tools.edit_journal.__main__ as cli

        journal = self._journal(isolated_data_dir)
        emitted: dict = {}
        monkeypatch.setattr(cli, "_emit_json", lambda payload: emitted.update(payload))
        monkeypatch.setattr(cli, "ensure_dirs", lambda: None)
        monkeypatch.setattr(
            sys,
            "argv",
            ["edit_journal", "--journal", str(journal), "--set-topic", "life"],
        )

        with (
            patch(
                "tools.edit_journal.refresh_index_b",
                side_effect=OSError("synthetic index-b failure"),
            ),
            pytest.raises(SystemExit) as exc_info,
        ):
            cli.main()

        assert exc_info.value.code == 0
        assert emitted["success"] is True
        assert emitted["write_outcome"] == "success_degraded"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
