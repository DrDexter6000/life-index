"""Contract tests for maintenance --dry-run (gbrain Phase D).

Covers:
  - CLI surface: maintenance --dry-run / --output=json
  - Six check categories (index freshness, entity audit, orphan related_entries,
    search eval smoke, backup verification, candidate edges count)
  - Status enum: pass / fail / needs-user-action
  - Subprocess delegation to existing CLI commands
  - Zero production writes
  - No LLM provider imports in default path
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MAINTENANCE_ROOT = REPO_ROOT / "tools" / "maintenance"

# ── Helpers ─────────────────────────────────────────────────────────


def _run_maintenance(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    """Run maintenance CLI via subprocess."""
    env = os.environ.copy()
    # Keep subprocess stdout UTF-8 even on Windows consoles with a legacy code page.
    env.setdefault("PYTHONUTF8", "1")
    # Ensure we use test directories when specified
    if "LIFE_INDEX_DATA_DIR" in kwargs:
        env["LIFE_INDEX_DATA_DIR"] = kwargs.pop("LIFE_INDEX_DATA_DIR")
    cmd = [sys.executable, "-m", "tools", "maintenance"] + args
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        encoding="utf-8",
        **kwargs,
    )


def _parse_json_output(proc: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """Parse JSON from subprocess stdout, raising AssertionError on failure."""
    assert proc.returncode == 0, f"Expected exit 0, got {proc.returncode}: stderr={proc.stderr}"
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise AssertionError(f"stdout is not valid JSON: {e}\nstdout={proc.stdout}") from e
    assert isinstance(data, dict), f"Expected JSON object, got {type(data)}"
    return data


def _file_hashes(data_dir: Path) -> dict[str, str]:
    """Compute SHA256 of all files under a directory, relative to it."""
    hashes: dict[str, str] = {}
    if not data_dir.exists():
        return hashes
    for fpath in sorted(data_dir.rglob("*")):
        if fpath.is_file():
            rel = fpath.relative_to(data_dir).as_posix()
            hashes[rel] = hashlib.sha256(fpath.read_bytes()).hexdigest()
    return hashes


DISALLOWED_PROVIDER_IMPORTS = {"anthropic", "openai", "llm_client"}


def _imported_modules(path: Path) -> set[str]:
    """Parse Python file and return set of imported module names."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
    return imports


def _maintenance_files() -> list[Path]:
    """All .py files in tools/maintenance/."""
    if not MAINTENANCE_ROOT.exists():
        return []
    return sorted(MAINTENANCE_ROOT.rglob("*.py"))


# ── Module-scoped fixture for dry-run JSON output ────────────────────
# Runs the full maintenance dry-run once and shares the parsed result
# across all tests that only inspect the JSON structure. This avoids
# repeatedly spawning slow subprocesses (especially search_eval_smoke).


@pytest.fixture(scope="module")
def dry_run_json() -> dict[str, Any]:
    """Run maintenance --dry-run --output=json once per test module."""
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["--dry-run", "--output=json"], LIFE_INDEX_DATA_DIR=tmpdir)
        return _parse_json_output(proc)


# ── CLI surface tests ───────────────────────────────────────────────


def test_maintenance_help_output() -> None:
    """maintenance --help prints usage and exits 0."""
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["--help"], LIFE_INDEX_DATA_DIR=tmpdir)
        assert proc.returncode == 0, f"help failed: {proc.stderr}"
        assert (
            "maintenance" in proc.stdout.lower()
        ), f"help output missing 'maintenance': {proc.stdout[:200]}"


def test_maintenance_dry_run_exits_zero() -> None:
    """maintenance --dry-run exits 0 and produces JSON output."""
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["--dry-run", "--output=json"], LIFE_INDEX_DATA_DIR=tmpdir)
        output = _parse_json_output(proc)
        assert output.get("success") is True, f"Expected success=True: {output}"
        assert "checks" in output, f"Expected 'checks' key: {output}"
        assert "schema_version" in output, f"Expected 'schema_version': {output}"


def test_maintenance_no_args_prints_help() -> None:
    """maintenance with no args prints help and exits 0 or non-zero.

    This test must use a temp data dir to avoid touching the real default
    ~/Documents/Life-Index when LIFE_INDEX_DATA_DIR is unset in the calling shell.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance([], LIFE_INDEX_DATA_DIR=tmpdir)
        # Should print usage info (either via argparse default or help)
        combined = proc.stdout + proc.stderr
        assert "maintenance" in combined.lower() or proc.returncode != 0


# ── Six check categories ────────────────────────────────────────────


def test_six_check_categories_present(dry_run_json: dict[str, Any]) -> None:
    """maintenance --dry-run reports exactly 6 check categories."""
    checks = dry_run_json["checks"]
    assert isinstance(checks, list), f"Expected list, got {type(checks)}"
    assert len(checks) == 6, f"Expected 6 checks, got {len(checks)}"

    expected_categories = {
        "index_freshness",
        "entity_audit",
        "orphan_related_entries",
        "search_eval_smoke",
        "backup_verification",
        "candidate_edges",
    }
    actual_categories = {c["category"] for c in checks}
    assert (
        actual_categories == expected_categories
    ), f"Missing/extra categories. Expected: {expected_categories}, Got: {actual_categories}"


def test_each_check_has_required_fields(dry_run_json: dict[str, Any]) -> None:
    """Each check has category, status, details, and timestamp."""
    for check in dry_run_json["checks"]:
        assert "category" in check, f"Missing 'category' in check: {check}"
        assert "status" in check, f"Missing 'status' in check: {check}"
        assert "details" in check, f"Missing 'details' in check: {check}"
        assert "timestamp" in check, f"Missing 'timestamp' in check: {check}"


def test_status_enum_values(dry_run_json: dict[str, Any]) -> None:
    """All check status values are valid enum members: pass, fail, needs-user-action."""
    valid_statuses = {"pass", "fail", "needs-user-action"}
    for check in dry_run_json["checks"]:
        assert (
            check["status"] in valid_statuses
        ), f"Invalid status '{check['status']}' in check '{check['category']}'"


# ── JSON output format ──────────────────────────────────────────────


def test_json_output_is_valid(dry_run_json: dict[str, Any]) -> None:
    """--output=json produces valid JSON with top-level keys."""
    assert "success" in dry_run_json
    assert "schema_version" in dry_run_json
    assert "checks" in dry_run_json
    assert "summary" in dry_run_json
    assert "timestamp" in dry_run_json
    assert isinstance(dry_run_json["checks"], list)
    assert isinstance(dry_run_json["summary"], dict)


def test_default_output_is_text_report() -> None:
    """Default output (no --output=json) is a human-readable text report."""
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["--dry-run"], LIFE_INDEX_DATA_DIR=tmpdir)
        assert proc.returncode == 0
        # Should contain check category names in text form
        combined = proc.stdout + proc.stderr
        assert "index" in combined.lower(), f"Output missing index check: {combined[:300]}"
        assert "entity" in combined.lower(), f"Output missing entity audit: {combined[:300]}"


# ── Zero-write behavior ─────────────────────────────────────────────


def test_zero_production_writes() -> None:
    """maintenance --dry-run must NOT create or modify ANY file under the target data dir.

    The full directory snapshot (all files, all subdirectories) must be identical
    before and after maintenance --dry-run. This includes .index/, .cache/,
    .life-index/metrics/, and any other subdirectory — zero writes, period.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        data_dir = Path(tmpdir)
        # Create a minimal data dir structure with a journal file
        journals_dir = data_dir / "Journals" / "2026" / "05"
        journals_dir.mkdir(parents=True, exist_ok=True)
        test_file = journals_dir / "life-index_2026-05-21_001.md"
        test_file.write_text(
            "---\ntitle: Test\ndate: 2026-05-21\n---\n# Test\n\nTest content.\n",
            encoding="utf-8",
        )

        # Capture FULL directory snapshot before
        before_hashes = _file_hashes(data_dir)
        assert len(before_hashes) > 0, "Test setup error: no files in data dir"

        # Run maintenance
        proc = _run_maintenance(["--dry-run", "--output=json"], LIFE_INDEX_DATA_DIR=str(data_dir))
        assert proc.returncode == 0

        # Capture FULL directory snapshot after
        after_hashes = _file_hashes(data_dir)

        # Assert ZERO changes: no new files, no modified files, no deleted files
        new_files = set(after_hashes.keys()) - set(before_hashes.keys())
        deleted_files = set(before_hashes.keys()) - set(after_hashes.keys())
        modified_files = {
            k for k in after_hashes if k in before_hashes and after_hashes[k] != before_hashes[k]
        }

        assert new_files == set(), (
            f"maintenance --dry-run created {len(new_files)} new file(s) "
            f"under target data dir: {sorted(new_files)}"
        )
        assert deleted_files == set(), (
            f"maintenance --dry-run deleted {len(deleted_files)} file(s) "
            f"from target data dir: {sorted(deleted_files)}"
        )
        assert modified_files == set(), (
            f"maintenance --dry-run modified {len(modified_files)} file(s) "
            f"in target data dir: {sorted(modified_files)}"
        )


# ── Subprocess boundary ─────────────────────────────────────────────


def test_maintenance_uses_subprocess_not_direct_import() -> None:
    """tools/maintenance/ must not directly import called module internals.

    The maintenance module delegates to existing CLI commands (index, entity,
    eval, backup) via subprocess. It must never import their internals directly.
    """
    disallowed_internal_imports = {
        "tools.build_index",
        "tools.entity",
        "tools.eval.ablation",
        "tools.backup",
        # Allowed: tools.lib.* (shared utilities)
    }

    offenders: list[str] = []
    for path in _maintenance_files():
        imports = _imported_modules(path)
        for imported in imports:
            if any(
                imported == disallowed or imported.startswith(f"{disallowed}.")
                for disallowed in disallowed_internal_imports
            ):
                rel = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"{rel}: {imported}")

    # Allow tools.entity.candidate_edges specifically for the orphan check,
    # but only at the function-import granularity, not wholesale module import.
    # The contract says "subprocess for CLI operations, no imports for called internals."
    assert offenders == [], (
        f"maintenance module directly imports called module internals "
        f"(should use subprocess): {offenders}"
    )


def test_maintenance_no_default_llm_imports() -> None:
    """tools/maintenance/ must not import LLM providers in default path."""
    offenders: list[str] = []
    for path in _maintenance_files():
        imports = _imported_modules(path)
        found = imports & DISALLOWED_PROVIDER_IMPORTS
        if found:
            rel = path.relative_to(REPO_ROOT).as_posix()
            offenders.append(f"{rel}: {sorted(found)}")

    assert offenders == [], f"maintenance module contains disallowed LLM imports: {offenders}"


# ── Schema version contract ─────────────────────────────────────────


def test_schema_version_is_stable(dry_run_json: dict[str, Any]) -> None:
    """JSON output includes a stable schema_version field."""
    sv = dry_run_json.get("schema_version")
    assert sv is not None, "Missing schema_version"
    assert isinstance(sv, str)
    assert sv == "v1.1.1", f"schema_version should match observability contract: {sv}"


# ── Summary contract ────────────────────────────────────────────────


def test_summary_contains_counts(dry_run_json: dict[str, Any]) -> None:
    """summary includes pass_count, fail_count, needs_user_action_count totals."""
    summary = dry_run_json["summary"]
    assert isinstance(summary, dict)
    assert "pass_count" in summary
    assert "fail_count" in summary
    assert "needs_user_action_count" in summary
    assert isinstance(summary["pass_count"], int)
    assert isinstance(summary["fail_count"], int)
    assert isinstance(summary["needs_user_action_count"], int)
    # Sum should equal 6
    total = summary["pass_count"] + summary["fail_count"] + summary["needs_user_action_count"]
    assert total == 6, f"Summary counts should sum to 6: {summary}"


# ── Dry-run flag is required for report ─────────────────────────────


def test_dry_run_flag_controls_report() -> None:
    """--dry-run flag produces the report; without it, behavior is the same
    (maintenance currently only supports dry-run mode)."""
    # Currently, --dry-run is the only mode. The command should work with it.
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["--dry-run", "--help"], LIFE_INDEX_DATA_DIR=tmpdir)
        assert proc.returncode == 0


# ── backup_verification: 0-backup and >0-backup behavior ────────────


def _mock_backup_list(backups: list[dict[str, Any]]):
    """Return a _run_subprocess replacement emitting a success backup --list."""

    def fake_run_subprocess(*_args: Any, **_kwargs: Any) -> tuple[int, str, str, None]:
        stdout = json.dumps({"success": True, "backups": backups})
        return 0, stdout, "", None

    return fake_run_subprocess


class TestBackupVerificationBackupCounts:
    """check_backup_verification treats 0 backups as needs-user-action, not pass."""

    def test_zero_backups_is_needs_user_action_with_initial_backup_hint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.maintenance import checks

        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", "D:/Backups/Life-Index")
        monkeypatch.setattr(checks, "_run_subprocess", _mock_backup_list([]))

        result = checks.check_backup_verification()

        assert result["category"] == "backup_verification"
        assert result["status"] == "needs-user-action"
        assert result["details"]["backup_dest"] == "D:/Backups/Life-Index"
        assert result["details"]["backup_count"] == 0
        assert "0 backups were found" in result["details"]["message"]
        assert "life-index backup --dest" in result["details"]["suggested_action"]

    def test_nonzero_backups_pass_confirms_catalog_not_restore(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.maintenance import checks

        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", "D:/Backups/Life-Index")
        backups = [{"file": "a.zip"}, {"file": "b.zip"}]
        monkeypatch.setattr(checks, "_run_subprocess", _mock_backup_list(backups))

        result = checks.check_backup_verification()

        assert result["category"] == "backup_verification"
        assert result["status"] == "pass"
        assert result["details"]["backup_dest"] == "D:/Backups/Life-Index"
        assert result["details"]["backup_count"] == 2
        assert "catalog is accessible" in result["details"]["message"]
        assert "not verified" in result["details"]["message"]

    @pytest.mark.parametrize("bad_backups", ["garbage", None, 42, {"k": "v"}, [None], ["bad"]])
    def test_non_list_backups_payload_fails_instead_of_counting_or_crashing(
        self, monkeypatch: pytest.MonkeyPatch, bad_backups: Any
    ) -> None:
        from tools.maintenance import checks

        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", "D:/Backups/Life-Index")

        def fake_run_subprocess(*_args: Any, **_kwargs: Any) -> tuple[int, str, str, None]:
            return 0, json.dumps({"success": True, "backups": bad_backups}), "", None

        monkeypatch.setattr(checks, "_run_subprocess", fake_run_subprocess)

        result = checks.check_backup_verification()
        assert result["category"] == "backup_verification"
        assert result["status"] == "fail"
        assert "must be a list" in result["details"]["error"]

    def test_missing_dest_and_corrupt_manifest_fail_end_to_end_without_creating_data_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.backup import BACKUP_CATALOG_NAME, _publish_backup_catalog
        from tools.maintenance import checks

        missing_data_dir = tmp_path / "never-created-data-dir"
        missing_dest = tmp_path / "does-not-exist"
        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", str(missing_dest))

        missing_res = checks.check_backup_verification(data_dir=str(missing_data_dir))
        assert missing_res["status"] == "fail"
        assert not missing_data_dir.exists()

        corrupt_dest = tmp_path / "corrupt-backups"
        corrupt_dest.mkdir()
        (corrupt_dest / BACKUP_CATALOG_NAME).write_text("{not valid json", encoding="utf-8")
        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", str(corrupt_dest))

        corrupt_res = checks.check_backup_verification(data_dir=str(missing_data_dir))
        assert corrupt_res["status"] == "fail"
        assert not missing_data_dir.exists()
        assert (
            _publish_backup_catalog(
                corrupt_dest,
                backup_record={"file": "x.zip"},
                file_entries={},
            )
            is False
        )
        assert (corrupt_dest / BACKUP_CATALOG_NAME).read_text(encoding="utf-8") == "{not valid json"

        bad_schema_dest = tmp_path / "bad-schema-backups"
        bad_schema_dest.mkdir()
        (bad_schema_dest / BACKUP_CATALOG_NAME).write_text(
            json.dumps({"backups": "garbage"}), encoding="utf-8"
        )
        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", str(bad_schema_dest))

        bad_schema_res = checks.check_backup_verification(data_dir=str(missing_data_dir))
        assert bad_schema_res["status"] == "fail"

        non_utf8_dest = tmp_path / "non-utf8-backups"
        non_utf8_dest.mkdir()
        (non_utf8_dest / BACKUP_CATALOG_NAME).write_bytes(b"\xff\xfe\x00\x01")
        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", str(non_utf8_dest))
        non_utf8_res = checks.check_backup_verification(data_dir=str(missing_data_dir))
        assert non_utf8_res["status"] == "fail"

        null_elem_dest = tmp_path / "null-elem-backups"
        null_elem_dest.mkdir()
        (null_elem_dest / BACKUP_CATALOG_NAME).write_text(
            json.dumps({"backups": [None]}), encoding="utf-8"
        )
        monkeypatch.setenv("LIFE_INDEX_BACKUP_DEST", str(null_elem_dest))
        null_elem_res = checks.check_backup_verification(data_dir=str(missing_data_dir))
        assert null_elem_res["status"] == "fail"


# ── orphan_related_entries: shared relation-audit contract ──────────


def _write_sandbox_journal(data_dir: Path, rel: str, related: list[str] | None) -> Path:
    """One sandbox journal/digest file with an optional related_entries list."""
    target = data_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ['title: "F"', "date: 2026-03-07"]
    if related is not None:
        items = ", ".join(f'"{item}"' for item in related)
        lines.append(f"related_entries: [{items}]")
    target.write_text("---\n" + "\n".join(lines) + "\n---\n\nbody\n", encoding="utf-8")
    return target


class TestOrphanRelatedEntriesContract:
    """The orphan check audits related_entries file paths, never entity names.

    Delegated to the shared ``tools.lib.relation_audit`` audit: both journal
    fragments and day digests are scanned, and a reference is judged by the
    canonical live-file rule, not by ``entity_graph.yaml``.
    """

    def test_clean_bidirectional_links_pass_without_entity_graph(
        self, tmp_path: Path
    ) -> None:
        from tools.maintenance import checks

        fragment_rel = "Journals/2026/03/life-index_2026-03-07_001.md"
        digest_rel = "Journals/2026/03/digest_2026-03-07.md"
        _write_sandbox_journal(tmp_path, fragment_rel, [digest_rel])
        _write_sandbox_journal(tmp_path, digest_rel, [fragment_rel])
        assert not (tmp_path / "entity_graph.yaml").exists()

        result = checks.check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["category"] == "orphan_related_entries"
        assert result["status"] == "pass"
        details = result["details"]
        assert details["orphans_found"] == 0
        assert details["scan_complete"] is True
        assert details["journals_scanned"] == 1
        assert details["digests_scanned"] == 1
        assert details["files_scanned"] == 2

    def test_broken_reference_reports_a_structured_orphan(self, tmp_path: Path) -> None:
        from tools.maintenance import checks

        missing = "Journals/2026/03/digest_2026-03-09.md"
        _write_sandbox_journal(
            tmp_path, "Journals/2026/03/life-index_2026-03-07_001.md", [missing]
        )

        result = checks.check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "needs-user-action"
        details = result["details"]
        assert details["orphans_found"] == 1
        assert details["scan_complete"] is True
        orphan = details["orphans"][0]
        assert set(orphan) == {"source_file", "source_kind", "target", "reason"}
        assert orphan["target"] == missing
        assert orphan["reason"] == "missing_target"
        assert "1 broken or invalid related_entries reference(s)" in details["message"]

    def test_entity_graph_names_are_never_compared(self, tmp_path: Path) -> None:
        """``related_entries`` are file paths; a seeded graph must not flag them."""
        from tools.maintenance import checks

        (tmp_path / "entity_graph.yaml").write_text(
            "entities:\n  - primary_name: work\n    aliases: []\n", encoding="utf-8"
        )
        fragment_rel = "Journals/2026/03/life-index_2026-03-07_001.md"
        digest_rel = "Journals/2026/03/digest_2026-03-07.md"
        _write_sandbox_journal(tmp_path, fragment_rel, [digest_rel])
        _write_sandbox_journal(tmp_path, digest_rel, [fragment_rel])

        result = checks.check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "pass"

    def test_orphan_check_is_read_only(self, tmp_path: Path) -> None:
        """The check itself writes nothing (the CLI-level zero-write sibling)."""
        from tools.maintenance import checks

        _write_sandbox_journal(
            tmp_path,
            "Journals/2026/03/life-index_2026-03-07_001.md",
            ["Journals/2026/03/digest_2026-03-09.md"],
        )
        before = _file_hashes(tmp_path)
        assert len(before) > 0

        result = checks.check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "needs-user-action"
        assert _file_hashes(tmp_path) == before


# ── Data Doctor CLI surface additions ───────────────────────────────


def test_maintenance_repair_help_lists_ack_flag() -> None:
    """maintenance repair exposes the --ack confirmation flag."""
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["repair", "--help"], LIFE_INDEX_DATA_DIR=tmpdir)
        assert proc.returncode == 0, proc.stderr
        assert "--ack" in proc.stdout


def test_maintenance_restore_help_lists_list_and_archive_path() -> None:
    """maintenance restore exposes --list and --archive-path modes."""
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = _run_maintenance(["restore", "--help"], LIFE_INDEX_DATA_DIR=tmpdir)
        assert proc.returncode == 0, proc.stderr
        assert "--list" in proc.stdout
        assert "--archive-path" in proc.stdout
        assert "--dry-run" in proc.stdout
        assert "--apply" in proc.stdout


def test_maintenance_restore_list_empty_data_dir_is_read_only() -> None:
    """restore --list on an empty data dir succeeds without creating files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        data_dir = Path(tmpdir)
        before = _file_hashes(data_dir)

        proc = _run_maintenance(["restore", "--list", "--json"], LIFE_INDEX_DATA_DIR=tmpdir)
        payload = _parse_json_output(proc)

        assert payload["success"] is True
        assert payload["schema_version"] == "m33.maintenance_restore.v0"
        assert payload["archives"] == []
        assert _file_hashes(data_dir) == before


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
