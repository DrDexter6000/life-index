#!/usr/bin/env python3

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

GIT_COMMIT_HEX_DIGITS = set("0123456789abcdef")


def read_pyproject_version() -> str:
    with (REPO_ROOT / "pyproject.toml").open("rb") as f:
        data = tomllib.load(f)
    return str(data["project"]["version"])


def head_commit_via_git() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


class TestCliVersion:
    def test_read_bootstrap_manifest_returns_expected_fields(self) -> None:
        from tools.__main__ import read_bootstrap_manifest

        manifest = read_bootstrap_manifest()
        expected_version = read_pyproject_version()

        assert manifest["repo_version"] == expected_version
        assert manifest["onboarding_schema_version"]
        assert manifest["requires_checkout_sync"] is True
        assert "required_authority_docs" in manifest

    def test_version_info_exposes_package_and_manifest_versions(self) -> None:
        from tools.__main__ import get_version_info

        payload = get_version_info()
        expected_version = read_pyproject_version()

        assert payload["package_version"] == expected_version
        assert payload["bootstrap_manifest"]["repo_version"] == expected_version
        assert payload["bootstrap_manifest"]["requires_checkout_sync"] is True

    def test_version_info_exposes_commit_field(self) -> None:
        from tools.__main__ import get_version_info

        payload = get_version_info()

        assert "commit" in payload
        commit = payload["commit"]
        if commit is not None:
            assert len(commit) == 40
            assert set(commit) <= GIT_COMMIT_HEX_DIGITS

    def test_version_command_prints_json_payload(self, capsys) -> None:
        from tools import __main__

        __main__.sys.argv = ["life-index", "--version"]
        __main__.main()

        out = capsys.readouterr().out
        payload = json.loads(out)
        expected_version = read_pyproject_version()
        assert payload["package_version"] == expected_version
        assert payload["bootstrap_manifest"]["repo_version"] == expected_version


class TestProgramIdentity:
    def test_get_package_version_matches_pyproject(self) -> None:
        from tools.lib.program_identity import get_package_version

        assert get_package_version() == read_pyproject_version()

    def test_get_program_commit_matches_checkout_head(self) -> None:
        from tools.lib.program_identity import get_program_commit

        expected = head_commit_via_git()
        if expected is None or not (REPO_ROOT / ".git").exists():
            pytest.skip("git or the program checkout is not available")
        assert get_program_commit() == expected

    def test_get_program_commit_is_none_outside_a_checkout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.lib import program_identity

        packaged_root = tmp_path / "site-packages" / "tools" / "lib"
        packaged_root.mkdir(parents=True)
        monkeypatch.setattr(
            program_identity,
            "__file__",
            str(packaged_root / "program_identity.py"),
        )

        assert program_identity.find_program_checkout() is None
        assert program_identity.get_program_commit() is None

    def test_git_probes_detach_stdin_for_stdio_transports(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Git probes reachable from stdio MCP must pass stdin=DEVNULL."""
        from tools.lib import git_freshness, program_identity

        calls: list[dict[str, object]] = []

        def fake_run(cmd, **kwargs):
            calls.append({"cmd": cmd, "kwargs": kwargs})
            return subprocess.CompletedProcess(cmd, 0, stdout=("a" * 40) + "\n", stderr="")

        monkeypatch.setattr(git_freshness.subprocess, "run", fake_run)
        monkeypatch.setattr(program_identity.subprocess, "run", fake_run)
        monkeypatch.setattr(program_identity, "find_program_checkout", lambda: tmp_path)

        git_freshness.run_git_local(tmp_path, ["status", "--porcelain"])
        assert program_identity.get_program_commit() == "a" * 40
        assert len(calls) == 2
        for call in calls:
            kwargs = call["kwargs"]
            assert isinstance(kwargs, dict)
            assert kwargs.get("stdin") is subprocess.DEVNULL
            assert isinstance(kwargs.get("timeout"), int) and kwargs["timeout"] > 0
