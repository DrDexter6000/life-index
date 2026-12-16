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


def test_raw_fragment_refuses_add_attachment_with_E0505(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fragment = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-05_001.md"
    fragment.parent.mkdir(parents=True, exist_ok=True)
    fragment.write_text(
        "---\n"
        "kind: fragment\n"
        'id: "' + "a" * 32 + '"\n'
        f"date: {DATE}\n"
        "---\n\n原话一字不改\n",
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

    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0505"
    assert payload["error"]["details"]["field"] == "add_attachments"
    _assert_no_attachment_side_effects(isolated_data_dir, fragment, original)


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
