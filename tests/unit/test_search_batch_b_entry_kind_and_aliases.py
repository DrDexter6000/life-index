#!/usr/bin/env python3
"""Batch B1 acceptance tests: people alias canonicalization, --entry-kind, P1-4 chain."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import tools.search_journals.l2_metadata as l2_metadata
    from tools.search_journals import core as core_module
    from tools.lib.index_freshness import FreshnessReport

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LIFE_INDEX_L2_CACHE", "1")
    monkeypatch.setattr(l2_metadata, "ENABLE_CACHE", True)
    fresh_report = FreshnessReport(
        fts_fresh=True,
        vector_fresh=True,
        overall_fresh=True,
        issues=[],
    )
    monkeypatch.setattr(
        "tools.lib.index_freshness.check_full_freshness",
        lambda *_args, **_kwargs: fresh_report,
    )
    monkeypatch.setattr(
        "tools.lib.pending_writes.has_pending",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(core_module, "_emit_search_metrics", lambda *_a, **_k: None)
    return tmp_path


def _write_journal(
    root: Path,
    rel_name: str,
    *,
    title: str = "",
    date: str = "2026-03-01",
    body: str = "正文",
    people: list[str] | None = None,
    mood: list[str] | None = None,
    topic: list[str] | None = None,
    abstract: str = "",
    raw_fragment: bool = False,
) -> Path:
    path = root / "Journals" / "2026" / "03" / rel_name
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = [
        "---",
        f"date: {date}",
        f"title: {json.dumps(title, ensure_ascii=False)}",
    ]
    if raw_fragment:
        meta.append("kind: fragment")
        meta.append(f"id: frag-{rel_name.removesuffix('.md')}")
    if people is not None:
        meta.append(f"people: {json.dumps(people, ensure_ascii=False)}")
    if mood is not None:
        meta.append(f"mood: {json.dumps(mood, ensure_ascii=False)}")
    if topic is not None:
        meta.append(f"topic: {json.dumps(topic, ensure_ascii=False)}")
    if abstract:
        meta.append(f"abstract: {json.dumps(abstract, ensure_ascii=False)}")
    meta.append("---")
    path.write_text("\n".join(meta) + f"\n\n{body}\n", encoding="utf-8")
    return path


def _write_graph(data_dir: Path, entities: list[dict]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "entity_graph.yaml").write_text(
        yaml.safe_dump({"entities": entities}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _populate_cache() -> None:
    from tools.lib.metadata_cache import ensure_cache_version_current, get_cache_stats

    ensure_cache_version_current()
    assert get_cache_stats()["total_entries"] > 0


def _names(result: dict) -> set[str]:
    return {Path(item["path"]).name for item in result["merged_results"]}


def _create_fts_db(db_path: Path, rows: list[tuple]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS journals USING fts5("
            "path, title UNINDEXED, title_segmented, content, date, location, weather, "
            "topic, project, tags, mood, people, file_hash UNINDEXED, modified_time UNINDEXED)"
        )
        placeholders = ", ".join(["?"] * 14)
        conn.executemany(f"INSERT INTO journals VALUES ({placeholders})", rows)
        conn.commit()
    finally:
        conn.close()


def _fts_row(rel_path: str, title: str, content: str, **overrides: object) -> tuple:
    values: dict[str, object] = {
        "path": rel_path,
        "title": title,
        "title_segmented": title,
        "content": content,
        "date": "2026-03-01",
        "location": "",
        "weather": "",
        "topic": "[]",
        "project": "",
        "tags": "[]",
        "mood": "[]",
        "people": "[]",
        "file_hash": "",
        "modified_time": "",
    }
    values.update(overrides)
    return tuple(
        values[key]
        for key in (
            "path",
            "title",
            "title_segmented",
            "content",
            "date",
            "location",
            "weather",
            "topic",
            "project",
            "tags",
            "mood",
            "people",
            "file_hash",
            "modified_time",
        )
    )


def _norm(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


# ── FacetCanonicalizer read-only helpers ──────────────────────────────────────


def test_canonicalizer_equivalent_labels_and_ambiguity_guard(tmp_path: Path) -> None:
    from tools.lib.facet_canonicalization import load_facet_canonicalizer

    data_dir = tmp_path / "graph-unambiguous"
    _write_graph(
        data_dir,
        [
            {"id": "p1", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]},
            {"id": "p2", "type": "actor", "primary_name": "Alice", "aliases": ["Alicia"]},
        ],
    )
    canon = load_facet_canonicalizer(data_dir)
    labels = canon.equivalent_raw_labels("people", "苏晴")
    lowered = {label.lower() for label in labels}
    assert "苏晴" in labels and "晴晴" in lowered
    assert canon.expand_aliases("people", ["晴晴"]) == labels
    # Other entities are never pulled in.
    assert "李四" not in labels

    data_dir_amb = tmp_path / "graph-ambiguous"
    _write_graph(
        data_dir_amb,
        [
            {"id": "p1", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]},
            {"id": "p3", "type": "actor", "primary_name": "周晴", "aliases": ["晴晴"]},
        ],
    )
    amb = load_facet_canonicalizer(data_dir_amb)
    assert amb.canonicalize("people", "晴晴").value == "晴晴"
    amb_labels = amb.equivalent_raw_labels("people", "晴晴")
    assert amb_labels == {"晴晴"}
    assert amb.equivalent_raw_labels("people", "苏晴") == {"苏晴"}


# ── P0-1 red-team cases ───────────────────────────────────────────────────────


def test_temporal_topic_query_people_augment_never_expands_candidates(sandbox: Path) -> None:
    from tools.search_journals import core as core_module
    from tools.search_journals.core import hierarchical_search

    _write_graph(
        sandbox,
        [{"id": "p-sq", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]}],
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-05_001.md",
        title="项目复盘记录",
        date="2026-03-05",
        topic=["work"],
        people=["晴晴"],
        body="三月 工作 复盘 细节",
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-06_002.md",
        title="李四的工作复盘",
        date="2026-03-06",
        topic=["work"],
        people=["李四"],
        body="三月 工作 复盘 李四",
    )
    _write_journal(
        sandbox,
        "life-index_2026-04-02_003.md",
        title="四月工作复盘",
        date="2026-04-02",
        topic=["work"],
        people=["晴晴"],
        body="四月 工作 复盘",
    )

    # Direct structured augmentation with a plan whose topic_hints match 李四's entry.
    candidate_paths = core_module.build_l0_candidate_set(
        people=["苏晴"], date_from="2026-03-01", date_to="2026-03-31", use_metadata_cache=False
    )
    assert candidate_paths is not None
    assert _norm(sandbox / "Journals/2026/03/life-index_2026-03-05_001.md") in candidate_paths
    assert _norm(sandbox / "Journals/2026/03/life-index_2026-03-06_002.md") not in candidate_paths

    l2_results: list[dict] = []
    result: dict = {"warnings": []}
    snapshot_before = set(candidate_paths)
    candidate_id = id(candidate_paths)
    plan = SimpleNamespace(date_range=object(), topic_hints=["work"], keywords=["工作"])
    added = core_module._augment_with_structured_metadata(
        l2_results,
        candidate_paths,
        plan,
        "2026-03-01",
        "2026-03-31",
        result,
        use_metadata_cache=False,
    )
    assert id(candidate_paths) == candidate_id
    assert candidate_paths == snapshot_before
    assert set(added).issubset(snapshot_before)
    assert {item["path"] for item in l2_results} == set(added)
    assert _norm(sandbox / "Journals/2026/03/life-index_2026-03-06_002.md") not in {
        _norm(Path(p)) for p in added
    }

    # Full hierarchical search with a temporal + topic query and --people 苏晴.
    captured: dict[str, object] = {}
    real_pipeline = core_module.run_keyword_pipeline

    def spy_pipeline(**kwargs):
        cp = kwargs.get("candidate_paths")
        captured["cp_object"] = cp
        captured["cp_snapshot"] = set(cp) if cp is not None else None
        return real_pipeline(**kwargs)

    with patch.object(core_module, "run_keyword_pipeline", side_effect=spy_pipeline):
        for use_index in (False, True):
            res = hierarchical_search(
                query="2026年3月的工作",
                people=["苏晴"],
                level=3,
                use_index=use_index,
                use_metadata_cache=False,
                emit_metrics=False,
            )
            assert res["success"] is True
            assert _names(res) == {"life-index_2026-03-05_001.md"}
            assert res["total_matches"] == 1

    assert id(captured["cp_object"]) is not None
    assert captured["cp_snapshot"] == snapshot_before


@pytest.mark.parametrize("use_index", [False, True])
def test_no_index_still_applies_people_filter(sandbox: Path, use_index: bool) -> None:
    from tools.search_journals.__main__ import run_search
    from tools.search_journals.core import hierarchical_search

    _write_journal(
        sandbox,
        "life-index_2026-03-10_001.md",
        title="夜谈",
        people=["张三"],
        body="共同关键词 needle 张三在场",
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-10_002.md",
        title="工作记录",
        people=["李四"],
        body="共同关键词 needle 张三也被正文提到",
    )

    res = hierarchical_search(
        query="needle",
        people=["张三"],
        use_index=use_index,
        use_metadata_cache=False,
        emit_metrics=False,
    )
    assert res["success"] is True
    assert _names(res) == {"life-index_2026-03-10_001.md"}

    app_res = run_search(
        query="needle",
        people=["张三"],
        use_index=False,
        include_events=False,
    )
    assert app_res["success"] is True
    assert _names(app_res) == {"life-index_2026-03-10_001.md"}


def test_people_multi_value_or_cross_field_and_and_pagination(sandbox: Path) -> None:
    from tools.search_journals.__main__ import run_search

    _write_graph(
        sandbox,
        [{"id": "p-sq", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]}],
    )
    expected_files = {
        "life-index_2026-03-01_001.md",
        "life-index_2026-03-02_002.md",
        "life-index_2026-03-05_005.md",
        "life-index_2026-03-06_006.md",
    }
    _write_journal(
        sandbox, "life-index_2026-03-01_001.md", date="2026-03-01", people=["苏晴"], mood=["happy"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-02_002.md", date="2026-03-02", people=["林晓"], mood=["happy"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-03_003.md", date="2026-03-03", people=["王强"], mood=["happy"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-04_004.md", date="2026-03-04", people=["苏晴"], mood=["sad"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-05_005.md", date="2026-03-05", people=["晴晴"], mood=["happy"]
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-06_006.md",
        date="2026-03-06",
        people=["林晓"],
        mood=["happy"],
    )
    _populate_cache()

    page1 = run_search(
        people=["苏晴", "林晓"], mood=["happy"], limit=2, offset=0, include_events=False
    )
    page2 = run_search(
        people=["苏晴", "林晓"], mood=["happy"], limit=2, offset=2, include_events=False
    )
    assert page1["success"] is True and page2["success"] is True
    assert page1["total_matches"] == 4
    assert page2["total_matches"] == 4
    assert page1["has_more"] is True
    assert page2["has_more"] is False
    assert len(page1["merged_results"]) == 2
    assert len(page2["merged_results"]) == 2
    combined = _names(page1) | _names(page2)
    assert combined == expected_files
    assert not (_names(page1) & _names(page2))

    # Without cache (pure filesystem path) the counts and intersection agree.
    from tools.search_journals.core import hierarchical_search

    no_cache = hierarchical_search(
        people=["苏晴", "林晓"],
        mood=["happy"],
        use_metadata_cache=False,
        use_index=False,
        emit_metrics=False,
    )
    assert _names(no_cache) == expected_files
    assert no_cache["total_matches"] == 4

    # CLI repeated --people A --people B also flattens to OR semantics.
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.search_journals",
            "--people",
            "苏晴",
            "--people",
            "林晓",
            "--mood",
            "happy",
            "--limit",
            "0",
            "--no-index",
        ],
        cwd=str(REPO_ROOT),
        env={**os.environ, "LIFE_INDEX_DATA_DIR": str(sandbox), "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    cli_payload = json.loads(proc.stdout)
    assert cli_payload["success"] is True
    assert _names(cli_payload) == expected_files
    assert cli_payload["total_matches"] == 4


@pytest.mark.parametrize("use_cache", [True, False])
@pytest.mark.parametrize("query_people", ["苏晴", "晴晴"])
def test_people_alias_canonicalization_cached_and_uncached(
    sandbox: Path, use_cache: bool, query_people: str
) -> None:
    from tools.search_journals.core import hierarchical_search

    _write_graph(
        sandbox,
        [{"id": "p-sq", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]}],
    )
    expected = {
        "life-index_2026-03-01_001.md",
        "life-index_2026-03-02_002.md",
        "life-index_2026-03-03_003.md",
    }
    _write_journal(
        sandbox, "life-index_2026-03-01_001.md", date="2026-03-01", people=["晴晴"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-02_002.md", date="2026-03-02", people=["苏晴"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-03_003.md", date="2026-03-03", people=["晴晴", "李四"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-04_004.md", date="2026-03-04", people=["李四"]
    )

    if use_cache:
        _populate_cache()

    res = hierarchical_search(
        people=[query_people],
        use_index=False,
        use_metadata_cache=use_cache,
        emit_metrics=False,
    )
    assert res["success"] is True
    assert _names(res) == expected
    assert res["total_matches"] == 3


def test_people_ambiguous_alias_does_not_merge_across_entities(sandbox: Path) -> None:
    from tools.search_journals.core import hierarchical_search

    _write_graph(
        sandbox,
        [
            {"id": "p1", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]},
            {"id": "p3", "type": "actor", "primary_name": "周晴", "aliases": ["晴晴"]},
        ],
    )
    _write_journal(
        sandbox, "life-index_2026-03-01_001.md", people=["苏晴"], title="canonical only"
    )
    _write_journal(
        sandbox, "life-index_2026-03-02_002.md", people=["周晴"], title="zhou"
    )
    _write_journal(
        sandbox, "life-index_2026-03-03_003.md", people=["晴晴"], title="ambiguous literal"
    )
    _populate_cache()

    amb_res = hierarchical_search(
        people=["晴晴"], use_index=False, emit_metrics=False
    )
    # Ambiguous label stays literal: must not pull in canonical-only 苏晴 or 周晴 rows.
    assert _names(amb_res) == {"life-index_2026-03-03_003.md"}
    sq_res = hierarchical_search(
        people=["苏晴"], use_index=False, emit_metrics=False
    )
    assert _names(sq_res) == {"life-index_2026-03-01_001.md"}


# ── P1-3 --entry-kind ─────────────────────────────────────────────────────────


@pytest.fixture
def mixed_kind_sandbox(sandbox: Path) -> Path:
    # 3 raw fragments, 3 structured journals, 1 day digest on disk (never searchable).
    for i in (1, 2, 3):
        _write_journal(
            sandbox,
            f"life-index_2026-03-{i:02d}_00{i}.md",
            title=f"片段 {i}",
            date=f"2026-03-{i:02d}",
            body=f"fragment body {i} needlefrag",
            people=["苏晴"] if i == 1 else ["李四"],
            raw_fragment=True,
        )
        _write_journal(
            sandbox,
            f"life-index_2026-03-{i + 10:02d}_0{i + 10:02d}.md",
            title=f"日志 {i}",
            date=f"2026-03-{i + 10:02d}",
            body=f"journal body {i} needlefrag",
            people=["苏晴"] if i == 1 else ["王五"],
            raw_fragment=False,
        )
    digest_path = sandbox / "Journals" / "2026" / "03" / "digest_2026-03-20.md"
    digest_path.write_text("---\ndate: 2026-03-20\n---\n\n日报摘要 needlefrag\n", encoding="utf-8")
    return sandbox


@pytest.mark.parametrize("use_cache", [True, False])
def test_entry_kind_fragment_browse_paginates_after_filter(
    mixed_kind_sandbox: Path, use_cache: bool
) -> None:
    from tools.search_journals.core import hierarchical_search

    if use_cache:
        _populate_cache()

    res = hierarchical_search(
        entry_kind=["fragment"],
        use_index=False,
        use_metadata_cache=use_cache,
        emit_metrics=False,
    )
    assert res["success"] is True
    assert res["total_matches"] == 3
    assert len(res["merged_results"]) == 3
    assert all(item.get("entry_kind") == "fragment" for item in res["merged_results"])

    from tools.search_journals.__main__ import _apply_presentation_layer

    # Page 1 via run_search-shaped presentation slice: verify limit/offset/totals after filter.
    for offset, expected_len, expected_has_more in ((0, 2, True), (2, 1, False)):
        page = dict(res)
        page["query_params"] = {**res["query_params"], "level": 3}
        _apply_presentation_layer(page, limit=2, offset=offset)
        assert page["total_matches"] == 3
        assert len(page["merged_results"]) == expected_len
        assert page["has_more"] is expected_has_more
        assert all(item["entry_kind"] == "fragment" for item in page["merged_results"])


def test_entry_kind_pagination_via_run_search_and_cli(mixed_kind_sandbox: Path) -> None:
    from tools.search_journals.__main__ import run_search

    sandbox = mixed_kind_sandbox
    _populate_cache()

    p1 = run_search(entry_kind=["fragment"], limit=2, offset=0, include_events=False)
    p2 = run_search(entry_kind=["fragment"], limit=2, offset=2, include_events=False)
    assert p1["success"] is True and p2["success"] is True
    assert p1["total_matches"] == 3 and p2["total_matches"] == 3
    assert p1["has_more"] is True and p2["has_more"] is False
    assert len(p1["merged_results"]) == 2 and len(p2["merged_results"]) == 1
    assert _names(p1) | _names(p2) == {
        "life-index_2026-03-01_001.md",
        "life-index_2026-03-02_002.md",
        "life-index_2026-03-03_003.md",
    }
    assert not (_names(p1) & _names(p2))

    # Case-insensitive + repeat flags + comma-separated flags on the real CLI.
    env = {**os.environ, "LIFE_INDEX_DATA_DIR": str(sandbox), "PYTHONUTF8": "1"}
    proc_case = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.search_journals",
            "--entry-kind",
            "Fragment",
            "--limit",
            "0",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc_case.returncode == 0, proc_case.stderr
    payload_case = json.loads(proc_case.stdout)
    assert payload_case["total_matches"] == 3
    assert all(item["entry_kind"] == "fragment" for item in payload_case["merged_results"])

    proc_repeat = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.search_journals",
            "--entry-kind",
            "journal",
            "--entry-kind",
            "fragment",
            "--limit",
            "0",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc_repeat.returncode == 0, proc_repeat.stderr
    payload_repeat = json.loads(proc_repeat.stdout)
    assert payload_repeat["total_matches"] == 6


def test_entry_kind_journal_fragment_isolation_and_union(sandbox: Path) -> None:
    from tools.search_journals.core import hierarchical_search

    _write_journal(
        sandbox, "life-index_2026-03-01_001.md", raw_fragment=True, body="raw"
    )
    _write_journal(
        sandbox, "life-index_2026-03-02_002.md", raw_fragment=False, body="structured"
    )

    only_j = hierarchical_search(entry_kind=["journal"], use_index=False, emit_metrics=False)
    only_f = hierarchical_search(entry_kind=["fragment"], use_index=False, emit_metrics=False)
    both = hierarchical_search(
        entry_kind=["journal", "fragment"], use_index=False, emit_metrics=False
    )
    comma = hierarchical_search(
        entry_kind=["journal,fragment"], use_index=False, emit_metrics=False
    )

    assert _names(only_j) == {"life-index_2026-03-02_002.md"}
    assert _names(only_f) == {"life-index_2026-03-01_001.md"}
    assert _names(both) == _names(comma) == {
        "life-index_2026-03-01_001.md",
        "life-index_2026-03-02_002.md",
    }
    assert comma["total_matches"] == 2


@pytest.mark.parametrize("use_index", [False, True])
def test_entry_kind_fragment_query_people_intersection(
    mixed_kind_sandbox: Path, use_index: bool
) -> None:
    from tools.lib.paths import get_fts_db_path
    from tools.search_journals.__main__ import run_search

    sandbox = mixed_kind_sandbox
    # Even put the keyword into titles so L2 query matches journals too; entry_kind must isolate.
    _write_journal(
        sandbox,
        "life-index_2026-03-05_005.md",
        title="needlefrag fragment extra",
        people=["苏晴"],
        body="body text without special phrase",
        raw_fragment=True,
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-16_016.md",
        title="needlefrag journal extra",
        people=["苏晴"],
        body="body text without special phrase",
        raw_fragment=False,
    )
    # Existing fragment 001 has people 苏晴 + body needlefrag; fragment 002 has 李四 + needlefrag;
    # journal 011 has 苏晴 + needlefrag in body. Only 001 and 005 should remain for fragment.
    expected = {
        "life-index_2026-03-01_001.md",
        "life-index_2026-03-05_005.md",
    }

    if use_index:
        rows = [
            _fts_row(
                "Journals/2026/03/life-index_2026-03-01_001.md",
                "片段 1",
                "fragment body 1 needlefrag",
                people='["苏晴"]',
            ),
            _fts_row(
                "Journals/2026/03/life-index_2026-03-02_002.md",
                "片段 2",
                "fragment body 2 needlefrag",
                people='["李四"]',
            ),
            _fts_row(
                "Journals/2026/03/life-index_2026-03-11_011.md",
                "日志 1",
                "journal body 1 needlefrag",
                people='["苏晴"]',
            ),
            _fts_row(
                "Journals/2026/03/life-index_2026-03-05_005.md",
                "needlefrag fragment extra",
                "body text without special phrase",
                people='["苏晴"]',
            ),
        ]
        _create_fts_db(get_fts_db_path(), rows)

    _populate_cache()
    res = run_search(
        query="needlefrag",
        people=["苏晴"],
        entry_kind=["fragment"],
        use_index=use_index,
        limit=0,
        include_events=False,
    )
    assert res["success"] is True
    assert _names(res) == expected
    assert res["total_matches"] == len(expected)
    assert all(item.get("entry_kind") == "fragment" for item in res["merged_results"])


def test_entry_kind_sql_prefilter_null_legacy_rows_resolved_by_python(sandbox: Path) -> None:
    from tools.lib.metadata_cache import init_metadata_cache
    from tools.search_journals.l2_metadata import (
        _sql_prefilter,
        search_l2_metadata,
    )

    _write_journal(
        sandbox, "life-index_2026-03-01_001.md", raw_fragment=True, people=["苏晴"]
    )
    _write_journal(
        sandbox, "life-index_2026-03-02_002.md", raw_fragment=False, people=["苏晴"]
    )
    _populate_cache()

    where_sql, params = _sql_prefilter(entry_kind=["fragment"])
    assert where_sql is not None and "entry_kind IS NULL" in where_sql
    assert "fragment" in params

    conn = init_metadata_cache()
    try:
        conn.execute("UPDATE metadata_cache SET entry_kind = NULL")
        conn.commit()
    finally:
        conn.close()

    cached = search_l2_metadata(entry_kind=["fragment"], use_cache=True)
    names = {Path(item["path"]).name for item in cached["results"]}
    assert names == {"life-index_2026-03-01_001.md"}

    cached_j = search_l2_metadata(entry_kind=["journal"], use_cache=True)
    names_j = {Path(item["path"]).name for item in cached_j["results"]}
    assert names_j == {"life-index_2026-03-02_002.md"}


@pytest.mark.parametrize("bad_value", ["digest", "DIGEST", "unknown", ""])
def test_entry_kind_invalid_values_rejected_with_structured_error(
    tmp_path: Path, bad_value: str
) -> None:
    data_dir = tmp_path / "clean-data"
    data_dir.mkdir()
    env = {**os.environ, "LIFE_INDEX_DATA_DIR": str(data_dir), "PYTHONUTF8": "1"}
    proc = subprocess.run(
        [sys.executable, "-m", "tools.search_journals", "--entry-kind", bad_value],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode != 0
    payload = json.loads(proc.stdout)
    assert payload["success"] is False
    assert isinstance(payload["error"], dict)
    assert payload["error"]["code"] == "E0001"

    from tools.search_journals.__main__ import run_search
    from tools.search_journals.core import hierarchical_search

    app_res = run_search(entry_kind=[bad_value], include_events=False)
    assert app_res["success"] is False
    assert app_res["error"]["code"] == "E0001"

    core_res = hierarchical_search(entry_kind=[bad_value], emit_metrics=False)
    assert core_res["success"] is False
    assert core_res["error"]["code"] == "E0001"


def test_entry_kind_digest_cannot_leak_even_with_digest_file_present(
    mixed_kind_sandbox: Path,
) -> None:
    from tools.search_journals.__main__ import run_search

    # Digest file exists on disk in mixed_kind_sandbox; never returned by search.
    res = run_search(entry_kind=["journal", "fragment"], limit=0, include_events=False)
    assert res["success"] is True
    assert res["total_matches"] == 6
    assert all(not Path(item["path"]).name.startswith("digest_") for item in res["merged_results"])


# ── P1-4 downstream chain: cleaned CJK snippet + literal query + ranking ──────


def test_cleaned_cjk_snippet_literal_query_and_ranking_cooperate(sandbox: Path) -> None:
    tmp_path = sandbox
    from tools.lib.fts_search import _clean_fts_snippet, search_fts
    from tools.search_journals.keyword_pipeline import (
        _contains_literal_query,
        _literal_query_forms,
        _segment_query_for_fts,
        run_keyword_pipeline,
    )
    from tools.search_journals.ranking import merge_and_rank_results

    raw_query = "晴晴季度复盘"
    segmented, was_segmented = _segment_query_for_fts(raw_query)
    assert was_segmented is True
    forms = _literal_query_forms(raw_query, segmented)

    db_path = tmp_path / "journals_fts.db"
    # Space-separated CJK tokens as stored by the jieba FTS index.
    content = "晴晴 季度 工作 复盘 顺利 进行 中 大家 很 开心"
    _create_fts_db(
        db_path,
        [_fts_row("Journals/2026/03/life-index_2026-03-01_001.md", "周报", content)],
    )

    fts_hits = search_fts(db_path, "晴晴 OR 复盘", min_relevance=0)
    assert len(fts_hits) == 1
    raw_snippet = fts_hits[0]["snippet"]
    assert "<mark>" in raw_snippet
    cleaned = _clean_fts_snippet(raw_snippet)
    # Jieba spaces between CJK characters are gone, marks preserved.
    assert "晴 晴" not in cleaned and "季 度" not in cleaned

    literal_item = {
        "path": "Journals/2026/03/life-index_2026-03-01_001.md",
        "date": "2026-03-01",
        "title": "周报",
        # Cleaned snippet text with <mark> splitting the literal phrase.
        "snippet": "<mark>晴晴</mark>季度复盘顺利",
        "relevance": 60,
        "source": "fts_index",
    }
    assert _contains_literal_query(literal_item, forms) is True
    assert _contains_literal_query(literal_item, forms + ["完全不存在的短语"]) is True
    assert _contains_literal_query({"title": "周报", "snippet": "无关内容"}, forms) is False

    # Pipeline with the cleaned snippet survives min-hits / merge and ranks cleanly.
    with patch("tools.lib.search_index.search_fts", return_value=[literal_item]):
        l1, l2, l3, l2_trunc, l2_total, perf = run_keyword_pipeline(
            query=raw_query,
            use_index=True,
            index_signature_current=True,
            fts_min_relevance=0,
        )
    assert l3 and Path(l3[0]["path"]).name == "life-index_2026-03-01_001.md"
    ranked = merge_and_rank_results(l1, l2, l3, raw_query)
    assert len(ranked) == 1
    assert Path(ranked[0]["path"]).name == "life-index_2026-03-01_001.md"
