from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HOST_ENV_VARS = (
    "LIFE_INDEX_HOST_SKILL_DIR",
    "CODEX_HOME",
    "AGENTS_HOME",
    "HERMES_HOME",
    "CLAUDE_HOME",
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_source(root: Path) -> None:
    (root / "references").mkdir(parents=True)
    (root / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index"
  - "记日志"
---

# Current Skill
""",
        encoding="utf-8",
    )
    (root / "references" / "WEATHER_FLOW.md").write_text("# Weather\n", encoding="utf-8")


def _write_managed_parent_stray(skills_parent: Path, trigger: str = "/life-index parent") -> None:
    skills_parent.mkdir(parents=True, exist_ok=True)
    (skills_parent / "SKILL.md").write_text(
        f"""---
name: life-index
triggers:
  - "{trigger}"
---

# Parent Stray Skill
""",
        encoding="utf-8",
    )
    (skills_parent / "references").mkdir()
    (skills_parent / "references" / "WEATHER_FLOW.md").write_text("# Weather\n", encoding="utf-8")


def _write_unmanaged_parent_stray(skills_parent: Path) -> None:
    skills_parent.mkdir(parents=True, exist_ok=True)
    (skills_parent / "SKILL.md").write_text("# Personal Skill\n", encoding="utf-8")
    (skills_parent / "references").mkdir()
    (skills_parent / "references" / "DECOY.md").write_text("# decoy\n", encoding="utf-8")


def _isolated_subprocess_env(home: Path) -> dict[str, str]:
    env = os.environ.copy()
    for name in HOST_ENV_VARS:
        env.pop(name, None)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    return env


def test_shipped_skill_is_byte_identical_to_canonical() -> None:
    canonical_path = REPO_ROOT / "SKILL.md"
    shipped_path = REPO_ROOT / "tools" / "_skill_artifacts" / "SKILL.md"
    assert (
        canonical_path.read_bytes() == shipped_path.read_bytes()
    ), "packaged Skill artifact drifted from canonical SKILL.md"


def test_sync_skill_copies_skill_and_references_preserving_custom_triggers(tmp_path: Path) -> None:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    target = tmp_path / "host" / "skills" / "life-index"
    source_root.mkdir()
    target.mkdir(parents=True)
    _write_source(source_root)
    (target / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index"
  - "/life-index custom"
---

# Old Skill
""",
        encoding="utf-8",
    )

    payload = sync_skill_artifacts(source_root=source_root, target_dir=target)

    assert payload["success"] is True
    assert payload["data"]["status"] == "synced"
    assert payload["data"]["target_dir"] == str(target)
    assert payload["data"]["copied"] == [
        "SKILL.md",
        "references/WEATHER_FLOW.md",
        "LAUNCHER.json",
    ]
    synced_skill = (target / "SKILL.md").read_text(encoding="utf-8")
    assert "# Current Skill" in synced_skill
    assert '  - "/life-index custom"' in synced_skill
    assert (target / "references" / "WEATHER_FLOW.md").read_text(encoding="utf-8") == "# Weather\n"


def test_sync_skill_gracefully_skips_when_no_host_dir(tmp_path: Path) -> None:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    source_root.mkdir()
    _write_source(source_root)

    payload = sync_skill_artifacts(source_root=source_root, target_dir=None)

    assert payload["success"] is True
    assert payload["data"]["status"] == "skipped"
    assert payload["data"]["target_dir"] is None
    assert payload["data"]["copied"] == []
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_NOT_FOUND"


def test_sync_skill_without_install_does_not_create_missing_target(tmp_path: Path) -> None:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    target = tmp_path / "host" / "skills" / "life-index"
    source_root.mkdir()
    _write_source(source_root)

    payload = sync_skill_artifacts(source_root=source_root, target_dir=target)

    assert payload["success"] is True
    assert payload["data"]["status"] == "skipped"
    assert payload["data"]["delivered"] is False
    assert not target.exists()


def test_sync_skill_install_creates_host_home_target(tmp_path: Path) -> None:
    from tools.sync_skill import install_target_from_host_home, sync_skill_artifacts

    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    target = install_target_from_host_home(host_home)
    source_root.mkdir()
    _write_source(source_root)

    payload = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)

    assert payload["success"] is True
    assert payload["data"]["status"] == "installed"
    assert payload["data"]["delivered"] is True
    assert payload["data"]["target_dir"] == str(target.resolve())
    assert payload["data"]["copied"] == [
        "SKILL.md",
        "references/WEATHER_FLOW.md",
        "LAUNCHER.json",
    ]
    assert (target / "SKILL.md").exists()
    assert (target / "references" / "WEATHER_FLOW.md").exists()


def _launcher_executable_name() -> str:
    return "life-index.exe" if os.name == "nt" else "life-index"


def _install_with_launcher(
    tmp_path: Path,
    monkeypatch,
    launcher: Path | None,
) -> tuple[Path, Path, dict]:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    target = tmp_path / "host" / "skills" / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    monkeypatch.setattr("tools.sync_skill.resolve_console_launcher", lambda: launcher)
    monkeypatch.setattr("tools.sync_skill.get_program_commit", lambda: "a" * 40)
    payload = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)
    return source_root, target, payload


def test_sync_skill_delivery_writes_launcher_json(tmp_path: Path, monkeypatch) -> None:
    from tools.lib.program_identity import get_package_version

    launcher = tmp_path / "venv" / _launcher_executable_name()
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    _source_root, target, payload = _install_with_launcher(tmp_path, monkeypatch, launcher)

    assert payload["success"] is True
    assert payload["data"]["launcher"] == str(launcher)
    assert payload["data"]["copied"][-1] == "LAUNCHER.json"
    launcher_file = target / "LAUNCHER.json"
    assert launcher_file.is_file()
    data = json.loads(launcher_file.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert data["launcher"] == str(launcher)
    assert Path(data["launcher"]).is_file()
    assert data["version"] == get_package_version()
    assert data["commit"] == "a" * 40
    assert isinstance(data["written_at"], str) and "T" in data["written_at"]
    raw = launcher_file.read_bytes()
    assert raw.endswith(b"\n")
    assert b"\r" not in raw


def test_sync_skill_delivery_records_null_launcher_with_diagnostic(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _source_root, target, payload = _install_with_launcher(tmp_path, monkeypatch, None)

    assert payload["success"] is True
    assert payload["data"]["launcher"] is None
    codes = [item["code"] for item in payload["data"]["diagnostics"]]
    assert "LAUNCHER_NOT_FOUND" in codes
    data = json.loads((target / "LAUNCHER.json").read_text(encoding="utf-8"))
    assert data["launcher"] is None


def test_sync_skill_dry_run_does_not_write_launcher_file(tmp_path: Path) -> None:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    target = tmp_path / "host" / "skills" / "life-index"
    source_root.mkdir()
    _write_source(source_root)

    payload = sync_skill_artifacts(
        source_root=source_root, target_dir=target, install=True, dry_run=True
    )

    assert payload["success"] is True
    assert payload["data"]["delivered"] is False
    assert "launcher" not in payload["data"]
    assert not (target / "LAUNCHER.json").exists()


def test_sync_skill_repeated_delivery_keeps_launcher_written_at(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from tools.sync_skill import sync_skill_artifacts

    launcher = tmp_path / "venv" / _launcher_executable_name()
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    source_root, target, _payload = _install_with_launcher(tmp_path, monkeypatch, launcher)
    launcher_file = target / "LAUNCHER.json"
    frozen = json.loads(launcher_file.read_text(encoding="utf-8"))
    frozen["written_at"] = "2000-01-01T00:00:00+00:00"
    launcher_file.write_text(
        json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    second = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)

    assert second["success"] is True
    assert "LAUNCHER.json" in second["data"]["copied"]
    unchanged = json.loads(launcher_file.read_text(encoding="utf-8"))
    assert unchanged["written_at"] == "2000-01-01T00:00:00+00:00"

    other_launcher = tmp_path / "venv2" / _launcher_executable_name()
    other_launcher.parent.mkdir(parents=True)
    other_launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr("tools.sync_skill.resolve_console_launcher", lambda: other_launcher)

    third = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)

    assert third["data"]["launcher"] == str(other_launcher)
    rewritten = json.loads(launcher_file.read_text(encoding="utf-8"))
    assert rewritten["launcher"] == str(other_launcher)
    assert rewritten["written_at"] != "2000-01-01T00:00:00+00:00"


def test_resolve_console_launcher_finds_command_beside_interpreter(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import sys as sys_module

    from tools.lib.program_identity import resolve_console_launcher

    fake_python = tmp_path / "venv" / ("python.exe" if os.name == "nt" else "python")
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("# interpreter placeholder\n", encoding="utf-8")
    launcher = fake_python.parent / _launcher_executable_name()
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(sys_module, "executable", str(fake_python))

    assert resolve_console_launcher() == launcher

    empty_dir = tmp_path / "empty" / ("python.exe" if os.name == "nt" else "python")
    empty_dir.parent.mkdir(parents=True)
    empty_dir.write_text("# interpreter placeholder\n", encoding="utf-8")
    monkeypatch.setattr(sys_module, "executable", str(empty_dir))

    assert resolve_console_launcher() is None


def test_resolve_console_launcher_does_not_follow_interpreter_symlink(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """A venv interpreter is a symlink on POSIX; the launcher must come from the venv."""
    import sys as sys_module

    import pytest

    from tools.lib.program_identity import resolve_console_launcher

    real_dir = tmp_path / "real"
    venv_bin = tmp_path / "venv" / "bin"
    real_dir.mkdir()
    venv_bin.mkdir(parents=True)
    python_name = "python.exe" if os.name == "nt" else "python"
    real_python = real_dir / python_name
    real_python.write_text("# interpreter placeholder\n", encoding="utf-8")
    venv_python = venv_bin / python_name
    try:
        os.symlink(real_python, venv_python)
    except OSError:
        pytest.skip("symlink creation is not permitted on this platform/user")

    launcher_name = _launcher_executable_name()
    venv_launcher = venv_bin / launcher_name
    venv_launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    other_install_launcher = real_dir / launcher_name
    other_install_launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(sys_module, "executable", str(venv_python))

    resolved = resolve_console_launcher()

    assert resolved == venv_launcher
    assert resolved != other_install_launcher


def test_sync_skill_uninstall_removes_only_managed_skill_dirs_and_preserves_data(
    tmp_path: Path,
) -> None:
    from tools.sync_skill import install_target_from_host_home, uninstall_skill_artifacts

    host_home = tmp_path / ".hermes"
    target = install_target_from_host_home(host_home)
    nested_target = host_home / "skills" / "journaling" / "life-index"
    data_dir = host_home / "Documents" / "Life-Index" / "Journals" / "2026" / "06"
    clone_dir = host_home / "src" / "life-index"
    pip_dir = host_home / "site-packages" / "life_index"
    unmanaged_skill = host_home / "skills" / "life-index-backup"
    for path in (target, nested_target, data_dir, clone_dir, pip_dir, unmanaged_skill):
        path.mkdir(parents=True)
    (target / "SKILL.md").write_text("# Life Index\n", encoding="utf-8")
    (nested_target / "SKILL.md").write_text("# Nested Life Index\n", encoding="utf-8")
    journal = data_dir / "life-index_2026-06-29_001.md"
    journal.write_text("journal data", encoding="utf-8")
    (clone_dir / "README.md").write_text("clone", encoding="utf-8")
    (pip_dir / "__init__.py").write_text("package", encoding="utf-8")
    (unmanaged_skill / "SKILL.md").write_text("backup", encoding="utf-8")

    payload = uninstall_skill_artifacts(host_home=host_home)

    assert payload["success"] is True
    assert payload["data"]["status"] == "uninstalled"
    assert sorted(payload["data"]["removed"]) == sorted(
        [str(target.resolve()), str(nested_target.resolve())]
    )
    assert not target.exists()
    assert not nested_target.exists()
    assert journal.read_text(encoding="utf-8") == "journal data"
    assert (clone_dir / "README.md").exists()
    assert (pip_dir / "__init__.py").exists()
    assert (unmanaged_skill / "SKILL.md").exists()

    second = uninstall_skill_artifacts(host_home=host_home)

    assert second["success"] is True
    assert second["data"]["status"] == "skipped"
    assert second["data"]["removed"] == []


def test_sync_skill_uninstall_dry_run_is_read_only(tmp_path: Path) -> None:
    from tools.sync_skill import install_target_from_host_home, uninstall_skill_artifacts

    host_home = tmp_path / ".codex"
    target = install_target_from_host_home(host_home)
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("# Life Index\n", encoding="utf-8")

    payload = uninstall_skill_artifacts(host_home=host_home, dry_run=True)

    assert payload["success"] is True
    assert payload["data"]["status"] == "dry_run"
    assert payload["data"]["removed"] == []
    assert payload["data"]["skipped"] == [{"path": str(target.resolve()), "reason": "dry_run"}]
    assert (target / "SKILL.md").exists()


def test_sync_skill_list_discovers_life_index_skill_dirs_without_mutation(
    tmp_path: Path,
) -> None:
    from tools.sync_skill import list_host_skill_dirs

    codex_target = tmp_path / ".codex" / "skills" / "life-index"
    hermes_nested = tmp_path / ".hermes" / "skills" / "journaling" / "life-index"
    non_matching = tmp_path / ".agents" / "skills" / "life-index-backup"
    for path in (codex_target, hermes_nested, non_matching):
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(path.name, encoding="utf-8")

    payload = list_host_skill_dirs(
        host_homes=[tmp_path / ".codex", tmp_path / ".hermes", tmp_path / ".agents"]
    )

    assert payload["success"] is True
    assert payload["data"]["status"] == "listed"
    assert sorted(payload["data"]["discovered"]) == sorted(
        [str(codex_target.resolve()), str(hermes_nested.resolve())]
    )
    assert payload["data"]["removed"] == []
    assert (codex_target / "SKILL.md").exists()
    assert (hermes_nested / "SKILL.md").exists()
    assert (non_matching / "SKILL.md").exists()


def test_sync_skill_cli_uses_host_skill_dir_env(tmp_path: Path, monkeypatch) -> None:
    source_root = tmp_path / "checkout"
    target = tmp_path / "host" / "skills" / "life-index"
    source_root.mkdir()
    target.mkdir(parents=True)
    _write_source(source_root)
    monkeypatch.setenv("LIFE_INDEX_HOST_SKILL_DIR", str(target))

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.sync_skill",
            "--source-root",
            str(source_root),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["command"] == "sync-skill"
    assert payload["data"]["status"] == "synced"
    assert payload["data"]["delivered"] is True
    assert (target / "SKILL.md").exists()


def test_sync_skill_cli_install_host_home(tmp_path: Path) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".codex"
    target = host_home / "skills" / "life-index"
    source_root.mkdir()
    _write_source(source_root)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--host-home",
            str(host_home),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["command"] == "sync-skill"
    assert payload["data"]["status"] == "installed"
    assert payload["data"]["delivered"] is True
    assert payload["data"]["target_dir"] == str(target.resolve())
    assert (target / "SKILL.md").exists()


def test_sync_skill_cli_install_env_parent_normalizes_to_canonical_slot(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """A host skills parent is not a skill slot; install must use skills/life-index."""
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    canonical.mkdir(parents=True)
    _write_source(source_root)
    (canonical / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index canonical"
---

# Existing Canonical Skill
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("LIFE_INDEX_HOST_SKILL_DIR", str(skills_parent))

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["target_dir"] == str(canonical.resolve())
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_PARENT_NORMALIZED"
    assert not (skills_parent / "SKILL.md").exists()
    assert not (skills_parent / "references").exists()
    assert (canonical / "SKILL.md").exists()
    synced_skill = (canonical / "SKILL.md").read_text(encoding="utf-8")
    assert "# Current Skill" in synced_skill
    assert '  - "/life-index canonical"' in synced_skill


def test_sync_skill_cli_install_host_skill_dir_parent_normalizes_to_canonical_slot(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    skills_parent.mkdir(parents=True)
    _write_source(source_root)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--host-skill-dir",
            str(skills_parent),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["target_dir"] == str(canonical.resolve())
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_PARENT_NORMALIZED"
    assert not (skills_parent / "SKILL.md").exists()
    assert (canonical / "SKILL.md").exists()


def test_sync_skill_cli_install_env_parent_recovers_missing_canonical_from_managed_stray(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    _write_managed_parent_stray(skills_parent, trigger="/life-index parent-env")
    monkeypatch.setenv("LIFE_INDEX_HOST_SKILL_DIR", str(skills_parent))

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "installed"
    assert payload["data"]["delivered"] is True
    assert payload["data"]["target_dir"] == str(canonical.resolve())
    assert not (skills_parent / "SKILL.md").exists()
    assert not (skills_parent / "references").exists()
    synced_skill = (canonical / "SKILL.md").read_text(encoding="utf-8")
    assert "# Current Skill" in synced_skill
    assert '  - "/life-index parent-env"' in synced_skill
    codes = [item["code"] for item in payload["data"]["diagnostics"]]
    assert "HOST_SKILL_DIR_PARENT_NORMALIZED" in codes
    assert "HOST_SKILL_DIR_PARENT_STRAY_CLEANED" in codes


def test_sync_skill_cli_install_default_home_recovers_missing_canonical_from_managed_stray(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    _write_managed_parent_stray(skills_parent, trigger="/life-index parent-default")
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "installed"
    assert payload["data"]["delivered"] is True
    assert payload["data"]["target_dir"] == str(canonical.resolve())
    assert not (skills_parent / "SKILL.md").exists()
    assert not (skills_parent / "references").exists()
    synced_skill = (canonical / "SKILL.md").read_text(encoding="utf-8")
    assert '  - "/life-index parent-default"' in synced_skill
    codes = [item["code"] for item in payload["data"]["diagnostics"]]
    assert "HOST_SKILL_DIR_PARENT_STRAY_RECOVERY_SELECTED" in codes
    assert "HOST_SKILL_DIR_PARENT_STRAY_CLEANED" in codes


def test_sync_skill_cli_install_default_home_does_not_guess_unmanaged_parent_stray(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    _write_unmanaged_parent_stray(skills_parent)
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "skipped"
    assert payload["data"]["delivered"] is False
    assert not canonical.exists()
    assert (skills_parent / "SKILL.md").read_text(encoding="utf-8") == "# Personal Skill\n"
    assert (skills_parent / "references" / "DECOY.md").exists()


def test_sync_skill_cli_non_install_env_parent_missing_canonical_does_not_create(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    _write_managed_parent_stray(skills_parent)
    monkeypatch.setenv("LIFE_INDEX_HOST_SKILL_DIR", str(skills_parent))

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "skipped"
    assert payload["data"]["delivered"] is False
    assert not canonical.exists()
    assert (skills_parent / "SKILL.md").exists()


def test_sync_skill_refuses_non_canonical_target_without_writing_parent(
    tmp_path: Path,
) -> None:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    canonical.mkdir(parents=True)
    _write_source(source_root)
    (canonical / "SKILL.md").write_text("# Existing Canonical\n", encoding="utf-8")

    payload = sync_skill_artifacts(source_root=source_root, target_dir=skills_parent, install=True)

    assert payload["success"] is False
    assert payload["data"]["status"] == "refused"
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_NOT_CANONICAL"
    assert not (skills_parent / "SKILL.md").exists()
    assert (canonical / "SKILL.md").read_text(encoding="utf-8") == "# Existing Canonical\n"


def test_sync_skill_refuses_life_index_leaf_outside_host_skills_layout(
    tmp_path: Path,
) -> None:
    from tools.sync_skill import sync_skill_artifacts

    source_root = tmp_path / "checkout"
    target = tmp_path / "not-a-host-slot" / "life-index"
    source_root.mkdir()
    target.mkdir(parents=True)
    _write_source(source_root)

    payload = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)

    assert payload["success"] is False
    assert payload["data"]["status"] == "refused"
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_NOT_CANONICAL"
    assert not (target / "SKILL.md").exists()


def test_sync_skill_install_recovers_managed_parent_stray_artifacts(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    _write_managed_parent_stray(skills_parent)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--host-home",
            str(host_home),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["target_dir"] == str(canonical.resolve())
    assert not (skills_parent / "SKILL.md").exists()
    assert not (skills_parent / "references").exists()
    synced_skill = (canonical / "SKILL.md").read_text(encoding="utf-8")
    assert "# Current Skill" in synced_skill
    assert '  - "/life-index parent"' in synced_skill
    codes = [item["code"] for item in payload["data"]["diagnostics"]]
    assert "HOST_SKILL_DIR_PARENT_STRAY_CLEANED" in codes


def test_sync_skill_install_preserves_unmanaged_parent_stray_artifacts(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    skills_parent = host_home / "skills"
    canonical = skills_parent / "life-index"
    source_root.mkdir()
    _write_source(source_root)
    _write_unmanaged_parent_stray(skills_parent)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--host-home",
            str(host_home),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert (skills_parent / "SKILL.md").read_text(encoding="utf-8") == "# Personal Skill\n"
    assert (skills_parent / "references" / "DECOY.md").exists()
    assert (canonical / "SKILL.md").exists()
    codes = [item["code"] for item in payload["data"]["diagnostics"]]
    assert "HOST_SKILL_DIR_PARENT_STRAY_PRESERVED" in codes


def test_sync_skill_default_source_root_falls_back_to_packaged_artifacts(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Wheel installs must deliver SKILL.md without a checkout root beside tools."""
    import tools.sync_skill.__main__ as sync_main
    from tools.sync_skill import sync_skill_artifacts

    fake_installed_main = (
        tmp_path / "venv" / "Lib" / "site-packages" / "tools" / "sync_skill" / "__main__.py"
    )
    fake_installed_main.parent.mkdir(parents=True)
    fake_installed_main.write_text("# installed entrypoint placeholder\n", encoding="utf-8")
    cwd_without_skill = tmp_path / "cwd"
    cwd_without_skill.mkdir()
    target = tmp_path / ".codex" / "skills" / "life-index"
    monkeypatch.setattr(sync_main, "__file__", str(fake_installed_main))
    monkeypatch.chdir(cwd_without_skill)

    payload = sync_skill_artifacts(
        source_root=sync_main._default_source_root(),
        target_dir=target,
        install=True,
    )

    assert payload["success"] is True
    assert payload["data"]["status"] == "installed"
    assert payload["data"]["delivered"] is True
    assert "SKILL.md" in payload["data"]["copied"]
    assert (target / "SKILL.md").is_file()
    assert sorted(path.name for path in (target / "references").glob("*.md")) == [
        "ALFRED_ROLE.md",
        "DIGEST_PLAYBOOK.md",
        "DIRECT_EDIT_SOP.md",
        "ENTITY_MAINTENANCE_PLAYBOOK.md",
        "FRAGMENT_PLAYBOOK.md",
        "GROUNDED_QUERY_PLAYBOOK.md",
        "ONBOARDING_PLAYBOOK.md",
        "OPS_PLAYBOOK.md",
        "PHOTO_IMPORT_REVIEW_PLAYBOOK.md",
        "PROFILE_PLAYBOOK.md",
        "STEWARD_PLAYBOOK.md",
        "WEATHER_FLOW.md",
    ]


def test_sync_skill_install_delivers_role_and_onboarding_playbooks_byte_identical(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """M2: fresh install and overwrite upgrade deliver the new role layer.

    ``sync-skill --install`` from this checkout must deliver ALFRED_ROLE.md
    and ONBOARDING_PLAYBOOK.md alongside the four purified tool playbooks,
    each byte-identical to its canonical source — both on a fresh host slot
    and on an overwrite upgrade over an older slot with stale playbook bytes.
    """
    from tools.sync_skill import install_target_from_host_home, sync_skill_artifacts

    playbook_names = (
        "ALFRED_ROLE.md",
        "ONBOARDING_PLAYBOOK.md",
        "STEWARD_PLAYBOOK.md",
        "PROFILE_PLAYBOOK.md",
        "FRAGMENT_PLAYBOOK.md",
        "DIGEST_PLAYBOOK.md",
    )
    monkeypatch.setattr("tools.sync_skill.resolve_console_launcher", lambda: None)
    monkeypatch.setattr("tools.sync_skill.get_program_commit", lambda: "a" * 40)

    # Fresh install: a brand-new host slot gets every playbook byte-identical.
    fresh_target = install_target_from_host_home(tmp_path / ".fresh-host")
    fresh_payload = sync_skill_artifacts(
        source_root=REPO_ROOT, target_dir=fresh_target, install=True
    )
    assert fresh_payload["success"] is True
    assert fresh_payload["data"]["status"] == "installed"
    # SKILL.md is delivered through a text write (platform newline translation
    # applies on Windows); content equality is checked on normalized text.
    assert (fresh_target / "SKILL.md").read_text(encoding="utf-8") == (
        REPO_ROOT / "SKILL.md"
    ).read_text(encoding="utf-8")
    for name in playbook_names:
        delivered = fresh_target / "references" / name
        assert delivered.is_file(), f"fresh install missing references/{name}"
        # references are copied byte-for-byte with shutil.copy2.
        assert delivered.read_bytes() == (REPO_ROOT / "references" / name).read_bytes()

    # Overwrite upgrade: an older slot with stale playbook bytes converges.
    old_target = install_target_from_host_home(tmp_path / ".old-host")
    (old_target / "references").mkdir(parents=True)
    for name in playbook_names:
        (old_target / "references" / name).write_text("# stale playbook\n", encoding="utf-8")
    (old_target / "SKILL.md").write_text("# very old skill\n", encoding="utf-8")

    upgrade_payload = sync_skill_artifacts(
        source_root=REPO_ROOT, target_dir=old_target, install=True
    )
    assert upgrade_payload["success"] is True
    assert upgrade_payload["data"]["status"] == "synced"
    for name in playbook_names:
        delivered = old_target / "references" / name
        assert delivered.read_bytes() == (REPO_ROOT / "references" / name).read_bytes()
    upgraded_skill = (old_target / "SKILL.md").read_text(encoding="utf-8")
    assert "# very old skill" not in upgraded_skill
    assert "## L0 角色卡（默认管家 Alfred · 全部刹车在 L0）" in upgraded_skill


def test_sync_skill_default_source_root_ignores_cwd_decoy_in_installed_layout(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Implicit source roots must not trust cwd; use --source-root for custom sources."""
    import tools.sync_skill.__main__ as sync_main
    from tools.sync_skill import sync_skill_artifacts

    fake_installed_main = (
        tmp_path / "venv" / "Lib" / "site-packages" / "tools" / "sync_skill" / "__main__.py"
    )
    fake_installed_main.parent.mkdir(parents=True)
    fake_installed_main.write_text("# installed entrypoint placeholder\n", encoding="utf-8")
    decoy_cwd = tmp_path / "decoy-cwd"
    decoy_cwd.mkdir()
    (decoy_cwd / "SKILL.md").write_text("# Decoy Skill\n", encoding="utf-8")
    (decoy_cwd / "references").mkdir()
    (decoy_cwd / "references" / "DECOY.md").write_text("# decoy\n", encoding="utf-8")
    target = tmp_path / ".codex" / "skills" / "life-index"
    monkeypatch.setattr(sync_main, "__file__", str(fake_installed_main))
    monkeypatch.chdir(decoy_cwd)

    source_root = sync_main._default_source_root()
    payload = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)

    assert source_root.name == "_skill_artifacts"
    assert payload["success"] is True
    assert payload["data"]["delivered"] is True
    installed_skill = (target / "SKILL.md").read_text(encoding="utf-8")
    assert "# Decoy Skill" not in installed_skill
    assert installed_skill == (source_root / "SKILL.md").read_text(encoding="utf-8")
    assert not (target / "references" / "DECOY.md").exists()
    assert (target / "references" / "GROUNDED_QUERY_PLAYBOOK.md").is_file()


def test_sync_skill_cli_install_dry_run_reports_nested_duplicate_without_mutation(
    tmp_path: Path,
) -> None:
    """UF-2: install dry-run previews nested duplicate cleanup without deleting files."""
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".codex"
    canonical = host_home / "skills" / "life-index"
    nested = canonical / "life-index"
    source_root.mkdir()
    nested.mkdir(parents=True)
    _write_source(source_root)
    (nested / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index nested"
---

# Nested Skill
""",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--host-home",
            str(host_home),
            "--dry-run",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "dry_run"
    assert payload["data"]["delivered"] is False
    assert payload["data"]["dedupe"]["status"] == "would_remove"
    assert payload["data"]["dedupe"]["nested_dir"] == str(nested.resolve())
    assert not (canonical / "SKILL.md").exists()
    assert (nested / "SKILL.md").exists()


def test_sync_skill_install_collapses_nested_duplicate_preserving_custom_triggers(
    tmp_path: Path,
) -> None:
    """UF-2: install converges skills/life-index/life-index to the canonical slot."""
    from tools.sync_skill import install_target_from_host_home, sync_skill_artifacts

    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".codex"
    target = install_target_from_host_home(host_home)
    nested = target / "life-index"
    source_root.mkdir()
    nested.mkdir(parents=True)
    _write_source(source_root)
    (nested / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index nested"
---

# Nested Skill
""",
        encoding="utf-8",
    )
    (nested / "references").mkdir()
    (nested / "references" / "OLD.md").write_text("# old\n", encoding="utf-8")

    payload = sync_skill_artifacts(source_root=source_root, target_dir=target, install=True)

    assert payload["success"] is True
    assert payload["data"]["status"] == "installed"
    assert payload["data"]["dedupe"]["status"] == "removed"
    assert payload["data"]["dedupe"]["nested_dir"] == str(nested.resolve())
    assert (target / "SKILL.md").exists()
    assert not nested.exists()
    synced_skill = (target / "SKILL.md").read_text(encoding="utf-8")
    assert "# Current Skill" in synced_skill
    assert '  - "/life-index nested"' in synced_skill


def test_sync_skill_cli_install_auto_converges_managed_nested_duplicate(
    tmp_path: Path,
) -> None:
    """Install without explicit dir converges canonical + managed nested duplicate."""
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    canonical = host_home / "skills" / "life-index"
    nested = canonical / "life-index"
    source_root.mkdir()
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    _write_source(source_root)
    (canonical / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index canonical"
---

# Canonical Skill
""",
        encoding="utf-8",
    )
    (nested / "SKILL.md").write_text(
        """---
name: life-index
triggers:
  - "/life-index nested"
---

# Nested Skill
""",
        encoding="utf-8",
    )
    (nested / "references").mkdir()
    (nested / "references" / "OLD.md").write_text("# old\n", encoding="utf-8")
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "synced"
    assert payload["data"]["target_dir"] == str(canonical.resolve())
    assert payload["data"]["dedupe"]["status"] == "removed"
    assert payload["data"]["dedupe"]["nested_dir"] == str(nested.resolve())
    assert not nested.exists()
    synced_skill = (canonical / "SKILL.md").read_text(encoding="utf-8")
    assert "# Current Skill" in synced_skill
    assert '  - "/life-index canonical"' in synced_skill
    assert '  - "/life-index nested"' in synced_skill
    diagnostics = payload["data"]["diagnostics"]
    assert diagnostics[0]["code"] == "HOST_SKILL_DIR_NESTED_DUPLICATE_AUTOCONVERGED"
    assert str(canonical.resolve()) in diagnostics[0]["message"]
    assert str(nested.resolve()) in diagnostics[0]["message"]


def test_sync_skill_cli_install_refuses_autoconverge_for_unmanaged_nested_content(
    tmp_path: Path,
) -> None:
    """Nested duplicates with extra user content remain fail-closed and untouched."""
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    canonical = host_home / "skills" / "life-index"
    nested = canonical / "life-index"
    source_root.mkdir()
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    _write_source(source_root)
    (canonical / "SKILL.md").write_text("# Canonical Skill\n", encoding="utf-8")
    (nested / "SKILL.md").write_text("# Nested Skill\n", encoding="utf-8")
    user_note = nested / "notes.md"
    user_note.write_text("user content", encoding="utf-8")
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "skipped"
    assert payload["data"]["delivered"] is False
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_AMBIGUOUS"
    assert nested.exists()
    assert user_note.read_text(encoding="utf-8") == "user content"
    assert (canonical / "SKILL.md").read_text(encoding="utf-8") == "# Canonical Skill\n"


def test_sync_skill_reports_playbook_unchanged_with_changelog_pointer(
    tmp_path: Path,
) -> None:
    """UF-3: upgrade path reports when code changed but playbook did not."""
    source_root = tmp_path / "checkout"
    target = tmp_path / "host" / "skills" / "life-index"
    source_root.mkdir()
    target.mkdir(parents=True)
    _write_source(source_root)
    (target / "SKILL.md").write_text(
        (source_root / "SKILL.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--host-skill-dir",
            str(target),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    assert "playbook unchanged; changelog: CHANGELOG.md" in result.stdout


def test_sync_skill_cli_uninstall_host_home_roundtrip(tmp_path: Path) -> None:
    source_root = tmp_path / "checkout"
    host_home = tmp_path / ".hermes"
    target = host_home / "skills" / "life-index"
    source_root.mkdir()
    _write_source(source_root)

    install = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--source-root",
            str(source_root),
            "--install",
            "--host-home",
            str(host_home),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert install.returncode == 0, install.stderr
    assert (target / "SKILL.md").exists()
    assert (target / "LAUNCHER.json").is_file()

    uninstall = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--uninstall",
            "--host-home",
            str(host_home),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert uninstall.returncode == 0, uninstall.stderr
    payload = json.loads(uninstall.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "uninstalled"
    assert payload["data"]["removed"] == [str(target.resolve())]
    assert not target.exists()
    assert not (target / "LAUNCHER.json").exists()


def test_sync_skill_cli_list_is_read_only_across_default_host_homes(
    tmp_path: Path,
) -> None:
    codex_target = tmp_path / ".codex" / "skills" / "life-index"
    hermes_nested = tmp_path / ".hermes" / "skills" / "journaling" / "life-index"
    for path in (codex_target, hermes_nested):
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(path.name, encoding="utf-8")
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--list",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert sorted(payload["data"]["discovered"]) == sorted(
        [str(codex_target.resolve()), str(hermes_nested.resolve())]
    )
    assert (codex_target / "SKILL.md").exists()
    assert (hermes_nested / "SKILL.md").exists()


def test_sync_skill_cli_uninstall_without_explicit_target_is_refused(tmp_path: Path) -> None:
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--uninstall",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["success"] is False
    assert payload["data"]["status"] == "refused"
    assert payload["data"]["diagnostics"][0]["code"] == "UNINSTALL_REQUIRES_HOST_HOME"


def test_sync_skill_cli_conflicting_actions_are_refused(tmp_path: Path) -> None:
    host_home = tmp_path / ".hermes"

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools",
            "sync-skill",
            "--list",
            "--uninstall",
            "--host-home",
            str(host_home),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["success"] is False
    assert payload["data"]["status"] == "refused"
    assert payload["data"]["diagnostics"][0]["code"] == "SYNC_SKILL_ACTION_CONFLICT"


def test_find_host_skill_dir_detects_nested_hermes_skill_dir(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import tools.sync_skill as sync_skill

    target = tmp_path / ".hermes" / "skills" / "productivity" / "life-index"
    target.mkdir(parents=True)
    monkeypatch.setattr(sync_skill.Path, "home", lambda: tmp_path)
    for name in (
        "LIFE_INDEX_HOST_SKILL_DIR",
        "CODEX_HOME",
        "AGENTS_HOME",
        "HERMES_HOME",
        "CLAUDE_HOME",
    ):
        monkeypatch.delenv(name, raising=False)

    found, diagnostics = sync_skill.find_host_skill_dir()

    assert found == target
    assert diagnostics == []


def test_find_host_skill_dir_reports_ambiguous_nested_matches(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import tools.sync_skill as sync_skill

    first = tmp_path / ".hermes" / "skills" / "productivity" / "life-index"
    second = tmp_path / ".claude" / "skills" / "journaling" / "life-index"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    monkeypatch.setattr(sync_skill.Path, "home", lambda: tmp_path)
    for name in (
        "LIFE_INDEX_HOST_SKILL_DIR",
        "CODEX_HOME",
        "AGENTS_HOME",
        "HERMES_HOME",
        "CLAUDE_HOME",
    ):
        monkeypatch.delenv(name, raising=False)

    found, diagnostics = sync_skill.find_host_skill_dir()

    assert found is None
    assert diagnostics[0]["code"] == "HOST_SKILL_DIR_AMBIGUOUS"
    assert str(first) in diagnostics[0]["message"]
    assert str(second) in diagnostics[0]["message"]


def test_sync_skill_cli_loudly_reports_undelivered_when_no_host_dir(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "checkout"
    source_root.mkdir()
    _write_source(source_root)
    env = _isolated_subprocess_env(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.sync_skill",
            "--source-root",
            str(source_root),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "skipped"
    assert payload["data"]["delivered"] is False
    assert payload["data"]["diagnostics"][0]["code"] == "HOST_SKILL_DIR_NOT_FOUND"
