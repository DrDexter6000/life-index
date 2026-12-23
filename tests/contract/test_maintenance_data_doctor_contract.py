"""Contract tests for Data Doctor maintenance commands.

These tests encode the m33 public maintenance envelope before runtime
implementation. All fixture data lives in temporary LIFE_INDEX_DATA_DIR roots.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

EXPECTED_AUDIT_DOMAINS = {
    "layout",
    "search_index",
    "frontmatter",
    "text_encoding",
    "links",
    "attachments",
    "revisions",
    "entity_nodes",
    "entity_relations",
    "import_jobs",
    "migration",
    "backup",
    "config",
    "path_portability",
    "privacy",
}


def _run_maintenance(args: list[str], data_dir: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-m", "tools", "maintenance", *args],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        encoding="utf-8",
    )


def _run_cli(args: list[str], data_dir: Path) -> subprocess.CompletedProcess[str]:
    """Run any ``life-index`` CLI command against a temporary data dir."""
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        encoding="utf-8",
    )


def _parse_json(proc: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert proc.returncode == 0, (
        f"expected exit 0, got {proc.returncode}\n" f"stdout={proc.stdout}\nstderr={proc.stderr}"
    )
    payload = json.loads(proc.stdout)
    assert isinstance(payload, dict)
    return payload


def _file_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _write_minimal_fixture(data_dir: Path) -> None:
    journal_dir = data_dir / "Journals" / "2026" / "06"
    journal_dir.mkdir(parents=True)
    (journal_dir / "life-index_2026-06-01_001.md").write_text(
        "---\n"
        "title: Audit Fixture\n"
        "date: 2026-06-01\n"
        "topic: testing\n"
        "---\n"
        "# Audit Fixture\n\n"
        "This fixture intentionally omits generated indexes.\n",
        encoding="utf-8",
    )
    config_dir = data_dir / ".life-index"
    config_dir.mkdir()
    (config_dir / "config.yaml").write_text(
        "api_key: sk-test-secret-should-not-leak\n",
        encoding="utf-8",
    )


def _write_detector_fixture(data_dir: Path) -> None:
    _write_minimal_fixture(data_dir)

    bad_frontmatter_dir = data_dir / "Journals" / "2026" / "07"
    bad_frontmatter_dir.mkdir(parents=True)
    (bad_frontmatter_dir / "life-index_2026-07-01_001.md").write_text(
        "---\n"
        "title: Missing Date\n"
        "source_path: C:\\Users\\dexter\\Desktop\\legacy.md\n"
        "---\n"
        "# Missing Date\n\n"
        "This entry links to [missing](missing-target.md).\n"
        "It also references ![missing attachment](../../../attachments/missing.jpg).\n"
        "Potential token ghp_1234567890abcdefghijklmnopqrstuvwx should be redacted.\n",
        encoding="utf-8",
    )

    (bad_frontmatter_dir / "life-index_2026-07-02_001.md").write_bytes(
        b"---\ntitle: Bad Encoding\ndate: 2026-07-02\n---\nInvalid byte: \xff\n"
    )

    attachments_dir = data_dir / "attachments"
    attachments_dir.mkdir()
    (attachments_dir / "orphan.bin").write_bytes(b"orphan")

    revisions_dir = data_dir / ".revisions"
    revisions_dir.mkdir()
    (revisions_dir / "orphan-revision.md").write_text("orphan", encoding="utf-8")

    (data_dir / "entity_graph.yaml").write_text(
        "entities:\n"
        "  - id: person-a\n"
        "    type: person\n"
        "    primary_name: Alice\n"
        "    aliases: [SharedAlias]\n"
        "    relationships:\n"
        "      - target: missing-person\n"
        "        relation: spouse_of\n"
        "  - id: person-b\n"
        "    type: person\n"
        "    primary_name: Bob\n"
        "    aliases: [SharedAlias]\n"
        "    relationships: []\n",
        encoding="utf-8",
    )

    import_dir = data_dir / ".life-index" / "imports" / "job-001"
    import_dir.mkdir(parents=True)
    (import_dir / "ledger.json").write_text(
        '{"status": "running", "rollback_manifest_rel_path": "missing.json"}',
        encoding="utf-8",
    )

    (data_dir / ".life-index" / "migration_required.marker").write_text(
        "schema drift fixture\n",
        encoding="utf-8",
    )


def _write_repair_fixture(data_dir: Path) -> None:
    _write_minimal_fixture(data_dir)
    attachments_dir = data_dir / "attachments"
    attachments_dir.mkdir()
    (attachments_dir / "keep.bin").write_bytes(b"protected attachment")
    (data_dir / "entity_graph.yaml").write_text("entities: []\n", encoding="utf-8")
    import_dir = data_dir / ".life-index" / "imports" / "job-keep"
    import_dir.mkdir(parents=True)
    ledger_payload = {
        "status": "completed",
        "rollback_manifest_rel_path": ".life-index/imports/job-keep/rollback.json",
    }
    (import_dir / "ledger.json").write_text(json.dumps(ledger_payload), encoding="utf-8")
    (import_dir / "rollback.json").write_text("{}", encoding="utf-8")


def _write_timestamp_duplicate_fixture(data_dir: Path) -> tuple[Path, Path]:
    _write_repair_fixture(data_dir)
    month_dir = data_dir / "Journals" / "2026" / "06"
    canonical = month_dir / "life-index_2026-06-01_001.md"
    duplicate = month_dir / "life-index_2026-06-01_001_20260413_213643_663199.md"
    duplicate.write_text(
        "---\n"
        "title: Prior Audit Fixture\n"
        "date: 2026-06-01\n"
        "topic: testing\n"
        "---\n"
        "# Prior Audit Fixture\n\n"
        "This is a loose timestamped copy that should be archived, not counted.\n",
        encoding="utf-8",
    )
    return canonical, duplicate


def _write_entity_graph_backup_fixture(
    data_dir: Path, backup_name: str = "entity_graph.yaml.backup_20260621_120000"
) -> tuple[Path, Path]:
    _write_repair_fixture(data_dir)
    canonical = data_dir / "entity_graph.yaml"
    canonical.write_text(
        "entities:\n"
        "  - id: project-life-index\n"
        "    type: project\n"
        "    primary_name: Life Index\n"
        "    aliases: [life-index]\n"
        "    relationships: []\n",
        encoding="utf-8",
    )
    backup = data_dir / backup_name
    backup.write_text(
        "entities:\n"
        "  - id: old-project\n"
        "    type: project\n"
        "    primary_name: Old Project\n"
        "    aliases: []\n"
        "    relationships: []\n",
        encoding="utf-8",
    )
    return canonical, backup


def _write_proposal_fixture(data_dir: Path) -> str:
    _write_repair_fixture(data_dir)
    (data_dir / "entity_graph.yaml").write_text(
        "entities:\n"
        "  - id: person-a\n"
        "    type: person\n"
        "    primary_name: Alice\n"
        "    aliases: [Ali]\n"
        "    relationships: []\n"
        "  - id: person-b\n"
        "    type: person\n"
        "    primary_name: Bob\n"
        "    aliases: []\n"
        "    relationships: []\n",
        encoding="utf-8",
    )
    return "Journals/2026/06/life-index_2026-06-01_001.md"


def _write_orphan_attachment_fixture(
    data_dir: Path,
    *,
    orphan_rel: str = "attachments/2026/06/orphan.bin",
    content: bytes = b"orphan attachment unique bytes",
    revision_paths: tuple[str, ...] = (),
) -> Path:
    _write_minimal_fixture(data_dir)
    orphan = data_dir / orphan_rel
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(content)
    for revision_rel in revision_paths:
        revision = data_dir / revision_rel
        revision.parent.mkdir(parents=True, exist_ok=True)
        if revision_rel.startswith(".revisions/"):
            raw_ref = orphan_rel
        else:
            raw_ref = f"../../../{orphan_rel}"
        revision.write_text(
            "---\n"
            "title: Historical Snapshot\n"
            "date: 2026-06-01\n"
            f'attachments: [{{"rel_path": "{raw_ref}", "filename": "orphan.bin"}}]\n'
            "---\n"
            "# Historical Snapshot\n\n"
            f"![old]({raw_ref})\n",
            encoding="utf-8",
        )
    return orphan


def _orphan_issue_id(orphan_rel: str) -> str:
    return f"attachments.orphan_attachment_candidate:{orphan_rel}"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _base_proposal(data_dir: Path, rel_path: str) -> dict[str, Any]:
    return {
        "schema_version": "m33.maintenance_proposal.v0",
        "proposal_id": "proposal-fixture-001",
        "requires_user_ack": True,
        "source": {
            "path": rel_path,
            "sha256": _sha256(data_dir / rel_path),
        },
        "evidence": [
            {
                "issue_id": f"frontmatter.missing_topic:{rel_path}",
                "path": rel_path,
            }
        ],
        "changes": [
            {
                "type": "frontmatter_update",
                "path": rel_path,
                "field": "topic",
                "value": "testing",
            }
        ],
    }


def _write_proposal_file(data_dir: Path, name: str, payload: dict[str, Any]) -> Path:
    path = data_dir / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


class TestMaintenanceAuditContract:
    def test_audit_json_envelope_reports_complete_issue_counts_and_detector_status(
        self, tmp_path: Path
    ) -> None:
        _write_minimal_fixture(tmp_path)

        proc = _run_maintenance(["audit", "--json"], tmp_path)
        payload = _parse_json(proc)

        assert payload["success"] is True
        assert payload["schema_version"] == "m33.maintenance_audit.v0"
        assert payload["command"] == "maintenance audit"
        assert payload["error"] is None

        issues = payload["issues"]
        assert isinstance(issues, list)
        assert issues, "fixture should produce at least one generated-index issue"

        summary = payload["summary"]
        assert summary["total_issues"] == len(issues)
        assert summary["total_issues"] == sum(summary["domain_counts"].values())
        assert set(summary["domain_counts"]) == EXPECTED_AUDIT_DOMAINS
        assert set(summary["detector_status"]) == EXPECTED_AUDIT_DOMAINS
        assert set(summary["detector_status"].values()) <= {"ok", "skipped", "error"}
        assert summary["truncated"] is False
        assert summary["limit"] is None
        assert summary["offset"] == 0
        assert summary["has_more"] is False

        detectors = payload["detectors"]
        assert {detector["domain"] for detector in detectors} == EXPECTED_AUDIT_DOMAINS
        for detector in detectors:
            assert detector["status"] in {"ok", "skipped", "error"}
            assert detector["issue_count"] == summary["domain_counts"][detector["domain"]]

        for issue in issues:
            assert issue["issue_id"]
            assert issue["domain"] in EXPECTED_AUDIT_DOMAINS
            assert issue["risk"] in {"low", "medium", "high"}
            for evidence in issue.get("evidence", []):
                path_value = evidence.get("path")
                if path_value:
                    assert not Path(path_value).is_absolute()

        serialized = json.dumps(payload, ensure_ascii=False)
        assert str(tmp_path) not in serialized
        assert "sk-test-secret-should-not-leak" not in serialized

    def test_audit_json_is_read_only(self, tmp_path: Path) -> None:
        _write_minimal_fixture(tmp_path)
        before = _file_hashes(tmp_path)

        proc = _run_maintenance(["audit", "--json"], tmp_path)
        _parse_json(proc)

        after = _file_hashes(tmp_path)
        assert after == before

    def test_audit_domain_filter_limits_detector_set(self, tmp_path: Path) -> None:
        _write_minimal_fixture(tmp_path)

        proc = _run_maintenance(["audit", "--domain", "layout,frontmatter", "--json"], tmp_path)
        payload = _parse_json(proc)

        expected_domains = {"layout", "frontmatter"}
        assert set(payload["summary"]["domain_counts"]) == expected_domains
        assert set(payload["summary"]["detector_status"]) == expected_domains
        assert {detector["domain"] for detector in payload["detectors"]} == expected_domains
        assert {issue["domain"] for issue in payload["issues"]} <= expected_domains

    def test_sqlite_plus_fresh_index_b_without_legacy_indexes_audits_zero_layout_issues(
        self, tmp_path: Path
    ) -> None:
        """Phase 2B layout contract: a modern archive needs no legacy Markdown indexes.

        An archive whose live artifacts are the SQLite metadata cache and a
        fresh Index B — with no ``INDEX.md`` and no ``index_YYYY*.md`` export
        anywhere — must report zero ``layout`` issues: the legacy generated
        indexes are on-demand exports, and their absence is no longer a
        finding.
        """
        added = _run_cli(
            [
                "fragment",
                "add",
                "--data",
                json.dumps(
                    {"text": "布局契约沙箱", "expressed_at": "2026-06-01T10:00:00+08:00"},
                    ensure_ascii=False,
                ),
            ],
            tmp_path,
        )
        assert added.returncode == 0, added.stdout + added.stderr

        # The legacy Markdown generated indexes do not exist anywhere ...
        assert not (tmp_path / "INDEX.md").exists()
        journals = tmp_path / "Journals"
        assert journals.is_dir()
        assert list(journals.rglob("index_*.md")) == []
        # ... while the live artifacts (SQLite metadata cache + Index B) do.
        assert (tmp_path / ".cache" / "metadata_cache.db").exists()
        assert (tmp_path / ".life-index" / "index-b" / "manifest.json").exists()

        payload = _parse_json(
            _run_maintenance(["audit", "--domain", "layout", "--json"], tmp_path)
        )

        assert payload["summary"]["detector_status"]["layout"] == "ok"
        assert payload["summary"]["domain_counts"]["layout"] == 0
        assert payload["issues"] == []


class TestMaintenanceDetectorAdapters:
    def test_audit_detectors_emit_representative_issue_for_each_domain(
        self, tmp_path: Path
    ) -> None:
        _write_detector_fixture(tmp_path)

        first = _parse_json(_run_maintenance(["audit", "--json"], tmp_path))
        second = _parse_json(_run_maintenance(["audit", "--json"], tmp_path))

        assert set(first["summary"]["domain_counts"]) == EXPECTED_AUDIT_DOMAINS
        assert all(
            first["summary"]["domain_counts"][domain] > 0 for domain in EXPECTED_AUDIT_DOMAINS
        )
        assert {issue["issue_id"] for issue in first["issues"]} == {
            issue["issue_id"] for issue in second["issues"]
        }

        for issue in first["issues"]:
            assert issue["domain"] in EXPECTED_AUDIT_DOMAINS
            assert issue["issue_id"].startswith(f"{issue['domain']}.")
            for evidence in issue.get("evidence", []):
                path_value = evidence.get("path")
                if path_value:
                    assert not Path(path_value).is_absolute()

        serialized = json.dumps(first, ensure_ascii=False)
        assert "sk-test-secret-should-not-leak" not in serialized
        assert "ghp_1234567890abcdefghijklmnopqrstuvwx" not in serialized
        assert str(tmp_path) not in serialized

    def test_detector_error_is_reported_without_truncating_other_domains(
        self, tmp_path: Path
    ) -> None:
        _write_minimal_fixture(tmp_path)
        (tmp_path / "entity_graph.yaml").write_text(
            "entities:\n  - id: [unterminated\n",
            encoding="utf-8",
        )

        payload = _parse_json(
            _run_maintenance(["audit", "--domain", "layout,entity_nodes", "--json"], tmp_path)
        )

        assert payload["summary"]["detector_status"]["entity_nodes"] == "error"
        assert payload["summary"]["detector_status"]["layout"] == "ok"
        assert payload["summary"]["domain_counts"]["layout"] > 0
        assert {detector["domain"] for detector in payload["detectors"]} == {
            "layout",
            "entity_nodes",
        }


class TestMaintenanceAuditLiveFileScanning:
    def test_revisions_and_non_live_markdown_do_not_trigger_live_domains(
        self, tmp_path: Path
    ) -> None:
        month_dir = tmp_path / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True)
        (month_dir / "life-index_2026-03-01_001.md").write_text(
            "---\n"
            "title: Clean Entry\n"
            "date: 2026-03-01\n"
            "topic: testing\n"
            "---\n"
            "# Clean Entry\n\n"
            "Nothing broken here.\n",
            encoding="utf-8",
        )
        stale_content = (
            "---\n"
            "title: Historical Copy\n"
            "date: 2026-03-01\n"
            "source_path: C:\\Users\\dexter\\Desktop\\legacy.md\n"
            "---\n\n"
            "![missing](../../../attachments/deleted.jpg)\n"
            "[broken](missing-target.md)\n"
        )
        non_live_paths = (
            "Journals/2026/03/.revisions/life-index_2026-03-01_001_20260302_101500_000000.md",
            ".revisions/alfred.rev1.md",
            ".trash/old.md",
            ".life-index/nested/old.md",
            ".index/old.md",
            ".cache/old.md",
            "INDEX.md",
            "Journals/2026/03/index_2026-03.md",
            "by-topic/work.md",
        )
        for rel_path in non_live_paths:
            path = tmp_path / rel_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(stale_content, encoding="utf-8")

        payload = _parse_json(
            _run_maintenance(
                [
                    "audit",
                    "--domain",
                    "attachments,links,path_portability",
                    "--json",
                ],
                tmp_path,
            )
        )

        counts = payload["summary"]["domain_counts"]
        assert counts["attachments"] == 0
        assert counts["links"] == 0
        assert counts["path_portability"] == 0
        assert not any(
            issue["type"] in {"missing_attachment", "missing_markdown_target"}
            for issue in payload["issues"]
        )

    def test_live_standing_docs_and_entity_profiles_are_still_scanned(self, tmp_path: Path) -> None:
        (tmp_path / "alfred.md").write_text(
            "---\nschema_version: m16.steward.v1\n---\n\n" "Source: /Users/dexter/old-notes.md\n",
            encoding="utf-8",
        )
        entities_dir = tmp_path / "Entities"
        entities_dir.mkdir()
        (entities_dir / "person-a.md").write_text(
            "---\nentity_id: person-a\n---\n\nSee C:\\Users\\dexter\\notes.md\n",
            encoding="utf-8",
        )

        payload = _parse_json(
            _run_maintenance(["audit", "--domain", "path_portability", "--json"], tmp_path)
        )

        issue_paths = {issue["evidence"][0]["path"] for issue in payload["issues"]}
        assert issue_paths == {"alfred.md", "Entities/person-a.md"}

    def test_missing_attachment_evidence_keeps_source_location_and_line(
        self, tmp_path: Path
    ) -> None:
        month_dir = tmp_path / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True)
        journal_rel = "Journals/2026/03/life-index_2026-03-01_001.md"
        (tmp_path / journal_rel).write_text(
            "---\n"
            "date: 2026-03-01\n"
            "topic: testing\n"
            'attachments: [{"rel_path": "../../../attachments/2026/03/front-missing.jpg", '
            '"filename": "front-missing.jpg"}]\n'
            "---\n"
            "# Entry\n"
            "\n"
            "![body](../../../attachments/2026/03/body-missing.jpg)\n"
            "[doc](../../../attachments/2026/03/report-missing.pdf)\n",
            encoding="utf-8",
        )

        payload = _parse_json(
            _run_maintenance(["audit", "--domain", "attachments", "--json"], tmp_path)
        )

        missing = [issue for issue in payload["issues"] if issue["type"] == "missing_attachment"]
        assert len(missing) == 3
        assert len({issue["issue_id"] for issue in missing}) == 3

        by_ref = {issue["issue_id"]: issue for issue in missing}
        front = by_ref["attachments.missing_attachment:attachments/2026/03/front-missing.jpg"]
        assert front["evidence"][0] == {
            "path": "attachments/2026/03/front-missing.jpg",
            "kind": "missing",
        }
        assert front["evidence"][1] == {
            "path": journal_rel,
            "kind": "source_reference",
            "location": "frontmatter",
            "line": None,
            "raw_ref": "../../../attachments/2026/03/front-missing.jpg",
        }

        body = by_ref["attachments.missing_attachment:attachments/2026/03/body-missing.jpg"]
        assert body["evidence"][0] == {
            "path": "attachments/2026/03/body-missing.jpg",
            "kind": "missing",
        }
        assert body["evidence"][1] == {
            "path": journal_rel,
            "kind": "source_reference",
            "location": "body",
            "line": 8,
            "raw_ref": "../../../attachments/2026/03/body-missing.jpg",
        }

        doc_link = by_ref["attachments.missing_attachment:attachments/2026/03/report-missing.pdf"]
        assert doc_link["evidence"][1] == {
            "path": journal_rel,
            "kind": "source_reference",
            "location": "body",
            "line": 9,
            "raw_ref": "../../../attachments/2026/03/report-missing.pdf",
        }

    def test_missing_bare_legacy_attachment_emits_one_canonical_issue(self, tmp_path: Path) -> None:
        month_dir = tmp_path / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True)
        (month_dir / "life-index_2026-03-01_001.md").write_text(
            "---\n"
            "date: 2026-03-01\n"
            "topic: testing\n"
            "---\n"
            "# Entry\n\n"
            "![pic](missing-photo.jpg)\n",
            encoding="utf-8",
        )

        payload = _parse_json(
            _run_maintenance(["audit", "--domain", "attachments", "--json"], tmp_path)
        )

        missing = [issue for issue in payload["issues"] if issue["type"] == "missing_attachment"]
        assert len(missing) == 1
        assert missing[0]["evidence"][0] == {
            "path": "attachments/2026/03/missing-photo.jpg",
            "kind": "missing",
        }
        assert missing[0]["evidence"][1]["location"] == "body"
        assert missing[0]["evidence"][1]["line"] == 7

    def test_missing_markdown_target_records_target_line_and_deduplicates(
        self, tmp_path: Path
    ) -> None:
        month_dir = tmp_path / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True)
        journal_rel = "Journals/2026/03/life-index_2026-03-01_001.md"
        (tmp_path / journal_rel).write_text(
            "---\n"
            "date: 2026-03-01\n"
            "topic: testing\n"
            "---\n"
            "# Entry\n"
            "\n"
            "First [one](missing-a.md).\n"
            "Second [again](missing-a.md).\n"
            "Third [two](missing-b.md).\n",
            encoding="utf-8",
        )

        payload = _parse_json(_run_maintenance(["audit", "--domain", "links", "--json"], tmp_path))

        issues = [
            issue for issue in payload["issues"] if issue["type"] == "missing_markdown_target"
        ]
        assert len(issues) == 2
        assert len({issue["issue_id"] for issue in issues}) == 2

        by_target = {issue["evidence"][0]["target"]: issue for issue in issues}
        repeated = by_target["missing-a.md"]
        assert repeated["evidence"][0]["path"] == journal_rel
        assert repeated["evidence"][0]["kind"] == "broken_link"
        assert repeated["evidence"][0]["line"] == 7
        assert repeated["evidence"][0]["lines"] == [7, 8]

        single = by_target["missing-b.md"]
        assert single["evidence"][0]["path"] == journal_rel
        assert single["evidence"][0]["line"] == 9
        assert "lines" not in single["evidence"][0]

    def test_bare_legacy_filename_resolves_to_dated_attachments_slot(self, tmp_path: Path) -> None:
        month_dir = tmp_path / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True)
        (month_dir / "life-index_2026-03-01_001.md").write_text(
            "---\n"
            "date: 2026-03-01\n"
            "topic: testing\n"
            'attachments: [{"rel_path": "photo.jpg", "filename": "photo.jpg"}]\n'
            "---\n"
            "# Entry\n\n"
            "![photo](photo.jpg)\n"
            "[photo link](photo.jpg)\n",
            encoding="utf-8",
        )
        attachment = tmp_path / "attachments" / "2026" / "03" / "photo.jpg"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"jpeg")

        payload = _parse_json(
            _run_maintenance(["audit", "--domain", "attachments", "--json"], tmp_path)
        )

        assert payload["summary"]["domain_counts"]["attachments"] == 0
        assert payload["issues"] == []


class TestMaintenancePlanContract:
    def test_plan_returns_repairable_low_risk_index_b_plan(self, tmp_path: Path) -> None:
        _write_detector_fixture(tmp_path)
        audit = _parse_json(_run_maintenance(["audit", "--json"], tmp_path))
        issue_id = next(
            issue["issue_id"]
            for issue in audit["issues"]
            if issue["domain"] == "layout" and issue["repairable"] is True
        )
        # Phase 2B: the only repairable layout finding is a stale/missing
        # Index B navigation tree.
        assert issue_id == "layout.stale_index_b:.life-index/index-b"

        before = _file_hashes(tmp_path)
        plan = _parse_json(_run_maintenance(["plan", "--issue-id", issue_id, "--json"], tmp_path))
        after = _file_hashes(tmp_path)

        assert after == before
        assert plan["success"] is True
        assert plan["schema_version"] == "m33.maintenance_plan.v0"
        assert plan["command"] == "maintenance plan"
        assert plan["issue_id"] == issue_id
        assert plan["repairable"] is True
        assert plan["risk"] == "low"
        assert plan["requires_user_ack"] is True
        assert plan["touched_paths"] == [".life-index/index-b"]
        assert all(not Path(path).is_absolute() for path in plan["touched_paths"])
        assert plan["plan_steps"] == [
            {
                "action": "materialize_index_b",
                "command": ["life-index", "index-tree", "materialize"],
                "write_class": "derived_artifact",
            }
        ]
        assert plan["preconditions"]
        assert plan["post_check_command"]
        assert plan["rollback_story"]
        assert plan["error"] is None

    def test_plan_marks_human_judgment_issue_non_repairable(self, tmp_path: Path) -> None:
        _write_detector_fixture(tmp_path)
        audit = _parse_json(_run_maintenance(["audit", "--json"], tmp_path))
        issue_id = next(
            issue["issue_id"]
            for issue in audit["issues"]
            if issue["domain"] == "frontmatter" and issue["repairable"] is False
        )

        plan = _parse_json(_run_maintenance(["plan", "--issue-id", issue_id, "--json"], tmp_path))

        assert plan["success"] is True
        assert plan["issue_id"] == issue_id
        assert plan["repairable"] is False
        assert plan["requires_user_ack"] is True
        assert plan["touched_paths"]
        assert plan["plan_steps"] == []
        assert "proposal" in plan["non_repairable_reason"].lower()

    def test_plan_unknown_issue_id_returns_structured_error(self, tmp_path: Path) -> None:
        _write_minimal_fixture(tmp_path)

        proc = _run_maintenance(
            ["plan", "--issue-id", "layout.stale_index_b:not-present", "--json"],
            tmp_path,
        )
        assert proc.returncode != 0
        payload = json.loads(proc.stdout)
        assert payload["success"] is False
        assert payload["schema_version"] == "m33.maintenance_plan.v0"
        assert payload["error"]["code"] == "MAINTENANCE_ISSUE_NOT_FOUND"


class TestMaintenanceRepairContract:
    def test_repair_dry_run_for_stale_index_b_changes_no_files(self, tmp_path: Path) -> None:
        _write_repair_fixture(tmp_path)
        issue_id = "layout.stale_index_b:.life-index/index-b"
        before = _file_hashes(tmp_path)

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--dry-run", "--json"], tmp_path)
        )
        after = _file_hashes(tmp_path)

        assert after == before
        assert repair["success"] is True
        assert repair["schema_version"] == "m33.maintenance_repair.v0"
        assert repair["command"] == "maintenance repair"
        assert repair["dry_run"] is True
        assert repair["applied"] is False
        assert repair["planned_paths"] == [".life-index/index-b"]
        assert repair["changed_paths"] == []
        assert repair["error"] is None

    def test_repair_apply_stale_index_b_touches_only_index_b_and_reaudits_clean(
        self, tmp_path: Path
    ) -> None:
        """The Index B repair succeeds cleanly inside its artifact allowlist.

        Materializing Index B writes only ``.life-index/index-b/*`` — never the
        legacy ``INDEX.md`` / ``index_YYYY*.md`` on-demand exports (they are no
        longer part of the layout contract) and never ``by-topic/`` — so the
        repair applies with exit 0 and a follow-up layout audit reports zero
        issues.
        """
        _write_repair_fixture(tmp_path)
        issue_id = "layout.stale_index_b:.life-index/index-b"
        protected_before = {
            path: digest
            for path, digest in _file_hashes(tmp_path).items()
            if not path.startswith(".life-index/index-b/") and not path.startswith(".cache/")
        }

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path)
        )

        assert repair["success"] is True
        assert repair["applied"] is True
        assert repair["changed_paths"]
        assert all(
            path.startswith(".life-index/index-b/") for path in repair["changed_paths"]
        )
        assert ".life-index/index-b/manifest.json" in repair["changed_paths"]
        assert (tmp_path / ".life-index" / "index-b" / "manifest.json").exists()

        protected_after = {
            path: digest
            for path, digest in _file_hashes(tmp_path).items()
            if path in protected_before
        }
        assert protected_after == protected_before
        # The legacy Markdown index is not part of this repair's contract.
        assert not (tmp_path / "INDEX.md").exists()
        assert not list((tmp_path / "Journals").rglob("index_*.md"))

        reaudit = _parse_json(
            _run_maintenance(["audit", "--domain", "layout", "--json"], tmp_path)
        )
        assert reaudit["summary"]["detector_status"]["layout"] == "ok"
        assert reaudit["summary"]["domain_counts"]["layout"] == 0
        assert reaudit["issues"] == []

    def test_repair_apply_search_index_touches_only_index_and_cache(self, tmp_path: Path) -> None:
        _write_repair_fixture(tmp_path)
        issue_id = "search_index.missing_rebuildable_index:.index"

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path)
        )

        assert repair["success"] is True
        assert repair["applied"] is True
        assert repair["changed_paths"]
        assert all(
            path.startswith(".index/")
            or path.startswith(".cache/")
            or path.startswith(".life-index/cache/")
            for path in repair["changed_paths"]
        )
        assert (tmp_path / ".index").exists()

    def test_repair_apply_refuses_human_judgment_issue_without_writes(self, tmp_path: Path) -> None:
        _write_detector_fixture(tmp_path)
        audit = _parse_json(_run_maintenance(["audit", "--json"], tmp_path))
        issue_id = next(
            issue["issue_id"]
            for issue in audit["issues"]
            if issue["domain"] == "frontmatter" and issue["repairable"] is False
        )
        before = _file_hashes(tmp_path)

        proc = _run_maintenance(["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path)

        after = _file_hashes(tmp_path)
        assert after == before
        assert proc.returncode != 0
        payload = json.loads(proc.stdout)
        assert payload["success"] is False
        assert payload["schema_version"] == "m33.maintenance_repair.v0"
        assert payload["error"]["code"] == "MAINTENANCE_REPAIR_NOT_ALLOWED"

    def test_audit_reports_loose_timestamped_journal_copy_as_repairable(
        self, tmp_path: Path
    ) -> None:
        _write_timestamp_duplicate_fixture(tmp_path)

        audit = _parse_json(
            _run_maintenance(["audit", "--domain", "revisions", "--json"], tmp_path)
        )

        issues = [
            issue for issue in audit["issues"] if issue["type"] == "loose_timestamped_journal_copy"
        ]
        assert len(issues) == 1
        issue = issues[0]
        assert issue["repairable"] is True
        assert issue["repair_class"] == "archive"
        assert issue["risk"] == "low"
        assert issue["evidence"][0]["path"] == (
            "Journals/2026/06/life-index_2026-06-01_001_20260413_213643_663199.md"
        )
        assert issue["evidence"][1]["path"] == "Journals/2026/06/life-index_2026-06-01_001.md"

    def test_repair_dry_run_for_loose_timestamped_copy_changes_no_files(
        self, tmp_path: Path
    ) -> None:
        _write_timestamp_duplicate_fixture(tmp_path)
        issue_id = (
            "revisions.loose_timestamped_journal_copy:"
            "Journals/2026/06/life-index_2026-06-01_001_20260413_213643_663199.md"
        )
        before = _file_hashes(tmp_path)

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--dry-run", "--json"], tmp_path)
        )
        after = _file_hashes(tmp_path)

        assert after == before
        assert repair["success"] is True
        assert repair["dry_run"] is True
        assert repair["applied"] is False
        assert repair["planned_paths"] == [
            "Journals/2026/06/life-index_2026-06-01_001.md",
            "Journals/2026/06/life-index_2026-06-01_001_20260413_213643_663199.md",
        ]
        assert repair["changed_paths"] == []

    def test_repair_apply_archives_loose_timestamped_copy_and_preserves_canonical(
        self, tmp_path: Path
    ) -> None:
        canonical, duplicate = _write_timestamp_duplicate_fixture(tmp_path)
        canonical_before = _sha256(canonical)
        duplicate_text = duplicate.read_text(encoding="utf-8")
        issue_id = (
            "revisions.loose_timestamped_journal_copy:"
            "Journals/2026/06/life-index_2026-06-01_001_20260413_213643_663199.md"
        )

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path)
        )

        archived = (
            tmp_path
            / ".trash"
            / "maintenance"
            / "timestamped-journal-copies"
            / "Journals"
            / "2026"
            / "06"
            / "life-index_2026-06-01_001_20260413_213643_663199.md"
        )
        assert repair["success"] is True
        assert repair["applied"] is True
        assert (
            "Journals/2026/06/life-index_2026-06-01_001_20260413_213643_663199.md"
            in repair["changed_paths"]
        )
        assert (
            ".trash/maintenance/timestamped-journal-copies/Journals/2026/06/"
            "life-index_2026-06-01_001_20260413_213643_663199.md"
        ) in repair["changed_paths"]
        assert canonical.exists()
        assert _sha256(canonical) == canonical_before
        assert not duplicate.exists()
        assert archived.read_text(encoding="utf-8") == duplicate_text

        post_audit = _parse_json(
            _run_maintenance(["audit", "--domain", "revisions", "--json"], tmp_path)
        )
        assert all(
            issue["type"] != "loose_timestamped_journal_copy" for issue in post_audit["issues"]
        )

    def test_audit_reports_entity_graph_backup_copy_as_repairable(self, tmp_path: Path) -> None:
        _write_entity_graph_backup_fixture(tmp_path)

        audit = _parse_json(
            _run_maintenance(["audit", "--domain", "revisions", "--json"], tmp_path)
        )

        issues = [issue for issue in audit["issues"] if issue["type"] == "entity_graph_backup_copy"]
        assert len(issues) == 1
        issue = issues[0]
        assert issue["repairable"] is True
        assert issue["repair_class"] == "archive"
        assert issue["risk"] == "low"
        assert issue["evidence"][0]["path"] == "entity_graph.yaml.backup_20260621_120000"
        assert issue["evidence"][1]["path"] == "entity_graph.yaml"

    def test_repair_dry_run_for_entity_graph_backup_changes_no_files(self, tmp_path: Path) -> None:
        _write_entity_graph_backup_fixture(tmp_path)
        issue_id = "revisions.entity_graph_backup_copy:entity_graph.yaml.backup_20260621_120000"
        before = _file_hashes(tmp_path)

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--dry-run", "--json"], tmp_path)
        )
        after = _file_hashes(tmp_path)

        assert after == before
        assert repair["success"] is True
        assert repair["dry_run"] is True
        assert repair["applied"] is False
        assert repair["planned_paths"] == [
            "entity_graph.yaml",
            "entity_graph.yaml.backup_20260621_120000",
        ]
        assert repair["changed_paths"] == []

    def test_repair_apply_archives_entity_graph_backup_and_preserves_canonical(
        self, tmp_path: Path
    ) -> None:
        canonical, backup = _write_entity_graph_backup_fixture(tmp_path)
        canonical_before = _sha256(canonical)
        backup_text = backup.read_text(encoding="utf-8")
        issue_id = "revisions.entity_graph_backup_copy:entity_graph.yaml.backup_20260621_120000"

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path)
        )

        archived = (
            tmp_path
            / ".trash"
            / "maintenance"
            / "entity-graph-backups"
            / "entity_graph.yaml.backup_20260621_120000"
        )
        assert repair["success"] is True
        assert repair["applied"] is True
        assert "entity_graph.yaml.backup_20260621_120000" in repair["changed_paths"]
        assert (
            ".trash/maintenance/entity-graph-backups/entity_graph.yaml.backup_20260621_120000"
            in repair["changed_paths"]
        )
        assert canonical.exists()
        assert _sha256(canonical) == canonical_before
        assert not backup.exists()
        assert archived.read_text(encoding="utf-8") == backup_text

        post_audit = _parse_json(
            _run_maintenance(["audit", "--domain", "revisions", "--json"], tmp_path)
        )
        assert all(issue["type"] != "entity_graph_backup_copy" for issue in post_audit["issues"])

    def test_audit_detects_all_entity_graph_backup_name_variants(self, tmp_path: Path) -> None:
        _write_entity_graph_backup_fixture(
            tmp_path,
            backup_name="entity_graph.yaml.backup_20260506_125632",
        )
        (tmp_path / "entity_graph.yaml.backup.2026-05-05-D5").write_text(
            "entities: []\n",
            encoding="utf-8",
        )

        audit = _parse_json(
            _run_maintenance(["audit", "--domain", "revisions", "--json"], tmp_path)
        )

        issue_paths = {
            issue["evidence"][0]["path"]
            for issue in audit["issues"]
            if issue["type"] == "entity_graph_backup_copy"
        }
        assert issue_paths == {
            "entity_graph.yaml.backup_20260506_125632",
            "entity_graph.yaml.backup.2026-05-05-D5",
        }

    def test_repair_apply_archives_dot_date_entity_graph_backup_variant(
        self, tmp_path: Path
    ) -> None:
        canonical, backup = _write_entity_graph_backup_fixture(
            tmp_path,
            backup_name="entity_graph.yaml.backup.2026-05-05-D5",
        )
        canonical_before = _sha256(canonical)
        backup_text = backup.read_text(encoding="utf-8")
        issue_id = "revisions.entity_graph_backup_copy:entity_graph.yaml.backup.2026-05-05-D5"

        repair = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path)
        )

        archived = (
            tmp_path
            / ".trash"
            / "maintenance"
            / "entity-graph-backups"
            / "entity_graph.yaml.backup.2026-05-05-D5"
        )
        assert repair["success"] is True
        assert repair["applied"] is True
        assert "entity_graph.yaml.backup.2026-05-05-D5" in repair["changed_paths"]
        assert (
            ".trash/maintenance/entity-graph-backups/entity_graph.yaml.backup.2026-05-05-D5"
            in repair["changed_paths"]
        )
        assert canonical.exists()
        assert _sha256(canonical) == canonical_before
        assert not backup.exists()
        assert archived.read_text(encoding="utf-8") == backup_text

        post_audit = _parse_json(
            _run_maintenance(["audit", "--domain", "revisions", "--json"], tmp_path)
        )
        assert all(issue["type"] != "entity_graph_backup_copy" for issue in post_audit["issues"])


class TestMaintenanceOrphanAttachmentQuarantineContract:
    ORPHAN_REL = "attachments/2026/06/orphan.bin"
    JOURNAL_REVISION_REL = (
        "Journals/2026/06/.revisions/life-index_2026-06-01_001_20260602_101500_000000.md"
    )
    DATA_REVISION_REL = ".revisions/alfred.rev1.md"

    def test_audit_plan_and_ack_gated_orphan_archive_contract(self, tmp_path: Path) -> None:
        orphan = _write_orphan_attachment_fixture(tmp_path, orphan_rel=self.ORPHAN_REL)
        content = orphan.read_bytes()
        issue_id = _orphan_issue_id(self.ORPHAN_REL)

        audit = _parse_json(
            _run_maintenance(["audit", "--domain", "attachments", "--json"], tmp_path)
        )
        issues = [
            issue for issue in audit["issues"] if issue["type"] == "orphan_attachment_candidate"
        ]
        assert len(issues) == 1
        issue = issues[0]
        assert issue["issue_id"] == issue_id
        assert issue["repairable"] is True
        assert issue["repair_class"] == "archive"
        assert issue["risk"] == "medium"
        assert issue["evidence"] == [{"path": self.ORPHAN_REL, "kind": "orphan_candidate"}]

        plan = _parse_json(_run_maintenance(["plan", "--issue-id", issue_id, "--json"], tmp_path))
        assert plan["success"] is True
        assert plan["repairable"] is True
        assert plan["requires_user_ack"] is True
        assert plan["touched_paths"] == [self.ORPHAN_REL]
        assert plan["plan_steps"] == [
            {
                "action": "archive_orphan_attachment",
                "command": [
                    "life-index",
                    "maintenance",
                    "repair",
                    "--issue-id",
                    "<issue-id>",
                    "--ack",
                    "--apply",
                ],
                "write_class": "user_data_archive",
            }
        ]
        assert "life-index maintenance restore --archive-path" in plan["rollback_story"]

        before = _file_hashes(tmp_path)
        dry_run = _parse_json(
            _run_maintenance(["repair", "--issue-id", issue_id, "--dry-run", "--json"], tmp_path)
        )
        assert _file_hashes(tmp_path) == before
        assert dry_run["success"] is True
        assert dry_run["dry_run"] is True
        assert dry_run["applied"] is False
        assert dry_run["planned_paths"] == [self.ORPHAN_REL]
        assert dry_run["archive_destination"] == (
            f".trash/maintenance/orphan-attachments/{self.ORPHAN_REL}"
        )
        assert dry_run["changed_paths"] == []

        dry_run_ack = _parse_json(
            _run_maintenance(
                ["repair", "--issue-id", issue_id, "--dry-run", "--ack", "--json"], tmp_path
            )
        )
        assert dry_run_ack["success"] is True
        assert dry_run_ack["archive_destination"] == dry_run["archive_destination"]
        assert _file_hashes(tmp_path) == before

        unacked = _run_maintenance(
            ["repair", "--issue-id", issue_id, "--apply", "--json"], tmp_path
        )
        assert unacked.returncode == 2
        unacked_payload = json.loads(unacked.stdout)
        assert unacked_payload["success"] is False
        assert unacked_payload["error"]["code"] == "MAINTENANCE_REPAIR_ACK_REQUIRED"
        assert _file_hashes(tmp_path) == before
        assert orphan.read_bytes() == content

        repaired = _parse_json(
            _run_maintenance(
                ["repair", "--issue-id", issue_id, "--apply", "--ack", "--json"], tmp_path
            )
        )
        archive_rel = f".trash/maintenance/orphan-attachments/{self.ORPHAN_REL}"
        manifest_rel = f"{archive_rel}.manifest.json"
        assert repaired["success"] is True
        assert repaired["applied"] is True
        assert repaired["archive_path"] == archive_rel
        assert repaired["manifest_path"] == manifest_rel
        assert set(repaired["changed_paths"]) == {self.ORPHAN_REL, archive_rel, manifest_rel}
        assert not orphan.exists()
        archived = tmp_path / archive_rel
        assert archived.is_file()
        assert archived.read_bytes() == content
        manifest = json.loads((tmp_path / manifest_rel).read_text(encoding="utf-8"))
        assert manifest["schema_version"] == "m33.maintenance_archive_manifest.v0"
        assert manifest["status"] == "archived"
        assert manifest["issue_id"] == issue_id
        assert manifest["category"] == "orphan-attachments"
        assert manifest["original_path"] == self.ORPHAN_REL
        assert manifest["archive_path"] == archive_rel
        assert manifest["sha256"] == hashlib.sha256(content).hexdigest()
        assert manifest["size"] == len(content)
        assert isinstance(manifest["archived_at"], str) and manifest["archived_at"]
        assert manifest["historical_revision_refs"] == []
        assert list((tmp_path / ".trash").rglob(".*.tmp")) == []

        post_audit = _parse_json(
            _run_maintenance(["audit", "--domain", "attachments", "--json"], tmp_path)
        )
        assert all(issue["type"] != "orphan_attachment_candidate" for issue in post_audit["issues"])

    def test_historical_revisions_record_advisory_evidence_and_manifest_refs(
        self, tmp_path: Path
    ) -> None:
        _write_orphan_attachment_fixture(
            tmp_path,
            orphan_rel=self.ORPHAN_REL,
            revision_paths=(self.JOURNAL_REVISION_REL, self.DATA_REVISION_REL),
        )
        issue_id = _orphan_issue_id(self.ORPHAN_REL)

        audit = _parse_json(
            _run_maintenance(["audit", "--domain", "attachments", "--json"], tmp_path)
        )
        issue = next(item for item in audit["issues"] if item["issue_id"] == issue_id)
        evidence = issue["evidence"]
        assert evidence[0] == {"path": self.ORPHAN_REL, "kind": "orphan_candidate"}
        revision_evidence = [
            item for item in evidence if item["kind"] == "historical_revision_reference"
        ]
        assert {item["path"] for item in revision_evidence} == {
            self.JOURNAL_REVISION_REL,
            self.DATA_REVISION_REL,
        }
        assert all(set(item) == {"path", "kind"} for item in revision_evidence)

        plan = _parse_json(_run_maintenance(["plan", "--issue-id", issue_id, "--json"], tmp_path))
        assert plan["repairable"] is True
        assert plan["touched_paths"] == [self.ORPHAN_REL]

        repaired = _parse_json(
            _run_maintenance(
                ["repair", "--issue-id", issue_id, "--apply", "--ack", "--json"], tmp_path
            )
        )
        assert repaired["success"] is True
        manifest = json.loads((tmp_path / repaired["manifest_path"]).read_text(encoding="utf-8"))
        assert manifest["historical_revision_refs"] == sorted(
            [self.JOURNAL_REVISION_REL, self.DATA_REVISION_REL]
        )

    def test_stale_live_reference_precondition_refuses_without_changes(
        self, tmp_path: Path
    ) -> None:
        orphan = _write_orphan_attachment_fixture(tmp_path, orphan_rel=self.ORPHAN_REL)
        issue_id = _orphan_issue_id(self.ORPHAN_REL)
        journal = tmp_path / "Journals" / "2026" / "06" / "life-index_2026-06-01_001.md"
        journal.write_text(
            journal.read_text(encoding="utf-8") + f"\n![now live](../../../{self.ORPHAN_REL})\n",
            encoding="utf-8",
        )
        before = _file_hashes(tmp_path)

        proc = _run_maintenance(
            ["repair", "--issue-id", issue_id, "--apply", "--ack", "--json"], tmp_path
        )

        assert proc.returncode == 2
        payload = json.loads(proc.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "MAINTENANCE_REPAIR_PRECONDITION_FAILED"
        assert _file_hashes(tmp_path) == before
        assert orphan.read_bytes() == b"orphan attachment unique bytes"

    def test_missing_orphan_file_precondition_refuses_without_changes(self, tmp_path: Path) -> None:
        orphan = _write_orphan_attachment_fixture(tmp_path, orphan_rel=self.ORPHAN_REL)
        issue_id = _orphan_issue_id(self.ORPHAN_REL)
        orphan.unlink()
        before = _file_hashes(tmp_path)

        proc = _run_maintenance(
            ["repair", "--issue-id", issue_id, "--apply", "--ack", "--json"], tmp_path
        )

        assert proc.returncode == 2
        payload = json.loads(proc.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "MAINTENANCE_REPAIR_PRECONDITION_FAILED"
        assert _file_hashes(tmp_path) == before


class TestMaintenanceRestoreContract:
    ORPHAN_REL = "attachments/2026/06/orphan.bin"
    REVISION_REL = "Journals/2026/06/.revisions/life-index_2026-06-01_001_20260602_101500_000000.md"
    CONTENT = b"restorable orphan bytes\x00\xff"

    def _archive_orphan(self, tmp_path: Path) -> tuple[str, str]:
        _write_orphan_attachment_fixture(
            tmp_path,
            orphan_rel=self.ORPHAN_REL,
            content=self.CONTENT,
            revision_paths=(self.REVISION_REL,),
        )
        repaired = _parse_json(
            _run_maintenance(
                [
                    "repair",
                    "--issue-id",
                    _orphan_issue_id(self.ORPHAN_REL),
                    "--apply",
                    "--ack",
                    "--json",
                ],
                tmp_path,
            )
        )
        return repaired["archive_path"], repaired["manifest_path"]

    def test_restore_list_dry_run_and_apply_round_trip(self, tmp_path: Path) -> None:
        archive_rel, manifest_rel = self._archive_orphan(tmp_path)
        staging_temp = (
            tmp_path
            / ".trash"
            / "maintenance"
            / "orphan-attachments"
            / "attachments"
            / "2026"
            / "06"
            / ".orphan.bin.manifest.json.tmp"
        )
        staging_temp.write_text("partial", encoding="utf-8")

        listed = _parse_json(_run_maintenance(["restore", "--list", "--json"], tmp_path))
        assert listed["success"] is True
        archives = listed["archives"]
        assert listed["items"] == archives
        assert all(not entry["archive_path"].endswith(".manifest.json") for entry in archives)
        assert all(not entry["archive_path"].endswith(".tmp") for entry in archives)
        entry = next(item for item in archives if item["archive_path"] == archive_rel)
        assert entry["original_path"] == self.ORPHAN_REL
        assert entry["sha256"] == hashlib.sha256(self.CONTENT).hexdigest()
        assert entry["size"] == len(self.CONTENT)
        assert entry["status"] == "archived"
        assert entry["manifest_path"] == manifest_rel
        assert entry["historical_revision_refs"] == [self.REVISION_REL]

        before = _file_hashes(tmp_path)
        dry_run = _parse_json(
            _run_maintenance(
                ["restore", "--archive-path", archive_rel, "--dry-run", "--json"], tmp_path
            )
        )
        assert _file_hashes(tmp_path) == before
        assert dry_run["success"] is True
        assert dry_run["dry_run"] is True
        assert dry_run["applied"] is False
        assert dry_run["archive_path"] == archive_rel
        assert dry_run["original_path"] == self.ORPHAN_REL
        assert dry_run["sha256"] == hashlib.sha256(self.CONTENT).hexdigest()
        assert dry_run["historical_revision_refs"] == [self.REVISION_REL]
        assert not (tmp_path / self.ORPHAN_REL).exists()

        applied = _parse_json(
            _run_maintenance(
                ["restore", "--archive-path", archive_rel, "--apply", "--json"], tmp_path
            )
        )
        assert applied["success"] is True
        assert applied["dry_run"] is False
        assert applied["applied"] is True
        assert applied["archive_path"] == archive_rel
        assert applied["original_path"] == self.ORPHAN_REL
        assert applied["sha256"] == hashlib.sha256(self.CONTENT).hexdigest()
        assert (tmp_path / self.ORPHAN_REL).read_bytes() == self.CONTENT
        assert not (tmp_path / archive_rel).exists()
        manifest = json.loads((tmp_path / manifest_rel).read_text(encoding="utf-8"))
        assert manifest["status"] == "restored"
        assert isinstance(manifest["restored_at"], str) and manifest["restored_at"]

        listed_after = _parse_json(_run_maintenance(["restore", "--list", "--json"], tmp_path))
        assert all(item["archive_path"] != archive_rel for item in listed_after["archives"])

    def test_restore_refuses_occupied_target_path(self, tmp_path: Path) -> None:
        archive_rel, _manifest_rel = self._archive_orphan(tmp_path)
        target = tmp_path / self.ORPHAN_REL
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"occupied bytes")
        before = _file_hashes(tmp_path)

        proc = _run_maintenance(
            ["restore", "--archive-path", archive_rel, "--apply", "--json"], tmp_path
        )

        assert proc.returncode == 2
        payload = json.loads(proc.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "MAINTENANCE_RESTORE_TARGET_EXISTS"
        assert _file_hashes(tmp_path) == before
        assert (tmp_path / archive_rel).read_bytes() == self.CONTENT
        assert target.read_bytes() == b"occupied bytes"

    def test_restore_refuses_tampered_archive_hash_mismatch(self, tmp_path: Path) -> None:
        archive_rel, _manifest_rel = self._archive_orphan(tmp_path)
        archived = tmp_path / archive_rel
        archived.write_bytes(archived.read_bytes() + b"tampered")
        before = _file_hashes(tmp_path)

        proc = _run_maintenance(
            ["restore", "--archive-path", archive_rel, "--apply", "--json"], tmp_path
        )

        assert proc.returncode == 2
        payload = json.loads(proc.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "MAINTENANCE_RESTORE_HASH_MISMATCH"
        assert _file_hashes(tmp_path) == before
        assert not (tmp_path / self.ORPHAN_REL).exists()

    def test_restore_rejects_escape_and_manifest_archive_paths(self, tmp_path: Path) -> None:
        _write_orphan_attachment_fixture(tmp_path, orphan_rel=self.ORPHAN_REL, content=self.CONTENT)
        for bad_path in (
            "../escape.bin",
            ".trash/maintenance/orphan-attachments/../../escape.bin",
            ".trash/maintenance/orphan-attachments/orphan.bin.manifest.json",
        ):
            proc = _run_maintenance(
                ["restore", "--archive-path", bad_path, "--apply", "--json"], tmp_path
            )
            assert proc.returncode == 2
            payload = json.loads(proc.stdout)
            assert payload["success"] is False
            assert payload["error"]["code"] == "MAINTENANCE_RESTORE_PATH_INVALID"

    def test_legacy_archive_without_manifest_infers_original_path(self, tmp_path: Path) -> None:
        _write_minimal_fixture(tmp_path)
        legacy_rel = ".trash/maintenance/entity-graph-backups/entity_graph.yaml.backup_legacy"
        legacy = tmp_path / legacy_rel
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_bytes(b"legacy backup bytes")

        listed = _parse_json(_run_maintenance(["restore", "--list", "--json"], tmp_path))
        entry = next(item for item in listed["archives"] if item["archive_path"] == legacy_rel)
        assert entry["original_path"] == "entity_graph.yaml.backup_legacy"
        assert entry["manifest_path"] is None
        assert entry["sha256"] == hashlib.sha256(b"legacy backup bytes").hexdigest()

        before = _file_hashes(tmp_path)
        dry_run = _parse_json(
            _run_maintenance(
                ["restore", "--archive-path", legacy_rel, "--dry-run", "--json"], tmp_path
            )
        )
        assert _file_hashes(tmp_path) == before
        assert dry_run["success"] is True
        assert dry_run["applied"] is False

        applied = _parse_json(
            _run_maintenance(
                ["restore", "--archive-path", legacy_rel, "--apply", "--json"], tmp_path
            )
        )
        assert applied["success"] is True
        assert applied["applied"] is True
        assert (tmp_path / "entity_graph.yaml.backup_legacy").read_bytes() == (
            b"legacy backup bytes"
        )


class TestMaintenanceProposalValidation:
    def test_proposal_validate_accepts_metadata_entity_and_relation_fixtures(
        self, tmp_path: Path
    ) -> None:
        rel_path = _write_proposal_fixture(tmp_path)
        metadata = _base_proposal(tmp_path, rel_path)
        alias = _base_proposal(tmp_path, rel_path)
        alias["proposal_id"] = "proposal-alias"
        alias["changes"] = [{"type": "entity_alias_add", "entity_id": "person-b", "alias": "Bobby"}]
        relation = _base_proposal(tmp_path, rel_path)
        relation["proposal_id"] = "proposal-relation"
        relation["changes"] = [
            {
                "type": "entity_relation_add",
                "source_id": "person-a",
                "target_id": "person-b",
                "relation": "spouse_of",
            }
        ]

        for name, proposal in {
            "metadata.json": metadata,
            "alias.json": alias,
            "relation.json": relation,
        }.items():
            proposal_file = _write_proposal_file(tmp_path, name, proposal)
            before = _file_hashes(tmp_path)

            payload = _parse_json(
                _run_maintenance(
                    ["proposal", "validate", "--file", str(proposal_file), "--json"],
                    tmp_path,
                )
            )

            after = _file_hashes(tmp_path)
            assert after == before
            assert payload["success"] is True
            assert payload["schema_version"] == "m33.maintenance_proposal.v0"
            assert payload["command"] == "maintenance proposal validate"
            assert payload["valid"] is True
            assert payload["proposal_id"] == proposal["proposal_id"]
            assert payload["error"] is None
            assert payload["errors"] == []

    def test_proposal_validate_rejects_unsafe_proposals(self, tmp_path: Path) -> None:
        rel_path = _write_proposal_fixture(tmp_path)
        base = _base_proposal(tmp_path, rel_path)

        cases: dict[str, tuple[dict[str, Any], str]] = {}

        missing_evidence = dict(base)
        missing_evidence["evidence"] = []
        cases["missing_evidence.json"] = (
            missing_evidence,
            "MAINTENANCE_PROPOSAL_MISSING_EVIDENCE",
        )

        invalid_schema = dict(base)
        invalid_schema["schema_version"] = "m33.maintenance_proposal.v9"
        cases["invalid_schema.json"] = (
            invalid_schema,
            "MAINTENANCE_PROPOSAL_INVALID_SCHEMA",
        )

        path_escape = _base_proposal(tmp_path, rel_path)
        path_escape["source"] = {"path": "../escape.md", "sha256": "x"}
        path_escape["changes"] = [
            {
                "type": "frontmatter_update",
                "path": "../escape.md",
                "field": "topic",
                "value": "testing",
            }
        ]
        cases["path_escape.json"] = (
            path_escape,
            "MAINTENANCE_PROPOSAL_PATH_ESCAPE",
        )

        secret_exposure = _base_proposal(tmp_path, rel_path)
        secret_exposure["changes"][0]["value"] = "sk-test-secret-should-not-pass"
        cases["secret.json"] = (
            secret_exposure,
            "MAINTENANCE_PROPOSAL_SECRET_EXPOSURE",
        )

        unsupported_field = _base_proposal(tmp_path, rel_path)
        unsupported_field["changes"][0]["field"] = "content"
        cases["unsupported_field.json"] = (
            unsupported_field,
            "MAINTENANCE_PROPOSAL_UNSUPPORTED_FIELD",
        )

        alias_collision = _base_proposal(tmp_path, rel_path)
        alias_collision["changes"] = [
            {"type": "entity_alias_add", "entity_id": "person-b", "alias": "Alice"}
        ]
        cases["alias_collision.json"] = (
            alias_collision,
            "MAINTENANCE_PROPOSAL_ENTITY_ALIAS_COLLISION",
        )

        missing_ack = _base_proposal(tmp_path, rel_path)
        missing_ack["requires_user_ack"] = False
        cases["missing_ack.json"] = (
            missing_ack,
            "MAINTENANCE_PROPOSAL_MISSING_USER_ACK",
        )

        stale_hash = _base_proposal(tmp_path, rel_path)
        stale_hash["source"]["sha256"] = "0" * 64
        cases["stale_hash.json"] = (
            stale_hash,
            "MAINTENANCE_PROPOSAL_STALE_SOURCE_HASH",
        )

        for name, (proposal, expected_code) in cases.items():
            proposal_file = _write_proposal_file(tmp_path, name, proposal)
            before = _file_hashes(tmp_path)

            proc = _run_maintenance(
                ["proposal", "validate", "--file", str(proposal_file), "--json"],
                tmp_path,
            )

            after = _file_hashes(tmp_path)
            assert after == before
            assert proc.returncode != 0
            payload = json.loads(proc.stdout)
            assert payload["success"] is False
            assert payload["schema_version"] == "m33.maintenance_proposal.v0"
            assert payload["valid"] is False
            assert payload["error"]["code"] == expected_code
