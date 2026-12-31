"""The cached L2 path narrows in SQL and returns exactly what the old path returned.

(a) Equivalence: the pre-SQL implementation is kept here as the oracle. The
    cached path must return the same list — same order and every field — for
    every filter combination and query shape the function accepts.
(b) The SQL predicate is the gate: only rows it admits are materialised (path
    fields + JSON decode), counted with a spy.

The fixture writes real journal files and lets the one cache writer
(``parse_and_cache_journal``) fill the rows; a few rows are then rewritten in
place to cover legacy stored shapes (a JSON scalar for a list column).
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest


def _pre_sql_search_with_cache(
    *,
    date_from=None,
    date_to=None,
    location=None,
    weather=None,
    topic=None,
    project=None,
    tags=None,
    mood=None,
    people=None,
    query=None,
):
    """The pre-change implementation, kept as the oracle (never in product code)."""
    from tools.lib.journal_files import classify_journal_path
    from tools.lib.metadata_cache import get_all_cached_metadata
    from tools.lib.path_contract import build_journal_path_fields
    from tools.lib.paths import get_journals_dir, get_user_data_dir
    from tools.search_journals.l2_metadata import _matches_filters

    results = []
    for entry in get_all_cached_metadata():
        if not _matches_filters(
            entry,
            date_from=date_from,
            date_to=date_to,
            location=location,
            weather=weather,
            topic=topic,
            project=project,
            tags=tags,
            mood=mood,
            people=people,
            query=query,
        ):
            continue
        file_path = Path(entry["file_path"])
        path_fields = build_journal_path_fields(
            file_path, journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
        )
        item = {
            "date": entry["date"],
            "title": entry.get("title", ""),
            "kind": classify_journal_path(file_path).value,
            "display_label": entry.get("display_label") or file_path.stem,
            **path_fields,
            "metadata": entry["metadata"],
            "word_count": entry.get("word_count", 0),
            "source": "metadata_cache",
        }
        entry_kind = entry.get("entry_kind")
        if entry_kind is not None:
            item["entry_kind"] = entry_kind
        attachment_count = entry.get("attachment_count")
        if attachment_count is not None:
            item["attachment_count"] = attachment_count
        results.append(item)
    return results


def _write(path: Path, frontmatter: str, body: str = "body") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter}\n---\n\n{body}\n", encoding="utf-8")
    return path


@pytest.fixture()
def populated_cache(isolated_data_dir: Path) -> Path:
    from tools.lib.metadata_cache import (
        ensure_cache_version_current,
        get_metadata_db_path,
        init_metadata_cache,
    )

    journals = isolated_data_dir / "Journals"
    _write(
        journals / "2026" / "03" / "life-index_2026-03-01_001.md",
        'title: "Refactor the search cache"\n'
        "date: 2026-03-01T09:15:00\n"
        'abstract: "The cache now narrows before materialising rows"\n'
        'location: "London, UK"\n'
        "weather: sunny\n"
        "topic: [work]\n"
        'project: "alpha"\n'
        "tags: [refactor, cache]\n"
        "mood: [calm]\n"
        "people: [Ada]\n",
        "refactor cache body",
    )
    _write(
        journals / "2026" / "03" / "life-index_2026-03-02_001.md",
        'title: "重构搜索缓存"\n'
        "date: 2026-03-02T19:43:02+01:00\n"
        'abstract: "元数据缓存的重构记录"\n'
        'location: "北京"\n'
        "weather: 晴\n"
        "topic: [life]\n"
        'project: "beta"\n'
        "tags: [测试]\n"
        "mood: [happy]\n"
        "people: [妈妈]\n",
        "重构缓存正文",
    )
    _write(
        journals / "2026" / "02" / "life-index_2026-02-28_001.md",
        'title: "İstanbul notları"\n'
        "date: 2026-02-28\n"
        'location: "İstanbul"\n'
        "weather: rainy\n"
        "topic: [travel]\n"
        'project: "gamma"\n'
        "tags: ['say \"hi\"', 'back\\\\slash']\n",
        "istanbul body",
    )
    _write(
        journals / "2025" / "12" / "life-index_2025-12-31_002.md",
        "date: 2025-12-31\n",
        "a fragment without a title or topic",
    )
    # A fragment whose frontmatter cannot be read: empty metadata, filename date.
    unreadable = journals / "2026" / "01" / "life-index_2026-01-15_003.md"
    unreadable.parent.mkdir(parents=True, exist_ok=True)
    unreadable.write_text("---\n- a list root\n---\n\nraw text\n", encoding="utf-8")

    assert ensure_cache_version_current()["rebuilt"] is True

    # Legacy stored shape: a list column holding a JSON scalar instead of an
    # array. The cache writer never writes this any more, but the reader still
    # accepts it, so the pre-filter must too.
    conn = init_metadata_cache()
    try:
        conn.execute(
            "UPDATE metadata_cache SET topic = ?, tags = ?, mood = ?, people = ? "
            "WHERE file_path LIKE ?",
            (
                json.dumps("work", ensure_ascii=False),
                json.dumps("refactor", ensure_ascii=False),
                json.dumps("calm", ensure_ascii=False),
                json.dumps("Ada", ensure_ascii=False),
                "%/life-index_2025-12-31_002.md",
            ),
        )
        conn.commit()
    finally:
        conn.close()
    assert get_metadata_db_path().exists()
    return isolated_data_dir


FILTER_CASES = [
    {},
    {"date_from": "2026-03-01"},
    {"date_to": "2026-03-01"},
    {"date_from": "2026-01-01", "date_to": "2026-12-31"},
    {"date_from": "2026-03-02T00:00:00"},
    {"location": "london"},
    {"location": "LONDON"},
    {"location": "İstanbul"},
    {"location": "istanbul"},
    {"weather": "SUN"},
    {"weather": "晴"},
    {"topic": "work"},
    {"topic": "refactor"},
    {"topic": "重构"},
    {"project": "alpha"},
    {"project": "missing"},
    {"tags": ["refactor"]},
    {"tags": ["refactor", "nope"]},
    {"tags": ["测试"]},
    {"tags": ['say "hi"']},
    {"mood": ["calm"]},
    {"mood": ["happy"]},
    {"people": ["ada"]},
    {"people": ["Ada", "nope"]},
    {"query": "cache"},
    {"query": "CACHE"},
    {"query": "refactor cache"},
    {"query": "重构"},
    {"query": "İstanbul"},
    {"query": "istanbul"},
    {"query": "i̇stanbul"},
    {"query": "say"},
    {"query": 'say "hi"'},
    {"query": "back\\slash"},
    {"query": "not-found-anywhere"},
    {"query": "   "},
    {"query": "cache", "topic": "work"},
    {"query": "重构", "date_from": "2026-03-01", "date_to": "2026-03-31"},
    {"query": "缓存", "date_from": "2026-03-02", "date_to": "2026-03-02"},
    {
        "query": "cache",
        "date_from": "2026-01-01",
        "date_to": "2026-12-31",
        "location": "london",
        "weather": "sunny",
        "topic": "work",
        "project": "alpha",
        "tags": ["refactor"],
        "mood": ["calm"],
        "people": ["Ada"],
    },
    {"topic": "work", "project": "alpha", "tags": ["refactor"], "mood": ["calm"]},
]


@pytest.mark.parametrize("filters", FILTER_CASES, ids=lambda case: repr(sorted(case.items())))
def test_cached_path_is_equivalent_to_the_pre_sql_path(populated_cache, filters):
    from tools.search_journals.l2_metadata import _search_with_cache

    new_results = _search_with_cache(**filters)
    oracle_results = _pre_sql_search_with_cache(**filters)

    assert new_results == oracle_results


def test_the_cached_path_asks_sql_to_exclude_rows(populated_cache):
    """A query/filter combination must reach the cache through a SQL predicate."""
    from tools.search_journals import l2_metadata

    captured = {}
    real_fetch = l2_metadata.get_all_cached_metadata

    def capturing_fetch(*args, **kwargs):
        captured.update(kwargs)
        return real_fetch(*args, **kwargs)

    with patch.object(l2_metadata, "get_all_cached_metadata", side_effect=capturing_fetch):
        l2_metadata._search_with_cache(query="refactor cache", topic="work")

    assert captured.get("where_sql")
    assert captured["where_sql"] != "1"
    assert captured.get("params")


def test_no_filter_uses_the_unchanged_full_fetch(populated_cache):
    """Without filters the call stays the today's unfiltered fetch (same order)."""
    from tools.search_journals import l2_metadata

    captured = {}
    real_fetch = l2_metadata.get_all_cached_metadata

    def capturing_fetch(*args, **kwargs):
        captured.update(kwargs)
        return real_fetch(*args, **kwargs)

    with patch.object(l2_metadata, "get_all_cached_metadata", side_effect=capturing_fetch):
        l2_metadata._search_with_cache()

    assert not captured.get("where_sql")


def test_rows_the_sql_excludes_are_not_materialised(populated_cache):
    """Only rows the SQL predicate admits pay for path fields and JSON decoding."""
    from tools.lib import metadata_cache
    from tools.search_journals import l2_metadata

    total_rows = len(metadata_cache.get_all_cached_metadata())
    assert total_rows == 5

    calls = []
    real_materialise = metadata_cache._cached_row_to_entry

    def counting_materialise(row):
        calls.append(row["file_path"])
        return real_materialise(row)

    with patch.object(metadata_cache, "_cached_row_to_entry", side_effect=counting_materialise):
        results = l2_metadata._search_with_cache(date_from="2026-03-01", date_to="2026-03-31")

    assert len(results) == 2
    assert len(calls) == 2
    assert len(calls) < total_rows


def test_every_row_still_has_a_chance_to_match_without_filters(populated_cache):
    """No filter: every row is materialised, as before."""
    from tools.lib import metadata_cache
    from tools.search_journals import l2_metadata

    calls = []
    real_materialise = metadata_cache._cached_row_to_entry

    def counting_materialise(row):
        calls.append(row["file_path"])
        return real_materialise(row)

    with patch.object(metadata_cache, "_cached_row_to_entry", side_effect=counting_materialise):
        results = l2_metadata._search_with_cache()

    assert len(results) == 5
    assert len(calls) == 5
