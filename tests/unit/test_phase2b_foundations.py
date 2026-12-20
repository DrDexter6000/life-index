#!/usr/bin/env python3
"""Phase 2B-1 foundations regression suite.

Five invariants, each over isolated ``tmp_path`` sandboxes
(``LIFE_INDEX_DATA_DIR``):

1. ``generate_index`` never deletes user-visible index files: obsolete
   month/year/root indexes are rewritten with empty derived sections (a
   user-written review is preserved verbatim) and a missing ``Journals/``
   tree leaves ``INDEX.md`` byte-identical.
2. ``rebuild_index_tree()`` reconstructs live ``by-topic/*.md`` rows while
   preserving hand-written lines and pruning dead rows.
3. A full-archive Index B materialize survives scoped freshness/ensure
   queries without ``range_mismatch`` clobbering, and the reverse (a
   full-archive check against a narrowed manifest) still reports stale.
4. ``health._check_index_tree()`` reads Index B freshness and suggests
   ``life-index index`` when Index B is missing or stale; ``ok`` again right
   after running it — even without any legacy ``index_YYYY-MM.md``.
5. ``life-index index --json`` refreshes both SQLite and Index B;
   ``--fts-only`` skips Index B; a simulated Index B failure fails the JSON
   run with ``success: false`` and exit code 1.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tools.generate_index import (
    generate_monthly_index,
    generate_root_index,
    generate_yearly_index,
    rebuild_index_tree,
)
from tools.index_tree import materialize

_MONTHLY_PLACEHOLDER = "> *(由月度报告填写——`generate_index` 不生成此段)*"


def _sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    (data_dir / "Journals").mkdir(parents=True, exist_ok=True)
    (data_dir / ".index").mkdir(parents=True, exist_ok=True)
    (data_dir / ".cache").mkdir(parents=True, exist_ok=True)
    return data_dir


def _write_journal(
    journals_dir: Path,
    date: str,
    *,
    title: str = "Test",
    topic: list[str] | None = None,
    tags: list[str] | None = None,
    project: str | None = None,
    seq: int = 1,
) -> Path:
    year, month, _day = date.split("-")
    month_dir = journals_dir / year / month
    month_dir.mkdir(parents=True, exist_ok=True)
    fm_lines = [f"title: {title}", f"date: {date}"]
    if topic:
        fm_lines.append("topic: [" + ", ".join(topic) + "]")
    if tags:
        fm_lines.append("tags: [" + ", ".join(tags) + "]")
    if project:
        fm_lines.append(f"project: {project}")
    path = month_dir / f"life-index_{date}_{seq:03d}.md"
    path.write_text("---\n" + "\n".join(fm_lines) + "\n---\n\nbody\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Invariant 1: regeneration never deletes a user-visible index file
# ---------------------------------------------------------------------------


class TestGenerateIndexNeverDeletesIndexes:
    def test_obsolete_month_index_is_rewritten_empty_with_review_kept(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        journal = _write_journal(journals_dir, "2026-03-14")
        generate_monthly_index(2026, 3)
        index_path = journals_dir / "2026" / "03" / "index_2026-03.md"
        review = "这个月把重构收尾了。"
        text = index_path.read_text(encoding="utf-8")
        assert _MONTHLY_PLACEHOLDER in text
        index_path.write_text(text.replace(_MONTHLY_PLACEHOLDER, review), encoding="utf-8")

        journal.unlink()
        result = generate_monthly_index(2026, 3)

        assert result["success"] is True
        assert result["updated"] is True
        assert index_path.exists(), "an obsolete month index is rewritten, never unlinked"
        content = index_path.read_text(encoding="utf-8")
        assert "entries: 0" in content
        assert "digests: 0" in content
        assert review in content, "the user-written review survives the empty rewrite"
        assert "| 03-14 |" not in content, "no stale entry rows remain"

    def test_obsolete_month_index_without_review_is_rewritten_not_deleted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        journal = _write_journal(journals_dir, "2026-04-02")
        generate_monthly_index(2026, 4)
        index_path = journals_dir / "2026" / "04" / "index_2026-04.md"
        assert index_path.exists()

        journal.unlink()
        result = generate_monthly_index(2026, 4)

        assert result["success"] is True
        assert result["updated"] is True
        assert index_path.exists(), "even without a review the file is kept"
        content = index_path.read_text(encoding="utf-8")
        assert "entries: 0" in content
        assert "| 04-02 |" not in content

    def test_obsolete_year_index_is_rewritten_not_deleted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        journal = _write_journal(journals_dir, "2026-05-01")
        generate_yearly_index(2026)
        year_index = journals_dir / "2026" / "index_2026.md"
        assert year_index.exists()

        journal.unlink()
        result = generate_yearly_index(2026)

        assert result["success"] is True
        assert result["updated"] is True
        assert year_index.exists(), "an obsolete year index is rewritten, never unlinked"
        content = year_index.read_text(encoding="utf-8")
        assert "entries: 0" in content
        assert "digests: 0" in content

    def test_missing_journals_dir_leaves_root_index_byte_identical(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        _write_journal(journals_dir, "2026-03-14")
        generate_root_index()
        root_index = data_dir / "INDEX.md"
        assert root_index.is_file()
        before = root_index.read_bytes()

        shutil.rmtree(journals_dir)
        result = generate_root_index()

        assert result["success"] is True
        assert result["updated"] is False, "a missing Journals/ never rewrites INDEX.md"
        assert root_index.read_bytes() == before, "fail closed: byte-identical"

    def test_empty_archive_rewrites_root_index_with_zero_derived_content(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        journal = _write_journal(journals_dir, "2026-03-14")
        generate_root_index()
        root_index = data_dir / "INDEX.md"
        assert root_index.is_file()

        journal.unlink()
        result = generate_root_index()

        assert result["success"] is True
        assert result["updated"] is True
        assert root_index.is_file(), "an empty archive never deletes the root index"
        content = root_index.read_text(encoding="utf-8")
        assert "total_entries: 0" in content
        assert "[2026](Journals/2026/index_2026.md)" not in content
        assert "digest_2026-03-14" not in content

    def test_dry_run_reports_the_clear_without_writing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        journal = _write_journal(journals_dir, "2026-03-14")
        generate_monthly_index(2026, 3)
        index_path = journals_dir / "2026" / "03" / "index_2026-03.md"
        before = index_path.read_bytes()

        journal.unlink()
        result = generate_monthly_index(2026, 3, dry_run=True)

        assert result["success"] is True
        assert result["updated"] is True
        assert index_path.read_bytes() == before, "dry run writes nothing"


# ---------------------------------------------------------------------------
# Invariant 2: rebuild reconstructs live by-topic rows
# ---------------------------------------------------------------------------


class TestRebuildReconstructsLiveByTopicRows:
    def test_rebuild_backfills_live_rows_and_keeps_handwritten_lines(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        _write_journal(journals_dir, "2026-03-01", topic=["work"], tags=["t1"], project="p1", seq=1)
        _write_journal(journals_dir, "2026-03-02", topic=["work"], seq=2)
        by_topic = data_dir / "by-topic"
        by_topic.mkdir()
        page = by_topic / "主题_work.md"
        handwritten = "# 主题: work\n\n手写备注行，重建时必须原样保留。\n\n"
        dead_row = "- [2025-01-01] [Gone](Journals/2025/01/life-index_2025-01-01_001.md)\n"
        page.write_text(handwritten + dead_row, encoding="utf-8")

        report = rebuild_index_tree()

        assert report["errors"] == []
        assert report["by_topic_links_dropped"] == 1, "the dead row is pruned"
        # Journal 1 owns three rows (topic work + tag t1 + project p1),
        # journal 2 one topic row.
        assert report["by_topic_links_upserted"] == 4, "every missing live row is backfilled"
        content = page.read_text(encoding="utf-8")
        assert "手写备注行" in content, "hand-written lines survive"
        assert "life-index_2025-01-01_001" not in content
        assert "- [2026-03-01] [Test](Journals/2026/03/life-index_2026-03-01_001.md)" in content
        assert "- [2026-03-02] [Test](Journals/2026/03/life-index_2026-03-02_002.md)" in content
        tag_page = by_topic / "标签_t1.md"
        assert (
            "- [2026-03-01] [Test](Journals/2026/03/life-index_2026-03-01_001.md)"
            in tag_page.read_text(encoding="utf-8")
        )
        project_page = by_topic / "项目_p1.md"
        assert (
            "- [2026-03-01] [Test](Journals/2026/03/life-index_2026-03-01_001.md)"
            in project_page.read_text(encoding="utf-8")
        )

    def test_dry_run_reports_upserts_without_writing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        _write_journal(journals_dir, "2026-03-01", topic=["work"], seq=1)
        by_topic = data_dir / "by-topic"
        by_topic.mkdir()
        page = by_topic / "主题_work.md"
        before = "# 主题: work\n\n手写备注行。\n"
        page.write_text(before, encoding="utf-8")

        report = rebuild_index_tree(dry_run=True)

        assert report["by_topic_links_upserted"] >= 1
        assert page.read_text(encoding="utf-8") == before, "dry run never writes"

    def test_up_to_date_rows_are_not_recounted_or_rewritten(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        _write_journal(journals_dir, "2026-03-01", topic=["work"], seq=1)
        rebuild_index_tree()
        page = data_dir / "by-topic" / "主题_work.md"
        before = page.read_bytes()

        report = rebuild_index_tree()

        assert report["by_topic_links_upserted"] == 0, "a matching row needs no upsert"
        assert page.read_bytes() == before


# ---------------------------------------------------------------------------
# Invariant 3: scoped queries never clobber a full-archive manifest
# ---------------------------------------------------------------------------


def _manifest(data_dir: Path) -> dict:
    return json.loads(
        (data_dir / ".life-index" / "index-b" / "manifest.json").read_text(encoding="utf-8")
    )


class TestScopedQueriesPreserveFullArchive:
    def _three_month_archive(self, data_dir: Path) -> None:
        journals_dir = data_dir / "Journals"
        _write_journal(journals_dir, "2026-03-10", title="March")
        _write_journal(journals_dir, "2026-04-10", title="April")
        _write_journal(journals_dir, "2026-05-10", title="May")

    def test_scoped_freshness_and_ensure_stay_fresh_after_full_materialize(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        self._three_month_archive(data_dir)

        materialize.build_materialize_payload()
        assert materialize.build_freshness_payload()["fresh"] is True

        scoped = materialize.build_freshness_payload(date_from="2026-04", date_to="2026-04")
        assert scoped["fresh"] is True
        assert "range_mismatch" not in json.dumps(scoped["reasons"])

        ensured = materialize.build_ensure_payload(date_from="2026-04", date_to="2026-04")
        assert ensured["source"] == "index-b"
        assert ensured["freshness"]["fresh"] is True
        assert ensured["fallback"]["used"] is False

        manifest = _manifest(data_dir)
        assert manifest["date_from"] is None and manifest["date_to"] is None
        assert materialize.build_freshness_payload()["fresh"] is True

    def test_scoped_materialize_merges_into_the_full_archive_manifest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        self._three_month_archive(data_dir)
        materialize.build_materialize_payload()
        year_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "index.md"
        march_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "03" / "index.md"
        year_before = year_doc.read_bytes()
        march_before = march_doc.read_bytes()
        root_record_before = _manifest(data_dir)["scopes"]["root"]

        april_journal = _write_journal(data_dir / "Journals", "2026-04-11", title="April Extra")
        payload = materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")

        manifest = _manifest(data_dir)
        assert manifest["date_from"] is None and manifest["date_to"] is None
        assert set(manifest["scopes"]) == {
            "root",
            "year:2026",
            "month:2026-03",
            "month:2026-04",
            "month:2026-05",
        }
        assert manifest["scopes"]["root"] == root_record_before, "root record untouched"
        assert manifest["scopes"]["month:2026-04"]["entry_count"] == 2
        assert year_doc.read_bytes() == year_before, "partial year doc untouched"
        assert march_doc.read_bytes() == march_before, "out-of-window month doc untouched"
        april_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "04" / "index.md"
        assert "April Extra" in april_doc.read_text(encoding="utf-8")
        assert ".life-index/index-b/Journals/2026/04/index.md" in payload["written_docs"]
        assert ".life-index/index-b/INDEX.md" not in payload["written_docs"]
        # The source changed and only the window was refreshed, so root and
        # the partial year are honestly stale — but never range_mismatch, and
        # the manifest keeps every archive scope. A full materialize heals it.
        full = materialize.build_freshness_payload()
        assert full["fresh"] is False
        assert "range_mismatch" not in set(full["reasons"].values())
        assert (
            materialize.build_freshness_payload(date_from="2026-04", date_to="2026-04")["fresh"]
            is True
        )
        materialize.build_materialize_payload()
        assert materialize.build_freshness_payload()["fresh"] is True
        assert _manifest(data_dir)["date_from"] is None
        assert april_journal.exists()

    def test_scoped_materialize_drops_a_scope_whose_sources_were_removed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        journals_dir = data_dir / "Journals"
        self._three_month_archive(data_dir)
        materialize.build_materialize_payload()
        april_journal = journals_dir / "2026" / "04" / "life-index_2026-04-10_001.md"

        april_journal.unlink()
        payload = materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")

        manifest = _manifest(data_dir)
        assert manifest["date_from"] is None and manifest["date_to"] is None
        assert "month:2026-04" not in manifest["scopes"], "removed scope record dropped"
        assert "month:2026-03" in manifest["scopes"]
        assert "month:2026-05" in manifest["scopes"]
        assert "year:2026" in manifest["scopes"], "the partial year record survives"
        assert not (
            data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "04" / "index.md"
        ).exists()
        assert ".life-index/index-b/Journals/2026/index.md" not in payload["unlinked_docs"]
        # A full materialize re-derives root/year and stays narrowed-manifest-free.
        materialize.build_materialize_payload()
        fresh = materialize.build_freshness_payload()
        assert fresh["fresh"] is True
        assert "month:2026-04" not in _manifest(data_dir)["scopes"]

    def test_full_check_still_reports_range_mismatch_against_a_narrowed_manifest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data_dir = _sandbox(tmp_path, monkeypatch)
        self._three_month_archive(data_dir)

        # First materialization is scoped: the manifest itself is narrowed.
        materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")
        manifest = _manifest(data_dir)
        assert manifest["date_from"] == "2026-04"

        full = materialize.build_freshness_payload()
        assert full["fresh"] is False, "the reverse case must stay stale"
        assert any(reason == "range_mismatch" for reason in full["reasons"].values())


# ---------------------------------------------------------------------------
# Invariant 4: health reads Index B freshness
# ---------------------------------------------------------------------------


def _run_index_cli(monkeypatch: pytest.MonkeyPatch, *flags: str) -> None:
    import tools.build_index.__main__ as index_cli

    monkeypatch.setattr("sys.argv", ["life-index-index", *flags])
    index_cli.main()


class TestHealthIndexTreeUsesIndexBFreshness:
    def test_reports_warning_when_index_b_is_missing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools import health as health_mod

        data_dir = _sandbox(tmp_path, monkeypatch)
        _write_journal(data_dir / "Journals", "2026-03-14")

        check = health_mod._check_index_tree()

        assert check["status"] == "warning"
        assert check["freshness_status"] == "has_issues"
        assert check["suggested_command"] == "life-index index"
        assert check["side_effect"] == "write"
        assert "life-index index" in check["issue"]
        assert check["issues"], "the stale scopes are named"

    def test_reports_ok_when_fresh_even_without_legacy_month_index(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools import health as health_mod

        data_dir = _sandbox(tmp_path, monkeypatch)
        _write_journal(data_dir / "Journals", "2026-03-14")
        _run_index_cli(monkeypatch, "--json")

        legacy_month_index = data_dir / "Journals" / "2026" / "03" / "index_2026-03.md"
        assert not legacy_month_index.exists(), "legacy Index A was never generated"

        check = health_mod._check_index_tree()

        assert check["status"] == "ok"
        assert check["freshness_status"] == "all_fresh"
        assert check["suggested_command"] is None
        assert check["issues"] == []
        assert check["total_nodes"] > 0

    def test_reports_warning_when_stale_then_ok_after_rerun(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools import health as health_mod

        data_dir = _sandbox(tmp_path, monkeypatch)
        journal = _write_journal(data_dir / "Journals", "2026-03-14")
        _run_index_cli(monkeypatch, "--json")
        assert health_mod._check_index_tree()["status"] == "ok"

        journal.write_text(
            "---\ntitle: Edited\ndate: 2026-03-14\n---\n\nedited body\n", encoding="utf-8"
        )
        stale = health_mod._check_index_tree()
        assert stale["status"] == "warning"
        assert stale["suggested_command"] == "life-index index"

        _run_index_cli(monkeypatch, "--json")
        recovered = health_mod._check_index_tree()
        assert recovered["status"] == "ok"
        assert recovered["freshness_status"] == "all_fresh"

    def test_empty_archive_is_ok(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from tools import health as health_mod

        _sandbox(tmp_path, monkeypatch)

        check = health_mod._check_index_tree()

        assert check["status"] == "ok"
        assert check["freshness_status"] == "empty_tree"
        assert check["total_nodes"] == 0
        assert check["issues"] == []
        assert check["suggested_command"] is None


# ---------------------------------------------------------------------------
# Invariant 5: `life-index index` unifies SQLite + Index B repair
# ---------------------------------------------------------------------------


def _fake_build_all(**_kwargs: object) -> dict:
    return {
        "success": True,
        "fts": {"success": True, "added": 0, "updated": 0, "removed": 0},
        "vector": None,
        "semantic_status": "disabled",
        "duration_seconds": 0.0,
        "warnings": [],
    }


class TestIndexCliUnifiedRepair:
    def test_default_run_refreshes_sqlite_and_index_b(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import tools.build_index.__main__ as index_cli

        _sandbox(tmp_path, monkeypatch)
        calls: list[bool] = []

        def fake_refresh(*, incremental: bool) -> dict:
            calls.append(incremental)
            return {"success": True, "fresh": True, "artifact": "index-b"}

        monkeypatch.setattr(index_cli, "build_all", _fake_build_all)
        monkeypatch.setattr(index_cli, "_refresh_index_b_for_index_cli", fake_refresh)
        monkeypatch.setattr(index_cli, "ensure_dirs", lambda: None)
        _run_index_cli(monkeypatch, "--json")

        payload = json.loads(capsys.readouterr().out)
        assert calls == [True], "the default run refreshes Index B incrementally"
        assert payload["index_b"]["success"] is True
        assert payload["success"] is True

    def test_fts_only_skips_index_b(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import tools.build_index.__main__ as index_cli

        _sandbox(tmp_path, monkeypatch)
        calls: list[bool] = []

        def fake_refresh(*, incremental: bool) -> dict:
            calls.append(incremental)
            return {"success": True, "fresh": True, "artifact": "index-b"}

        monkeypatch.setattr(index_cli, "build_all", _fake_build_all)
        monkeypatch.setattr(index_cli, "_refresh_index_b_for_index_cli", fake_refresh)
        monkeypatch.setattr(index_cli, "ensure_dirs", lambda: None)
        _run_index_cli(monkeypatch, "--fts-only", "--json")

        payload = json.loads(capsys.readouterr().out)
        assert calls == [], "--fts-only keeps the run strictly SQLite"
        assert "index_b" not in payload
        assert payload["success"] is True

    def test_index_b_failure_fails_the_json_run_with_exit_1(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import tools.build_index.__main__ as index_cli

        _sandbox(tmp_path, monkeypatch)

        def failing_refresh(*, incremental: bool) -> dict:
            return {
                "success": False,
                "fresh": False,
                "artifact": "index-b",
                "error": "simulated index-b failure",
                "recovery": "life-index index-tree materialize --json",
            }

        monkeypatch.setattr(index_cli, "build_all", _fake_build_all)
        monkeypatch.setattr(index_cli, "_refresh_index_b_for_index_cli", failing_refresh)
        monkeypatch.setattr(index_cli, "ensure_dirs", lambda: None)

        with pytest.raises(SystemExit) as exc_info:
            _run_index_cli(monkeypatch, "--json")

        assert exc_info.value.code == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["success"] is False
        assert payload["index_b"]["success"] is False
        assert any("index-tree materialize" in warning for warning in payload.get("warnings", []))

    def test_scoped_freshness_against_full_archive_still_detects_stale_source_hash(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.index_tree.materialize import build_freshness_payload, build_materialize_payload

        data_dir = _sandbox(tmp_path, monkeypatch)
        journal = _write_journal(
            data_dir / "Journals", "2026-03-10", title="Original title", topic=["work"]
        )
        _write_journal(data_dir / "Journals", "2026-04-12", title="April entry", topic=["life"])

        build_materialize_payload(incremental=False)
        assert build_freshness_payload(date_from="2026-03", date_to="2026-03")["fresh"] is True

        # Modify the March journal on disk without refreshing Index B.
        journal.write_text(
            journal.read_text(encoding="utf-8") + "\nExtra line changing sha256.\n",
            encoding="utf-8",
        )
        scoped = build_freshness_payload(date_from="2026-03", date_to="2026-03")
        assert scoped["fresh"] is False
        assert scoped["reasons"].get("month:2026-03") == "source_hash_mismatch"

    def test_refresh_index_b_helper_reports_failure_when_still_stale(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import tools.build_index.__main__ as index_cli
        import tools.index_tree.materialize as materialize_mod

        monkeypatch.setattr(materialize_mod, "build_materialize_payload", lambda **_: {})
        monkeypatch.setattr(materialize_mod, "build_freshness_payload", lambda: {"fresh": False})

        outcome = index_cli._refresh_index_b_for_index_cli(incremental=True)
        assert outcome["success"] is False
        assert outcome["fresh"] is False
        assert "recovery" in outcome


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
