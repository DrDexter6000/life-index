"""The ``steward`` CLI surface: JSON stdout purity and payload loading (row 19-20)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.unit.steward_test_support import EMPTY_SECTIONS, first_write_payload

WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def _run(args: list[str], data_dir: Path, *, console_encoding: str = "utf-8"):
    """Run one steward CLI command with a fixed console encoding for its output."""
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["PYTHONIOENCODING"] = console_encoding
    return subprocess.run(
        [sys.executable, "-m", "tools", "steward", *args],
        capture_output=True,
        text=True,
        encoding=console_encoding,
        errors="replace",
        cwd=WORKTREE_ROOT,
        env=env,
        timeout=120,
    )


def test_show_is_pure_json_under_gbk(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    result = _run(["show"], data_dir, console_encoding="gbk")
    assert result.returncode == 0, result.stderr
    shown = json.loads(result.stdout)
    assert shown["success"] is True
    assert shown["exists"] is False


def test_write_output_is_pure_json_under_gbk(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(
        json.dumps(first_write_payload(EMPTY_SECTIONS), ensure_ascii=False),
        encoding="utf-8",
    )
    result = _run(["write", "--data-file", str(payload_path)], data_dir, console_encoding="gbk")
    assert result.returncode == 0, result.stderr
    written = json.loads(result.stdout)
    assert written["success"] is True
    assert (data_dir / "alfred.md").is_file()

    shown = _run(["show"], data_dir, console_encoding="gbk")
    shown_payload = json.loads(shown.stdout)
    assert shown_payload["exists"] is True
    assert shown_payload["revision"] == 1


def test_write_accepts_a_stdin_payload(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["PYTHONIOENCODING"] = "gbk"
    result = subprocess.run(
        [sys.executable, "-m", "tools", "steward", "write", "--data", "-"],
        input=json.dumps(first_write_payload(EMPTY_SECTIONS), ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=WORKTREE_ROOT,
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    written = json.loads(result.stdout)
    assert written["success"] is True
    assert (data_dir / "alfred.md").read_text(encoding="utf-8").startswith("---")


def test_bad_json_payload_is_reported(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    result = _run(["write", "--data", "{not json"], data_dir)
    assert result.returncode == 1
    error = json.loads(result.stdout)
    assert error["success"] is False
    assert error["error"]["code"] == "E0001"


def test_missing_payload_file_is_reported(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    result = _run(["write", "--data-file", str(tmp_path / "missing.json")], data_dir)
    assert result.returncode == 1
    error = json.loads(result.stdout)
    assert error["success"] is False
    assert error["error"]["code"] == "E0100"


def test_show_creates_no_directories(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    result = _run(["show"], data_dir)
    assert result.returncode == 0
    assert list(data_dir.iterdir()) == []


def test_steward_is_registered_on_the_main_cli():
    result = subprocess.run(
        [sys.executable, "-c", "import sys; sys.argv=['life-index']; import tools.__main__"],
        capture_output=True,
        cwd=WORKTREE_ROOT,
        timeout=60,
    )
    source = (WORKTREE_ROOT / "tools" / "__main__.py").read_text(encoding="utf-8")
    assert '"steward": "tools.steward.__main__"' in source
    assert result.returncode == 0
