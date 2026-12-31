"""Tests for ``life-index edit --add-attachment`` transactional staging."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tools.edit_journal import edit_journal
from tools.edit_journal.__main__ import main
from tools.lib.frontmatter import parse_frontmatter
from tools.lib.revisions import list_revisions
from tools.verify.core import run_verify

DATE = "2026-03-05"


def _run_cli(monkeypatch: pytest.MonkeyPatch, *argv: str) -> tuple[int, dict]:
    captured: list[dict] = []
    monkeypatch.setattr("tools.edit_journal.__main__._emit_json", captured.append)
    monkeypatch.setattr(sys, "argv", ["edit_journal", *argv])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert captured, "CLI did not emit a JSON payload"
    return int(exc_info.value.code), captured[0]


def _make_source(tmp_path: Path, name: str, content: bytes = b"attachment-bytes") -> Path:
    sources = tmp_path / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    path = sources / name
    path.write_bytes(content)
    return path


def _write_structured_journal(data_dir: Path, frontmatter: str | None = None) -> Path:
    journal = data_dir / "Journals" / "2026" / "03" / f"life-index_{DATE}_001.md"
    journal.parent.mkdir(parents=True, exist_ok=True)
    fm = (
        frontmatter
        if frontmatter is not None
        else ('title: "结构化日志"\n' f"date: {DATE}\n" 'topic: ["work"]\n' 'abstract: "摘要"')
    )
    journal.write_text(f"---\n{fm}\n---\n\n# 结构化日志\n\n正文内容\n", encoding="utf-8")
    return journal


def _month_dir(data_dir: Path, date: str = DATE) -> Path:
    year, month = date.split("-")[:2]
    return data_dir / "attachments" / year / month


def _attachment_files(data_dir: Path) -> list[Path]:
    root = data_dir / "attachments"
    if not root.exists():
        return []
    return sorted(path for path in root.rglob("*") if path.is_file())


def _staging_dirs(data_dir: Path) -> list[Path]:
    root = data_dir / "attachments"
    if not root.exists():
        return []
    return sorted(root.glob(".write-stage-*"))


def _assert_no_attachment_side_effects(data_dir: Path, journal: Path, before: bytes) -> None:
    assert _attachment_files(data_dir) == []
    assert not _month_dir(data_dir).exists()
    assert _staging_dirs(data_dir) == []
    assert list_revisions(journal) == []
    assert journal.read_bytes() == before


def test_cli_add_attachment_archives_file_and_verify_passes(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    source = _make_source(tmp_path, "receipt.pdf", b"%PDF-1.4 receipt")

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(source),
    )

    assert code == 0, payload
    assert payload["success"] is True
    rel_path = "../../../attachments/2026/03/receipt.pdf"
    assert payload["attachments_processed"] == 1
    assert payload["attachments_added"] == [rel_path]

    archived = isolated_data_dir / "attachments" / "2026" / "03" / "receipt.pdf"
    assert archived.read_bytes() == b"%PDF-1.4 receipt"
    revisions = list_revisions(journal)
    assert len(revisions) == 1
    assert revisions[0].read_bytes() == original
    assert payload["revision_path"] == str(revisions[0])

    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    stored = metadata["attachments"]
    assert len(stored) == 1
    assert stored[0]["filename"] == "receipt.pdf"
    assert stored[0]["rel_path"] == rel_path
    assert stored[0]["original_name"] == "receipt.pdf"
    assert stored[0]["description"] == ""
    assert stored[0]["size"] == len(b"%PDF-1.4 receipt")
    assert payload["changes"]["attachments"] == {
        "old": None,
        "new": stored,
    }

    verify = run_verify()
    assert verify["success"] is True
    assert verify["issues_count"] == 0


def test_repeatable_add_attachment_appends_after_existing_attachments_in_order(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing = [
        "../../../attachments/2026/03/existing-a.pdf",
        {
            "filename": "existing-b.png",
            "rel_path": "../../../attachments/2026/03/existing-b.png",
            "description": "旧图",
        },
    ]
    frontmatter = (
        'title: "已有附件"\n'
        f"date: {DATE}\n"
        f"attachments: {json.dumps(existing, ensure_ascii=False)}\n"
        'topic: ["work"]'
    )
    journal = _write_structured_journal(isolated_data_dir, frontmatter)
    first = _make_source(tmp_path, "first.txt", b"first")
    second = _make_source(tmp_path, "second.jpg", b"second")

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(first),
        "--add-attachment",
        str(second),
    )

    assert code == 0, payload
    assert payload["success"] is True
    expected_added = [
        "../../../attachments/2026/03/first.txt",
        "../../../attachments/2026/03/second.jpg",
    ]
    assert payload["attachments_processed"] == 2
    assert payload["attachments_added"] == expected_added

    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    stored = metadata["attachments"]
    assert stored[:2] == existing
    assert [entry["filename"] for entry in stored[2:]] == ["first.txt", "second.jpg"]
    assert [entry["rel_path"] for entry in stored[2:]] == expected_added
    assert payload["changes"]["attachments"] == {"old": existing, "new": stored}
    assert (
        isolated_data_dir / "attachments" / "2026" / "03" / "first.txt"
    ).read_bytes() == b"first"
    assert (
        isolated_data_dir / "attachments" / "2026" / "03" / "second.jpg"
    ).read_bytes() == b"second"


def test_add_attachment_collision_adds_suffix_without_clobbering(
    isolated_data_dir: Path, tmp_path: Path
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    existing_file = month_dir / "report.pdf"
    existing_file.write_bytes(b"old-report")
    source = _make_source(tmp_path, "report.pdf", b"new-report")

    result = edit_journal(journal, {"add_attachments": [str(source)]})

    assert result["success"] is True, result
    assert result["attachments_added"] == ["../../../attachments/2026/03/report_001.pdf"]
    assert existing_file.read_bytes() == b"old-report"
    assert (month_dir / "report_001.pdf").read_bytes() == b"new-report"
    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    assert metadata["attachments"][0]["filename"] == "report_001.pdf"
    assert _staging_dirs(isolated_data_dir) == []


def test_dry_run_with_add_attachment_copies_nothing_and_previews(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    source = _make_source(tmp_path, "diagram.png", b"png-bytes")

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(source),
        "--dry-run",
    )

    assert code == 0, payload
    assert payload["success"] is True
    rel_path = "../../../attachments/2026/03/diagram.png"
    assert payload["attachments_processed"] == 1
    assert payload["attachments_added"] == [rel_path]
    assert rel_path in payload["preview"]["frontmatter"]
    assert payload["changes"]["attachments"]["new"][0]["rel_path"] == rel_path
    assert journal.read_bytes() == original
    assert _attachment_files(isolated_data_dir) == []
    assert not _month_dir(isolated_data_dir).exists()
    assert list_revisions(journal) == []


@pytest.mark.parametrize("mixed", [False, True], ids=["missing_only", "mixed_valid_and_missing"])
def test_fail_closed_on_missing_attachment(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mixed: bool,
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    valid = _make_source(tmp_path, "valid.png", b"valid")
    missing = tmp_path / "sources" / "missing.pdf"
    flags = ["--add-attachment", str(missing)]
    if mixed:
        flags = ["--add-attachment", str(valid), "--add-attachment", str(missing)]

    code, payload = _run_cli(monkeypatch, "--journal", str(journal), *flags)

    assert code == 1
    assert payload["success"] is False
    error = payload["error"]
    assert error["code"] == "E0100"
    assert error["details"]["missing_paths"] == [str(missing)]
    _assert_no_attachment_side_effects(isolated_data_dir, journal, original)


def test_fail_closed_on_directory_url_and_blank_paths(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    directory = tmp_path / "sources" / "folder"
    directory.mkdir(parents=True, exist_ok=True)

    for bad in (str(directory), "https://example.com/a.pdf", "", "   "):
        result = edit_journal(journal, {"add_attachments": [bad]})
        assert result["success"] is False, bad
        assert result["error"]["code"] == "E0001", result
        _assert_no_attachment_side_effects(isolated_data_dir, journal, original)

    code, payload = _run_cli(monkeypatch, "--journal", str(journal), "--add-attachment", "")
    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0001"
    _assert_no_attachment_side_effects(isolated_data_dir, journal, original)


def test_raw_fragment_allows_add_attachment_and_preserves_body_and_notes(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fragment = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-05_001.md"
    fragment.parent.mkdir(parents=True, exist_ok=True)
    boundary = "0123456789abcdef0123456789abcdef"
    note_header = (
        '{"id":"fedcba9876543210fedcba9876543210",'
        '"noted_at":"2026-03-06T09:00:00+08:00","by":"alfred","based_on":[]}'
    )
    suffix = (
        "\n\n原话一字不改\n第二行也一字不改\n\n"
        f"<!-- life-index:note {boundary} {note_header} -->\n"
        "批注区原样保留\n"
        f"<!-- /life-index:note {boundary} -->\n"
    )
    fragment.write_text(
        "---\n"
        "kind: fragment\n"
        'id: "' + "a" * 32 + '"\n'
        f"date: {DATE}\n"
        f"notes_boundary: {boundary}\n"
        "---" + suffix,
        encoding="utf-8",
    )
    original = fragment.read_bytes()
    source = _make_source(tmp_path, "photo.jpg", b"jpg-bytes")

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(fragment),
        "--add-attachment",
        str(source),
    )

    assert code == 0, payload
    assert payload["success"] is True
    assert payload["content_modified"] is False
    assert payload["attachments_processed"] == 1
    assert payload["attachments_added"] == ["../../../attachments/2026/03/photo.jpg"]
    archived = isolated_data_dir / "attachments" / "2026" / "03" / "photo.jpg"
    assert archived.read_bytes() == b"jpg-bytes"
    assert payload["revision_path"] is not None
    assert Path(payload["revision_path"]).read_bytes() == original
    from tools.lib.journal_rewrite import split_journal_bytes

    before_split = split_journal_bytes(original)
    after_split = split_journal_bytes(fragment.read_bytes())
    assert before_split is not None and after_split is not None
    assert after_split.suffix == before_split.suffix

    # Search --has-attachments & journal get immediately reflect attachment_count == 1
    from tools.journal.__main__ import run_journal_get
    from tools.search_journals.__main__ import run_search

    got = run_journal_get(path="Journals/2026/03/life-index_2026-03-05_001.md")
    assert got["success"] is True
    assert got["data"]["attachment_count"] == 1
    found = run_search(has_attachments=True)
    assert found["total_matches"] == 1
    assert found["merged_results"][0]["attachment_count"] == 1

    # Raw bulk overwrite & body edits remain strictly refused with E0505
    bad_bulk = edit_journal(fragment, {"attachments": ["a.png"]})
    assert bad_bulk["success"] is False
    assert bad_bulk["error"]["code"] == "E0505"
    assert bad_bulk["error"]["details"]["field"] == "attachments"
    bad_body = edit_journal(fragment, {}, append_content="should fail")
    assert bad_body["success"] is False
    assert bad_body["error"]["code"] == "E0505"


def test_raw_fragment_add_attachment_extracts_compact_exif_from_jpeg(
    isolated_data_dir: Path, tmp_path: Path
) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    fragment = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-05_002.md"
    fragment.parent.mkdir(parents=True, exist_ok=True)
    fragment.write_text(
        "---\n"
        "kind: fragment\n"
        'id: "' + "c" * 32 + '"\n'
        f"date: {DATE}\n"
        "---\n\n带照片 EXIF 的碎片\n",
        encoding="utf-8",
    )
    img_path = tmp_path / "camera.jpg"
    img = Image.new("RGB", (16, 16), color=(10, 20, 30))
    exif = img.getexif()
    exif[0x010F] = "Apple"
    exif[0x0110] = "iPhone 15 Pro"
    exif[0x0132] = "2026:03:05 14:20:00"
    img.save(img_path, format="JPEG", exif=exif)

    result = edit_journal(fragment, {"add_attachments": [str(img_path)]})
    assert result["success"] is True, result
    assert result["attachment_exif"] == [
        {
            "rel_path": "../../../attachments/2026/03/camera.jpg",
            "exif": {"capture_time": "2026-03-05T14:20:00", "camera": "iPhone 15 Pro"},
        }
    ]
    metadata, _body = parse_frontmatter(fragment.read_text(encoding="utf-8"))
    assert metadata["attachments"][0]["exif"] == {
        "capture_time": "2026-03-05T14:20:00",
        "camera": "iPhone 15 Pro",
    }


def test_unreplaceable_journal_fails_closed_before_attachment_staging(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    source = _make_source(tmp_path, "photo.jpg", b"jpg-bytes")

    target = journal
    link = journal.parent / "life-index_2026-03-05_002.md"
    try:
        os.symlink(journal, link)
    except (OSError, NotImplementedError):
        monkeypatch.setattr("tools.lib.journal_rewrite.os.access", lambda *args: False)
    else:
        target = link

    result = edit_journal(target, {"add_attachments": [str(source)]})

    assert result["success"] is False
    assert result["error"]["code"] == "E0200"
    _assert_no_attachment_side_effects(isolated_data_dir, journal, original)
    assert _staging_dirs(isolated_data_dir) == []


def test_add_attachment_uses_set_date_for_target_month(
    isolated_data_dir: Path, tmp_path: Path
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    source = _make_source(tmp_path, "old-note.txt", b"note")

    result = edit_journal(
        journal,
        {"date": "2025-11-02", "add_attachments": [str(source)]},
    )

    assert result["success"] is True, result
    assert result["attachments_added"] == ["../../../attachments/2025/11/old-note.txt"]
    archived = isolated_data_dir / "attachments" / "2025" / "11" / "old-note.txt"
    assert archived.read_bytes() == b"note"
    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    assert metadata["date"] == "2025-11-02"
    assert metadata["attachments"][0]["rel_path"] == ("../../../attachments/2025/11/old-note.txt")


def test_add_attachment_in_place_reuse_matches_dry_run_and_makes_no_copy(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    existing = month_dir / "photo.jpg"
    existing.write_bytes(b"orphan-photo")

    code, dry_payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(existing),
        "--dry-run",
    )

    rel_path = "../../../attachments/2026/03/photo.jpg"
    assert code == 0, dry_payload
    assert dry_payload["success"] is True
    assert dry_payload["attachments_added"] == [rel_path]
    assert dry_payload["changes"]["attachments"]["new"][0]["filename"] == "photo.jpg"
    assert journal.read_bytes() == original
    assert _attachment_files(isolated_data_dir) == [existing]
    assert existing.read_bytes() == b"orphan-photo"
    assert list_revisions(journal) == []

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(existing),
    )

    assert code == 0, payload
    assert payload["success"] is True
    assert payload["attachments_added"] == dry_payload["attachments_added"] == [rel_path]
    assert _attachment_files(isolated_data_dir) == [existing]
    assert existing.read_bytes() == b"orphan-photo"
    assert not (month_dir / "photo_001.jpg").exists()
    assert list_revisions(journal)

    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    stored = metadata["attachments"]
    assert len(stored) == 1
    assert stored[0]["filename"] == "photo.jpg"
    assert stored[0]["rel_path"] == rel_path
    assert stored[0]["original_name"] == "photo.jpg"
    assert "reused_in_place" not in stored[0]
    assert not any(key.startswith("_") for key in stored[0])


def test_add_attachment_external_collision_predicts_suffix_in_dry_run_and_real_write(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    existing = month_dir / "report.pdf"
    existing.write_bytes(b"old-report")
    source = _make_source(tmp_path, "report.pdf", b"new-report")

    code, dry_payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(source),
        "--dry-run",
    )

    expected = ["../../../attachments/2026/03/report_001.pdf"]
    assert code == 0, dry_payload
    assert dry_payload["attachments_added"] == expected
    assert dry_payload["changes"]["attachments"]["new"][0]["filename"] == "report_001.pdf"
    assert journal.read_bytes() == original
    assert _attachment_files(isolated_data_dir) == [existing]
    assert existing.read_bytes() == b"old-report"
    assert list_revisions(journal) == []

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(source),
    )

    assert code == 0, payload
    assert payload["attachments_added"] == dry_payload["attachments_added"] == expected
    assert existing.read_bytes() == b"old-report"
    assert (month_dir / "report_001.pdf").read_bytes() == b"new-report"
    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    assert [entry["filename"] for entry in metadata["attachments"]] == ["report_001.pdf"]


def test_two_external_files_with_same_basename_predict_consistent_suffixes(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    first = tmp_path / "first" / "photo.jpg"
    first.parent.mkdir(parents=True, exist_ok=True)
    first.write_bytes(b"first-photo")
    second = tmp_path / "second" / "photo.jpg"
    second.parent.mkdir(parents=True, exist_ok=True)
    second.write_bytes(b"second-photo")

    code, dry_payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(first),
        "--add-attachment",
        str(second),
        "--dry-run",
    )

    expected = [
        "../../../attachments/2026/03/photo.jpg",
        "../../../attachments/2026/03/photo_001.jpg",
    ]
    assert code == 0, dry_payload
    assert dry_payload["attachments_added"] == expected
    assert [entry["filename"] for entry in dry_payload["changes"]["attachments"]["new"]] == [
        "photo.jpg",
        "photo_001.jpg",
    ]
    assert journal.read_bytes() == original
    assert _attachment_files(isolated_data_dir) == []
    assert not _month_dir(isolated_data_dir).exists()

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--add-attachment",
        str(first),
        "--add-attachment",
        str(second),
    )

    assert code == 0, payload
    assert payload["attachments_added"] == dry_payload["attachments_added"] == expected
    archived_dir = _month_dir(isolated_data_dir)
    assert (archived_dir / "photo.jpg").read_bytes() == b"first-photo"
    assert (archived_dir / "photo_001.jpg").read_bytes() == b"second-photo"
    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    assert [entry["filename"] for entry in metadata["attachments"]] == [
        "photo.jpg",
        "photo_001.jpg",
    ]


def test_journal_replace_failure_after_in_place_reuse_keeps_original_file(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _write_structured_journal(isolated_data_dir)
    original = journal.read_bytes()
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    existing = month_dir / "photo.jpg"
    existing.write_bytes(b"orphan-photo")

    def fail_replace(*args, **kwargs):
        raise OSError("simulated journal replace failure")

    monkeypatch.setattr("tools.edit_journal.replace_journal_bytes", fail_replace)

    result = edit_journal(journal, {"add_attachments": [str(existing)]})

    assert result["success"] is False
    assert result["error"]["code"] == "E0200"
    assert journal.read_bytes() == original
    assert existing.exists()
    assert existing.read_bytes() == b"orphan-photo"
    assert _attachment_files(isolated_data_dir) == [existing]
    assert not (month_dir / "photo_001.jpg").exists()
    assert _staging_dirs(isolated_data_dir) == []


def test_remove_attachment_removes_legacy_and_dict_entries_leaving_files_intact(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = month_dir / "legacy.png"
    legacy_file.write_bytes(b"legacy-bytes")
    photo_file = month_dir / "photo.jpg"
    photo_file.write_bytes(b"photo-bytes")
    report_file = month_dir / "report.pdf"
    report_file.write_bytes(b"report-bytes")

    existing = [
        "attachments/2026/03/legacy.png",
        {
            "filename": "photo.jpg",
            "rel_path": "../../../attachments/2026/03/photo.jpg",
            "description": "图",
        },
        {"filename": "report.pdf", "path": "attachments/2026/03/report.pdf"},
        {"filename": "keep.txt", "rel_path": "../../../attachments/2026/03/keep.txt"},
    ]
    frontmatter = (
        'title: "移除附件"\n'
        f"date: {DATE}\n"
        f"attachments: {json.dumps(existing, ensure_ascii=False)}\n"
        'topic: ["work"]'
    )
    journal = _write_structured_journal(isolated_data_dir, frontmatter)
    original = journal.read_bytes()

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--remove-attachment",
        "attachments/2026/03/legacy.png",
        "--remove-attachment",
        "attachments/2026/03/photo.jpg",
        "--remove-attachment",
        "report.pdf",
    )

    assert code == 0, payload
    assert payload["success"] is True
    assert payload["attachments_removed"] == [
        "attachments/2026/03/legacy.png",
        "../../../attachments/2026/03/photo.jpg",
        "attachments/2026/03/report.pdf",
    ]
    assert payload["changes"]["attachments"] == {
        "old": existing,
        "new": [existing[3]],
    }
    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    assert metadata["attachments"] == [existing[3]]
    assert "remove_attachments" not in metadata

    assert legacy_file.read_bytes() == b"legacy-bytes"
    assert photo_file.read_bytes() == b"photo-bytes"
    assert report_file.read_bytes() == b"report-bytes"
    revisions = list_revisions(journal)
    assert len(revisions) == 1
    assert revisions[0].read_bytes() == original


def test_remove_attachment_dry_run_and_real_removal_of_all_entries(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    archived = month_dir / "foo.png"
    archived.write_bytes(b"legacy-file")
    existing = [
        {
            "filename": "foo.png",
            "rel_path": "../../../attachments/2026/03/foo.png",
        }
    ]
    frontmatter = (
        'title: "清空附件"\n'
        f"date: {DATE}\n"
        f"attachments: {json.dumps(existing, ensure_ascii=False)}\n"
        'topic: ["work"]'
    )
    journal = _write_structured_journal(isolated_data_dir, frontmatter)
    original = journal.read_bytes()

    code, dry_payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--remove-attachment",
        "../../../attachments/2026/03/foo.png",
        "--dry-run",
    )

    assert code == 0, dry_payload
    assert dry_payload["success"] is True
    assert dry_payload["attachments_removed"] == ["../../../attachments/2026/03/foo.png"]
    assert dry_payload["changes"]["attachments"] == {"old": existing, "new": []}
    assert "attachments: []" in dry_payload["preview"]["frontmatter"]
    assert journal.read_bytes() == original
    assert archived.read_bytes() == b"legacy-file"
    assert list_revisions(journal) == []

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--remove-attachment",
        "attachments/2026/03/foo.png",
    )

    assert code == 0, payload
    assert payload["attachments_removed"] == ["../../../attachments/2026/03/foo.png"]
    metadata, _body = parse_frontmatter(journal.read_text(encoding="utf-8"))
    assert metadata["attachments"] == []
    assert archived.exists()
    assert archived.read_bytes() == b"legacy-file"
    assert list_revisions(journal)


def test_remove_attachment_on_raw_fragment_removes_frontmatter_ref_only(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fragment = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-05_001.md"
    fragment.parent.mkdir(parents=True, exist_ok=True)
    suffix = "\n\n原话一字不改，行内引用 ![](../../../attachments/2026/03/inline.png) 也绝不动\n"
    fragment.write_text(
        "---\n"
        "kind: fragment\n"
        'id: "' + "a" * 32 + '"\n'
        f"date: {DATE}\n"
        'attachments: ["attachments/2026/03/foo.png"]\n'
        "---" + suffix,
        encoding="utf-8",
    )
    archived = isolated_data_dir / "attachments" / "2026" / "03" / "foo.png"
    archived.parent.mkdir(parents=True, exist_ok=True)
    archived.write_bytes(b"foo-bytes")
    original = fragment.read_bytes()

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(fragment),
        "--remove-attachment",
        "attachments/2026/03/foo.png",
    )

    assert code == 0, payload
    assert payload["success"] is True
    assert payload["content_modified"] is False
    assert payload["attachments_removed"] == ["attachments/2026/03/foo.png"]
    assert archived.read_bytes() == b"foo-bytes"
    assert list_revisions(fragment)
    assert Path(payload["revision_path"]).read_bytes() == original
    from tools.lib.journal_rewrite import split_journal_bytes

    before_split = split_journal_bytes(original)
    after_split = split_journal_bytes(fragment.read_bytes())
    assert before_split is not None and after_split is not None
    assert after_split.suffix == before_split.suffix

    # Body-only inline attachment is not in frontmatter attachments -> E0001, body untouched
    code_inline, payload_inline = _run_cli(
        monkeypatch,
        "--journal",
        str(fragment),
        "--remove-attachment",
        "attachments/2026/03/inline.png",
    )
    assert code_inline == 1
    assert payload_inline["error"]["code"] == "E0001"
    after_inline = split_journal_bytes(fragment.read_bytes())
    assert after_inline is not None
    assert after_inline.suffix == before_split.suffix


@pytest.mark.parametrize(
    "bad_value",
    [
        [],
        None,
        "attachments/2026/03/foo.png",
        [""],
        ["   "],
        ["attachments/2026/03/foo.png\nattachments/2026/03/bar.png"],
        [123],
    ],
)
def test_remove_attachment_invalid_input_refused_with_E0001(
    isolated_data_dir: Path, bad_value
) -> None:
    existing = [{"filename": "foo.png", "rel_path": "../../../attachments/2026/03/foo.png"}]
    frontmatter = (
        'title: "非法移除参数"\n'
        f"date: {DATE}\n"
        f"attachments: {json.dumps(existing, ensure_ascii=False)}\n"
        'topic: ["work"]'
    )
    journal = _write_structured_journal(isolated_data_dir, frontmatter)
    original = journal.read_bytes()

    result = edit_journal(journal, {"remove_attachments": bad_value})

    assert result["success"] is False, bad_value
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == "remove_attachments"
    assert journal.read_bytes() == original
    assert list_revisions(journal) == []


def test_remove_attachment_missing_target_refused_with_E0001(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    month_dir = _month_dir(isolated_data_dir)
    month_dir.mkdir(parents=True, exist_ok=True)
    existing_file = month_dir / "foo.png"
    existing_file.write_bytes(b"foo")
    existing = [{"filename": "foo.png", "rel_path": "../../../attachments/2026/03/foo.png"}]
    frontmatter = (
        'title: "缺失目标"\n'
        f"date: {DATE}\n"
        f"attachments: {json.dumps(existing, ensure_ascii=False)}\n"
        'topic: ["work"]'
    )
    journal = _write_structured_journal(isolated_data_dir, frontmatter)
    original = journal.read_bytes()

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--remove-attachment",
        "attachments/2026/03/missing.png",
    )

    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0001"
    assert payload["error"]["details"]["field"] == "remove_attachments"
    assert payload["error"]["details"]["missing_targets"] == ["attachments/2026/03/missing.png"]
    assert journal.read_bytes() == original
    assert existing_file.read_bytes() == b"foo"
    assert list_revisions(journal) == []


def test_remove_attachment_ambiguous_target_refused_with_E0001(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    march_file = isolated_data_dir / "attachments" / "2026" / "03" / "foo.jpg"
    april_file = isolated_data_dir / "attachments" / "2026" / "04" / "foo.jpg"
    for path, content in ((march_file, b"march"), (april_file, b"april")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    existing = [
        {"filename": "foo.jpg", "rel_path": "../../../attachments/2026/03/foo.jpg"},
        {"filename": "foo.jpg", "rel_path": "../../../attachments/2026/04/foo.jpg"},
    ]
    frontmatter = (
        'title: "歧义目标"\n'
        f"date: {DATE}\n"
        f"attachments: {json.dumps(existing, ensure_ascii=False)}\n"
        'topic: ["work"]'
    )
    journal = _write_structured_journal(isolated_data_dir, frontmatter)
    original = journal.read_bytes()

    code, payload = _run_cli(
        monkeypatch,
        "--journal",
        str(journal),
        "--remove-attachment",
        "attachments/2026/03/foo.jpg",
        "--remove-attachment",
        "foo.jpg",
    )

    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0001"
    assert payload["error"]["details"]["field"] == "remove_attachments"
    assert payload["error"]["details"]["ambiguous_target"] == "foo.jpg"
    assert journal.read_bytes() == original
    assert march_file.read_bytes() == b"march"
    assert april_file.read_bytes() == b"april"
    assert list_revisions(journal) == []
