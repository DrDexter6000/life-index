#!/usr/bin/env python3
"""Contract tests: edit_journal response shape and golden snapshots."""

import json
from pathlib import Path
from unittest.mock import patch

from tools.edit_journal import edit_journal

REQUIRED_EDIT_FIELDS = {
    "success",
    "journal_path",
    "revision_path",
    "changes",
    "content_modified",
    "indices_updated",
    "fts_row_updated",
    "pending_marked",
    "index_b_updated",
    "metadata_cache_updated",
    "error",
}


def _load_golden(name: str) -> dict:
    return json.loads((Path(__file__).parent / "goldens" / name).read_text(encoding="utf-8"))


def _index_b_refresh_fixture() -> dict:
    return {
        "success": True,
        "updated": True,
        "artifact": "index-b",
        "payload": {"written_docs": [".life-index/index-b/manifest.json"]},
    }


def test_edit_response_has_all_required_fields(tmp_path: Path) -> None:
    journal_path = tmp_path / "life-index_2026-03-14_001.md"
    journal_path.write_text(
        '---\ntitle: "Original"\ndate: 2026-03-14\n---\n\n\nBody\n',
        encoding="utf-8",
    )

    with (
        patch("tools.edit_journal.mark_pending"),
        patch("tools.edit_journal.refresh_index_b", return_value=_index_b_refresh_fixture()),
    ):
        result = edit_journal(
            journal_path=journal_path,
            frontmatter_updates={"title": "Updated"},
        )

    for field in REQUIRED_EDIT_FIELDS:
        assert field in result, f"Missing required field: {field}"


def test_edit_result_matches_golden_snapshot(tmp_path: Path) -> None:
    journal_path = tmp_path / "life-index_2026-03-14_001.md"
    journal_path.write_text(
        '---\ntitle: "Original"\ndate: 2026-03-14\n---\n\n\nBody\n',
        encoding="utf-8",
    )

    with (
        patch("tools.edit_journal.mark_pending"),
        patch("tools.edit_journal.save_revision_bytes", return_value="REVISION_PATH"),
        patch("tools.edit_journal.refresh_index_b", return_value=_index_b_refresh_fixture()),
    ):
        result = edit_journal(
            journal_path=journal_path,
            frontmatter_updates={"title": "Updated"},
            replace_content="New body",
        )

    normalized = dict(result)
    normalized["journal_path"] = "JOURNAL_PATH"

    assert normalized == _load_golden("edit_result.json")


def test_edit_of_a_malformed_scalar_field_keeps_the_other_metadata(
    isolated_data_dir: Path,
) -> None:
    """D1: a list where a scalar belongs costs only that field.

    The edit commits a parsable fragment: the list title is flattened to text,
    topic and date survive, the FTS row is complete (not queued, not raw text)
    and the metadata cache stores the same values. The fragment must stay
    searchable by a token that only occurs in its body.
    """
    journal_path = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-04_001.md"
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    journal_path.write_text(
        "---\ntitle: [not, a, string]\ndate: 2026-03-04\ntopic: [life]\n---\n\nraw body token\n",
        encoding="utf-8",
    )

    with patch("tools.edit_journal.refresh_index_b", return_value=_index_b_refresh_fixture()):
        result = edit_journal(
            journal_path=journal_path,
            frontmatter_updates={"weather": "sunny"},
        )

    assert result["success"] is True, result.get("error")
    assert result["fts_row_updated"] is True
    assert result["pending_marked"] is False
    assert result["fts_row"] == {
        "status": "complete",
        "reason": None,
        "recovery": None,
    }
    assert result["metadata_cache_updated"] is True

    import sqlite3

    conn = sqlite3.connect(str(isolated_data_dir / ".index" / "journals_fts.db"))
    try:
        row = conn.execute(
            "SELECT title, date, topic FROM journals WHERE path = ?",
            ("Journals/2026/03/life-index_2026-03-04_001.md",),
        ).fetchone()
    finally:
        conn.close()
    assert row == ("not, a, string", "2026-03-04", "life")

    # The fragment is still reachable from its FTS row after the edit.
    from tools.search_journals.core import hierarchical_search

    response = hierarchical_search(query="raw body token", level=3)

    assert response["success"] is True, response.get("error")
    hits = {
        str(item.get("path") or "").replace("\\", "/")
        for item in (response.get("merged_results") or [])
    }
    assert str(journal_path).replace("\\", "/") in hits


def test_edit_response_omits_attachment_result_keys_unless_requested(tmp_path: Path) -> None:
    journal_path = tmp_path / "life-index_2026-03-14_001.md"
    journal_path.write_text(
        '---\ntitle: "Original"\ndate: 2026-03-14\n---\n\n\nBody\n',
        encoding="utf-8",
    )

    with (
        patch("tools.edit_journal.mark_pending"),
        patch("tools.edit_journal.refresh_index_b", return_value=_index_b_refresh_fixture()),
    ):
        result = edit_journal(
            journal_path=journal_path,
            frontmatter_updates={"title": "Updated"},
        )

    assert result["success"] is True
    assert "attachments_added" not in result
    assert "attachments_removed" not in result
    assert "attachments_processed" not in result


def test_edit_remove_attachment_reports_removed_and_keeps_disk_file(
    isolated_data_dir: Path,
) -> None:
    journal_path = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-06_001.md"
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    journal_path.write_text(
        "---\n"
        'title: "Legacy attachment"\n'
        "date: 2026-03-06\n"
        'attachments: ["attachments/2026/03/legacy.png"]\n'
        "---\n\nBody\n",
        encoding="utf-8",
    )
    archived = isolated_data_dir / "attachments" / "2026" / "03" / "legacy.png"
    archived.parent.mkdir(parents=True, exist_ok=True)
    archived.write_bytes(b"legacy-bytes")
    original = journal_path.read_bytes()

    with patch("tools.edit_journal.refresh_index_b", return_value=_index_b_refresh_fixture()):
        result = edit_journal(
            journal_path=journal_path,
            frontmatter_updates={"remove_attachments": ["attachments/2026/03/legacy.png"]},
        )

    assert result["success"] is True, result.get("error")
    assert result["attachments_removed"] == ["attachments/2026/03/legacy.png"]
    assert result["changes"]["attachments"] == {
        "old": ["attachments/2026/03/legacy.png"],
        "new": [],
    }
    assert archived.read_bytes() == b"legacy-bytes"
    assert result["revision_path"] is not None
    assert Path(result["revision_path"]).read_bytes() == original
    from tools.lib.frontmatter import parse_frontmatter

    metadata, _body = parse_frontmatter(journal_path.read_text(encoding="utf-8"))
    assert metadata["attachments"] == []


def test_edit_remove_attachment_on_new_form_fragment_keeps_body_and_disk_file(
    isolated_data_dir: Path,
) -> None:
    fragment = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-06_001.md"
    fragment.parent.mkdir(parents=True, exist_ok=True)
    boundary = "0123456789abcdef0123456789abcdef"
    note_header = (
        '{"id":"fedcba9876543210fedcba9876543210",'
        '"noted_at":"2026-03-07T09:00:00+08:00","by":"alfred","based_on":[]}'
    )
    suffix = (
        "\n\nraw words — untouched\n\n"
        f"<!-- life-index:note {boundary} {note_header} -->\n"
        "note text — untouched\n"
        f"<!-- /life-index:note {boundary} -->\n"
    )
    fragment.write_text(
        "---\n"
        "kind: fragment\n"
        'id: "' + "b" * 32 + '"\n'
        "date: 2026-03-06\n"
        f"notes_boundary: {boundary}\n"
        'attachments: ["attachments/2026/03/legacy.png"]\n'
        "---" + suffix,
        encoding="utf-8",
    )
    archived = isolated_data_dir / "attachments" / "2026" / "03" / "legacy.png"
    archived.parent.mkdir(parents=True, exist_ok=True)
    archived.write_bytes(b"legacy-bytes")
    original = fragment.read_bytes()

    with patch("tools.edit_journal.refresh_index_b", return_value=_index_b_refresh_fixture()):
        result = edit_journal(
            journal_path=fragment,
            frontmatter_updates={"remove_attachments": ["attachments/2026/03/legacy.png"]},
        )

    assert result["success"] is True, result.get("error")
    assert result["content_modified"] is False
    assert result["attachments_removed"] == ["attachments/2026/03/legacy.png"]
    assert archived.read_bytes() == b"legacy-bytes"
    assert result["revision_path"] is not None
    assert Path(result["revision_path"]).read_bytes() == original
    from tools.lib.journal_rewrite import split_journal_bytes

    before_split = split_journal_bytes(original)
    after_split = split_journal_bytes(fragment.read_bytes())
    assert before_split is not None and after_split is not None
    assert after_split.suffix == before_split.suffix
    from tools.lib.frontmatter import parse_frontmatter

    metadata, _body = parse_frontmatter(fragment.read_text(encoding="utf-8"))
    assert metadata["attachments"] == []
