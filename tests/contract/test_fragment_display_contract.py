#!/usr/bin/env python3
"""Contract: an untitled fragment is valid and carries kind + display_label.

A fragment with no ``title`` (and no ``topic``) must (a) pass ``verify`` and
the maintenance data audit, (b) come back from ``search`` (cache path and
full-text path), ``timeline``, ``on-this-day`` and ``journal list`` with
``title == ""``, ``kind == "fragment"`` and the expected ``display_label``,
and (c) appear under its label in the generated indexes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATE = "2026-03-04"
BODY_FIRST_LINE = "今天在公园里散步，遇到了老朋友！"
# The token appears on two lines so the fallback content scan's relevance
# cut-off is cleared by body hits alone (no title to match).
BODY = (
    BODY_FIRST_LINE + "\n\nuniquedisplaytoken 第一段正文，没有标题。\nuniquedisplaytoken 第二段。"
)
LABEL = BODY_FIRST_LINE  # the first terminator cuts here and is kept
FILENAME = "life-index_2026-03-04_001.md"
REL_PATH = f"Journals/2026/03/{FILENAME}"

# (data dir, untitled fragment path) as built by the untitled_archive fixture
Archive = tuple[Path, Path]


def _write_untitled_fragment(data_dir: Path) -> Path:
    month_dir = data_dir / "Journals" / "2026" / "03"
    month_dir.mkdir(parents=True, exist_ok=True)
    path = month_dir / FILENAME
    path.write_text(
        f"---\ndate: {DATE}\n---\n\n{BODY}\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def untitled_archive(isolated_data_dir: Path) -> Archive:
    from tools.build_index import build_all

    path = _write_untitled_fragment(isolated_data_dir)
    build = build_all(incremental=False)
    assert build["success"] is True
    return isolated_data_dir, path


class TestValidationAndAudit:
    def test_untitled_fragment_is_not_flagged_by_verify(self, untitled_archive: Archive) -> None:
        from tools.verify.core import run_verify

        _data_dir, path = untitled_archive
        result = run_verify()

        by_name = {check["name"]: check for check in result["checks"]}
        for name in ("frontmatter_valid", "required_fields"):
            issues = [i for i in by_name[name]["issues"] if i.startswith(path.name)]
            assert issues == [], (name, issues)

    def test_untitled_fragment_is_not_flagged_by_the_data_audit(
        self, untitled_archive: Archive
    ) -> None:
        from tools.maintenance.audit import run_audit

        data_dir, _path = untitled_archive
        audit = run_audit(data_dir=data_dir, domains=["frontmatter"])

        frontmatter_issues = [
            issue for issue in audit["issues"] if issue["evidence"][0]["path"] == REL_PATH
        ]
        assert frontmatter_issues == []

    def test_fragment_without_date_is_still_flagged(self, isolated_data_dir: Path) -> None:
        from tools.maintenance.audit import run_audit

        month_dir = isolated_data_dir / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True, exist_ok=True)
        (month_dir / "life-index_2026-03-05_001.md").write_text(
            "---\ntitle: T\n---\n\nbody\n", encoding="utf-8"
        )

        audit = run_audit(data_dir=isolated_data_dir, domains=["frontmatter"])

        issue_ids = [issue["issue_id"] for issue in audit["issues"]]
        assert "frontmatter.missing_date:Journals/2026/03/life-index_2026-03-05_001.md" in (
            issue_ids
        )
        issue_types = {issue["type"] for issue in audit["issues"]}
        assert "missing_title" not in issue_types
        assert "missing_topic" not in issue_types


class TestSearchSurfaces:
    def test_cache_path_l2_result_carries_kind_and_label(self, untitled_archive: Archive) -> None:
        from tools.search_journals.l2_metadata import search_l2_metadata

        response = search_l2_metadata(date_from=DATE, date_to=DATE)

        assert len(response["results"]) == 1
        hit = response["results"][0]
        assert hit["title"] == ""
        assert hit["kind"] == "fragment"
        assert hit["display_label"] == LABEL

    def test_full_text_path_result_carries_kind_and_label(self, untitled_archive: Archive) -> None:
        from tools.search_journals.core import hierarchical_search

        response = hierarchical_search(query="uniquedisplaytoken", level=3)

        assert response["success"] is True
        merged = response["merged_results"]
        assert len(merged) == 1
        assert merged[0]["title"] == ""
        assert merged[0]["kind"] == "fragment"
        assert merged[0]["display_label"] == LABEL
        fts_hit = response["l3_results"][0]
        assert fts_hit["source"] == "fts_index"
        assert fts_hit["title"] == ""
        assert fts_hit["kind"] == "fragment"
        assert fts_hit["display_label"] == LABEL

    def test_fallback_content_scan_carries_kind_and_label(self, untitled_archive: Archive) -> None:
        from tools.search_journals.l3_content import search_l3_content

        results = search_l3_content("uniquedisplaytoken")

        assert len(results) == 1
        assert results[0]["title"] == ""
        assert results[0]["kind"] == "fragment"
        assert results[0]["display_label"] == LABEL

    def test_fts_result_without_cache_row_falls_back_to_file_name(
        self, untitled_archive: Archive
    ) -> None:
        from tools.lib.metadata_cache import get_display_labels_for_keys
        from tools.search_journals.utils import annotate_kind_and_display_label

        data_dir, path = untitled_archive
        missing_path = data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-09_042.md"
        missing_path.parent.mkdir(parents=True, exist_ok=True)
        missing_path.write_text("---\ndate: 2026-03-09\n---\n\nbody\n", encoding="utf-8")

        assert get_display_labels_for_keys([str(missing_path).replace("\\", "/")]) == {}

        items = annotate_kind_and_display_label([{"path": str(missing_path)}])
        assert items[0]["kind"] == "fragment"
        assert items[0]["display_label"] == "life-index_2026-03-09_042"


class TestTimelineAndOnThisDay:
    def test_timeline_entry_carries_kind_and_label(self, untitled_archive: Archive) -> None:
        from tools.timeline.core import run_timeline

        result = run_timeline("2026-03", "2026-03")

        assert result["success"] is True
        assert len(result["entries"]) == 1
        entry = result["entries"][0]
        assert entry["title"] == ""
        assert entry["kind"] == "fragment"
        assert entry["display_label"] == LABEL

    def test_on_this_day_match_carries_kind_and_label(self, untitled_archive: Archive) -> None:
        from tools.on_this_day.core import run_on_this_day

        result = run_on_this_day(date_str="2027-03-04", years_back=1)

        assert result["success"] is True
        assert len(result["matches"]) == 1
        match = result["matches"][0]
        assert match["title"] == ""
        assert match["kind"] == "fragment"
        assert match["display_label"] == LABEL


class TestJournalList:
    def test_journal_list_item_carries_kind_and_label(self, untitled_archive: Archive) -> None:
        data_dir, _path = untitled_archive
        env = os.environ.copy()
        env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [sys.executable, "-m", "tools", "journal", "list", "--recent"],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            encoding="utf-8",
            cwd=str(PROJECT_ROOT),
        )
        assert proc.returncode == 0, proc.stderr

        payload = json.loads(proc.stdout)
        items = payload["data"]["items"]
        assert len(items) == 1
        assert items[0]["title"] == ""
        assert items[0]["kind"] == "fragment"
        assert items[0]["display_label"] == LABEL


class TestEntryKindProjection:
    """``entry_kind`` separates a fragment-add file from a structured write.

    Additive on every surface that has frontmatter in hand: the file-name
    ``kind`` keeps its backwards-compat value (``fragment`` for every
    ``life-index_*.md`` file), while ``entry_kind`` reads ``fragment`` only
    for the new-form fragment identity (``kind: fragment`` + ``id``) and
    ``journal`` for the structured write shape — including the untitled bare
    fragment this module's fixture writes. The FTS index row carries no
    frontmatter and the label cache stores no ``kind``/``id``, so FTS-row
    results keep the old shape (no ``entry_kind``) rather than guessing;
    the surfaces tested here are exactly the ones that parse the file.
    """

    NEW_FORM_FILENAME = "life-index_2026-03-05_001.md"
    NEW_FORM_REL = f"Journals/2026/03/{NEW_FORM_FILENAME}"
    NEW_FORM_ID = "c" * 32
    NEW_FORM_TOKEN = "entrykindfragment 原话标记"

    @pytest.fixture
    def mixed_archive(self, isolated_data_dir: Path) -> Path:
        data_dir = isolated_data_dir
        _write_untitled_fragment(data_dir)
        (data_dir / "Journals" / "2026" / "03" / self.NEW_FORM_FILENAME).write_text(
            "---\n"
            f"id: {self.NEW_FORM_ID}\n"
            "kind: fragment\n"
            "date: 2026-03-05\n"
            "---\n"
            f"\n{self.NEW_FORM_TOKEN}。\n",
            encoding="utf-8",
        )
        return data_dir

    def _entry_kind_by_rel_path(self, items: list[dict]) -> dict[str, str]:
        return {item["rel_path"]: item.get("entry_kind") for item in items}

    def test_content_scan_search_reports_entry_kind(self, mixed_archive: Path) -> None:
        from tools.search_journals.l3_content import search_l3_content

        untitled_hits = search_l3_content("uniquedisplaytoken")
        assert len(untitled_hits) == 1
        assert untitled_hits[0]["kind"] == "fragment"
        assert untitled_hits[0]["entry_kind"] == "journal"

        new_form_hits = search_l3_content("entrykindfragment")
        assert len(new_form_hits) == 1
        assert new_form_hits[0]["kind"] == "fragment"
        assert new_form_hits[0]["entry_kind"] == "fragment"

    def test_l2_filesystem_read_reports_entry_kind(self, mixed_archive: Path) -> None:
        from tools.search_journals.l2_metadata import search_l2_metadata

        response = search_l2_metadata(use_cache=False)

        kinds = self._entry_kind_by_rel_path(response["results"])
        assert kinds["Journals/2026/03/life-index_2026-03-04_001.md"] == "journal"
        assert kinds[self.NEW_FORM_REL] == "fragment"

    def test_l2_cached_search_reports_entry_kind_without_disk_reads(
        self, mixed_archive: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.lib.metadata_cache import ensure_cache_version_current
        from tools.search_journals.l2_metadata import search_l2_metadata

        ensure_cache_version_current()

        reads: list[str] = []
        orig_read_text = Path.read_text

        def _spy_read_text(path: Path, *args, **kwargs):
            if "Journals" in path.parts:
                reads.append(str(path))
            return orig_read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", _spy_read_text)
        response = search_l2_metadata(use_cache=True)

        assert reads == []
        kinds = self._entry_kind_by_rel_path(response["results"])
        assert kinds["Journals/2026/03/life-index_2026-03-04_001.md"] == "journal"
        assert kinds[self.NEW_FORM_REL] == "fragment"

    def test_timeline_reports_entry_kind(self, mixed_archive: Path) -> None:
        from tools.timeline.core import run_timeline

        result = run_timeline("2026-03", "2026-03")

        assert result["success"] is True
        by_path = {entry["path"].replace("\\", "/"): entry for entry in result["entries"]}
        assert len(by_path) == 2
        assert by_path[REL_PATH]["kind"] == "fragment"
        assert by_path[REL_PATH]["entry_kind"] == "journal"
        assert by_path[self.NEW_FORM_REL]["kind"] == "fragment"
        assert by_path[self.NEW_FORM_REL]["entry_kind"] == "fragment"

    def test_on_this_day_reports_entry_kind(self, mixed_archive: Path) -> None:
        from tools.on_this_day.core import run_on_this_day

        untitled = run_on_this_day(date_str="2027-03-04", years_back=1)
        assert untitled["success"] is True
        assert untitled["matches"][0]["kind"] == "fragment"
        assert untitled["matches"][0]["entry_kind"] == "journal"

        new_form = run_on_this_day(date_str="2027-03-05", years_back=1)
        assert new_form["success"] is True
        assert new_form["matches"][0]["kind"] == "fragment"
        assert new_form["matches"][0]["entry_kind"] == "fragment"


class TestSearchNotesAttribution:
    """A search result whose file carries notes says where the query matched."""

    FILENAME = "life-index_2026-03-11_001.md"
    REL_PATH = f"Journals/2026/03/{FILENAME}"
    ORIGINAL = "今天把会议挪到了 Tuesday。"
    NOTE_TEXT = "更正：不是 Monday，是 Tuesday。"

    def _write_fragment_with_note(
        self,
        data_dir: Path,
        *,
        filename: str = FILENAME,
        original: str = ORIGINAL,
        note_text: str = NOTE_TEXT,
    ) -> Path:
        from tools.lib.fragment_notes import generate_boundary, render_note_block

        month_dir = data_dir / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True, exist_ok=True)
        rel_path = f"Journals/2026/03/{filename}"
        boundary = generate_boundary()
        note = {
            "id": "a" * 32,
            "noted_at": "2026-03-11T09:30:00+01:00",
            "by": "host-agent",
            "based_on": [
                {
                    "path": rel_path,
                    "id": None,
                    "quote": original,
                    "sha256": "b" * 64,
                }
            ],
        }
        block = render_note_block(boundary, note, note_text).decode("utf-8")
        path = month_dir / filename
        path.write_text(
            "---\n"
            "date: 2026-03-11\n"
            f'notes_boundary: "{boundary}"\n'
            "---\n\n"
            f"{original}\n\n"
            f"{block}",
            encoding="utf-8",
        )
        return path

    def _search(self, data_dir: Path, query: str) -> dict:
        from tools.search_journals.__main__ import run_search

        assert str(data_dir) == os.environ["LIFE_INDEX_DATA_DIR"]
        return run_search(query=query, limit=0, include_events=False)

    def test_note_only_match_is_labelled_note(self, isolated_data_dir: Path) -> None:
        self._write_fragment_with_note(isolated_data_dir)

        result = self._search(isolated_data_dir, "Monday")

        assert result["total_matches"] == 1
        hit = result["merged_results"][0]
        assert hit["rel_path"] == self.REL_PATH
        assert hit["matched_in"] == "note"
        assert "<mark>Monday</mark>" in hit["snippet"]

    def test_match_in_original_and_note_is_labelled_both(self, isolated_data_dir: Path) -> None:
        self._write_fragment_with_note(isolated_data_dir)

        result = self._search(isolated_data_dir, "Tuesday")

        assert result["merged_results"][0]["matched_in"] == "both"

    def test_original_only_match_is_labelled_original(self, isolated_data_dir: Path) -> None:
        self._write_fragment_with_note(isolated_data_dir)

        result = self._search(isolated_data_dir, "会议")

        assert result["merged_results"][0]["matched_in"] == "original"

    def test_fragment_without_notes_does_not_get_the_field(self, isolated_data_dir: Path) -> None:
        month_dir = isolated_data_dir / "Journals" / "2026" / "03"
        month_dir.mkdir(parents=True, exist_ok=True)
        (month_dir / "life-index_2026-03-12_001.md").write_text(
            "---\ndate: 2026-03-12\n---\n\n星期二 Tuesday 的记录。\n",
            encoding="utf-8",
        )

        result = self._search(isolated_data_dir, "Tuesday")

        assert result["total_matches"] == 1
        assert "matched_in" not in result["merged_results"][0]

    def _matched_in(self, data_dir: Path, query: str) -> str:
        result = self._search(data_dir, query)
        assert result["total_matches"] == 1
        return result["merged_results"][0]["matched_in"]

    def test_a_latin_token_is_not_found_by_substring(self, isolated_data_dir: Path) -> None:
        """Fix 4: ``aRt`` is ``art`` as a token, not the ``art`` inside ``part``."""
        self._write_fragment_with_note(
            isolated_data_dir,
            filename="life-index_2026-03-21_001.md",
            original="part of the plan.",
            note_text="ART exhibition.",
        )

        assert self._matched_in(isolated_data_dir, "aRt") == "note"

    def test_a_stop_word_is_not_evidence(self, isolated_data_dir: Path) -> None:
        """Fix 4: ``the`` in the original is not evidence for ``the falcon``."""
        self._write_fragment_with_note(
            isolated_data_dir,
            filename="life-index_2026-03-22_001.md",
            original="the thing.",
            note_text="Falcon sighting.",
        )

        assert self._matched_in(isolated_data_dir, "the falcon") == "note"

    def test_diacritics_are_folded_like_the_index(self, isolated_data_dir: Path) -> None:
        """Fix 4: the index matches ``café`` for ``cafe``, so the label must too."""
        self._write_fragment_with_note(
            isolated_data_dir,
            filename="life-index_2026-03-23_001.md",
            original="no accent here.",
            note_text="café visit.",
        )

        assert self._matched_in(isolated_data_dir, "cafe") == "note"


class TestGeneratedIndexes:
    def test_month_index_prints_the_label(self, untitled_archive: Archive) -> None:
        from tools.generate_index import generate_monthly_index

        data_dir, _path = untitled_archive
        result = generate_monthly_index(year=2026, month=3)

        assert result["success"] is True
        content = (data_dir / "Journals" / "2026" / "03" / "index_2026-03.md").read_text(
            encoding="utf-8"
        )
        assert f"[{LABEL}]({FILENAME})" in content
        assert "无标题" not in content
        assert "未命名" not in content

    def test_by_topic_index_prints_the_label(self, untitled_archive: Archive) -> None:
        from tools.write_journal.index_updater import update_topic_index

        data_dir, path = untitled_archive
        updated = update_topic_index("life", path, {"date": DATE, "title": "", "content": BODY})

        assert updated, "by-topic index was not written"
        content = updated[0].read_text(encoding="utf-8")
        assert f"[{LABEL}](Journals/2026/03/{FILENAME})" in content
        assert "无标题" not in content

    def test_edit_skips_by_topic_and_label_surfaces_via_rebuild_and_live_scan(
        self, untitled_archive: Archive
    ) -> None:
        """Phase 2B-2: the default edit no longer writes ``by-topic/``; the
        display label surfaces through the explicit ``generate-index`` rebuild
        and the live-scan L1 search instead of a placeholder.
        """
        from tools.edit_journal import edit_journal
        from tools.generate_index import rebuild_index_tree
        from tools.lib.paths import get_by_topic_dir
        from tools.search_journals.l1_index import search_l1_index

        _data_dir, path = untitled_archive
        result = edit_journal(journal_path=path, frontmatter_updates={"topic": ["life"]})

        # The default edit records the honest on-demand skip and writes no
        # legacy Markdown page at all.
        assert result["success"] is True, result
        assert result["indices_updated"] == []
        assert not get_by_topic_dir().exists()

        # The explicit on-demand rebuild prints the display label, never a
        # placeholder, into the by-topic page (the live-rows backfill upserts
        # this journal's row without errors).
        rebuilt = rebuild_index_tree()
        assert rebuilt["errors"] == []
        assert rebuilt["by_topic_links_upserted"] >= 1
        index_text = "".join(
            index.read_text(encoding="utf-8") for index in get_by_topic_dir().glob("*life*.md")
        )
        assert f"[{LABEL}]({REL_PATH})" in index_text
        assert "无标题" not in index_text

        # The always-fresh live-scan L1 layer serves the same entry without
        # any generated page. An untitled fragment carries no invented title:
        # its live-scan title is the honest file stem (never a placeholder);
        # the display label lives in the generated page above.
        hits = search_l1_index("topic", "life")
        assert [Path(item["path"]).name for item in hits] == [FILENAME]
        assert "无标题" not in hits[0]["title"]
        assert "未命名" not in hits[0]["title"]

    def test_navigation_index_entry_pointer_prints_the_label(
        self, untitled_archive: Archive
    ) -> None:
        from tools.index_tree.materialize import build_materialize_payload

        data_dir, _path = untitled_archive
        payload = build_materialize_payload(dry_run=False, incremental=False)

        assert payload["entry_count"] == 1
        month_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "03" / "index.md"
        content = month_doc.read_text(encoding="utf-8")
        assert f"| {DATE} | {LABEL} | {REL_PATH} |" in content
