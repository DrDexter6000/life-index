#!/usr/bin/env python3
"""
Unit tests for tools/backup/__init__.py
"""

import hashlib
import json
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tools.backup import (
    calculate_file_hash,
    load_backup_manifest,
    save_backup_manifest,
    create_backup,
    list_backups,
    restore_backup,
)


class TestCalculateFileHash:
    """Tests for calculate_file_hash function"""

    def test_calculate_hash_success(self, tmp_path):
        """Test successful hash calculation"""
        test_file = tmp_path / "test.txt"
        test_content = b"Hello, World!"
        test_file.write_bytes(test_content)

        result = calculate_file_hash(test_file)

        # Verify hash matches expected MD5
        expected = hashlib.md5(test_content).hexdigest()
        assert result == expected

    def test_calculate_hash_empty_file(self, tmp_path):
        """Test hash of empty file"""
        test_file = tmp_path / "empty.txt"
        test_file.touch()

        result = calculate_file_hash(test_file)

        expected = hashlib.md5(b"").hexdigest()
        assert result == expected

    def test_calculate_hash_file_not_found(self, tmp_path):
        """Test hash of non-existent file returns empty string"""
        non_existent = tmp_path / "nonexistent.txt"

        result = calculate_file_hash(non_existent)

        assert result == ""

    def test_calculate_hash_large_file(self, tmp_path):
        """Test hash of file larger than chunk size"""
        test_file = tmp_path / "large.bin"
        # Create file larger than 4096 bytes (chunk size)
        test_content = b"x" * 10000
        test_file.write_bytes(test_content)

        result = calculate_file_hash(test_file)

        expected = hashlib.md5(test_content).hexdigest()
        assert result == expected


class TestLoadBackupManifest:
    """Tests for load_backup_manifest function"""

    def test_load_existing_manifest(self, tmp_path):
        """Test loading an existing manifest file"""
        manifest_path = tmp_path / ".life-index-backup-manifest.json"
        manifest_data = {
            "backups": [{"timestamp": "20260320_120000", "type": "full"}],
            "files": {"test.txt": {"hash": "abc123"}},
        }
        manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")

        result = load_backup_manifest(tmp_path)

        assert result == manifest_data

    def test_load_nonexistent_manifest(self, tmp_path):
        """Test loading when manifest doesn't exist"""
        result = load_backup_manifest(tmp_path)

        assert result == {"backups": [], "files": {}}

    def test_load_invalid_json(self, tmp_path):
        """Test loading when manifest has invalid JSON"""
        manifest_path = tmp_path / ".life-index-backup-manifest.json"
        manifest_path.write_text("not valid json", encoding="utf-8")

        result = load_backup_manifest(tmp_path)

        assert result == {"backups": [], "files": {}}


class TestSaveBackupManifest:
    """Tests for save_backup_manifest function"""

    def test_save_manifest_success(self, tmp_path):
        """Test saving manifest successfully"""
        manifest_data = {
            "backups": [{"timestamp": "20260320_120000"}],
            "files": {"test.txt": {"hash": "abc123"}},
        }

        save_backup_manifest(tmp_path, manifest_data)

        manifest_path = tmp_path / ".life-index-backup-manifest.json"
        assert manifest_path.exists()
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert loaded == manifest_data

    def test_save_manifest_creates_file(self, tmp_path):
        """Test that save creates the manifest file"""
        manifest_data = {"backups": [], "files": {}}

        save_backup_manifest(tmp_path, manifest_data)

        manifest_path = tmp_path / ".life-index-backup-manifest.json"
        assert manifest_path.exists()

    def test_save_manifest_io_error(self, tmp_path):
        """Test saving manifest when IOError occurs (lines 66-67)"""
        manifest_data = {"backups": [], "files": {}}
        # Create a read-only directory to trigger IOError
        with patch("builtins.open", side_effect=IOError("Permission denied")):
            # Should not raise, just log error
            save_backup_manifest(tmp_path, manifest_data)

        # Verify function completed without raising
        assert True


class TestCreateBackup:
    """Tests for create_backup function"""

    @pytest.fixture(autouse=True)
    def _isolate_user_data_root(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        owned_root = tmp_path / "unit-user-data"
        owned_root.mkdir()
        monkeypatch.setattr("tools.backup.get_user_data_dir", lambda: owned_root)

    @patch("tools.backup.get_journals_dir")
    @patch("tools.backup.get_by_topic_dir")
    @patch("tools.backup.get_attachments_dir")
    def test_unit_source_roots_ignore_ambient_session_entity_graph(
        self,
        mock_attach: MagicMock,
        mock_topic: MagicMock,
        mock_journals: MagicMock,
        tmp_path: Path,
    ) -> None:
        from tools.lib.paths import get_user_data_dir

        mock_journals.exists.return_value = False
        mock_topic.exists.return_value = False
        mock_attach.exists.return_value = False
        ambient_graph = get_user_data_dir() / "entity_graph.yaml"
        previous_bytes = ambient_graph.read_bytes() if ambient_graph.exists() else None
        ambient_graph.write_text("entities: []\n", encoding="utf-8")
        try:
            result = create_backup(str(tmp_path / "backup"), dry_run=True)
        finally:
            if previous_bytes is None:
                ambient_graph.unlink(missing_ok=True)
            else:
                ambient_graph.write_bytes(previous_bytes)

        assert result["success"] is True
        assert result["files_backed_up"] == 0

    @patch("tools.backup.get_journals_dir")
    @patch("tools.backup.get_by_topic_dir")
    @patch("tools.backup.get_attachments_dir")
    def test_create_backup_dry_run(self, mock_attach, mock_topic, mock_journals, tmp_path):
        """Test backup in dry-run mode"""
        # Setup mock directories
        mock_journals.exists.return_value = False
        mock_topic.exists.return_value = False
        mock_attach.exists.return_value = False

        result = create_backup(str(tmp_path), dry_run=True)

        assert result["success"] is True
        assert result["files_backed_up"] == 0
        assert result["files_skipped"] == 0

    @patch("tools.backup.get_journals_dir")
    @patch("tools.backup.get_by_topic_dir")
    @patch("tools.backup.get_attachments_dir")
    def test_create_backup_full_mode(self, mock_attach, mock_topic, mock_journals, tmp_path):
        """Test full backup mode"""
        # Setup mock directories as non-existent
        mock_journals.exists.return_value = False
        mock_topic.exists.return_value = False
        mock_attach.exists.return_value = False

        result = create_backup(str(tmp_path), full=True, dry_run=True)

        assert result["success"] is True

    @patch("tools.backup.get_journals_dir")
    @patch("tools.backup.get_by_topic_dir")
    @patch("tools.backup.get_attachments_dir")
    def test_create_backup_with_exclude_patterns(
        self, mock_attach, mock_topic, mock_journals, tmp_path
    ):
        """Test backup with custom exclude patterns"""
        mock_journals.exists.return_value = False
        mock_topic.exists.return_value = False
        mock_attach.exists.return_value = False

        result = create_backup(
            str(tmp_path),
            dry_run=True,
            exclude_patterns=["*.log", "temp_*"],
        )

        assert result["success"] is True

    def test_create_backup_actual_files(self, tmp_path):
        """Test backup with actual files (lines 107, 113, 143-180)"""
        # Create real source directories with files
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("---\ntitle: Test\n---\nContent", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        # Patch config to use our temp directories
        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            result = create_backup(str(backup_dest), dry_run=False)

        assert result["success"] is True
        assert result["files_backed_up"] >= 1
        assert result["backup_path"] != ""
        assert result["manifest_path"] != ""

    def test_create_backup_excludes_matching_files(self, tmp_path):
        """Test should_exclude function (lines 132-135)"""
        # Create source with files that should be excluded
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()

        # Regular file
        regular_file = journals_src / "2026" / "03" / "regular.md"
        regular_file.write_text("content", encoding="utf-8")

        # Excluded by the caller pattern ".tmp" (the historical substring rule).
        tmp_file = journals_src / "2026" / "03" / "test.tmp"
        tmp_file.write_text("temp content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        # Use custom exclude pattern that will match via substring
        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            result = create_backup(str(backup_dest), dry_run=False, exclude_patterns=[".tmp"])

        # Only regular file should be backed up, .tmp excluded
        assert result["files_backed_up"] == 1

    def test_create_backup_incremental_skips_unchanged(self, tmp_path):
        """Test incremental backup skips unchanged files (lines 158-162)"""
        # Create source directory
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("unchanged content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            # First backup
            result1 = create_backup(str(backup_dest), dry_run=False)
            assert result1["files_backed_up"] == 1
            assert result1["files_skipped"] == 0

            # Second backup (incremental) - file unchanged
            result2 = create_backup(str(backup_dest), dry_run=False, full=False)
            assert result2["files_skipped"] >= 1  # Should skip unchanged file

    def test_create_backup_incremental_with_changed_file(self, tmp_path):
        """Test incremental backup copies changed files (line 160->164)"""
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("original content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            # First backup
            result1 = create_backup(str(backup_dest), dry_run=False)
            assert result1["files_backed_up"] == 1

            # Modify the file
            test_file.write_text("modified content", encoding="utf-8")

            # Second backup (incremental) - file changed
            result2 = create_backup(str(backup_dest), dry_run=False, full=False)
            assert result2["files_backed_up"] >= 1  # Should backup changed file

    def test_create_backup_dry_run_with_files(self, tmp_path):
        """Test dry_run mode with actual files (lines 144->147, 164->168)"""
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            result = create_backup(str(backup_dest), dry_run=True)

        # In dry_run mode, files should be counted but not copied
        assert result["files_backed_up"] >= 1
        # No backup directory should be created
        assert not (backup_dest / "life-index-backup").exists()

    def test_create_backup_saves_manifest_with_records(self, tmp_path):
        """Test saving manifest with backup records (lines 194-206)"""
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            create_backup(str(backup_dest), dry_run=False)

        # Verify manifest was saved with backup record
        manifest_path = backup_dest / ".life-index-backup-manifest.json"
        assert manifest_path.exists()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert len(manifest["backups"]) == 1
        assert manifest["backups"][0]["type"] == "incremental"
        assert manifest["backups"][0]["files_backed_up"] == 1

    def test_create_backup_manifest_without_backups_key(self, tmp_path):
        """Test manifest initialization when 'backups' key is missing (line 202)"""
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"
        backup_dest.mkdir()

        # Create a manifest without 'backups' key
        manifest_path = backup_dest / ".life-index-backup-manifest.json"
        manifest_path.write_text('{"files": {}}', encoding="utf-8")

        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
        ):
            create_backup(str(backup_dest), dry_run=False)

        # Verify manifest was updated with backups key
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert "backups" in manifest
        assert len(manifest["backups"]) == 1

    def test_create_backup_error_handling(self, tmp_path):
        """Test error handling in backup_directory (lines 177-180)"""
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()
        (journals_src / "2026").mkdir()
        (journals_src / "2026" / "03").mkdir()
        test_file = journals_src / "2026" / "03" / "test.md"
        test_file.write_text("content", encoding="utf-8")

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        with (
            patch("tools.backup.get_journals_dir", return_value=journals_src),
            patch("tools.backup.get_by_topic_dir", return_value=by_topic_src),
            patch("tools.backup.get_attachments_dir", return_value=attachments_src),
            patch("tools.backup.shutil.copy2", side_effect=IOError("Disk full")),
        ):
            result = create_backup(str(backup_dest), dry_run=False)

        assert len(result["errors"]) > 0
        assert "Disk full" in result["errors"][0]

    def test_create_backup_outer_error_handling(self, tmp_path):
        """Test outer error handling in create_backup (lines 215-218)"""
        journals_src = tmp_path / "Journals"
        journals_src.mkdir()

        by_topic_src = tmp_path / "by-topic"
        by_topic_src.mkdir()

        attachments_src = tmp_path / "attachments"
        attachments_src.mkdir()

        backup_dest = tmp_path / "backup_dest"

        # Make Path.mkdir raise an error
        def raise_oserror(self, *args, **kwargs):
            raise OSError("System error")

        with patch.object(Path, "mkdir", raise_oserror):
            result = create_backup(str(backup_dest), dry_run=False)

        assert result["success"] is False
        assert len(result["errors"]) > 0
        assert "System error" in result["errors"][0]

    def test_restore_backup_outer_error_handling(self, tmp_path):
        """Test outer error handling in restore_backup (lines 286-289)"""
        backup_dir = tmp_path / "backup"
        backup_dir.mkdir()

        dest_dir = tmp_path / "restore_dest"
        dest_dir.mkdir()

        # Mock Path.exists to raise error
        with patch("pathlib.Path.exists", side_effect=OSError("System error")):
            result = restore_backup(str(backup_dir), dest_path=str(dest_dir), dry_run=False)

        assert result["success"] is False
        assert len(result["errors"]) > 0


class TestBackupExclusionRelativeToSourceRoot:
    """Exclusion is based on source-relative paths, never absolute location."""

    @staticmethod
    def _write_archive(root: Path) -> None:
        journal = root / "Journals" / "2026" / "03" / "life-index_2026-03-20_001.md"
        journal.parent.mkdir(parents=True)
        journal.write_text("---\ntitle: Keep\n---\nbody\n", encoding="utf-8")
        attachment = root / "attachments" / "2026" / "03" / "evidence.bin"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"evidence")
        topic = root / "by-topic" / "topic_work.md"
        topic.parent.mkdir(parents=True)
        topic.write_text("index\n", encoding="utf-8")
        (root / "entity_graph.yaml").write_text("entities: []\n", encoding="utf-8")

    @staticmethod
    def _activate(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr("tools.backup.get_user_data_dir", lambda: root)
        monkeypatch.setattr("tools.backup.get_journals_dir", lambda: root / "Journals")
        monkeypatch.setattr("tools.backup.get_by_topic_dir", lambda: root / "by-topic")
        monkeypatch.setattr("tools.backup.get_attachments_dir", lambda: root / "attachments")

    @staticmethod
    def _backup_files(result: dict) -> list[str]:
        backup_root = Path(str(result["backup_path"]))
        return sorted(
            path.relative_to(backup_root).as_posix()
            for path in backup_root.rglob("*")
            if path.is_file()
        )

    @pytest.mark.parametrize("full", [True, False], ids=["full", "incremental"])
    @pytest.mark.parametrize(
        "cache_parent", [".cache", "x.cache-old"], ids=["dot-cache", "cache-old"]
    )
    def test_absolute_source_location_does_not_change_backup(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, full: bool, cache_parent: str
    ) -> None:
        neutral_root = tmp_path / "neutral" / "data"
        cached_root = tmp_path / cache_parent / "data"
        self._write_archive(neutral_root)
        self._write_archive(cached_root)

        self._activate(monkeypatch, neutral_root)
        neutral = create_backup(str(tmp_path / "neutral-backups"), full=full)
        self._activate(monkeypatch, cached_root)
        cached = create_backup(str(tmp_path / "cached-backups"), full=full)

        assert neutral["success"] is True
        assert cached["success"] is True
        assert neutral["files_backed_up"] == cached["files_backed_up"] == 4
        assert neutral["files_skipped"] == cached["files_skipped"] == 0
        assert neutral["files_excluded"] == cached["files_excluded"] == 0
        assert self._backup_files(neutral) == self._backup_files(cached)

    def test_builtin_exclusions_use_relative_path_components(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        root = tmp_path / "neutral-data"
        self._write_archive(root)
        journals_month = root / "Journals" / "2026" / "03"
        cache_dir = journals_month / ".cache"
        cache_dir.mkdir()
        (cache_dir / "cached.md").write_text("cache\n", encoding="utf-8")
        (journals_month / "draft.tmp").write_text("tmp\n", encoding="utf-8")
        (journals_month / ".life-index-backup-manifest.json").write_text("{}\n", encoding="utf-8")
        self._activate(monkeypatch, root)

        result = create_backup(str(tmp_path / "backups"))

        assert result["success"] is True
        assert result["files_backed_up"] == 5
        assert result["files_excluded"] == 2
        backed_up = self._backup_files(result)
        assert "Journals/2026/03/life-index_2026-03-20_001.md" in backed_up
        # A `.tmp` file under a source root is canonical source like any other:
        # no built-in rule drops it.
        assert "Journals/2026/03/draft.tmp" in backed_up
        assert "Journals/2026/03/.life-index-backup-manifest.json" not in backed_up
        assert all(".cache" not in path.split("/") for path in backed_up)

    def test_full_backup_keeps_tmp_named_files_and_agrees_with_its_inventory(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A leftover or user-named `.tmp` file must not fail or thin a full backup."""
        root = tmp_path / "neutral-data"
        self._write_archive(root)
        (root / "Journals" / "2026" / "03" / "life-index_2026-03-20_002.tmp").write_text(
            "half written\n", encoding="utf-8"
        )
        (root / "attachments").mkdir(exist_ok=True)
        (root / "attachments" / "scan.tmp").write_bytes(b"an attachment named .tmp")
        self._activate(monkeypatch, root)

        result = create_backup(str(tmp_path / "backups"), full=True)

        assert result["success"] is True, result["errors"]
        assert result["files_excluded"] == 0
        backed_up = self._backup_files(result)
        assert "Journals/2026/03/life-index_2026-03-20_002.tmp" in backed_up
        assert "attachments/scan.tmp" in backed_up

    def test_caller_patterns_match_relative_path_globs_and_substrings(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        root = tmp_path / "neutral-data"
        self._write_archive(root)
        journals_month = root / "Journals" / "2026" / "03"
        (journals_month / "debug.log").write_text("log\n", encoding="utf-8")
        (journals_month / "temp_note.md").write_text("temp\n", encoding="utf-8")
        self._activate(monkeypatch, root)

        result = create_backup(str(tmp_path / "backups"), exclude_patterns=["*.log", "temp_"])

        assert result["success"] is True
        assert result["files_backed_up"] == 4
        assert result["files_excluded"] == 2
        backed_up = self._backup_files(result)
        assert "Journals/2026/03/debug.log" not in backed_up
        assert "Journals/2026/03/temp_note.md" not in backed_up

    def test_caller_pattern_does_not_match_absolute_source_location(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        root = tmp_path / "private-root" / "data"
        self._write_archive(root)
        self._activate(monkeypatch, root)

        result = create_backup(str(tmp_path / "backups"), exclude_patterns=["private-root"])

        assert result["success"] is True
        assert result["files_backed_up"] == 4
        assert result["files_excluded"] == 0

    def test_full_backup_refusal_does_not_depend_on_absolute_location(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        excluded_name = "life-index_2026-03-20_001.md"
        outcomes = {}
        for label, parent in (
            ("neutral", None),
            ("dot-cache", ".cache"),
            ("cache-old", "x.cache-old"),
        ):
            root = tmp_path / parent / "data" if parent else tmp_path / "neutral" / "data"
            self._write_archive(root)
            self._activate(monkeypatch, root)

            refused = create_backup(
                str(tmp_path / f"{label}-refused"),
                full=True,
                exclude_patterns=[excluded_name],
            )
            allowed = create_backup(
                str(tmp_path / f"{label}-allowed"),
                full=True,
                exclude_patterns=[".cache"],
            )

            assert refused["success"] is False
            assert any(
                excluded_name in error and "canonical" in error.lower()
                for error in refused["errors"]
            )
            assert refused["recovery_manifest_path"] == ""
            assert allowed["success"] is True
            assert allowed["files_backed_up"] == 4
            assert allowed["files_excluded"] == 0

            outcomes[label] = (
                refused["success"],
                tuple(refused["errors"]),
                allowed["success"],
                allowed["files_backed_up"],
            )

        assert outcomes["dot-cache"] == outcomes["neutral"]
        assert outcomes["cache-old"] == outcomes["neutral"]

    @pytest.mark.parametrize("scenario", ["builtin", "caller"])
    def test_all_sources_excluded_is_not_plain_success(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scenario: str
    ) -> None:
        root = tmp_path / "data"
        if scenario == "builtin":
            cached_journal = root / "Journals" / ".cache" / "draft.md"
            cached_journal.parent.mkdir(parents=True)
            cached_journal.write_text("cached\n", encoding="utf-8")
            cache_file = root / "attachments" / ".cache" / "hidden.bin"
            cache_file.parent.mkdir(parents=True)
            cache_file.write_bytes(b"hidden")
            exclude_patterns = None
            expected_excluded = 2
        else:
            self._write_archive(root)
            exclude_patterns = ["*"]
            expected_excluded = 4
        self._activate(monkeypatch, root)

        result = create_backup(str(tmp_path / "backups"), exclude_patterns=exclude_patterns)

        assert result["success"] is False
        assert result["files_backed_up"] == 0
        assert result["files_skipped"] == 0
        assert result["files_excluded"] == expected_excluded
        assert any(
            "excluded" in error.lower() and str(expected_excluded) in error
            for error in result["errors"]
        )

    def test_empty_source_still_succeeds_with_zero_excluded(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        root = tmp_path / "empty-data"
        root.mkdir()
        self._activate(monkeypatch, root)

        result = create_backup(str(tmp_path / "backups"))

        assert result["success"] is True
        assert result["files_backed_up"] == 0
        assert result["files_excluded"] == 0
        assert result["errors"] == []


class TestListBackups:
    """Tests for list_backups function"""

    def test_list_backups_empty(self, tmp_path):
        """list_backups should return empty list when manifest missing"""
        result = list_backups(tmp_path)

        assert result == []

    def test_list_backups_with_records(self, tmp_path):
        """list_backups should return backup records from manifest"""
        manifest_path = tmp_path / ".life-index-backup-manifest.json"
        manifest_data = {
            "backups": [
                {"timestamp": "20260320_120000", "type": "full"},
                {"timestamp": "20260320_130000", "type": "incremental"},
            ],
            "files": {},
        }
        manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")

        result = list_backups(tmp_path)

        assert len(result) == 2
        assert result[0]["type"] == "full"
        assert result[1]["type"] == "incremental"


class TestRestoreBackup:
    """Tests for restore_backup function"""

    def test_restore_backup_missing_directory(self, tmp_path):
        """restore_backup should report missing backup directory"""
        result = restore_backup(str(tmp_path / "missing"), dry_run=False)

        assert result["success"] is False
        assert result["files_restored"] == 0
        assert result["errors"]

    def test_restore_backup_with_files(self, tmp_path):
        """restore_backup should copy files from Journals/by-topic/attachments"""
        backup_dir = tmp_path / "backup"
        journals_dir = backup_dir / "Journals" / "2026" / "03"
        topic_dir = backup_dir / "by-topic"
        attachments_dir = backup_dir / "attachments" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        topic_dir.mkdir(parents=True)
        attachments_dir.mkdir(parents=True)

        (journals_dir / "life-index_2026-03-20_001.md").write_text("journal", encoding="utf-8")
        (topic_dir / "主题_work.md").write_text("index", encoding="utf-8")
        (attachments_dir / "img.png").write_text("attachment", encoding="utf-8")

        dest_dir = tmp_path / "restored"

        result = restore_backup(str(backup_dir), dest_path=str(dest_dir), dry_run=False)

        assert result["success"] is True
        assert result["files_restored"] == 3
        assert (dest_dir / "Journals" / "2026" / "03" / "life-index_2026-03-20_001.md").exists()
        assert (dest_dir / "by-topic" / "主题_work.md").exists()
        assert (dest_dir / "attachments" / "2026" / "03" / "img.png").exists()

    def test_restore_backup_dry_run_counts_without_copying(self, tmp_path):
        """restore_backup dry run should count files without creating output"""
        backup_dir = tmp_path / "backup"
        journals_dir = backup_dir / "Journals" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        (journals_dir / "life-index_2026-03-20_001.md").write_text("journal", encoding="utf-8")

        dest_dir = tmp_path / "restored"
        result = restore_backup(str(backup_dir), dest_path=str(dest_dir), dry_run=True)

        assert result["success"] is True
        assert result["files_restored"] == 1
        assert not dest_dir.exists()

    def test_restore_backup_file_copy_error(self, tmp_path):
        """restore_backup should collect per-file copy errors"""
        backup_dir = tmp_path / "backup"
        journals_dir = backup_dir / "Journals" / "2026" / "03"
        journals_dir.mkdir(parents=True)
        source_file = journals_dir / "life-index_2026-03-20_001.md"
        source_file.write_text("journal", encoding="utf-8")

        dest_dir = tmp_path / "restored"

        with patch("tools.backup.shutil.copy2", side_effect=IOError("copy failed")):
            result = restore_backup(str(backup_dir), dest_path=str(dest_dir), dry_run=False)

        assert result["success"] is False
        assert result["files_restored"] == 0
        assert any("copy failed" in err for err in result["errors"])


def test_save_backup_manifest_interrupted_replace_preserves_prior_bytes(monkeypatch, tmp_path):
    from tools import backup as backup_module

    manifest_path = tmp_path / ".life-index-backup-manifest.json"
    prior_bytes = b'{"backups":[{"path":"prior"}],"files":{"prior":{"hash":"abc"}}}\n'
    manifest_path.write_bytes(prior_bytes)

    def fail_catalog_replace(source: Path, target: Path) -> Path:
        if Path(target) == manifest_path:
            raise OSError("injected catalog replace interruption")
        return source

    monkeypatch.setattr(backup_module.Path, "replace", fail_catalog_replace)
    result = save_backup_manifest(
        tmp_path,
        {"backups": [{"path": "new"}], "files": {"new": {"hash": "def"}}},
    )

    assert result is False
    assert manifest_path.read_bytes() == prior_bytes
    assert list(tmp_path.glob(".life-index-backup-manifest.json*.tmp")) == []


def test_manifest_path_identity_policy_is_filesystem_aware():
    from tools import backup as backup_module

    validate_identities = backup_module._validate_manifest_path_identities
    case_variants = ["attachments/Case.bin", "attachments/case.bin"]

    validate_identities(case_variants, destination_case_sensitive=True)
    with pytest.raises(ValueError, match="duplicate"):
        validate_identities(
            ["attachments/exact.bin", "attachments/exact.bin"],
            destination_case_sensitive=True,
        )
    with pytest.raises(ValueError, match="case"):
        validate_identities(case_variants, destination_case_sensitive=False)


def test_inventory_creation_and_validation_share_artifact_path_policy(monkeypatch, tmp_path):
    from tools import backup as backup_module

    real_policy = backup_module._artifact_path_policy
    calls = []

    def tracking_policy(path):
        calls.append(path)
        return real_policy(path)

    monkeypatch.setattr(backup_module, "_artifact_path_policy", tracking_policy)
    journal = tmp_path / "Journals" / "2026" / "07" / "case.md"
    journal.parent.mkdir(parents=True)
    journal.write_text("journal", encoding="utf-8")
    inventory = backup_module._canonical_source_inventory(tmp_path)
    assert "Journals/2026/07/case.md" in inventory

    artifact_file = tmp_path / "artifact.bin"
    artifact_file.write_bytes(b"artifact")
    record = backup_module._artifact_record(
        path="attachments/artifact.bin",
        file_path=artifact_file,
    )
    backup_module._validate_recovery_artifact(record)

    assert calls.count("Journals/2026/07/case.md") == 1
    assert calls.count("attachments/artifact.bin") == 2
    policy = real_policy("entity_graph.yaml")
    assert policy.classification == "canonical_source"
    assert policy.included is True
    assert policy.canonical_required is True


def test_backup_after_digest_rewrite_copies_digest_and_stored_revision(isolated_data_dir):
    """A backup made after a digest rewrite carries the digest and its revision.

    Read-only product contract check: nothing here changes backup code. The
    ``.revisions/`` directory under a month folder is copied like any other
    journal-tree file.
    """
    from tests.unit.digest_test_support import (
        FRAGMENT_A_ID,
        fragment_content,
        marker,
        write_fragment,
        write_payload,
    )
    from tools.backup import create_backup
    from tools.digest.prepare import prepare_day
    from tools.digest.write import write_digest

    day = "2026-03-07"
    write_fragment(
        isolated_data_dir,
        wall_day=day,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{day}T09:15:00", text="the words"
        ),
    )
    body = f"> the words {marker(FRAGMENT_A_ID)}\n"
    first = write_digest(write_payload(prepare_day(day), body))
    assert first["success"] is True, first
    rewritten = write_digest(write_payload(prepare_day(day), body + "\nA later paragraph.\n"))
    assert rewritten["success"] is True, rewritten
    assert rewritten["revision"] == 2

    result = create_backup(str(isolated_data_dir.parent / "backup"), full=True)
    assert result["success"] is True, result
    backup_root = Path(result["backup_path"])

    digest_source = isolated_data_dir / "Journals" / "2026" / "03" / f"digest_{day}.md"
    revision_source = (
        isolated_data_dir / "Journals" / "2026" / "03" / ".revisions" / f"digest_{day}.rev1.md"
    )
    assert digest_source.is_file() and revision_source.is_file()

    digest_copy = backup_root / "Journals" / "2026" / "03" / f"digest_{day}.md"
    revision_copy = (
        backup_root / "Journals" / "2026" / "03" / ".revisions" / f"digest_{day}.rev1.md"
    )
    assert digest_copy.is_file(), "a backup made after a digest write must carry the digest"
    assert revision_copy.is_file(), "a backup must carry the stored digest revision"
    assert digest_copy.read_bytes() == digest_source.read_bytes()
    assert revision_copy.read_bytes() == revision_source.read_bytes()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_user_profile_backup_and_recovery(isolated_data_dir, tmp_path):
    dest = tmp_path / "backups"
    revisions = isolated_data_dir / ".revisions"
    revisions.mkdir()
    paths = ["user_profile.md", ".revisions/user_profile.rev1.abc123def456.md"]
    for path in paths:
        (isolated_data_dir / path).write_bytes(path.encode())
    for path in paths:
        denied = create_backup(str(dest), full=True, exclude_patterns=[path])
        assert not denied["success"]
    backup = create_backup(str(dest), full=True)
    assert backup["success"], backup["errors"]
    restored = tmp_path / "restored"
    result = restore_backup(backup["backup_path"], str(restored))
    assert result["restore_mode"] == "manifest_verified" and result["success"]
    for path in paths:
        assert (restored / path).read_bytes() == path.encode()
    (isolated_data_dir / "user_profile.md").write_bytes(b"changed")
    incremental = create_backup(str(dest))
    assert incremental["success"]
    assert (Path(incremental["backup_path"]) / "user_profile.md").read_bytes() == b"changed"


def test_full_backup_and_restore_preserves_trash_maintenance_quarantine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "data"
    root.mkdir()
    archive_rel = ".trash/maintenance/orphan-attachments/attachments/2026/03/orphan.bin"
    manifest_rel = f"{archive_rel}.manifest.json"
    temp_rel = (
        ".trash/maintenance/orphan-attachments/attachments/2026/03/" ".orphan.bin.manifest.json.tmp"
    )
    content = b"quarantined unique bytes\x00\xff"
    manifest_payload = {
        "schema_version": "m33.maintenance_archive_manifest.v0",
        "status": "archived",
        "issue_id": "attachments.orphan_attachment_candidate:attachments/2026/03/orphan.bin",
        "category": "orphan-attachments",
        "original_path": "attachments/2026/03/orphan.bin",
        "archive_path": archive_rel,
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "archived_at": "2026-03-07T00:00:00+00:00",
        "historical_revision_refs": [],
    }
    for rel, data in (
        (archive_rel, content),
        (manifest_rel, json.dumps(manifest_payload, indent=2).encode("utf-8")),
        (temp_rel, b"staging temp must be skipped"),
    ):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    monkeypatch.setattr("tools.backup.get_user_data_dir", lambda: root)
    monkeypatch.setattr("tools.backup.get_journals_dir", lambda: root / "Journals")
    monkeypatch.setattr("tools.backup.get_by_topic_dir", lambda: root / "by-topic")
    monkeypatch.setattr("tools.backup.get_attachments_dir", lambda: root / "attachments")

    backup_dest = tmp_path / "backups"
    result = create_backup(str(backup_dest), full=True)
    assert result["success"] is True, result["errors"]
    assert result["files_backed_up"] == 2
    assert result["files_excluded"] == 0
    backup_root = Path(result["backup_path"])
    assert (backup_root / archive_rel).read_bytes() == content
    assert (backup_root / manifest_rel).read_bytes() == (root / manifest_rel).read_bytes()
    assert not (backup_root / temp_rel).exists()

    recovery_manifest = json.loads(
        (backup_root / ".life-index-recovery-manifest.json").read_text(encoding="utf-8")
    )
    artifacts = {artifact["path"]: artifact for artifact in recovery_manifest["artifacts"]}
    assert set(artifacts) == {archive_rel, manifest_rel}
    for rel in (archive_rel, manifest_rel):
        assert artifacts[rel]["classification"] == "canonical_source"
        assert artifacts[rel]["included"] is True

    refused = create_backup(
        str(tmp_path / "refused-backups"),
        full=True,
        exclude_patterns=["orphan.bin"],
    )
    assert refused["success"] is False
    assert any("Canonical source cannot be excluded" in error for error in refused["errors"])

    restored = tmp_path / "restored"
    restore_result = restore_backup(result["backup_path"], str(restored))
    assert restore_result["success"] is True, restore_result["errors"]
    assert restore_result["restore_mode"] == "manifest_verified"
    assert restore_result["recovery_manifest_verified"] is True
    assert restore_result["files_restored"] == 2
    assert (restored / archive_rel).read_bytes() == content
    assert (restored / manifest_rel).read_bytes() == (root / manifest_rel).read_bytes()
    assert not (restored / temp_rel).exists()
