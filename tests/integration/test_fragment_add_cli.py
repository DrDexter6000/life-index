#!/usr/bin/env python3
"""Integration tests for the `life-index fragment add` CLI surface.

Drives the real CLI through subprocesses against a temporary
LIFE_INDEX_DATA_DIR: the three input forms (`--data`, `--data-file`,
`--data -`), exit codes, immediate searchability, `journal get` read-back,
`verify` / `health --data-audit` cleanliness, and the two-real-process
concurrency guarantee for the dedupe key (one file on disk).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPRESSED = "2026-11-12T15:02:10+01:00"


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    data = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data))
    return data


def _run_cli(data_dir: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        input=stdin,
        env=env,
    )


def _fragment_add(data_dir: Path, payload: dict, *extra: str) -> subprocess.CompletedProcess:
    return _run_cli(
        data_dir, "fragment", "add", "--data", json.dumps(payload, ensure_ascii=False), *extra
    )


def _fragment_files(data_dir: Path) -> list[Path]:
    journals = data_dir / "Journals"
    if not journals.exists():
        return []
    return sorted(p for p in journals.rglob("life-index_*.md") if p.is_file())


class TestInputForms:
    def test_data_flag(self, data_dir):
        result = _fragment_add(data_dir, {"text": "命令行表格式的原话", "expressed_at": EXPRESSED})
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert payload["success"] is True
        assert payload["deduplicated"] is False
        assert len(_fragment_files(data_dir)) == 1

    def test_data_file_flag(self, data_dir, tmp_path):
        payload_file = tmp_path / "fragment.json"
        payload_file.write_text(
            json.dumps({"text": "文件形式的原话", "expressed_at": EXPRESSED}, ensure_ascii=False),
            encoding="utf-8",
        )
        result = _run_cli(data_dir, "fragment", "add", "--data-file", str(payload_file))
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["success"] is True

    def test_data_dash_reads_stdin(self, data_dir):
        result = _run_cli(
            data_dir,
            "fragment",
            "add",
            "--data",
            "-",
            stdin=json.dumps({"text": "标准输入的原话", "expressed_at": EXPRESSED}),
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["success"] is True

    def test_invalid_json_exits_nonzero_with_error_envelope(self, data_dir):
        result = _run_cli(data_dir, "fragment", "add", "--data", "{not json")
        assert result.returncode == 1
        payload = json.loads(result.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "E0001"

    def test_missing_payload_exits_nonzero(self, data_dir):
        result = _run_cli(data_dir, "fragment", "add")
        assert result.returncode != 0

    def test_error_envelope_exits_one(self, data_dir):
        result = _fragment_add(data_dir, {"text": "x", "title": "会被拒绝"})
        assert result.returncode == 1
        payload = json.loads(result.stdout)
        assert payload["error"]["code"] == "E0001"
        assert _fragment_files(data_dir) == []


class TestImmediateRetrieval:
    def test_search_and_journal_get_right_after_add(self, data_dir):
        added = _fragment_add(data_dir, {"text": "江边看鹭的傍晚", "expressed_at": EXPRESSED})
        assert added.returncode == 0
        rel_path = json.loads(added.stdout)["rel_path"]

        search = _run_cli(data_dir, "search", "--query", "看鹭", "--level", "3")
        assert search.returncode == 0, search.stderr
        results = json.loads(search.stdout)
        assert any(
            item.get("rel_path") == rel_path
            and item.get("kind") == "fragment"
            and item.get("display_label")
            for item in results.get("merged_results", [])
        )

        got = _run_cli(data_dir, "journal", "get", "--path", rel_path)
        assert got.returncode == 0, got.stderr
        entry = json.loads(got.stdout)
        assert entry["data"]["content"] == "江边看鹭的傍晚"
        assert entry["data"]["metadata"]["kind"] == "fragment"

    def test_verify_and_health_data_audit_stay_clean(self, data_dir, tmp_path):
        attachment = tmp_path / "note.txt"
        attachment.write_bytes("attachment-bytes".encode("utf-8"))
        added = _fragment_add(
            data_dir,
            {
                "text": "带附件的碎片",
                "expressed_at": EXPRESSED,
                "attachments": [{"source_path": str(attachment)}],
            },
        )
        assert added.returncode == 0, added.stderr

        verified = _run_cli(data_dir, "verify", "--json")
        assert verified.returncode == 0, verified.stdout + verified.stderr
        assert json.loads(verified.stdout)["success"] is True

        health = _run_cli(data_dir, "health", "--data-audit")
        assert health.returncode == 0, health.stdout + health.stderr
        audit = json.loads(health.stdout)
        assert audit["success"] is True
        # Allowed pre-existing audit facts, identical for `write`:
        # - the layout domain only reports a missing/stale Index B (Phase 2B:
        #   the legacy Markdown indexes are on-demand exports and their
        #   absence is no finding; a fragment write refreshes Index B, so it
        #   stays quiet here);
        # - a fresh data dir has no backup manifest.
        # Nothing may implicate the fragment itself.
        rel_path = json.loads(added.stdout)["rel_path"]
        allowed = (
            "layout.stale_index_b",
            "backup.",
            "attachments.orphan_attachment_candidate",
        )
        for issue in audit["data"]["issues_preview"]:
            issue_text = json.dumps(issue, ensure_ascii=False)
            assert rel_path not in issue_text, issue_text
            assert issue["issue_id"].startswith(allowed), issue_text


class TestConcurrentSameKeyProcesses:
    def test_two_real_processes_same_key_yield_one_file(self, data_dir):
        """Two concurrent `fragment add` processes with the same dedupe key.

        Both hold the same journals lock in turn; the second one's file-authority
        dedupe scan sees the first one's fragment. Exactly one file lands on
        disk and both invocations succeed (one stored, one deduplicated).
        """
        payload = json.dumps(
            {
                "text": "并发写入的同一句话",
                "expressed_at": EXPRESSED,
                "source": {"channel": "race", "message_id": "race-mid-1"},
            },
            ensure_ascii=False,
        )
        env = dict(os.environ)
        env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
        env.setdefault("PYTHONIOENCODING", "utf-8")

        processes = [
            subprocess.Popen(
                [sys.executable, "-m", "tools", "fragment", "add", "--data", payload],
                cwd=str(PROJECT_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=env,
            )
            for _ in range(2)
        ]
        outputs = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=180)
            outputs.append((process.returncode, stdout, stderr))

        for returncode, stdout, stderr in outputs:
            assert returncode == 0, f"exit={returncode}\nstdout={stdout}\nstderr={stderr}"

        results = [json.loads(stdout) for _code, stdout, _stderr in outputs]
        assert sorted(r["deduplicated"] for r in results) == [False, True]
        assert len({r["id"] for r in results}) == 1
        files = _fragment_files(data_dir)
        assert len(files) == 1, f"expected exactly one fragment, found: {files}"


class TestCompactOutput:
    """`--compact` leans a healthy write out and never hides a failure."""

    def test_healthy_write_emits_the_lean_envelope(self, data_dir):
        result = _fragment_add(
            data_dir,
            {"text": "精简回包的中文原话", "date": "2026-05-15", "expressed_at": EXPRESSED},
            "--compact",
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert set(payload.keys()) == {
            "success",
            "id",
            "rel_path",
            "date",
            "expressed_at",
            "ingested_at",
            "deduplicated",
            "write_outcome",
            "index_status",
            "stored_text",
            "attachments",
        }
        assert payload["success"] is True
        assert payload["write_outcome"] == "success"
        assert payload["deduplicated"] is False
        assert payload["date"] == "2026-05-15"
        # The stored text echo confirms the Chinese words were not mangled.
        assert payload["stored_text"] == "精简回包的中文原话"
        assert payload["attachments"] == []

    def test_healthy_write_with_photo_carries_attachment_exif(self, data_dir, tmp_path):
        from PIL import Image

        photo = tmp_path / "compact.jpg"
        exif = Image.Exif()
        exif[272] = "iPhone 15 Pro"
        exif.get_ifd(0x8769)[36867] = "2026:09:08 18:45:00"
        exif.get_ifd(0x8769)[0x9011] = "+08:00"
        Image.new("RGB", (8, 8)).save(photo, format="JPEG", exif=exif.tobytes())

        result = _fragment_add(
            data_dir,
            {
                "text": "带照片的精简回包",
                "date": "2026-09-08",
                "attachments": [{"source_path": str(photo)}],
            },
            "--compact",
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert set(payload.keys()) == {
            "success",
            "id",
            "rel_path",
            "date",
            "expressed_at",
            "ingested_at",
            "deduplicated",
            "write_outcome",
            "index_status",
            "stored_text",
            "attachments",
            "attachment_exif",
        }
        assert payload["attachment_exif"][0]["exif"]["capture_time"] == "2026-09-08T18:45:00+08:00"
        assert payload["attachment_exif"][0]["rel_path"] == payload["attachments"][0]

    def test_clean_dedupe_is_lean_and_echoes_the_stored_text(self, data_dir):
        payload_obj = {
            "text": "重发同一句话",
            "source": {"channel": "cli", "message_id": "compact-1"},
        }
        first = _fragment_add(data_dir, payload_obj, "--compact")
        assert first.returncode == 0, first.stderr
        first_payload = json.loads(first.stdout)
        assert first_payload["deduplicated"] is False

        replay = _fragment_add(data_dir, payload_obj, "--compact")
        assert replay.returncode == 0, replay.stderr
        replay_payload = json.loads(replay.stdout)
        assert replay_payload["deduplicated"] is True
        assert replay_payload["write_outcome"] == "success"
        assert replay_payload["stored_text"] == "重发同一句话"
        assert replay_payload["id"] == first_payload["id"]

    def test_error_still_prints_the_full_envelope(self, data_dir):
        result = _fragment_add(data_dir, {"text": "x", "date": "2026-02-30"}, "--compact")
        assert result.returncode == 1
        payload = json.loads(result.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "E0001"
        assert payload["error"]["details"]["field"] == "date"
        assert "events" in payload  # the standard emission, not a lean one
        assert "stored_text" not in payload

    def test_default_output_stays_the_full_envelope(self, data_dir):
        result = _fragment_add(data_dir, {"text": "完整回包", "date": "2026-05-15"})
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert payload["success"] is True
        for key in ("side_effects", "metrics", "events", "journal_path", "dedupe_check"):
            assert key in payload, key
