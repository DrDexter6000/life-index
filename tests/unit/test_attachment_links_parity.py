#!/usr/bin/env python3
"""Parity contract: ``verify`` and ``maintenance audit`` read attachments alike.

The single grammar lives in ``tools.lib.attachment_links``. These tests pin
the guarantee that matters for data safety: a live attachment whose name
carries ``#``, spaces or balanced parentheses is clean on BOTH surfaces (no
false ``missing_attachment``, no false ``missing_markdown_target``, and no
false ``orphan_attachment_candidate`` that could archive a referenced file
to trash), and a genuinely missing file is reported by BOTH with the full
untruncated name.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.lib.attachment_links import (
    ATTACHMENT_REF_PATTERN,
    MARKDOWN_INLINE_LINK_PATTERN,
    clean_markdown_link_target,
    extract_body_attachment_refs,
)

DATE = "2026-03-04"
MONTH_DIR = "Journals/2026/03"

DECK_REF = "../../../attachments/2026/03/deck_#2_final.pptx"
PHOTO_REF = "../../../attachments/2026/03/photo (1).png"
NOTES_REF = "../../../attachments/2026/03/notes with spaces (v2).pdf"
PLAIN_REF = "attachments/2026/03/plain-note.txt"

LIVE_NAMES = ("deck_#2_final.pptx", "photo (1).png", "notes with spaces (v2).pdf")

LIVE_BODY = "\n".join(
    [
        f"![deck]({DECK_REF})",
        f"[photo]({PHOTO_REF})",
        f"![notes]({NOTES_REF})",
        f"See {PLAIN_REF} for the plain reference.",
    ]
)

MISSING_REF = "../../../attachments/2026/03/gone deck (2)_#final.pdf"
MISSING_NAME = "gone deck (2)_#final.pdf"
MISSING_BODY = f"![gone]({MISSING_REF})\n[report](report_#3 (draft).md)\n"


def _seed_journal(data_dir: Path, *, seq: str, body: str) -> Path:
    year, month, _day = DATE.split("-")
    journal_dir = data_dir / "Journals" / year / month
    journal_dir.mkdir(parents=True, exist_ok=True)
    path = journal_dir / f"life-index_{DATE}_{seq}.md"
    path.write_text(
        "---\n"
        "title: Attachment Fixture\n"
        f"date: {DATE}\n"
        "topic: testing\n"
        "---\n"
        f"\n{body}\n",
        encoding="utf-8",
    )
    return path


def _write_live_attachments(data_dir: Path) -> None:
    attachments_dir = data_dir / "attachments" / "2026" / "03"
    attachments_dir.mkdir(parents=True, exist_ok=True)
    for name in (*LIVE_NAMES, "plain-note.txt"):
        (attachments_dir / name).write_bytes(b"fixture bytes")


# ---------------------------------------------------------------------------
# Unit-level parity of the shared grammar
# ---------------------------------------------------------------------------


def test_verify_imports_the_single_shared_pattern() -> None:
    from tools.verify.core import ATTACHMENT_REF_PATTERN as VERIFY_PATTERN

    assert VERIFY_PATTERN is ATTACHMENT_REF_PATTERN


def test_extract_body_attachment_refs_keeps_tricky_names_whole() -> None:
    body = LIVE_BODY

    assert extract_body_attachment_refs(body) == [DECK_REF, PHOTO_REF, NOTES_REF, PLAIN_REF]


def test_attachment_ref_pattern_matches_one_level_of_balanced_parentheses() -> None:
    match = ATTACHMENT_REF_PATTERN.match("![photo](img (1).png)")

    assert match is not None
    assert match.group("path") == "img (1).png"


def test_markdown_inline_link_pattern_handles_balanced_parentheses() -> None:
    match = MARKDOWN_INLINE_LINK_PATTERN.search("text [x](photo (1).png) more")

    assert match is not None
    assert match.group("target") == "photo (1).png"


@pytest.mark.parametrize(
    ("raw_target", "expected"),
    [
        (DECK_REF, DECK_REF),
        (PHOTO_REF, PHOTO_REF),
        (NOTES_REF, NOTES_REF),
        ("  notes.md#anchor  ", "notes.md"),
        ("Journals/2026/03/life-index_2026-03-04_001.md", None),
        ("notes.md?x=1", "notes.md"),
        ("deck_#2.md", "deck_#2.md"),
        ("https://example.com/page#section?x=1", "https://example.com/page"),
        ("mailto:someone@example.com", "mailto:someone@example.com"),
        ("#anchor", "#anchor"),
        ("   ", ""),
    ],
)
def test_clean_markdown_link_target_table(raw_target: str, expected: str | None) -> None:
    assert clean_markdown_link_target(raw_target) == (
        raw_target.strip() if expected is None else expected
    )


# ---------------------------------------------------------------------------
# Both surfaces on a live archive with tricky attachment names
# ---------------------------------------------------------------------------


def test_live_tricky_attachments_are_clean_on_both_surfaces(isolated_data_dir: Path) -> None:
    from tools.maintenance.audit import run_audit
    from tools.verify.core import run_verify

    _seed_journal(isolated_data_dir, seq="001", body=LIVE_BODY)
    _write_live_attachments(isolated_data_dir)

    verify = run_verify()
    audit = run_audit(data_dir=isolated_data_dir, domains=["attachments", "links"])

    by_name = {check["name"]: check for check in verify["checks"]}
    attachment_check = by_name["attachment_refs"]
    assert attachment_check["status"] == "ok"
    assert attachment_check["issues"] == []

    audit_types = {issue["type"] for issue in audit["issues"]}
    assert audit_types == set()
    assert audit["summary"]["domain_counts"] == {"attachments": 0, "links": 0}


def test_audit_registers_every_tricky_reference_as_a_ref(isolated_data_dir: Path) -> None:
    """The audit refs map covers all four live files (the false-orphan root cause)."""
    from tools.maintenance.audit import _attachment_refs

    _seed_journal(isolated_data_dir, seq="001", body=LIVE_BODY)
    _write_live_attachments(isolated_data_dir)

    refs = _attachment_refs(isolated_data_dir)

    expected = {"attachments/2026/03/" + name for name in (*LIVE_NAMES, "plain-note.txt")}
    assert set(refs) == expected
    assert extract_body_attachment_refs(LIVE_BODY) == [DECK_REF, PHOTO_REF, NOTES_REF, PLAIN_REF]


# ---------------------------------------------------------------------------
# A genuinely missing tricky file is reported by BOTH, untruncated
# ---------------------------------------------------------------------------


def test_missing_tricky_attachment_is_reported_by_both_with_full_name(
    isolated_data_dir: Path,
) -> None:
    from tools.maintenance.audit import run_audit
    from tools.verify.core import run_verify

    _seed_journal(isolated_data_dir, seq="003", body=MISSING_BODY)

    verify = run_verify()
    audit = run_audit(data_dir=isolated_data_dir, domains=["attachments", "links"])

    by_name = {check["name"]: check for check in verify["checks"]}
    verify_issues = by_name["attachment_refs"]["issues"]
    assert any(MISSING_NAME in issue for issue in verify_issues), verify_issues

    missing = [issue for issue in audit["issues"] if issue["type"] == "missing_attachment"]
    assert len(missing) == 1
    assert missing[0]["evidence"][0]["path"] == f"attachments/2026/03/{MISSING_NAME}"

    broken = [issue for issue in audit["issues"] if issue["type"] == "missing_markdown_target"]
    assert len(broken) == 1
    assert broken[0]["evidence"][0]["target"] == "report_#3 (draft).md"


def test_bare_tricky_attachment_refs_and_md_anchor_agree_across_verify_and_audit(
    isolated_data_dir: Path,
) -> None:
    """Bare `#` / `(1)` refs and `.md#anchor` targets agree on verify and audit."""
    from tools.maintenance.audit import run_audit
    from tools.verify.core import run_verify

    att_dir = isolated_data_dir / "attachments" / "2026" / "03"
    att_dir.mkdir(parents=True, exist_ok=True)
    (att_dir / "photo (1).png").write_bytes(b"png")
    (att_dir / "deck_#2_final.pptx").write_bytes(b"pptx")
    (att_dir / "notes.md").write_text("# heading\n", encoding="utf-8")

    body = (
        "Bare paren: ../../../attachments/2026/03/photo (1).png\n"
        "Bare hash: ../../../attachments/2026/03/deck_#2_final.pptx\n"
        "Anchored md: [notes](../../../attachments/2026/03/notes.md#heading)\n"
        "URL param ignored: https://example.com/?u=attachments/2026/03/fake.png\n"
    )
    _seed_journal(isolated_data_dir, seq="004", body=body)

    verify = run_verify()
    audit = run_audit(data_dir=isolated_data_dir, domains=["attachments", "links"])

    by_name = {check["name"]: check for check in verify["checks"]}
    assert by_name["attachment_refs"]["status"] == "ok"
    assert by_name["attachment_refs"]["issues"] == []
    assert audit["issues"] == []


def test_frontmatter_attachment_with_spaces_produces_no_phantom_ref(
    isolated_data_dir: Path,
) -> None:
    """Frontmatter attachments containing spaces are never truncated by bare-body scan."""
    from tools.maintenance.audit import _attachment_refs, run_audit
    from tools.verify.core import run_verify

    att_dir = isolated_data_dir / "attachments" / "2026" / "03"
    att_dir.mkdir(parents=True, exist_ok=True)
    (att_dir / "shared photo.txt").write_bytes(b"photo bytes")

    journal_dir = isolated_data_dir / "Journals" / "2026" / "03"
    journal_dir.mkdir(parents=True, exist_ok=True)
    (journal_dir / f"life-index_{DATE}_005.md").write_text(
        "---\n"
        "title: Space Attachment Fixture\n"
        f"date: {DATE}\n"
        "topic: testing\n"
        "attachments:\n"
        "- filename: shared photo.txt\n"
        "  rel_path: ../../../attachments/2026/03/shared photo.txt\n"
        "---\n\n"
        "Body without inline attachment link.\n",
        encoding="utf-8",
    )

    refs = _attachment_refs(isolated_data_dir)
    assert set(refs) == {"attachments/2026/03/shared photo.txt"}
    assert all(
        entry["location"] == "frontmatter" for entry in refs["attachments/2026/03/shared photo.txt"]
    )

    verify = run_verify()
    audit = run_audit(data_dir=isolated_data_dir, domains=["attachments", "links"])
    by_name = {check["name"]: check for check in verify["checks"]}
    assert by_name["attachment_refs"]["status"] == "ok"
    assert by_name["attachment_refs"]["issues"] == []
    assert audit["issues"] == []
