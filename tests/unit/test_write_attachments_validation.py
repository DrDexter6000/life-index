#!/usr/bin/env python3
"""
Unit tests: write_journal fail-closed ``attachments`` input validation (E0001).

Contract under test (pre-v1.7.0):
1. A malformed ``attachments`` input is refused with E0001 at the write
   input boundary — before weather lookup, enrichment, locking, URL
   downloads, or staging — on BOTH the real write and ``--dry-run``,
   leaving zero journal files and zero attachment files.
2. Shape rules: the container must be a list; string items must be
   non-blank and not a directory; object items must carry exactly one of
   ``source_path``/``source_url`` (a ``"path"`` key is named as the
   offender); optional metadata is typed.
3. Shape errors are distinct from save-first per-item attachment failures:
   a valid ``source_path`` that does not exist on disk still commits the
   journal and reports a per-item failure instead of an E0001 refusal.
4. ``--dry-run`` with a valid ``source_url`` must not leave downloaded
   bytes in the real archive attachments directory.
5. A directory that still reaches the attachment processor is recorded as
   a visible per-item failure, never silently skipped.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.write_journal import attachments as attachment_ops
from tools.write_journal.__main__ import _WRITE_EPILOG, main
from tools.write_journal.core import write_journal


@pytest.fixture
def write_env(tmp_path, monkeypatch):
    """Per-test Life Index data directory: every write lands inside tmp_path."""
    data_dir = tmp_path / "Life-Index"
    journals_dir = data_dir / "Journals"
    cache_dir = data_dir / ".cache"
    index_dir = data_dir / ".index"
    attachments_dir = data_dir / "attachments"
    for directory in (journals_dir, cache_dir, index_dir, attachments_dir):
        directory.mkdir(parents=True)
    lock_path = cache_dir / "journals.lock"
    lock_path.touch()
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    return {
        "data_dir": data_dir,
        "journals_dir": journals_dir,
        "attachments_dir": attachments_dir,
        "lock_path": lock_path,
    }


def _run_write(data: dict, write_env: dict, dry_run: bool = False) -> dict:
    """Run write_journal with the standard hermetic patch stack."""
    with patch("tools.write_journal.core.get_journals_dir", return_value=write_env["journals_dir"]):
        with patch(
            "tools.write_journal.core.get_journals_lock_path",
            return_value=write_env["lock_path"],
        ):
            with patch("tools.write_journal.core.get_year_month", return_value=(2026, 3)):
                with patch("tools.write_journal.core.get_next_sequence", return_value=1):
                    with patch(
                        "tools.write_journal.core.query_weather_for_location",
                        return_value="Sunny 25°C",
                    ):
                        with patch(
                            "tools.write_journal.core.update_topic_index",
                            return_value=[],
                        ):
                            with patch(
                                "tools.write_journal.core.update_project_index",
                                return_value=None,
                            ):
                                with patch(
                                    "tools.write_journal.core.update_tag_indices",
                                    return_value=[],
                                ):
                                    with patch(
                                        "tools.write_journal.core.update_monthly_abstract",
                                        return_value="abstract.md",
                                    ):
                                        with patch("tools.write_journal.core.mark_pending"):
                                            return write_journal(data, dry_run=dry_run)


def _assert_no_journal_or_attachment_files(write_env: dict) -> None:
    """The strongest zero-side-effect evidence: no file exists in either tree."""
    archived_files = [
        path.relative_to(write_env["data_dir"])
        for path in sorted(write_env["journals_dir"].rglob("*"))
        + sorted(write_env["attachments_dir"].rglob("*"))
        if path.is_file()
    ]
    assert archived_files == []


def _refusal_details(result: dict) -> dict:
    assert result["success"] is False
    error = result["error"]
    assert error["code"] == "E0001"
    return error["details"]


def _source_file(tmp_path: Path) -> Path:
    source = tmp_path / "report.pdf"
    source.write_bytes(b"%PDF-fake")
    return source


class TestAttachmentShapeRefusals:
    """Malformed attachments items are refused with E0001 before any write."""

    def test_path_key_rejected_on_real_write_and_dry_run(self, write_env):
        """The historical ``path`` key is named as the offender, on both paths."""
        for dry_run in (False, True):
            result = write_journal(
                {"title": "T", "content": "C", "attachments": [{"path": "x.txt"}]},
                dry_run=dry_run,
            )
            details = _refusal_details(result)
            assert details["field"] == "attachments[0].source_path"
            assert details["offending_key"] == "path"
            message = result["error"]["message"]
            assert 'requires "source_path"' in message
            assert '"path" is not supported; use "source_path"' in message
            assert "side_effects" not in result
            _assert_no_journal_or_attachment_files(write_env)

    def test_both_source_path_and_source_url_rejected(self, write_env):
        result = write_journal(
            {
                "title": "T",
                "content": "C",
                "attachments": [
                    {
                        "source_path": "a.txt",
                        "source_url": "https://example.com/a.txt",
                    }
                ],
            }
        )
        details = _refusal_details(result)
        assert details["field"] == "attachments[0]"
        assert "ambiguous" in result["error"]["message"]
        assert "not both" in result["error"]["message"]
        _assert_no_journal_or_attachment_files(write_env)

    def test_blank_string_item_rejected(self, write_env):
        for blank in ("", "   "):
            result = write_journal({"title": "T", "content": "C", "attachments": [blank]})
            details = _refusal_details(result)
            assert details["field"] == "attachments[0]"
            _assert_no_journal_or_attachment_files(write_env)

    def test_empty_dict_rejected(self, write_env):
        result = write_journal({"title": "T", "content": "C", "attachments": [{}]})
        details = _refusal_details(result)
        assert details["field"] == "attachments[0].source_path"
        assert "offending_key" not in details
        _assert_no_journal_or_attachment_files(write_env)

    def test_non_list_container_rejected(self, write_env):
        for container in ({"source_path": "a.txt"}, "a.txt", 3):
            result = write_journal({"title": "T", "content": "C", "attachments": container})
            details = _refusal_details(result)
            assert details["field"] == "attachments"
            _assert_no_journal_or_attachment_files(write_env)

    def test_none_attachments_is_ignored_not_rejected(self, write_env):
        """``attachments: null`` means "no attachments", like an absent key."""
        result = write_journal({"title": "T", "content": "C", "attachments": None}, dry_run=True)
        assert result["success"] is True

    def test_string_item_directory_rejected(self, write_env, tmp_path):
        target_dir = tmp_path / "a-directory"
        target_dir.mkdir()
        result = write_journal({"title": "T", "content": "C", "attachments": [str(target_dir)]})
        details = _refusal_details(result)
        assert details["field"] == "attachments[0]"
        assert "directory, not a file" in result["error"]["message"]
        _assert_no_journal_or_attachment_files(write_env)

    def test_dict_source_path_directory_rejected(self, write_env, tmp_path):
        target_dir = tmp_path / "b-directory"
        target_dir.mkdir()
        result = write_journal(
            {
                "title": "T",
                "content": "C",
                "attachments": [{"source_path": str(target_dir)}],
            }
        )
        details = _refusal_details(result)
        assert details["field"] == "attachments[0].source_path"
        assert "directory, not a file" in result["error"]["message"]
        _assert_no_journal_or_attachment_files(write_env)

    def test_other_item_types_rejected(self, write_env):
        for bad_item in (None, 42, True, ["a.txt"]):
            result = write_journal({"title": "T", "content": "C", "attachments": [bad_item]})
            details = _refusal_details(result)
            assert details["field"] == "attachments[0]"
            _assert_no_journal_or_attachment_files(write_env)

    def test_non_string_or_blank_key_values_rejected(self, write_env):
        for key in ("source_path", "source_url"):
            for bad_value in (None, 123, "", "  "):
                result = write_journal(
                    {
                        "title": "T",
                        "content": "C",
                        "attachments": [{key: bad_value}],
                    }
                )
                details = _refusal_details(result)
                assert details["field"] == f"attachments[0].{key}"
                _assert_no_journal_or_attachment_files(write_env)

    def test_typed_optional_metadata_enforced(self, write_env):
        cases = (
            ({"source_path": "a.txt", "description": 3}, "attachments[0].description"),
            (
                {"source_path": "a.txt", "content_type": 5},
                "attachments[0].content_type",
            ),
            ({"source_path": "a.txt", "size": "big"}, "attachments[0].size"),
            ({"source_path": "a.txt", "size": True}, "attachments[0].size"),
        )
        for item, expected_field in cases:
            result = write_journal({"title": "T", "content": "C", "attachments": [item]})
            details = _refusal_details(result)
            assert details["field"] == expected_field
            _assert_no_journal_or_attachment_files(write_env)

    def test_mixed_valid_and_malformed_batch_leaves_zero_files(self, write_env, tmp_path):
        """One malformed item poisons the whole batch: the valid one is not staged."""
        source = _source_file(tmp_path)
        result = write_journal(
            {
                "title": "T",
                "content": "C",
                "attachments": [{"source_path": str(source)}, {"path": "oops.txt"}],
            }
        )
        _refusal_details(result)
        assert "side_effects" not in result
        _assert_no_journal_or_attachment_files(write_env)
        assert source.is_file()

    def test_auto_detected_paths_do_not_mask_invalid_explicit_item(self, write_env, tmp_path):
        """A detectable content path cannot rescue a malformed explicit item."""
        source = _source_file(tmp_path)
        result = write_journal(
            {
                "title": "T",
                "content": f"日志附件：{source}",
                "attachments": [{"path": "oops.txt"}],
            }
        )
        details = _refusal_details(result)
        assert details["offending_key"] == "path"
        _assert_no_journal_or_attachment_files(write_env)


class TestSaveFirstPerItemFailures:
    """Shape-valid items keep the save-first per-item failure semantics."""

    def test_valid_missing_file_is_per_item_failure_not_e0001(self, write_env):
        """A source_path that does not exist still commits the journal."""
        result = _run_write(
            {
                "date": "2026-03-14",
                "title": "Save First",
                "content": "Body.",
                "topic": ["work"],
                "attachments": [{"source_path": "Z:/definitely/missing.txt"}],
            },
            write_env,
        )
        assert result["success"] is True
        assert result["write_outcome"] == "success_degraded"
        assert result["attachments_failed_count"] == 1
        assert result["error"] is None
        assert any(
            record["name"] == "journal_commit" and record["status"] == "complete"
            for record in result["side_effects"]
        )
        failed = result["attachments_processed"][0]
        assert failed["error"]
        committed = Path(result["journal_path"])
        assert committed.is_file()

    def test_empty_attachments_list_is_valid(self, write_env):
        result = _run_write(
            {
                "date": "2026-03-14",
                "title": "Empty List",
                "content": "Body.",
                "topic": ["work"],
                "attachments": [],
            },
            write_env,
            dry_run=True,
        )
        assert result["success"] is True
        assert result["attachments_failed_count"] == 0


class TestDryRunUrlDownloadIsolation:
    def test_dry_run_valid_source_url_leaves_no_stray_files_in_real_archive(
        self, write_env, monkeypatch
    ):
        """Preview downloads are transient: the real archive gains zero files."""
        downloaded: dict = {}

        async def fake_download(url, target_dir, date_str=None, timeout=30.0):
            dated = Path(target_dir) / "2026" / "03"
            dated.mkdir(parents=True, exist_ok=True)
            target = dated / "photo.jpg"
            target.write_bytes(b"fake-image-bytes")
            downloaded["target_dir"] = str(target_dir)
            return {
                "success": True,
                "path": str(target),
                "filename": "photo.jpg",
                "size": 16,
            }

        monkeypatch.setattr(
            "tools.write_journal.attachments.download_attachment_from_url", fake_download
        )
        result = _run_write(
            {
                "date": "2026-03-14",
                "title": "Preview Download",
                "content": "Body.",
                "topic": ["work"],
                "attachments": [{"source_url": "https://example.com/photo.jpg"}],
            },
            write_env,
            dry_run=True,
        )
        assert result["success"] is True
        assert result["write_outcome"] == "success"
        entry = result["attachments_processed"][0]
        assert entry["filename"] == "photo.jpg"
        assert "attachments/2026/03" in entry["rel_path"]
        assert entry["dry_run_preview"] is True
        assert result["attachments_failed_count"] == 0
        # Dry-run preview performs zero network downloads and writes zero files.
        assert downloaded == {}
        _assert_no_journal_or_attachment_files(write_env)


class TestProcessorDirectoryFailures:
    def test_processor_records_visible_failure_for_directory(self, write_env):
        """A directory that still reaches the processor is a per-item failure."""
        target_dir = write_env["data_dir"] / "some-directory"
        target_dir.mkdir()
        processed = attachment_ops.process_attachments([str(target_dir)], "2026-03-14", True)
        assert len(processed) == 1
        assert processed[0].get("error")
        assert "目录" in processed[0]["error"]
        assert processed[0]["filename"].startswith("[目录不支持:")


class TestHelpAndSchemaDocumentAttachmentKeys:
    def test_write_help_documents_attachment_object_keys(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["tools.write_journal", "write", "--help"])
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 0
        output = capsys.readouterr().out
        assert '"source_path"' in output
        assert '"source_url"' in output
        assert '"content_type"' in output
        assert '"size"' in output
        assert '"path" is not supported; use "source_path"' in output
        assert "--compact" in output

    def test_epilog_names_the_rejected_path_key(self):
        assert '"path" is not supported' in _WRITE_EPILOG
        assert '{"source_path": "<path>", "description": "..."}' in _WRITE_EPILOG
        assert '{"source_url": "<url>", "description":' in _WRITE_EPILOG

    def test_schema_documents_attachment_object_keys(self):
        schema_path = Path(__file__).parents[2] / "tools" / "write_journal" / "schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        attachments_schema = schema["parameters"]["properties"]["attachments"]
        assert attachments_schema["type"] == "array"
        dumped = json.dumps(attachments_schema, ensure_ascii=False)
        assert '"source_path"' in dumped
        assert '"source_url"' in dumped
        assert "exactly one" in dumped
        assert "E0001" in dumped
