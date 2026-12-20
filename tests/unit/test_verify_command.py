#!/usr/bin/env python3
"""Runtime behavior tests for verify command."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tools.build_index import build_all
from tools.edit_journal import edit_journal
from tools.verify.core import run_verify


def _write_journal(
    journals_dir: Path,
    *,
    year: str,
    month: str,
    filename: str,
    frontmatter: str,
    body: str,
) -> Path:
    target = journals_dir / year / month / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{frontmatter}\n---\n\n{body}\n", encoding="utf-8")
    return target


def _rel_path(base_dir: Path, file_path: Path) -> str:
    return str(file_path.relative_to(base_dir)).replace("\\", "/")


def _create_fts_db(base_dir: Path, indexed_paths: list[str]) -> None:
    index_dir = base_dir / ".index"
    index_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(index_dir / "journals_fts.db")
    try:
        conn.execute("""
            CREATE TABLE journals (
                path TEXT,
                title TEXT,
                content TEXT,
                date TEXT,
                location TEXT,
                weather TEXT,
                topic TEXT,
                project TEXT,
                tags TEXT,
                file_hash TEXT,
                modified_time TEXT
            )
            """)
        for path in indexed_paths:
            conn.execute(
                "INSERT INTO journals VALUES (?, '', '', '', '', '', '', '', '', '', '')",
                (path,),
            )
        conn.commit()
    finally:
        conn.close()


def _create_topic_index(by_topic_dir: Path, links: list[str]) -> None:
    by_topic_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# 主题: work", ""] + [f"- [2026-04-03] [Entry]({link})" for link in links]
    (by_topic_dir / "主题_work.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _check(result: dict, name: str) -> dict:
    return next(check for check in result["checks"] if check["name"] == name)


@pytest.fixture
def verify_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Path]:
    journals_dir = tmp_path / "Journals"
    by_topic_dir = tmp_path / "by-topic"
    attachments_dir = tmp_path / "attachments"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("tools.verify.core.get_journals_dir", lambda: journals_dir)
    monkeypatch.setattr("tools.verify.core.get_by_topic_dir", lambda: by_topic_dir)
    monkeypatch.setattr("tools.verify.core.get_user_data_dir", lambda: tmp_path, raising=False)
    return {
        "base_dir": tmp_path,
        "journals_dir": journals_dir,
        "by_topic_dir": by_topic_dir,
        "attachments_dir": attachments_dir,
    }


class TestVerifyCommand:
    def test_clean_data_all_passed(self, verify_paths: dict[str, Path]) -> None:
        journal_a = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter=(
                'title: "A"\ndate: 2026-04-03\ntopic: ["work"]\nabstract: "Alpha"\n'
                'id: "' + "a" * 32 + '"'
            ),
            body="# A\n\nBody A",
        )
        journal_b = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-04_001.md",
            frontmatter=(
                'title: "B"\ndate: 2026-04-04\ntopic: ["work"]\nabstract: "Beta"\n'
                'id: "' + "b" * 32 + '"'
            ),
            body="# B\n\nBody B",
        )
        indexed = [
            _rel_path(verify_paths["base_dir"], journal_a),
            _rel_path(verify_paths["base_dir"], journal_b),
        ]
        _create_fts_db(verify_paths["base_dir"], indexed)
        _create_topic_index(verify_paths["by_topic_dir"], indexed)

        result = run_verify()

        assert result["success"] is True
        assert result["issues_count"] == 0
        # frontmatter, required fields, FTS, attachments, by-topic, entry ids,
        # day digests, related_entries targets, the steward document, the
        # user profile document
        assert [c["name"] for c in result["checks"]] == [
            "frontmatter_valid",
            "required_fields",
            "fts_consistency",
            "attachment_refs",
            "topic_consistency",
            "entry_ids",
            "digest_files",
            "related_entries",
            "steward_file",
            "user_profile_file",
        ]
        user_profile_check = _check(result, "user_profile_file")
        assert user_profile_check["status"] == "ok"
        assert user_profile_check["count"] == 0
        entry_id_check = _check(result, "entry_ids")
        assert entry_id_check["status"] == "ok"
        assert entry_id_check["issues"] == []
        assert result["total_digests"] == 0
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "ok"
        assert digest_check["count"] == 0

    def test_missing_required_field_detected(self, verify_paths: dict[str, Path]) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter="title: A fragment without a date",
            body="Body",
        )

        result = run_verify()
        frontmatter_check = _check(result, "frontmatter_valid")

        assert frontmatter_check["status"] != "ok"
        assert any("missing date" in issue for issue in frontmatter_check["issues"])

    def test_untitled_fragment_is_not_flagged(self, verify_paths: dict[str, Path]) -> None:
        journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter="date: 2026-04-03",
            body="Body without any title",
        )
        indexed = [_rel_path(verify_paths["base_dir"], journal)]
        _create_fts_db(verify_paths["base_dir"], indexed)

        result = run_verify()
        frontmatter_check = _check(result, "frontmatter_valid")
        required_check = _check(result, "required_fields")

        assert frontmatter_check["status"] == "ok"
        assert frontmatter_check["issues"] == []
        assert required_check["status"] == "ok"
        assert required_check["issues"] == []

    def test_orphan_fts_entry_detected(self, verify_paths: dict[str, Path]) -> None:
        _create_fts_db(verify_paths["base_dir"], ["Journals/2026/04/life-index_2026-04-03_001.md"])

        result = run_verify()
        fts_check = _check(result, "fts_consistency")

        assert fts_check["status"] != "ok"
        assert any("orphan" in issue for issue in fts_check["issues"])

    def test_missing_fts_entry_detected(self, verify_paths: dict[str, Path]) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03',
            body="Body",
        )
        _create_fts_db(verify_paths["base_dir"], [])

        result = run_verify()
        fts_check = _check(result, "fts_consistency")

        assert fts_check["status"] != "ok"
        assert any("missing" in issue for issue in fts_check["issues"])

    def test_broken_attachment_ref_detected(self, verify_paths: dict[str, Path]) -> None:
        journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03',
            body="![](attachments/2026/04/foo.png)",
        )
        indexed = [_rel_path(verify_paths["base_dir"], journal)]
        _create_fts_db(verify_paths["base_dir"], indexed)

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["status"] != "ok"
        assert any("foo.png" in issue for issue in attachment_check["issues"])

    def test_topic_index_orphan_detected(self, verify_paths: dict[str, Path]) -> None:
        _create_fts_db(verify_paths["base_dir"], [])
        _create_topic_index(
            verify_paths["by_topic_dir"],
            ["Journals/2026/04/life-index_2026-04-03_001.md"],
        )

        result = run_verify()
        topic_check = _check(result, "topic_consistency")

        assert topic_check["status"] != "ok"
        assert any("orphan" in issue for issue in topic_check["issues"])

    def test_verify_output_json_structure(self, verify_paths: dict[str, Path]) -> None:
        result = run_verify()

        assert set(result.keys()) >= {
            "success",
            "total_journals",
            "checks",
            "issues_count",
            "suggestion",
        }

    def test_edit_revision_is_not_treated_as_canonical_fts_input(
        self, verify_paths: dict[str, Path]
    ) -> None:
        journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03\ntopic: ["work"]\nabstract: "Alpha"',
            body="Body before edit",
        )
        first_build = build_all(incremental=False)
        assert first_build["success"] is True

        edit_result = edit_journal(
            journal_path=journal,
            frontmatter_updates={"weather": "Clear"},
        )
        assert edit_result["success"] is True
        revision_path = Path(edit_result["revision_path"])
        assert revision_path.is_file()

        rebuild = build_all(incremental=False)
        assert rebuild["success"] is True
        with sqlite3.connect(verify_paths["base_dir"] / ".index" / "journals_fts.db") as conn:
            fts_paths = {row[0] for row in conn.execute("SELECT path FROM journals")}
        revision_rel_path = _rel_path(verify_paths["base_dir"], revision_path)
        assert revision_rel_path not in fts_paths

        result = run_verify()
        fts_check = _check(result, "fts_consistency")

        assert result["total_journals"] == 1
        assert fts_check["status"] == "ok"
        assert fts_check["issues"] == []

    def test_revision_exclusion_preserves_real_missing_and_orphan_detection(
        self, verify_paths: dict[str, Path]
    ) -> None:
        indexed_journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "Indexed"\ndate: 2026-04-03',
            body="Indexed body",
        )
        missing_journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-04_001.md",
            frontmatter='title: "Missing"\ndate: 2026-04-04',
            body="Missing body",
        )
        revision_dir = indexed_journal.parent / ".revisions"
        revision_dir.mkdir()
        revision = revision_dir / "life-index_2026-04-03_001_20260719_120000_000000.md"
        revision.write_bytes(indexed_journal.read_bytes())
        orphan_path = "Journals/2026/04/life-index_2026-04-05_001.md"
        _create_fts_db(
            verify_paths["base_dir"],
            [_rel_path(verify_paths["base_dir"], indexed_journal), orphan_path],
        )

        result = run_verify()
        fts_check = _check(result, "fts_consistency")

        assert result["total_journals"] == 2
        assert fts_check["status"] == "warning"
        assert fts_check["issues"] == [
            f"missing: {_rel_path(verify_paths['base_dir'], missing_journal)}",
            f"orphan: {orphan_path}",
        ]

    def test_data_root_ancestor_named_revisions_does_not_hide_canonical_journals(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        base_dir = tmp_path / ".revisions" / "synthetic-data"
        journals_dir = base_dir / "Journals"
        by_topic_dir = base_dir / "by-topic"
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(base_dir))
        monkeypatch.setattr("tools.verify.core.get_journals_dir", lambda: journals_dir)
        monkeypatch.setattr("tools.verify.core.get_by_topic_dir", lambda: by_topic_dir)
        monkeypatch.setattr("tools.verify.core.get_user_data_dir", lambda: base_dir)
        journal = _write_journal(
            journals_dir,
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03',
            body="Canonical body",
        )
        indexed = [_rel_path(base_dir, journal)]
        _create_fts_db(base_dir, indexed)

        result = run_verify()
        fts_check = _check(result, "fts_consistency")

        assert result["total_journals"] == 1
        assert fts_check["status"] == "ok"
        assert fts_check["issues"] == []

    def test_frontmatter_kind_agreeing_with_filename_is_not_flagged(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter="kind: fragment\ndate: 2026-04-03",
            body="Body",
        )

        result = run_verify()
        frontmatter_check = _check(result, "frontmatter_valid")

        assert frontmatter_check["status"] == "ok"
        assert frontmatter_check["issues"] == []

    def test_frontmatter_kind_missing_or_blank_is_not_flagged(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter="date: 2026-04-03\nkind:",
            body="Body",
        )

        result = run_verify()
        frontmatter_check = _check(result, "frontmatter_valid")

        assert frontmatter_check["status"] == "ok"
        assert frontmatter_check["issues"] == []

    def test_frontmatter_kind_differing_from_filename_is_a_warning(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter="kind: digest\ndate: 2026-04-03",
            body="Body",
        )

        result = run_verify()
        frontmatter_check = _check(result, "frontmatter_valid")

        assert frontmatter_check["status"] == "warning"
        assert any(
            "frontmatter kind 'digest' does not match filename kind 'fragment'" in issue
            for issue in frontmatter_check["issues"]
        )

    def test_frontmatter_kind_unknown_value_is_a_warning(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter="kind: notebook\ndate: 2026-04-03",
            body="Body",
        )

        result = run_verify()
        frontmatter_check = _check(result, "frontmatter_valid")

        assert frontmatter_check["status"] == "warning"
        assert any(
            "unknown frontmatter kind 'notebook'" in issue for issue in frontmatter_check["issues"]
        )


class TestAttachmentRefs:
    """Attachment references from the body and from frontmatter attachments."""

    def test_body_link_relative_to_the_entry_file_resolves(
        self, verify_paths: dict[str, Path]
    ) -> None:
        attachment = verify_paths["attachments_dir"] / "2026" / "09" / "x.png"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"png")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body="![x](../../../attachments/2026/09/x.png)",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == []

    def test_data_root_relative_body_link_still_resolves(
        self, verify_paths: dict[str, Path]
    ) -> None:
        attachment = verify_paths["attachments_dir"] / "2026" / "09" / "x.png"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"png")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body="![](attachments/2026/09/x.png)",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == []

    def test_url_image_link_is_not_an_attachment_reference(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body=("![web](https://example.com/a.png)\n\n" "![inline](data:image/png;base64,AAAA)"),
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 0
        assert attachment_check["issues"] == []

    def test_url_mention_in_body_text_is_not_an_attachment_reference(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body="See https://example.com/attachments/2026/09/x.png for context.",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 0
        assert attachment_check["issues"] == []

    def test_non_image_link_relative_to_the_entry_file_is_counted(
        self, verify_paths: dict[str, Path]
    ) -> None:
        attachment = verify_paths["attachments_dir"] / "2026" / "09" / "report.pdf"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"pdf")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body="[report](../../../attachments/2026/09/report.pdf)",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == []

    def test_missing_non_image_link_relative_to_the_entry_file_is_reported(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body="[report](../../../attachments/2026/09/report.pdf)",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == [
            "life-index_2026-09-01_001.md: missing attachment report.pdf"
        ]

    def test_bare_entry_relative_attachment_path_in_body_is_counted(
        self, verify_paths: dict[str, Path]
    ) -> None:
        attachment = verify_paths["attachments_dir"] / "2026" / "09" / "report.pdf"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"pdf")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body="see ../../../attachments/2026/09/report.pdf for details",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == []

    def test_present_frontmatter_attachment_is_counted_and_not_an_issue(
        self, verify_paths: dict[str, Path]
    ) -> None:
        attachment = verify_paths["attachments_dir"] / "2026" / "09" / "x.png"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"png")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter=(
                'title: "A"\ndate: 2026-09-01\nattachments: '
                '[{"rel_path": "../../../attachments/2026/09/x.png", "filename": "x.png"}]'
            ),
            body="No body image.",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == []

    def test_missing_frontmatter_attachment_is_reported(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter=(
                'title: "A"\ndate: 2026-09-01\nattachments: '
                '[{"rel_path": "../../../attachments/2026/09/x.png", "filename": "x.png"}]'
            ),
            body="No body image.",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == [
            "life-index_2026-09-01_001.md: missing attachment x.png"
        ]

    def test_file_referenced_from_body_and_frontmatter_is_counted_twice(
        self, verify_paths: dict[str, Path]
    ) -> None:
        attachment = verify_paths["attachments_dir"] / "2026" / "09" / "x.png"
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b"png")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter=(
                'title: "A"\ndate: 2026-09-01\nattachments: '
                '[{"rel_path": "../../../attachments/2026/09/x.png", "filename": "x.png"}]'
            ),
            body="![x](../../../attachments/2026/09/x.png)",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["count"] == 2
        assert attachment_check["issues"] == []

    def test_markdown_links_with_hash_spaces_and_parentheses_are_not_truncated(
        self, verify_paths: dict[str, Path]
    ) -> None:
        att_dir = verify_paths["attachments_dir"] / "2026" / "03"
        att_dir.mkdir(parents=True)
        (att_dir / "2026-03-01_#2_deck.pptx").write_bytes(b"pptx")
        (att_dir / "diagram v2 (1).png").write_bytes(b"png")
        (att_dir / "photo (2).png").write_bytes(b"png")
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="03",
            filename="life-index_2026-03-01_001.md",
            frontmatter='title: "A"\ndate: 2026-03-01',
            body=(
                "See [deck](../../../attachments/2026/03/2026-03-01_#2_deck.pptx), "
                "[diagram](../../../attachments/2026/03/diagram v2 (1).png), and "
                "![photo](../../../attachments/2026/03/photo (2).png).\n"
                "Non-attachment [journal](../02/life-index_2026-02-01_001.md) and "
                "[url](https://example.com/attachments/ignored.png) are skipped."
            ),
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["status"] == "ok"
        assert attachment_check["count"] == 3
        assert attachment_check["issues"] == []

    def test_missing_markdown_link_with_special_chars_reports_full_filename(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="03",
            filename="life-index_2026-03-01_001.md",
            frontmatter='title: "A"\ndate: 2026-03-01',
            body="Missing [doc](../../../attachments/2026/03/missing #1 (1).png).",
        )

        result = run_verify()
        attachment_check = _check(result, "attachment_refs")

        assert attachment_check["status"] == "warning"
        assert attachment_check["count"] == 1
        assert attachment_check["issues"] == [
            "life-index_2026-03-01_001.md: missing attachment missing #1 (1).png"
        ]


class TestVerifySuggestion:
    """The suggestion names what actually repairs each failing check."""

    def _journal(
        self, verify_paths: dict[str, Path], *, body: str = "Body", indexed: bool = True
    ) -> Path:
        journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01',
            body=body,
        )
        if indexed:
            _create_fts_db(
                verify_paths["base_dir"],
                [_rel_path(verify_paths["base_dir"], journal)],
            )
        return journal

    def test_fts_issue_suggests_index_rebuild(self, verify_paths: dict[str, Path]) -> None:
        self._journal(verify_paths, indexed=False)

        result = run_verify()

        assert "life-index index --rebuild" in result["suggestion"]
        assert "generate-index" not in result["suggestion"]

    def test_topic_issue_suggests_generate_index_rebuild(
        self, verify_paths: dict[str, Path]
    ) -> None:
        self._journal(verify_paths)
        _create_topic_index(
            verify_paths["by_topic_dir"],
            ["Journals/2026/09/life-index_2026-09-09_001.md"],
        )

        result = run_verify()

        assert "life-index generate-index --rebuild" in result["suggestion"]

    def test_unrepairable_issue_asks_for_a_look(self, verify_paths: dict[str, Path]) -> None:
        self._journal(verify_paths, body="![missing](attachments/2026/09/missing.png)")

        result = run_verify()

        assert "look by the user or host agent" in result["suggestion"]
        assert "rebuild" not in result["suggestion"]

    def test_entry_id_issue_suggests_migrate_and_a_look(
        self, verify_paths: dict[str, Path]
    ) -> None:
        journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"\ndate: 2026-09-01\nid: "not-an-id"',
            body="Body",
        )
        _create_fts_db(
            verify_paths["base_dir"],
            [_rel_path(verify_paths["base_dir"], journal)],
        )

        result = run_verify()

        assert "life-index migrate" in result["suggestion"]
        assert "look by the user or host agent" in result["suggestion"]

    def test_suggestion_joins_the_sentence_of_every_failing_check(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="09",
            filename="life-index_2026-09-01_001.md",
            frontmatter='title: "A"',
            body="![missing](attachments/2026/09/missing.png)",
        )

        result = run_verify()

        assert "life-index index --rebuild" in result["suggestion"]
        assert "The frontmatter_valid issues need a look by the user or host agent." in (
            result["suggestion"]
        )
        assert "The attachment_refs issues need a look by the user or host agent." in (
            result["suggestion"]
        )


class TestEntryIdFindings:
    """The identity check over live entry files: missing / malformed / duplicate."""

    def test_entries_without_an_id_are_a_counted_note_not_an_issue(
        self, verify_paths: dict[str, Path]
    ) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03',
            body="Body A",
        )
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-04_001.md",
            frontmatter='title: "B"\ndate: 2026-04-04',
            body="Body B",
        )

        result = run_verify()
        entry_id_check = _check(result, "entry_ids")

        assert entry_id_check["status"] == "ok"
        assert entry_id_check["issues"] == []
        assert entry_id_check["without_id"] == 2
        assert entry_id_check["note"] == (
            "2 entry file(s) have no id; run `life-index migrate` to assign one"
        )

    def test_a_malformed_id_names_the_file(self, verify_paths: dict[str, Path]) -> None:
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03\nid: "not-an-id"',
            body="Body",
        )

        result = run_verify()
        entry_id_check = _check(result, "entry_ids")

        assert entry_id_check["status"] == "warning"
        assert entry_id_check["issues"] == [
            "Journals/2026/04/life-index_2026-04-03_001.md: malformed entry id"
        ]

    def test_a_duplicated_id_names_every_file_that_carries_it(
        self, verify_paths: dict[str, Path]
    ) -> None:
        shared = "c" * 32
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter=f'title: "A"\ndate: 2026-04-03\nid: "{shared}"',
            body="Body A",
        )
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="05",
            filename="life-index_2026-05-01_001.md",
            frontmatter=f'title: "B"\ndate: 2026-05-01\nid: "{shared}"',
            body="Body B",
        )

        result = run_verify()
        entry_id_check = _check(result, "entry_ids")

        assert entry_id_check["status"] == "warning"
        assert entry_id_check["issues"] == [
            "duplicate entry id " + shared + ": "
            "Journals/2026/04/life-index_2026-04-03_001.md, "
            "Journals/2026/05/life-index_2026-05-01_001.md"
        ]


class TestVerifyDigests:
    """Day digests in ``verify`` (ruling B3: stored form, not staleness)."""

    def _write_digest(self, data_dir: Path, *, day: str = "2026-03-07") -> Path:
        from tests.unit.digest_test_support import (
            FRAGMENT_A_ID,
            fragment_content,
            marker,
            write_fragment,
            write_payload,
        )
        from tools.digest.prepare import prepare_day
        from tools.digest.write import write_digest

        write_fragment(
            data_dir,
            wall_day=day,
            seq=1,
            content=fragment_content(
                fragment_id=FRAGMENT_A_ID, wall=f"{day}T09:15:00", text="the words"
            ),
        )
        prepared = prepare_day(day)
        body = f"> the words {marker(FRAGMENT_A_ID)}\n"
        result = write_digest(write_payload(prepared, body, snapshot=dict(prepared["snapshot"])))
        assert result["success"] is True, result
        return data_dir / "Journals" / day[:4] / day[5:7] / f"digest_{day}.md"

    def test_a_valid_digest_is_not_an_issue(self, verify_paths: dict[str, Path]) -> None:
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "ok"
        assert digest_check["issues"] == []
        assert digest_check["count"] == 1
        assert result["total_digests"] == 1
        assert digest.is_file()

    def test_digest_is_not_counted_as_a_journal(self, verify_paths: dict[str, Path]) -> None:
        """``total_journals`` stays the fragment count; digests are separate."""
        data_dir = verify_paths["base_dir"]
        self._write_digest(data_dir)
        result = run_verify()
        assert result["total_journals"] == 1
        assert result["total_digests"] == 1

    def test_digest_missing_required_fields_reported(self, verify_paths: dict[str, Path]) -> None:
        journals_dir = verify_paths["journals_dir"]
        target = journals_dir / "2026" / "03" / "digest_2026-03-07.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            '---\nkind: "digest"\nlevel: "day"\ndate: 2026-03-07\n---\n\nbody\n',
            encoding="utf-8",
        )
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "warning"
        assert len(digest_check["issues"]) == 1
        issue = digest_check["issues"][0]
        assert issue.startswith("Journals/2026/03/digest_2026-03-07.md: ")
        assert "missing_fields" in issue
        assert result["success"] is False

    def test_digest_date_disagreeing_with_filename_reported(
        self, verify_paths: dict[str, Path]
    ) -> None:
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        digest.write_text(
            digest.read_text(encoding="utf-8").replace("date: 2026-03-07", "date: 2026-03-08", 1),
            encoding="utf-8",
            newline="",
        )
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "warning"
        assert any("date_mismatch" in issue for issue in digest_check["issues"])

    def test_digest_with_a_foreign_key_reported(self, verify_paths: dict[str, Path]) -> None:
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        digest.write_text(
            digest.read_text(encoding="utf-8").replace(
                "written_at:", 'zebra_field: "nope"\nwritten_at:', 1
            ),
            encoding="utf-8",
            newline="",
        )
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "warning"
        assert any("unexpected_fields" in issue for issue in digest_check["issues"])

    def test_digest_with_malformed_descriptive_field_reported(
        self, verify_paths: dict[str, Path]
    ) -> None:
        """A recognized descriptive key with a broken shape is an issue too."""
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        digest.write_text(
            digest.read_text(encoding="utf-8").replace(
                "written_at:", 'mood: "happy"\nwritten_at:', 1
            ),
            encoding="utf-8",
            newline="",
        )
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "warning"
        assert any("bad_field" in issue for issue in digest_check["issues"])

    def test_digest_with_descriptive_fields_missing_written_by_reported(
        self, verify_paths: dict[str, Path]
    ) -> None:
        """Descriptive fields without an attribution are flagged by ``verify``."""
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        text = digest.read_text(encoding="utf-8")
        # Drop the written_by block and add a descriptive field in its place.
        replaced = text.replace(
            "written_by:\n  persona: host-agent\n  harness: example-harness\n"
            "  model: example-model\n",
            'mood: ["calm", "focused"]\n',
            1,
        )
        assert replaced != text
        digest.write_text(replaced, encoding="utf-8", newline="")
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "warning"
        assert any("missing_fields" in issue for issue in digest_check["issues"])
        assert result["success"] is False

    def test_digest_with_valid_descriptive_fields_is_not_an_issue(
        self, verify_paths: dict[str, Path]
    ) -> None:
        """A well-formed metadata-bearing digest verifies clean."""
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        digest.write_text(
            digest.read_text(encoding="utf-8").replace(
                "written_at:",
                'title: "A day reset"\n'
                'abstract: "One meeting moved; the rest held."\n'
                'location: "home office"\n'
                'weather: "小雨"\n'
                'project: "life-index"\n'
                'topic: ["work", "learn"]\n'
                'mood: ["calm"]\n'
                'tags: ["meeting"]\n'
                'people: ["李雷"]\n'
                "written_at:",
                1,
            ),
            encoding="utf-8",
            newline="",
        )
        result = run_verify()
        digest_check = _check(result, "digest_files")
        assert digest_check["status"] == "ok", digest_check["issues"]
        assert digest_check["issues"] == []

    def test_stored_revision_is_not_counted_as_a_journal_or_digest(
        self, verify_paths: dict[str, Path]
    ) -> None:
        data_dir = verify_paths["base_dir"]
        digest = self._write_digest(data_dir)
        fragment = data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md"
        _create_fts_db(data_dir, [_rel_path(data_dir, fragment)])
        sidecar = digest.parent / ".revisions" / "digest_2026-03-07.rev1.md"
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_bytes(digest.read_bytes())

        result = run_verify()
        assert result["success"] is True
        assert result["total_journals"] == 1
        assert result["total_digests"] == 1
        issues = [issue for check in result["checks"] for issue in check["issues"]]
        assert not [issue for issue in issues if ".revisions" in issue]

    def test_a_digest_present_does_not_break_fts_or_topic_checks(
        self, verify_paths: dict[str, Path]
    ) -> None:
        """A digest is never expected in FTS, so its presence is not a warning."""
        data_dir = verify_paths["base_dir"]
        journal = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter='title: "A"\ndate: 2026-04-03\nid: "' + "a" * 32 + '"',
            body="Body A",
        )
        _create_fts_db(data_dir, [_rel_path(data_dir, journal)])
        self._write_digest(data_dir, day="2026-04-03")

        result = run_verify()
        assert _check(result, "fts_consistency")["status"] == "ok"
        assert _check(result, "topic_consistency")["status"] == "ok"
        assert _check(result, "digest_files")["status"] == "ok"
        assert result["success"] is True


class TestVerifyRelatedEntries:
    """The shared related_entries relation-target check (Slice 3A).

    Source-aware: fragments and day digests both carry ``related_entries``,
    and every target must be a canonical live file inside the archive.
    """

    def _write_digest_file(
        self,
        journals_dir: Path,
        *,
        day: str,
        related: list[str] | None = None,
    ) -> Path:
        """A structurally valid handcrafted day digest (passes digest_files)."""
        target = journals_dir / day[:4] / day[5:7] / f"digest_{day}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            'kind: "digest"',
            'level: "day"',
            'id: "' + "d" * 32 + '"',
            "revision: 1",
            "schema_version: 3",
            f'date: "{day}"',
            'day_boundary: "04:00"',
            "inputs: []",
            'written_at: "2026-03-08T01:00:00+00:00"',
        ]
        if related is not None:
            items = ", ".join(f'"{item}"' for item in related)
            lines.append(f"related_entries: [{items}]")
        target.write_text(
            "---\n" + "\n".join(lines) + "\n---\n\ndigest body\n", encoding="utf-8"
        )
        return target

    def test_valid_journal_and_digest_links_are_not_issues(
        self, verify_paths: dict[str, Path]
    ) -> None:
        """A fragment→digest and a digest→fragment link both verify clean."""
        fragment = _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="03",
            filename="life-index_2026-03-07_001.md",
            frontmatter=(
                'title: "A"\ndate: 2026-03-07\n'
                'related_entries: ["Journals/2026/03/digest_2026-03-07.md"]'
            ),
            body="Body A",
        )
        self._write_digest_file(
            verify_paths["journals_dir"],
            day="2026-03-07",
            related=["Journals/2026/03/life-index_2026-03-07_001.md"],
        )
        _create_fts_db(
            verify_paths["base_dir"],
            [_rel_path(verify_paths["base_dir"], fragment)],
        )

        result = run_verify()
        check = _check(result, "related_entries")

        assert check["status"] == "ok"
        assert check["count"] == 0
        assert check["issues"] == []
        assert _check(result, "digest_files")["status"] == "ok"
        assert result["success"] is True

    def test_dangling_target_is_a_warning(
        self, verify_paths: dict[str, Path]
    ) -> None:
        missing = "Journals/2026/03/digest_2026-03-09.md"
        _write_journal(
            verify_paths["journals_dir"],
            year="2026",
            month="04",
            filename="life-index_2026-04-03_001.md",
            frontmatter=f'title: "A"\ndate: 2026-04-03\nrelated_entries: ["{missing}"]',
            body="Body",
        )

        result = run_verify()
        check = _check(result, "related_entries")

        assert check["status"] == "warning"
        assert check["issues"] == [
            "Journals/2026/04/life-index_2026-04-03_001.md: "
            f"related_entries missing_target -> {missing}"
        ]
        assert result["success"] is False

    def test_digest_self_link_is_a_warning(self, verify_paths: dict[str, Path]) -> None:
        self_path = "Journals/2026/03/digest_2026-03-07.md"
        self._write_digest_file(
            verify_paths["journals_dir"],
            day="2026-03-07",
            related=[self_path],
        )

        result = run_verify()
        check = _check(result, "related_entries")

        assert check["status"] == "warning"
        assert check["issues"] == [
            f"{self_path}: related_entries self_link -> {self_path}"
        ]
        assert result["success"] is False

    def test_revisions_target_is_an_invalid_target(
        self, verify_paths: dict[str, Path]
    ) -> None:
        stored = "Journals/2026/03/.revisions/digest_2026-03-07.md"
        self._write_digest_file(
            verify_paths["journals_dir"],
            day="2026-03-07",
            related=[stored],
        )
        # Make the stored revision physically exist: it still is not a live
        # relation target, because the canonical shape refuses the segment.
        (verify_paths["journals_dir"] / "2026" / "03" / ".revisions").mkdir(
            parents=True, exist_ok=True
        )
        revision = (
            verify_paths["journals_dir"]
            / "2026"
            / "03"
            / ".revisions"
            / "digest_2026-03-07.md"
        )
        revision.write_text("---\nkind: \"digest\"\n---\n\nstale\n", encoding="utf-8")

        result = run_verify()
        check = _check(result, "related_entries")

        assert check["status"] == "warning"
        assert check["issues"] == [
            f"Journals/2026/03/digest_2026-03-07.md: related_entries invalid_target -> {stored}"
        ]

    def test_unreadable_file_is_reported_not_silently_green(
        self, verify_paths: dict[str, Path]
    ) -> None:
        """A file the audit cannot read must fail the check, never pass it."""
        target = verify_paths["journals_dir"] / "2026" / "04" / "life-index_2026-04-03_001.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(
            b"---\ntitle: broken\ndate: 2026-04-03\nrelated_entries: []\n---\n\n\xff\xfe\n"
        )

        result = run_verify()
        check = _check(result, "related_entries")

        assert check["status"] == "warning"
        assert check["issues"] == [
            "Journals/2026/04/life-index_2026-04-03_001.md: "
            "unreadable file during related_entries scan"
        ]
        assert result["success"] is False
