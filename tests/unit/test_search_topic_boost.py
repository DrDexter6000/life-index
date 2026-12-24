#!/usr/bin/env python3
"""Topic hint ranking boost and topic/project/tag filtering tests.

The boost tests pin ``search_plan.topic_hints`` ranking behaviour. The filter
tests pin the rule that a metadata filter narrows the candidate set from the
entries' own frontmatter fields, not from a derived by-topic page.
"""

from pathlib import Path

import pytest

# ── Test 1: topic_hints boosts matching results above others ────────────


# ── Test 2: Empty topic_hints = no change ───────────────────────────────


# ── Test 3: Multiple topic hints all get boost ──────────────────────────


# ── Test 4: Boost not enough to override large FTS score gap ────────────


# ── Metadata-filter candidate sets ──────────────────────────────────────


def _write_entry(
    path: Path,
    *,
    date: str,
    body: str = "needle in the body",
    topic: str = "work",
    project: str = "",
    tags: tuple[str, ...] = (),
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", f'title: "{path.stem}"', f"date: {date}", f'topic: ["{topic}"]']
    if project:
        lines.append(f'project: "{project}"')
    if tags:
        lines.append("tags: [" + ", ".join(f'"{tag}"' for tag in tags) + "]")
    lines.extend(["---", "", body, ""])
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _candidate_names(candidates: set[str] | None) -> list[str]:
    assert candidates is not None
    return sorted(Path(path).name for path in candidates)


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    return tmp_path


def test_topic_candidate_set_comes_from_the_entries(archive: Path) -> None:
    from tools.search_journals.core import build_l0_candidate_set

    work = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        topic="work",
    )
    _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-08_001.md",
        date="2026-03-08",
        topic="life",
    )
    assert not (archive / "by-topic" / "主题_work.md").exists()

    assert _candidate_names(build_l0_candidate_set(topic="work")) == [work.name]


def test_a_topic_no_entry_has_gives_an_empty_candidate_set(archive: Path) -> None:
    from tools.search_journals.core import build_l0_candidate_set

    _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        topic="work",
    )

    assert build_l0_candidate_set(topic="health") == set()


def test_a_stale_by_topic_page_does_not_define_the_topic_filter(archive: Path) -> None:
    from tools.search_journals.core import build_l0_candidate_set

    work = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        topic="work",
    )
    life = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-08_001.md",
        date="2026-03-08",
        topic="life",
    )
    by_topic = archive / "by-topic"
    by_topic.mkdir()
    (by_topic / "主题_work.md").write_text(
        f"- [2026-03-08] [stale pointer]({life.as_posix()})\n",
        encoding="utf-8",
    )

    assert _candidate_names(build_l0_candidate_set(topic="work")) == [work.name]


def test_project_and_tags_come_from_the_entries_too(archive: Path) -> None:
    from tools.search_journals.core import build_l0_candidate_set

    alpha = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        project="Alpha",
        tags=("alpha",),
    )
    beta = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-08_001.md",
        date="2026-03-08",
        project="Beta",
        tags=("beta",),
    )

    assert _candidate_names(build_l0_candidate_set(project="Alpha")) == [alpha.name]
    assert _candidate_names(build_l0_candidate_set(tags=["beta"])) == [beta.name]


def test_topic_filter_keeps_only_entries_with_that_topic(archive: Path) -> None:
    from tools.search_journals.core import hierarchical_search

    work = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        topic="work",
    )
    _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-08_001.md",
        date="2026-03-08",
        topic="life",
    )

    result = hierarchical_search(query="needle", topic="work", level=3, use_index=False)

    assert result["success"] is True
    assert [Path(item["path"]).name for item in result["merged_results"]] == [work.name]


def test_a_topic_no_entry_has_returns_no_results(archive: Path) -> None:
    from tools.search_journals.core import hierarchical_search

    _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        topic="work",
    )

    result = hierarchical_search(query="needle", topic="health", level=3, use_index=False)

    assert result["success"] is True
    assert result["merged_results"] == []
    assert result["total_matches"] == 0


def _merged_names(tmp_path: Path, **kwargs) -> list[str]:
    from tools.search_journals.core import hierarchical_search

    result = hierarchical_search(
        query="needle", topic="work", level=3, semantic=False, use_index=False, **kwargs
    )
    assert result["success"] is True
    return sorted(Path(item["path"]).name for item in result["merged_results"])


def test_cold_warm_and_no_cache_filters_see_every_live_fragment(archive: Path) -> None:
    """Fix 1: the metadata filesystem pass walks the one journals tree."""
    work = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-05_001.md",
        date="2026-03-05",
        topic="work",
        body="needle here.",
    )
    imported = _write_entry(
        archive / "Journals" / "imported" / "life-index_2026-03-06_001.md",
        date="2026-03-06",
        topic="work",
        body="needle in the imported fragment.",
    )
    expected = sorted([work.name, imported.name])

    assert _merged_names(archive) == expected  # cold: metadata cache empty
    assert _merged_names(archive) == expected  # warm: metadata cache filled
    assert _merged_names(archive, use_metadata_cache=False) == expected  # no-cache


def test_a_by_topic_page_cannot_add_entries_to_merged_results(archive: Path) -> None:
    """Fix 2: level-3 results come only from the L0 candidates and the query."""
    needle = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-05_001.md",
        date="2026-03-05",
        topic="work",
        body="needle is here.",
    )
    unrelated = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md",
        date="2026-03-07",
        topic="work",
        body="nothing to see here.",
    )
    # Filename is in March (so the date candidate set keeps it) while the
    # entry's own date is in April: only the by-topic page could surface it.
    april = _write_entry(
        archive / "Journals" / "2026" / "03" / "life-index_2026-03-20_001.md",
        date="2026-04-02",
        topic="work",
        body="nothing either.",
    )
    by_topic = archive / "by-topic"
    by_topic.mkdir()
    page = by_topic / "主题_work.md"

    without_page = _merged_names(archive, date_from="2026-03-01", date_to="2026-03-31")

    page.write_text(
        "\n".join(
            [
                (f"- [2026-03-07] [unrelated]({unrelated.as_posix()})"),
                (f"- [2026-04-02] [april]({april.as_posix()})"),
                "",
            ]
        ),
        encoding="utf-8",
    )
    with_page = _merged_names(archive, date_from="2026-03-01", date_to="2026-03-31")

    assert without_page == [needle.name]
    assert with_page == without_page
