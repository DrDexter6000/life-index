#!/usr/bin/env python3
"""Unit tests for Search & Display batch A fixes (L0 filters, FTS snippets, labels)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from tools.lib.fts_search import _clean_fts_snippet, search_fts
from tools.lib.metadata_cache import get_display_labels_for_keys
from tools.lib.path_contract import build_journal_path_fields
from tools.search_journals import core as core_module
from tools.search_journals.utils import annotate_kind_and_display_label


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import tools.search_journals.l2_metadata as l2_metadata
    from tools.lib.index_freshness import FreshnessReport

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(l2_metadata, "ENABLE_CACHE", False)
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
    return tmp_path


def _write_journal(
    root: Path,
    rel_name: str,
    *,
    title: str = "",
    date: str = "2026-03-01",
    body: str = "needle body",
    people: list[str] | None = None,
    mood: list[str] | None = None,
    location: str = "",
    weather: str = "",
) -> Path:
    path = root / "Journals" / "2026" / "03" / rel_name
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = [
        "---",
        f"date: {date}",
        f"title: {json.dumps(title, ensure_ascii=False)}",
    ]
    if people is not None:
        meta.append(f"people: {json.dumps(people, ensure_ascii=False)}")
    if mood is not None:
        meta.append(f"mood: {json.dumps(mood, ensure_ascii=False)}")
    if location:
        meta.append(f"location: {json.dumps(location, ensure_ascii=False)}")
    if weather:
        meta.append(f"weather: {json.dumps(weather, ensure_ascii=False)}")
    meta.append("---")
    path.write_text("\n".join(meta) + f"\n\n{body}\n", encoding="utf-8")
    return path


def _create_fts_db(db_path: Path, rows: list[tuple], *, legacy: bool = False) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        if legacy:
            conn.execute(
                "CREATE VIRTUAL TABLE journals USING fts5("
                "path, title, title_segmented, content, date, location, weather, "
                "topic, project, tags)"
            )
            conn.executemany(
                "INSERT INTO journals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [row[:10] for row in rows],
            )
        else:
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS journals USING fts5("
                "path, title UNINDEXED, title_segmented, content, date, location, weather, "
                "topic, project, tags, mood, people, file_hash UNINDEXED, modified_time UNINDEXED)"
            )
            conn.executemany(
                "INSERT INTO journals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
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


# ── Fix 1: L0 candidate set people/mood/location/weather ──────────────────────


def test_build_l0_candidate_set_forwards_new_metadata_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def fake_l2(**kwargs: object) -> dict:
        calls.append(dict(kwargs))
        return {"results": [{"path": "/tmp/Journals/2026/03/a.md"}]}

    monkeypatch.setattr(core_module, "search_l2_metadata", fake_l2)
    monkeypatch.setattr(
        core_module, "get_journals_dir", lambda: Path("/tmp/Journals"), raising=False
    )

    result = core_module.build_l0_candidate_set(
        people=["张三"],
        mood=["开心"],
        location="北京",
        weather="晴",
        use_metadata_cache=False,
    )

    assert result is not None and len(result) == 1
    assert len(calls) == 1
    kwargs = calls[0]
    assert kwargs["people"] == ["张三"]
    assert kwargs["mood"] == ["开心"]
    assert kwargs["location"] == "北京"
    assert kwargs["weather"] == "晴"
    assert kwargs["use_cache"] is False

    calls.clear()
    assert core_module.build_l0_candidate_set() is None
    assert calls == []


def test_build_l0_candidate_set_real_frontmatter_filters(sandbox: Path) -> None:
    p1 = _write_journal(
        sandbox,
        "life-index_2026-03-01_001.md",
        people=["张三"],
        mood=["开心"],
        location="北京",
        weather="晴",
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-01_002.md",
        people=["李四"],
        mood=["平静"],
        location="上海",
        weather="雨",
    )

    for kwargs in (
        {"people": ["张三"]},
        {"mood": ["开心"]},
        {"location": "北京"},
        {"weather": "晴"},
    ):
        candidates = core_module.build_l0_candidate_set(**kwargs)
        assert candidates == {str(p1.resolve()).replace("\\", "/")}


@pytest.mark.parametrize("use_index", [False, True])
@pytest.mark.parametrize(
    "filter_kwargs",
    [
        {"people": ["张三"]},
        {"mood": ["开心"]},
        {"location": "北京"},
        {"weather": "晴"},
    ],
)
def test_hierarchical_search_metadata_filters_strict_and_with_query(
    sandbox: Path,
    filter_kwargs: dict,
    use_index: bool,
) -> None:
    from tools.lib.paths import get_fts_db_path
    from tools.search_journals.core import hierarchical_search

    match_rel = "Journals/2026/03/life-index_2026-03-01_001.md"
    other_rel = "Journals/2026/03/life-index_2026-03-01_002.md"
    _write_journal(
        sandbox,
        "life-index_2026-03-01_001.md",
        body="needle shared token",
        people=["张三"],
        mood=["开心"],
        location="北京",
        weather="晴",
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-01_002.md",
        body="needle shared token",
        people=["李四"],
        mood=["平静"],
        location="上海",
        weather="雨",
    )
    if use_index:
        _create_fts_db(
            get_fts_db_path(),
            [
                _fts_row(match_rel, "One", "needle shared token"),
                _fts_row(other_rel, "Two", "needle shared token"),
            ],
        )

    result = hierarchical_search(
        query="needle",
        level=3,
        use_index=use_index,
        emit_metrics=False,
        **filter_kwargs,
    )

    assert result["success"] is True
    merged_paths = {Path(item["path"]).name for item in result["merged_results"]}
    l3_paths = {Path(item["path"]).name for item in result["l3_results"]}
    assert merged_paths == {"life-index_2026-03-01_001.md"}
    assert l3_paths == {"life-index_2026-03-01_001.md"}


@pytest.mark.parametrize("use_index", [False, True])
def test_hierarchical_search_empty_candidate_set_strict_empty_intersection(
    sandbox: Path, use_index: bool
) -> None:
    from tools.lib.paths import get_fts_db_path
    from tools.search_journals.core import hierarchical_search

    other_rel = "Journals/2026/03/life-index_2026-03-01_002.md"
    _write_journal(
        sandbox,
        "life-index_2026-03-01_001.md",
        body="unrelated body words",
        people=["张三"],
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-01_002.md",
        body="needle shared token",
        people=["李四"],
    )
    if use_index:
        _create_fts_db(
            get_fts_db_path(),
            [
                _fts_row(other_rel, "Two", "needle shared token"),
                _fts_row("Journals/2026/03/life-index_2026-03-01_001.md", "One", "unrelated"),
            ],
        )

    result = hierarchical_search(
        query="needle",
        people=["完全不匹配的人"],
        level=3,
        use_index=use_index,
        emit_metrics=False,
    )

    assert result["success"] is True
    assert result["l1_results"] == []
    assert result["l2_results"] == []
    assert result["l3_results"] == []
    assert result["merged_results"] == []
    assert result["total_found"] == 0
    assert result["total_matches"] == 0
    assert result["total_available"] == 0


def test_hierarchical_search_disjoint_candidate_and_fts_returns_empty(sandbox: Path) -> None:
    from tools.search_journals.core import hierarchical_search

    _write_journal(
        sandbox,
        "life-index_2026-03-01_001.md",
        body="quiet journal without keyword",
        people=["张三"],
    )
    _write_journal(
        sandbox,
        "life-index_2026-03-01_002.md",
        body="needle shared token",
        people=["李四"],
    )

    result = hierarchical_search(
        query="needle",
        people=["张三"],
        level=3,
        use_index=False,
        emit_metrics=False,
    )

    assert result["l3_results"] == []
    assert result["merged_results"] == []
    assert result["total_found"] == 0


def test_search_compact_schema_unchanged_no_people_field(sandbox: Path) -> None:
    from tools.search_journals.__main__ import _project_compact_search_result
    from tools.search_journals.core import hierarchical_search

    _write_journal(
        sandbox,
        "life-index_2026-03-01_001.md",
        body="needle shared token",
        people=["张三"],
    )
    result = hierarchical_search(
        query="needle",
        people=["张三"],
        level=3,
        use_index=False,
        emit_metrics=False,
    )
    assert result["merged_results"], "expected a hit to project"

    compact = _project_compact_search_result(result)
    item = compact["merged_results"][0]
    assert "people" not in item
    assert set(item) <= {
        "rel_path",
        "title",
        "display_label",
        "date",
        "kind",
        "entry_kind",
        "snippet",
        "matched_in",
        "search_rank",
        "final_score",
        "confidence",
    }


# ── Fix 2: _clean_fts_snippet ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("今 天 <mark>张 三</mark> 来 了", "今天<mark>张三</mark>来了"),
        ("去 找 <mark>张三</mark> 聊天", "去找<mark>张三</mark>聊天"),
        ("<mark>张 三</mark> ， 好 久 不 见", "<mark>张三</mark>，好久不见"),
        ("（ 今 天 ） 很 好 ！", "（今天）很好！"),
        ("今\t天\t\t去 了", "今天去了"),
        ("今 天\n明 天\n\n后 天", "今天\n明天\n\n后天"),
        ("Claude Code 2026", "Claude Code 2026"),
        ("<mark>Claude</mark> Code", "<mark>Claude</mark> Code"),
        ("<mark>Claude</mark> <mark>Code</mark>", "<mark>Claude</mark> <mark>Code</mark>"),
        ("和 Claude 一起写代码", "和 Claude 一起写代码"),
        ("今 天 和 Claude 一 起 聊 天", "今天和 Claude 一起聊天"),
        ("用 <mark>Python</mark> 写 代 码", "用 <mark>Python</mark> 写代码"),
        ("", ""),
        (None, ""),
    ],
)
def test_clean_fts_snippet_cases(raw: str | None, expected: str) -> None:
    cleaned = _clean_fts_snippet(raw)
    assert isinstance(cleaned, str)
    assert cleaned == expected
    assert cleaned.count("\n") == (expected.count("\n"))


def test_search_fts_primary_snippet_has_no_jieba_spaces(tmp_path: Path) -> None:
    db_path = tmp_path / "journals_fts.db"
    content = "今 天 去 见 张 三 聊 Claude Code 2026 的 事"
    _create_fts_db(db_path, [_fts_row("Journals/2026/03/a.md", "T", content)])

    results = search_fts(db_path, "三", min_relevance=0)

    assert len(results) == 1
    snippet = results[0]["snippet"]
    assert "<mark>三</mark>" in snippet
    assert "张<mark>三</mark>聊" in snippet
    assert "Claude Code 2026" in snippet
    assert " 三" not in snippet and "三 " not in snippet


def test_search_fts_legacy_fallback_snippet_has_no_jieba_spaces(tmp_path: Path) -> None:
    db_path = tmp_path / "journals_fts_legacy.db"
    content = "去 找 张 三 聊 Claude Code"
    row = _fts_row("Journals/2026/03/a.md", "T", content)[:10]
    _create_fts_db(db_path, [row], legacy=True)

    results = search_fts(db_path, "三", min_relevance=0)

    assert len(results) == 1
    snippet = results[0]["snippet"]
    assert "找张<mark>三</mark>聊" in snippet
    assert "Claude Code" in snippet


# ── Fix 3: annotate_kind_and_display_label + get_display_labels_for_keys ──────


def _seed_metadata_cache(db_path: Path, file_path_key: str, label: str, title: str = "") -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE metadata_cache "
            "(file_path TEXT PRIMARY KEY, display_label TEXT, title TEXT)"
        )
        conn.execute(
            "INSERT INTO metadata_cache (file_path, display_label, title) VALUES (?, ?, ?)",
            (file_path_key, label, title),
        )
        conn.commit()
    finally:
        conn.close()


def test_annotate_kind_and_display_label_resolves_relative_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.lib.paths import get_journals_dir, get_metadata_db_path, get_user_data_dir

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    rel = "Journals/2026/03/life-index_2026-03-04_001.md"
    label = "今天在公园里散步，遇到了老朋友！"
    abs_path = tmp_path / rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_text("---\ndate: 2026-03-04\n---\n\nbody\n", encoding="utf-8")
    key = build_journal_path_fields(
        abs_path, journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
    )["path"]
    db_path = get_metadata_db_path()
    _seed_metadata_cache(db_path, key, label)

    items = [
        {"path": rel, "title": "", "source": "fts"},
        {"rel_path": rel, "title": ""},
        {"path": "2026/03/life-index_2026-03-04_001.md", "title": ""},
        {"path": ".\\Journals\\2026\\03\\life-index_2026-03-04_001.md", "title": ""},
    ]
    out = annotate_kind_and_display_label(items)

    for item in out:
        assert item["display_label"] == label
        assert item["title"] == ""
        assert item["kind"] == "fragment"
    assert abs_path.read_text(encoding="utf-8").endswith("body\n")


def test_get_display_labels_for_keys_case_and_slash_tolerant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.lib.paths import get_metadata_db_path

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    db_path = get_metadata_db_path()
    stored_key = "c:/Users/Tester/Life-Index/Journals/2026/03/life-index_2026-03-04_001.md"
    label = "无标题片段的可读标签"
    _seed_metadata_cache(db_path, stored_key, label)

    exact = get_display_labels_for_keys([stored_key])
    assert exact == {stored_key: label}

    variant = stored_key.replace("/", "\\").upper()
    variant_cased = "C:/Users/tester/life-index/JOURNALS/2026/03/LIFE-INDEX_2026-03-04_001.MD"
    found = get_display_labels_for_keys([variant, variant_cased, "missing/key.md"])
    assert found[variant] == label
    assert found[variant_cased] == label
    assert "missing/key.md" not in found


def test_display_label_missing_cache_is_read_only_and_keeps_title_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.lib.paths import get_metadata_db_path

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    db_path = get_metadata_db_path()
    key = str(tmp_path / "Journals/2026/03/life-index_2026-03-09_042.md").replace("\\", "/")

    assert get_display_labels_for_keys([key]) == {}
    assert not db_path.exists()

    items = [{"path": key, "title": ""}]
    annotate_kind_and_display_label(items)
    assert items[0]["title"] == ""
    assert items[0]["display_label"] == "life-index_2026-03-09_042"
    assert not db_path.exists()
    assert not (tmp_path / ".cache").exists()


def test_get_display_labels_for_keys_does_not_modify_db_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.lib.paths import get_metadata_db_path

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    db_path = get_metadata_db_path()
    stored_key = str(tmp_path / "Journals/2026/03/life-index_2026-03-04_001.md").replace("\\", "/")
    _seed_metadata_cache(db_path, stored_key, "标签")

    stat_before = db_path.stat()
    labels = get_display_labels_for_keys([stored_key.upper()])
    stat_after = db_path.stat()

    assert labels == {stored_key.upper(): "标签"}
    assert stat_before.st_mtime_ns == stat_after.st_mtime_ns
    assert stat_before.st_size == stat_after.st_size
    assert not (db_path.parent / (db_path.name + "-journal")).exists()
    assert not (db_path.parent / (db_path.name + "-wal")).exists()
    assert not (db_path.parent / (db_path.name + "-shm")).exists()


def test_clean_fts_snippet_collapses_cjk_digit_spaces_and_keeps_latin_spaces() -> None:
    assert _clean_fts_snippet("<mark>协议</mark> <mark>2026</mark> 启动") == (
        "<mark>协议</mark><mark>2026</mark>启动"
    )
    assert _clean_fts_snippet("在 2026 年 3 月") == "在2026年3月"
    assert _clean_fts_snippet("We verified <mark>Claude</mark> <mark>Code</mark> 2026") == (
        "We verified <mark>Claude</mark> <mark>Code</mark> 2026"
    )


def test_readonly_backlink_query_leaves_no_wal_or_shm_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.lib.metadata_cache import (
        init_metadata_cache,
        query_backlinked_by_items_readonly,
        query_backlinked_by_readonly,
    )
    from tools.lib.paths import get_metadata_db_path

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    conn = init_metadata_cache()
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()

    db_path = get_metadata_db_path()
    for suffix in ("-wal", "-shm"):
        db_path.with_name(db_path.name + suffix).unlink(missing_ok=True)

    links, status = query_backlinked_by_readonly(["Journals/2026/03/life-index_2026-03-01_001.md"])
    assert status == "ok" and links is not None
    items, status_items = query_backlinked_by_items_readonly(
        ["Journals/2026/03/life-index_2026-03-01_001.md"]
    )
    assert status_items == "ok" and items is not None
    assert not db_path.with_name(db_path.name + "-wal").exists()
    assert not db_path.with_name(db_path.name + "-shm").exists()
