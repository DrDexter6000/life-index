"""Contract tests for the steward commands (B3).

Covers the two-session race (row 1), the backup/restore recovery boundary
(row 16), the scan-honesty rule (row 8), and the public-contract docs parity
(API.md section + E10xx block, ARCHITECTURE stored-form section, the
classification SSOT row, the playbook and SKILL.md pointers).
"""

from __future__ import annotations

import json
from pathlib import Path

from tests._api_docs import read_api_docs
from tests.unit.steward_test_support import (
    FRAGMENT_A_ID,
    ITEM_A,
    fragment,
    marker_line,
    pending_line,
    steward_text,
)
from tools.backup import create_backup, restore_backup
from tools.steward.files import steward_path, resolve_fragments
from tools.steward.show import show_steward
from tools.steward.write import write_steward

REPO_ROOT = Path(__file__).resolve().parents[2]


def _first_write(body_text: str) -> dict:
    result = write_steward({"text": body_text, "expected_sha256": None, "withdrawn": []})
    assert result["success"] is True, result
    return result


# ---------------------------------------------------------------------------
# Row 1: two sessions write in turn; the loser re-reads and retries
# ---------------------------------------------------------------------------


def test_two_sessions_serialize_through_the_sha_precondition(isolated_data_dir: Path):
    body_v1 = steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),))
    session_a_read = _first_write(body_v1)

    # Session B holds the same sha and writes revision 2 first.
    body_v2 = steward_text(about=(marker_line(item_id=ITEM_A, text="第二版。"),))
    session_b_write = write_steward(
        {"text": body_v2, "expected_sha256": session_a_read["file_sha256"], "withdrawn": []}
    )
    assert session_b_write["success"] is True

    # Session A's write (still holding the revision-1 sha) is refused.
    body_v3 = steward_text(about=(marker_line(item_id=ITEM_A, text="第三版。"),))
    session_a_write = write_steward(
        {"text": body_v3, "expected_sha256": session_a_read["file_sha256"], "withdrawn": []}
    )
    assert session_a_write["success"] is False
    assert session_a_write["error"]["code"] == "E1000"
    assert session_a_write["error"]["details"]["reason"] == "sha_changed"

    # A re-runs show, then retries from what it serves.
    fresh = show_steward()
    assert fresh["file_sha256"] == session_b_write["file_sha256"]
    session_a_retry = write_steward(
        {"text": body_v3, "expected_sha256": fresh["file_sha256"], "withdrawn": []}
    )
    assert session_a_retry["success"] is True
    assert session_a_retry["revision"] == 3


# ---------------------------------------------------------------------------
# Row 8: source states are honest about scan completeness
# ---------------------------------------------------------------------------


def test_missing_answer_is_never_reported_as_empty(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="今天开始散步。")
    body = steward_text(about=(pending_line(item_id=ITEM_A, text="今天开始散步。"),))
    _first_write(body)
    # Another fragment file becomes unreadable: the scan is now incomplete.
    stray = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-08_001.md"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"\xff\xfe not utf-8")
    shown = show_steward()
    assert shown["sources_complete"] is False
    assert shown["unreadable_paths"] == ["Journals/2026/03/life-index_2026-03-08_001.md"]
    item = next(item for item in shown["items"] if item["id"] == ITEM_A)
    assert item["source_state"] is None
    assert any(problem["kind"] == "source_scan_incomplete" for problem in shown["problems"])
    stray.unlink()


def test_resolve_fragments_reports_read_failures(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="可读碎片。")
    stray = isolated_data_dir / "Journals" / "2026" / "04" / "life-index_2026-04-01_001.md"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"\xff\xfe not utf-8")
    resolution = resolve_fragments({FRAGMENT_A_ID})
    assert resolution.complete is False
    assert resolution.files_seen == 2
    assert len(resolution.hits[FRAGMENT_A_ID]) == 1
    stray.unlink()


# ---------------------------------------------------------------------------
# Row 16: backup --full carries alfred.md + its stored revisions; both restore
# paths behave
# ---------------------------------------------------------------------------


def _prepare_archive(isolated_data_dir: Path) -> bytes:
    from tests.unit.steward_test_support import write_payload

    fragment(isolated_data_dir, text="今天开始散步。")
    first = _first_write(steward_text(about=(pending_line(item_id=ITEM_A, text="今天开始散步。"),)))
    live_before = steward_path().read_bytes()
    # A real second write (re-sending the same pending form would now be a
    # byte-identical replay, by correction 2).
    second = write_steward(
        write_payload(
            steward_text(
                about=(pending_line(item_id=ITEM_A, text="今天开始散步。"),),
                rules=(marker_line(item_id="a6b7c8d9", text="先引用再整理。"),),
            ),
            first["file_sha256"],
        )
    )
    assert second["success"] is True, second
    assert second["deduplicated"] is False
    assert live_before != steward_path().read_bytes()
    return live_before


def test_full_backup_and_manifest_restore_recreate_steward_bytes(
    isolated_data_dir: Path, tmp_path: Path
):
    live_before = _prepare_archive(isolated_data_dir)
    backup_dest = tmp_path / "backups"
    backup = create_backup(str(backup_dest), full=True)
    assert backup["success"] is True, backup["errors"]
    manifest = json.loads(Path(backup["recovery_manifest_path"]).read_text(encoding="utf-8"))
    paths = {artifact["path"] for artifact in manifest["artifacts"]}
    assert "alfred.md" in paths
    assert ".revisions/alfred.rev1.md" in paths
    alfred_artifact = next(a for a in manifest["artifacts"] if a["path"] == "alfred.md")
    assert alfred_artifact["classification"] == "canonical_source"

    restore_dir = tmp_path / "restored"
    restore_dir.mkdir()
    restore = restore_backup(backup["backup_path"], str(restore_dir))
    assert restore["success"] is True, restore["errors"]
    assert restore["restore_mode"] == "manifest_verified"
    restored_live = (restore_dir / "alfred.md").read_bytes()
    restored_revision = (restore_dir / ".revisions" / "alfred.rev1.md").read_bytes()
    assert restored_live == steward_path().read_bytes()
    assert restored_revision == live_before


def test_legacy_restore_without_steward_artifacts_is_unchanged(
    isolated_data_dir: Path, tmp_path: Path
):
    # A pre-B3 backup cannot contain alfred.md; the legacy restore path is
    # deliberately not widened (draft §5.1 place 4).
    backup_dir = tmp_path / "legacy-backup"
    (backup_dir / "Journals").mkdir(parents=True)
    fragment(isolated_data_dir, text="今天开始散步。")
    import shutil

    shutil.copytree(isolated_data_dir / "Journals", backup_dir / "Journals", dirs_exist_ok=True)
    restore_dir = tmp_path / "restored-legacy"
    restore_dir.mkdir()
    restore = restore_backup(str(backup_dir), str(restore_dir))
    assert restore["success"] is True
    assert restore["restore_mode"] == "legacy_unverified"
    assert not (restore_dir / "alfred.md").exists()


def test_incremental_backup_picks_up_a_changed_alfred_md(isolated_data_dir: Path, tmp_path: Path):
    _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="一。"),)))
    backup_dest = tmp_path / "backups"
    first_backup = create_backup(str(backup_dest), full=True)
    assert first_backup["success"] is True

    from tests.unit.steward_test_support import write_payload

    shown = show_steward()
    write_steward(
        write_payload(
            steward_text(about=(marker_line(item_id=ITEM_A, text="二。"),)),
            shown["file_sha256"],
        )
    )
    incremental = create_backup(str(backup_dest))
    assert incremental["success"] is True
    backup_subdir = Path(incremental["backup_path"])
    restored_live = (backup_subdir / "alfred.md").read_bytes()
    assert restored_live == steward_path().read_bytes()


def test_incremental_backup_restore_preserves_standing_docs_entity_graph_and_revisions(
    isolated_data_dir: Path, tmp_path: Path
):
    _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="一。"),)))
    entity_graph = isolated_data_dir / "entity_graph.yaml"
    entity_graph.write_text("entities: []\n", encoding="utf-8")
    backup_dest = tmp_path / "backups"
    first_backup = create_backup(str(backup_dest), full=True)
    assert first_backup["success"] is True

    from tests.unit.steward_test_support import write_payload

    shown = show_steward()
    write_steward(
        write_payload(
            steward_text(about=(marker_line(item_id=ITEM_A, text="二。"),)),
            shown["file_sha256"],
        )
    )
    entity_graph.write_text("entities:\n  - id: person-a\n", encoding="utf-8")
    incremental = create_backup(str(backup_dest))
    assert incremental["success"] is True

    restore_dir = tmp_path / "restored-incremental"
    restore_dir.mkdir()
    restore = restore_backup(str(incremental["backup_path"]), str(restore_dir))
    assert restore["success"] is True
    assert restore["restore_mode"] == "legacy_unverified"
    assert (restore_dir / "alfred.md").read_bytes() == steward_path().read_bytes()
    assert (restore_dir / "entity_graph.yaml").read_bytes() == entity_graph.read_bytes()
    assert (restore_dir / ".revisions" / "alfred.rev1.md").exists()


# ---------------------------------------------------------------------------
# Public-contract docs parity
# ---------------------------------------------------------------------------


def test_envelope_schema_version_is_pinned():
    from tools.steward import STEWARD_ENVELOPE_SCHEMA_VERSION

    assert STEWARD_ENVELOPE_SCHEMA_VERSION == "m16.steward.v1"
    shown = show_steward()
    assert shown["schema_version"] == "m16.steward.v1"


def test_api_md_documents_the_steward_section_and_e10xx_block():
    api = read_api_docs()
    assert "## steward" in api
    for code in ("E1000", "E1001", "E1002", "E1003"):
        assert code in api
    assert "steward | E10xx" in api


def test_architecture_md_owns_the_stored_form():
    architecture = (REPO_ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "### 4.13" in architecture
    assert "steward stored form" in architecture
    assert "| steward | Core | C2, C8 |" in architecture


def test_playbook_and_skill_pointers_exist():
    assert (REPO_ROOT / "references" / "STEWARD_PLAYBOOK.md").is_file()
    skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "STEWARD_PLAYBOOK.md" in skill
    assert "steward show" in skill
    assert len(skill.splitlines()) <= 290
