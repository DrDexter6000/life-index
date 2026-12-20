"""Unit tests: trajectory mood extraction and L2 subprocess hygiene.

The mood extractor must faithfully report explicit frontmatter ``mood``
entries in their original language, and must never fabricate English mood
labels from emojis or body substrings. The L2 adapter must not pass the
deprecated ``--no-semantic`` flag and must detach ``stdin`` so child
processes cannot inherit a stdio JSON-RPC pipe.
"""

from __future__ import annotations

import subprocess
from typing import Any

from tools.trajectory.data_provider import fetch_journals_via_l2
from tools.trajectory.extractors.mood import extract_mood


class TestExtractMoodFrontmatter:
    def test_preserves_chinese_moods_verbatim(self):
        metadata = {"mood": ["踏实", "开心"]}
        assert extract_mood(metadata, "今天很满足 😊") == ["踏实", "开心"]

    def test_preserves_english_moods_verbatim(self):
        metadata = {"mood": ["happy", "stressed"]}
        assert extract_mood(metadata, "warmup walk") == ["happy", "stressed"]

    def test_single_string_mood_is_extracted(self):
        assert extract_mood({"mood": "踏实"}, "") == ["踏实"]

    def test_deduplicates_while_preserving_order(self):
        metadata = {"mood": ["开心", "踏实", "开心", "  踏实 ", "兴奋"]}
        assert extract_mood(metadata, "") == ["开心", "踏实", "兴奋"]

    def test_missing_mood_returns_empty(self):
        assert extract_mood({"title": "no mood here"}, "happy 😊") == []

    def test_empty_list_mood_returns_empty(self):
        assert extract_mood({"mood": []}, "") == []

    def test_blank_string_mood_returns_empty(self):
        assert extract_mood({"mood": "   "}, "") == []

    def test_non_string_items_are_skipped(self):
        assert extract_mood({"mood": ["开心", 42, None, "平静"]}, "") == ["开心", "平静"]


class TestExtractMoodNeverFabricates:
    def test_emojis_do_not_become_english_moods(self):
        for emoji in ("🎉", "😰", "😊"):
            assert extract_mood({}, f"moodless body {emoji} ") == []

    def test_body_substrings_do_not_become_english_moods(self):
        for word in ("warmup", "happy", "stressed"):
            assert extract_mood({}, f"Feeling great during {word}.") == []

    def test_frontmatter_mood_is_not_augmented_from_body(self):
        metadata = {"mood": ["踏实"]}
        assert extract_mood(metadata, "I felt happy and stressed 😰") == ["踏实"]


def _fake_run_recording(captured: dict[str, Any]) -> Any:
    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout='{"merged_results": []}',
            stderr="",
        )

    return fake_run


class TestFetchJournalsViaL2Subprocess:
    def test_omits_deprecated_flag_and_detaches_stdin(self, monkeypatch):
        captured: dict[str, Any] = {}
        monkeypatch.setattr(
            "tools.trajectory.data_provider.subprocess.run",
            _fake_run_recording(captured),
        )

        entries = fetch_journals_via_l2("2025-01", "2025-03")

        assert entries == []
        assert "--no-semantic" not in captured["cmd"]
        assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
        assert captured["kwargs"]["encoding"] == "utf-8"

    def test_targets_search_cli_with_expanded_date_range(self, monkeypatch):
        captured: dict[str, Any] = {}
        monkeypatch.setattr(
            "tools.trajectory.data_provider.subprocess.run",
            _fake_run_recording(captured),
        )

        fetch_journals_via_l2("2025-01", "2025-03")

        cmd = captured["cmd"]
        assert cmd[1:3] == ["-m", "tools"]
        assert "search" in cmd
        assert cmd[cmd.index("--date-from") + 1] == "2025-01-01"
        assert cmd[cmd.index("--date-to") + 1] == "2025-03-31"

    def test_nonzero_child_exit_returns_no_entries(self, monkeypatch):
        def failing_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="boom")

        monkeypatch.setattr("tools.trajectory.data_provider.subprocess.run", failing_run)

        assert fetch_journals_via_l2("2025-01", "2025-03") == []
