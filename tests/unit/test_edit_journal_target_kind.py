#!/usr/bin/env python3
"""`edit` refuses a target that is not a fragment.

The decision comes from the one shared file-kind rule
(`tools/lib/journal_files.py`): a digest, a derived index, a `.revisions/`
copy and every other file are not editable. The refusal happens inside the
journals lock before any write: the file's bytes stay identical, no revision
is saved, and no derived state (FTS row, metadata-cache row, by-topic page) is
created for it. Legacy and new-form fragments are covered by the existing
edit suites; one fragment case is repeated here to show the guard does not
touch them.
"""

from pathlib import Path

import pytest

from tools.edit_journal import edit_journal

FRONTMATTER = "---\nkind: {kind}\ndate: 2026-01-05\ntopic: [work]\n---\n\n正文\n"


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    data = tmp_path / "Life-Index"
    (data / "Journals").mkdir(parents=True)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data))
    return data


def _write(path: Path, kind: str = "fragment") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FRONTMATTER.format(kind=kind), encoding="utf-8")
    return path


def _journals_tree(data_dir: Path) -> list[str]:
    journals = data_dir / "Journals"
    return sorted(path.relative_to(journals).as_posix() for path in journals.rglob("*"))


@pytest.mark.parametrize(
    ("relative", "kind_text", "expected_kind"),
    [
        ("2026/01/digest_2026-01-05.md", "digest", "digest"),
        ("2026/01/index_2026-01.md", "derived_index", "derived_index"),
        ("2026/01/monthly_report_2026-01.md", "derived_index", "derived_index"),
        ("2026/01/notes.md", "unknown", "unknown"),
        (
            "2026/01/.revisions/life-index_2026-01-05_001_20260106_101500_000000.md",
            "unknown",
            "unknown",
        ),
        # A canonical-looking name inside .revisions/ is still never a live
        # fragment (the shared rule's dot-directory rule).
        ("2026/01/.revisions/life-index_2026-01-05_001.md", "fragment", "unknown"),
    ],
)
def test_non_fragment_target_is_refused_before_any_write(
    data_dir, relative, kind_text, expected_kind
):
    journal_path = _write(data_dir / "Journals" / relative, kind_text)
    before = journal_path.read_bytes()
    tree_before = _journals_tree(data_dir)

    result = edit_journal(journal_path, {"weather": "Sunny"})

    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["path"] == str(journal_path)
    assert result["error"]["details"]["kind"] == expected_kind
    assert expected_kind in result["error"]["message"]
    assert journal_path.read_bytes() == before, "the target file must not be rewritten"
    assert _journals_tree(data_dir) == tree_before, "no revision may be created"


def test_non_fragment_target_is_refused_even_for_a_topic_change(data_dir):
    """A topic field change would otherwise add the file to a by-topic page."""
    journal_path = _write(data_dir / "Journals" / "2026/01/digest_2026-01-05.md", "digest")
    before = journal_path.read_bytes()

    result = edit_journal(journal_path, {"topic": ["life"], "weather": "Sunny"})

    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["kind"] == "digest"
    assert journal_path.read_bytes() == before
    assert not (data_dir / "by-topic").exists()


def test_non_fragment_target_is_refused_on_dry_run_too(data_dir):
    journal_path = _write(data_dir / "Journals" / "2026/01/index_2026-01.md", "derived_index")

    result = edit_journal(journal_path, {"weather": "Sunny"}, dry_run=True)

    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["kind"] == "derived_index"
    assert "preview" not in result


def test_legacy_fragment_target_is_still_editable(data_dir):
    journal_path = _write(
        data_dir / "Journals" / "2026/01/life-index_2026-01-05_001.md", "fragment"
    )

    result = edit_journal(journal_path, {"weather": "Sunny"})

    assert result["success"] is True
    assert result["changes"]["weather"] == {"old": None, "new": "Sunny"}
    assert 'weather: "Sunny"' in journal_path.read_text(encoding="utf-8")
