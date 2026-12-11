"""Incremental `index` leaves the metadata cache current for every live fragment.

A following search must not pay a whole-archive parse: the cache rows come from
the build itself, through the same reconcile/update functions the search path
uses (no second population path).
"""

from __future__ import annotations

import os
from pathlib import Path


def _write_journal(path: Path, *, title: str, date: str, body: str = "body") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\ntitle: {title}\ndate: {date}\ntopic: [life]\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return path


def _cached_rows() -> dict[str, str]:
    from tools.lib.metadata_cache import init_metadata_cache

    conn = init_metadata_cache()
    try:
        return {
            row[0]: row[1]
            for row in conn.execute("SELECT file_path, title FROM metadata_cache").fetchall()
        }
    finally:
        conn.close()


def _live_fragment_keys(data_dir: Path) -> set[str]:
    from tools.lib.journal_files import iter_journal_files
    from tools.lib.path_contract import build_journal_path_fields

    journals = data_dir / "Journals"
    return {
        build_journal_path_fields(path, journals_dir=journals, user_data_dir=data_dir)["path"]
        for path in iter_journal_files(journals)
    }


def test_incremental_index_leaves_a_current_row_for_every_live_fragment(isolated_data_dir):
    from tools.build_index import build_all

    journals = isolated_data_dir / "Journals" / "2026" / "03"
    _write_journal(journals / "life-index_2026-03-01_001.md", title="first", date="2026-03-01")
    _write_journal(journals / "life-index_2026-03-02_001.md", title="second", date="2026-03-02")
    _write_journal(
        isolated_data_dir / "Journals" / "2026" / "04" / "life-index_2026-04-05_002.md",
        title="third",
        date="2026-04-05",
    )

    result = build_all(incremental=True)

    assert result["success"] is True
    rows = _cached_rows()
    assert set(rows) == _live_fragment_keys(isolated_data_dir)
    assert {title for title in rows.values()} == {"first", "second", "third"}


def test_incremental_index_refreshes_a_changed_fragment_row(isolated_data_dir):
    from tools.build_index import build_all

    journals = isolated_data_dir / "Journals" / "2026" / "03"
    changed = _write_journal(
        journals / "life-index_2026-03-01_001.md", title="before", date="2026-03-01"
    )
    _write_journal(journals / "life-index_2026-03-02_001.md", title="stable", date="2026-03-02")
    assert build_all(incremental=True)["success"] is True

    changed.write_text(
        "---\ntitle: after\ndate: 2026-03-01\ntopic: [life]\n---\n\nnew body\n",
        encoding="utf-8",
    )
    os.utime(changed, (changed.stat().st_mtime + 10, changed.stat().st_mtime + 10))
    assert build_all(incremental=True)["success"] is True

    rows = _cached_rows()
    assert "after" in rows.values()
    assert "before" not in rows.values()


def test_search_after_incremental_index_parses_no_fragment(isolated_data_dir, monkeypatch):
    from tools.build_index import build_all
    from tools.search_journals.l2_metadata import search_l2_metadata

    journals = isolated_data_dir / "Journals" / "2026" / "03"
    for day in range(1, 6):
        _write_journal(
            journals / f"life-index_2026-03-{day:02d}_001.md",
            title=f"entry {day} rareword",
            date=f"2026-03-{day:02d}",
            body=f"body {day}",
        )
    assert build_all(incremental=True)["success"] is True

    parse_calls: list[str] = []
    import tools.lib.metadata_cache as metadata_cache

    real_parse = metadata_cache.parse_and_cache_journal

    def counting_parse(conn, file_path):
        parse_calls.append(str(file_path))
        return real_parse(conn, file_path)

    monkeypatch.setattr(metadata_cache, "parse_and_cache_journal", counting_parse)

    response = search_l2_metadata(query="rareword")

    assert parse_calls == []
    assert len(response["results"]) == 5
