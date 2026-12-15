"""Contract tests for the compatibility no-op ``--json`` flag on JSON-only commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_cli(data_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "LIFE_INDEX_DATA_DIR": str(data_dir),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
        check=False,
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "cmd",
    [
        ("digest", "pending", "--json"),
        ("digest", "--json", "pending"),
        ("digest", "prepare", "--date", "2026-03-07", "--json"),
        ("digest", "--json", "prepare", "--date", "2026-03-07"),
        ("steward", "show", "--view", "session", "--json"),
        ("steward", "--json", "show", "--view", "session"),
        ("user-profile", "show", "--view", "session", "--json"),
        ("user-profile", "--json", "show", "--view", "session"),
    ],
)
def test_read_only_json_commands_accept_compat_json_flag(
    isolated_data_dir: Path, cmd: tuple[str, ...]
) -> None:
    proc = _run_cli(isolated_data_dir, *cmd)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["success"] is True


@pytest.mark.parametrize(
    "cmd",
    [
        ("digest", "show", "--date", "2026-03-07", "--json"),
        ("digest", "write", "--data", "{}", "--json"),
        ("steward", "write", "--data", "{}", "--json"),
        ("user-profile", "write", "--data", "{}", "--json"),
        ("fragment", "add", "--data", '{"text":"hello"}', "--json"),
        ("fragment", "--json", "add", "--data", '{"text":"hello 2"}'),
        ("fragment", "note", "--data", "{}", "--json"),
    ],
)
def test_remaining_json_subcommands_accept_compat_json_flag_without_argparse_error(
    isolated_data_dir: Path, cmd: tuple[str, ...]
) -> None:
    proc = _run_cli(isolated_data_dir, *cmd)
    assert proc.returncode in (0, 1), f"unexpected argparse exit {proc.returncode}: {proc.stderr}"
    assert "unrecognized arguments" not in proc.stderr
    payload = json.loads(proc.stdout)
    assert "success" in payload


@pytest.mark.parametrize(
    "help_cmd",
    [
        ("digest", "pending", "--help"),
        ("digest", "prepare", "--help"),
        ("digest", "write", "--help"),
        ("digest", "show", "--help"),
        ("steward", "show", "--help"),
        ("steward", "write", "--help"),
        ("user-profile", "show", "--help"),
        ("user-profile", "write", "--help"),
        ("fragment", "add", "--help"),
        ("fragment", "note", "--help"),
    ],
)
def test_json_compat_flag_documented_in_subcommand_help(
    isolated_data_dir: Path, help_cmd: tuple[str, ...]
) -> None:
    proc = _run_cli(isolated_data_dir, *help_cmd)
    assert proc.returncode == 0, proc.stderr
    assert "--json" in proc.stdout
