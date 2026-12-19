#!/usr/bin/env python3
"""Contract: JSON-only CLI commands accept the --json flag and --data-file.

``--json`` is already the output mode of these commands, so a host agent that
uniformly appends ``--json`` must never hit an argparse exit code 2. The same
input uniformity gives ``write --data-file`` parity with
``fragment add --data-file``: a UTF-8 JSON file payload keeps Chinese verbatim
(no console code-page mojibake).

All invocations run the real CLI surface in subprocesses against a temporary
LIFE_INDEX_DATA_DIR; the real user data directory is never touched.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

WRITE_PAYLOAD = {
    "date": "2026-03-04",
    "title": "统一输入契约测试",
    "content": "中文内容必须原样落盘",
    "abstract": "统一输入契约",
    "topic": ["work"],
}


def _run_cli(*args: str, data_dir: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if data_dir is not None:
        env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    # The sandbox data directory owns the configuration: a developer-machine
    # default location must not leak in (it would trigger a weather lookup).
    env.pop("LIFE_INDEX_DEFAULT_LOCATION", None)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        env=env,
    )


class TestJsonFlagAcceptedEverywhere:
    def test_write_data_file_with_json_flag(self, tmp_path: Path) -> None:
        """`write --data-file f --json` commits UTF-8 Chinese verbatim."""
        data_dir = tmp_path / "data"
        payload_file = tmp_path / "write-input.json"
        payload_file.write_text(
            json.dumps(WRITE_PAYLOAD, ensure_ascii=False),
            encoding="utf-8",
        )

        result = _run_cli(
            "write",
            "--data-file",
            str(payload_file),
            "--json",
            data_dir=data_dir,
        )

        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        journal = Path(envelope["journal_path"])
        assert journal.is_file()
        stored = journal.read_text(encoding="utf-8")
        assert WRITE_PAYLOAD["title"] in stored
        assert WRITE_PAYLOAD["content"] in stored

    def test_search_with_json_flag(self, tmp_path: Path) -> None:
        """`search --query x --json` runs cleanly on a fresh data directory."""
        result = _run_cli(
            "search",
            "--query",
            "needle",
            "--json",
            data_dir=tmp_path / "data",
        )

        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True

    def test_timeline_with_json_flag(self, tmp_path: Path) -> None:
        """`timeline --range 2026-01 2026-03 --json` runs cleanly."""
        result = _run_cli(
            "timeline",
            "--range",
            "2026-01",
            "2026-03",
            "--json",
            data_dir=tmp_path / "data",
        )

        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True

    def test_fragment_add_data_file_with_json_flag(self, tmp_path: Path) -> None:
        """`fragment add --data-file f --json` keeps the exact stored words."""
        data_dir = tmp_path / "data"
        payload_file = tmp_path / "fragment.json"
        payload = {"text": "碎片也接受统一输入", "expressed_at": "2026-11-12T15:02:10+01:00"}
        payload_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        result = _run_cli(
            "fragment",
            "add",
            "--data-file",
            str(payload_file),
            "--json",
            data_dir=data_dir,
        )

        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        stored = Path(envelope["journal_path"]).read_text(encoding="utf-8")
        assert payload["text"] in stored

    def test_json_only_read_commands_accept_json_flag(self, tmp_path: Path) -> None:
        """digest pending / steward show / user-profile show all accept --json."""
        data_dir = tmp_path / "data"
        for args in (
            ("digest", "pending"),
            ("steward", "show"),
            ("user-profile", "show"),
        ):
            result = _run_cli(*args, "--json", data_dir=data_dir)
            assert (
                result.returncode == 0
            ), f"{args} exited {result.returncode}\nstderr: {result.stderr}"
            envelope = json.loads(result.stdout)
            assert envelope["success"] is True, f"{args}: {envelope}"

    def test_attachment_inspect_accepts_json_flag(self, tmp_path: Path) -> None:
        """`attachment inspect <dir> --json` returns the batch envelope."""
        folder = tmp_path / "photos"
        folder.mkdir()

        result = _run_cli("attachment", "inspect", str(folder), "--json")

        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        assert envelope["schema_version"] == "m18.attachment-inspect-batch.v1"
