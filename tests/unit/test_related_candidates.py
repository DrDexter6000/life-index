#!/usr/bin/env python3

from tools.lib.related_candidates import suggest_related_entries


def test_suggest_related_entries_prefers_same_people_project_topic() -> None:
    current = {
        "path": "Journals/2026/04/current.md",
        "date": "2026-04-03",
        "topic": ["work"],
        "people": ["Alice"],
        "project": "Life-Index",
        "tags": ["search", "ranking"],
    }
    entries = [
        {
            "rel_path": "Journals/2026/04/high.md",
            "date": "2026-04-01",
            "title": "High",
            "abstract": "High match",
            "topic": ["work"],
            "people": ["Alice"],
            "project": "Life-Index",
            "tags": ["search", "ranking"],
            "related_entries": [],
        },
        {
            "rel_path": "Journals/2026/04/low.md",
            "date": "2026-01-01",
            "title": "Low",
            "abstract": "Low match",
            "topic": ["life"],
            "people": ["Bob"],
            "project": "Other",
            "tags": ["misc"],
            "related_entries": [],
        },
    ]

    candidates = suggest_related_entries(current, entries, max_candidates=5)

    assert candidates[0]["rel_path"] == "Journals/2026/04/high.md"
    assert candidates[0]["score"] > 0
    assert any(reason["type"] == "same_people" for reason in candidates[0]["reasons"])
    assert any(reason["type"] == "same_project" for reason in candidates[0]["reasons"])


def test_suggest_related_entries_skips_self_and_existing_relations() -> None:
    current = {
        "path": "Journals/2026/04/current.md",
        "date": "2026-04-03",
        "topic": ["work"],
        "people": ["Alice"],
        "project": "Life-Index",
        "tags": ["search", "ranking"],
        "related_entries": ["Journals/2026/04/already.md"],
    }
    entries = [
        {
            "rel_path": "Journals/2026/04/current.md",
            "date": "2026-04-03",
            "title": "Self",
            "abstract": "Self",
            "topic": ["work"],
            "people": ["Alice"],
            "project": "Life-Index",
            "tags": ["search", "ranking"],
            "related_entries": [],
        },
        {
            "rel_path": "Journals/2026/04/already.md",
            "date": "2026-04-02",
            "title": "Already linked",
            "abstract": "Already linked",
            "topic": ["work"],
            "people": ["Alice"],
            "project": "Life-Index",
            "tags": ["search", "ranking"],
            "related_entries": [],
        },
    ]

    candidates = suggest_related_entries(current, entries, max_candidates=5)

    assert candidates == []


def test_suggest_related_entries_includes_structured_reasons_and_human_summary() -> None:
    current = {
        "path": "Journals/2026/04/current.md",
        "date": "2026-04-03",
        "topic": ["work"],
        "people": ["Alice"],
        "project": "Life-Index",
        "tags": ["search", "ranking"],
    }
    entries = [
        {
            "rel_path": "Journals/2026/04/high.md",
            "date": "2026-04-01",
            "title": "High",
            "abstract": "High match",
            "topic": ["work"],
            "people": ["Alice"],
            "project": "Life-Index",
            "tags": ["search", "ranking"],
            "related_entries": [],
        }
    ]

    candidates = suggest_related_entries(current, entries, max_candidates=5)

    assert candidates[0]["match_reason"]
    assert candidates[0]["reasons"]
    assert candidates[0]["score_breakdown"]
    assert candidates[0]["score"] == sum(item["score"] for item in candidates[0]["score_breakdown"])


def test_suggest_related_entries_assigns_stable_candidate_ids() -> None:
    current = {
        "path": "Journals/2026/04/current.md",
        "date": "2026-04-03",
        "topic": ["work"],
        "people": ["Alice"],
        "project": "Life-Index",
        "tags": ["search", "ranking"],
    }
    entries = [
        {
            "rel_path": "Journals/2026/04/a.md",
            "date": "2026-04-01",
            "title": "A",
            "abstract": "A match",
            "topic": ["work"],
            "people": ["Alice"],
            "project": "Life-Index",
            "tags": ["search", "ranking"],
            "related_entries": [],
        },
        {
            "rel_path": "Journals/2026/04/b.md",
            "date": "2026-04-02",
            "title": "B",
            "abstract": "B match",
            "topic": ["work"],
            "people": ["Alice"],
            "project": "Life-Index",
            "tags": ["search", "ranking"],
            "related_entries": [],
        },
    ]

    candidates = suggest_related_entries(current, entries, max_candidates=5)

    assert [candidate["candidate_id"] for candidate in candidates] == [1, 2]


# ---------------------------------------------------------------------------
# Slice 2 (CHARTER v1.21.0): thematic recall, anti-crowding, new fields
# ---------------------------------------------------------------------------


def _journal(rel_path: str, date: str, **extra: object) -> dict:
    entry: dict = {
        "rel_path": rel_path,
        "date": date,
        "title": "",
        "abstract": "",
        "topic": [],
        "people": [],
        "project": "",
        "tags": [],
        "related_entries": [],
    }
    entry.update(extra)
    return entry


def test_cross_month_entropy_entries_rank_above_recent_topic_crowd() -> None:
    """Friction-1600 regression: 2 cross-month "熵" entries beat 5 recent weak ones."""
    current = _journal(
        "Journals/2026/04/current.md",
        "2026-04-20",
        title="低熵体的思考",
        topic=["think"],
        tags=["低熵体"],
        abstract="关于低熵体与熵的笔记",
    )
    entries = [
        _journal(
            f"Journals/2026/04/recent{index}.md",
            day,
            title=f"日常记录{index}",
            abstract="生活流水",
            topic=["think"],
            tags=["杂记"],
        )
        for index, day in enumerate(
            ["2026-04-01", "2026-04-05", "2026-04-09", "2026-04-13", "2026-04-17"]
        )
    ]
    entries.append(
        _journal(
            "Journals/2026/01/entropy-a.md",
            "2026-01-05",
            title="熵与秩序",
            abstract="关于熵的思考",
            topic=["think"],
            tags=["熵"],
        )
    )
    entries.append(
        _journal(
            "Journals/2026/02/entropy-b.md",
            "2026-02-10",
            title="熵增笔记",
            abstract="熵的讨论",
            topic=["think"],
            tags=["熵增"],
        )
    )

    candidates = suggest_related_entries(current, entries, max_candidates=5)

    top_two_paths = {candidate["rel_path"] for candidate in candidates[:2]}
    assert top_two_paths == {
        "Journals/2026/01/entropy-a.md",
        "Journals/2026/02/entropy-b.md",
    }
    cross_month_evidence = [
        candidate["evidence_score"]
        for candidate in candidates
        if candidate["rel_path"] in top_two_paths
    ]
    recent_evidence = [
        candidate["evidence_score"]
        for candidate in candidates
        if candidate["rel_path"] not in top_two_paths
    ]
    assert min(cross_month_evidence) > max(recent_evidence)
    assert recent_evidence and max(recent_evidence) == 20
    for candidate in candidates:
        assert candidate["score"] == sum(item["score"] for item in candidate["score_breakdown"])


def test_single_exact_tag_scores_ten_and_multi_scores_fifteen_non_stacking() -> None:
    base = {"date": "2026-01-05"}
    current = _journal("Journals/2026/04/current.md", "2026-04-20", **{"tags": ["search"]})
    single = _journal("Journals/2026/01/single.md", **base, tags=["search"])
    current_multi = _journal("Journals/2026/04/multi.md", "2026-04-20", tags=["search", "ranking"])
    multi = _journal("Journals/2026/01/multi.md", **base, tags=["search", "ranking"])

    single_candidates = suggest_related_entries(current, [single], max_candidates=5)
    assert len(single_candidates) == 1
    assert [item["score"] for item in single_candidates[0]["score_breakdown"]] == [10]
    assert single_candidates[0]["score"] == 10
    assert single_candidates[0]["score_breakdown"][0]["type"] == "tag_overlap"

    multi_candidates = suggest_related_entries(current_multi, [multi], max_candidates=5)
    assert len(multi_candidates) == 1
    # One non-stacking tag_overlap item: >= 2 tags score 15, never 15 + 10.
    assert [item["type"] for item in multi_candidates[0]["score_breakdown"]] == ["tag_overlap"]
    assert multi_candidates[0]["score"] == 15


def test_root_tag_overlap_matches_separator_bounded_parts_only() -> None:
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["ai"])
    hierarchy = _journal("Journals/2026/01/hierarchy.md", "2026-01-05", tags=["ai/agents"])
    nested = _journal("Journals/2026/01/nested.md", "2026-01-05", tags=["ai/memory"])
    substring = _journal("Journals/2026/01/substring.md", "2026-01-05", tags=["start"])

    hierarchy_candidates = suggest_related_entries(current, [hierarchy, nested], max_candidates=5)
    assert len(hierarchy_candidates) == 2
    for candidate in hierarchy_candidates:
        assert candidate["score"] == 6
        assert [item["type"] for item in candidate["score_breakdown"]] == ["root_tag_overlap"]

    # "art" MUST NOT match "start": no separators, no shared part, no evidence.
    art = _journal("Journals/2026/04/art.md", "2026-04-20", tags=["art"])
    assert suggest_related_entries(art, [substring], max_candidates=5) == []


def test_cjk_stopword_single_chars_never_match_unrelated_docs() -> None:
    current = _journal("Journals/2026/04/current.md", "2026-04-20", title="体的日记", tags=["甲"])
    candidate = _journal("Journals/2026/01/other.md", "2026-01-05", title="体的随笔", tags=["乙"])
    stopword_tags_current = _journal("Journals/2026/04/sw.md", "2026-04-20", tags=["低体"])
    stopword_tags_other = _journal("Journals/2026/01/sw.md", "2026-01-05", tags=["体低"])

    assert suggest_related_entries(current, [candidate], max_candidates=5) == []
    both_stopword = suggest_related_entries(
        stopword_tags_current, [stopword_tags_other], max_candidates=5
    )
    assert both_stopword == []


def test_close_in_time_only_candidates_are_excluded_but_time_breaks_ties() -> None:
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["shared"])
    time_only = _journal("Journals/2026/04/time-only.md", "2026-04-17", tags=["unrelated"])

    # Zero non-time evidence: never returned, however close in time.
    assert suggest_related_entries(current, [time_only], max_candidates=5) == []

    closer = _journal("Journals/2026/04/closer.md", "2026-03-11", tags=["shared"])
    farther = _journal("Journals/2026/04/farther.md", "2026-02-19", tags=["shared"])
    ranked = suggest_related_entries(current, [farther, closer], max_candidates=5)
    assert [candidate["rel_path"] for candidate in ranked] == [
        "Journals/2026/04/closer.md",
        "Journals/2026/04/farther.md",
    ]
    for candidate in ranked:
        # Both carry the same non-time evidence (one shared tag = 10) and are
        # both outside the time window, so the closer one wins on the
        # -distance_days component of the sort key alone.
        assert candidate["evidence_score"] == 10
        assert candidate["score"] == 10


def test_score_breakdown_invariant_evidence_score_and_entry_kind() -> None:
    current = _journal(
        "Journals/2026/04/current.md",
        "2026-04-20",
        topic=["work"],
        tags=["search"],
    )
    candidate = _journal(
        "Journals/2026/04/candidate.md",
        "2026-04-19",
        topic=["work"],
        tags=["search"],
        entry_kind="digest",
    )

    candidates = suggest_related_entries(current, [candidate], max_candidates=5)
    assert len(candidates) == 1
    result = candidates[0]
    assert result["score"] == sum(item["score"] for item in result["score_breakdown"])
    time_items = [item for item in result["score_breakdown"] if item["type"] == "close_in_time"]
    non_time = sum(item["score"] for item in result["score_breakdown"]) - sum(
        item["score"] for item in time_items
    )
    assert result["evidence_score"] == non_time
    assert result["evidence_score"] == 30
    assert result["entry_kind"] == "digest"

    legacy = _journal("Journals/2026/04/legacy.md", "2026-04-19", topic=["work"])
    legacy_candidates = suggest_related_entries(current, [legacy], max_candidates=5)
    # A legacy dict without entry_kind reads as a journal.
    assert legacy_candidates[0]["entry_kind"] == "journal"


def test_excluded_rel_paths_are_dropped() -> None:
    current = _journal("Journals/2026/04/current.md", "2026-04-20", topic=["work"])
    excluded = _journal("Journals/2026/04/excluded.md", "2026-04-19", topic=["work"])
    kept = _journal("Journals/2026/04/kept.md", "2026-04-19", topic=["work"])

    candidates = suggest_related_entries(
        current,
        [excluded, kept],
        max_candidates=5,
        excluded_rel_paths=["Journals/2026/04/excluded.md"],
    )
    assert [candidate["rel_path"] for candidate in candidates] == ["Journals/2026/04/kept.md"]


def test_lexical_overlap_dedupes_surfaces_and_caps_at_twelve() -> None:
    current = _journal(
        "Journals/2026/04/current.md",
        "2026-04-20",
        title="entropy machine learning",
        tags=["概念甲"],
        abstract="entropy machine learning notes",
    )
    candidate = _journal(
        "Journals/2026/01/concept.md",
        "2026-01-05",
        title="entropy machine learning",
        tags=["概念乙"],
        abstract="entropy machine learning notes",
    )

    candidates = suggest_related_entries(current, [candidate], max_candidates=5)
    assert len(candidates) == 1
    lexical_items = [
        item for item in candidates[0]["score_breakdown"] if item["type"] == "lexical_overlap"
    ]
    # One concept found across title + tags + abstract is counted once, and
    # the lexical signal caps at 12 even though three surfaces matched.
    assert len(lexical_items) == 1
    assert lexical_items[0]["score"] == 12
    assert candidates[0]["score"] == 12


def test_exact_tag_match_does_not_double_count_as_lexical() -> None:
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["熵"])
    candidate = _journal("Journals/2026/01/tagged.md", "2026-01-05", tags=["熵"])

    candidates = suggest_related_entries(current, [candidate], max_candidates=5)
    assert len(candidates) == 1
    # Far apart, no other evidence: exactly the single exact tag +10; the
    # same tag is not re-counted as lexical evidence.
    assert [item["type"] for item in candidates[0]["score_breakdown"]] == ["tag_overlap"]
    assert candidates[0]["score"] == 10


def test_rare_single_cjk_char_matches_via_standalone_tag_or_low_df() -> None:
    # Rule (a): the char is a standalone exact tag on the current entry.
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["熵"])
    standalone = _journal(
        "Journals/2026/01/standalone.md", "2026-01-05", title="熵的讨论", tags=["其他"]
    )
    candidates = suggest_related_entries(current, [standalone], max_candidates=5)
    assert len(candidates) == 1
    assert [item["type"] for item in candidates[0]["score_breakdown"]] == ["lexical_overlap"]
    assert candidates[0]["score"] == 8

    # Rule (b): low document frequency across the pool AND present in both
    # sides' title/tags (the "低熵体" / "熵增" / "熵" recall case).
    df_current = _journal(
        "Journals/2026/04/df-current.md", "2026-04-20", title="低熵体的思考", tags=["低熵体"]
    )
    df_pool = [
        _journal("Journals/2026/01/df-a.md", "2026-01-05", title="熵增的记录", tags=["熵增"]),
        _journal("Journals/2026/01/df-b.md", "2026-01-06", title="熵", tags=["熵"]),
        _journal("Journals/2026/01/df-c.md", "2026-01-07", title="别的记录", tags=["别的"]),
        _journal("Journals/2026/01/df-d.md", "2026-01-08", title="更多记录", tags=["更多"]),
    ]
    df_candidates = suggest_related_entries(df_current, df_pool, max_candidates=5)
    assert {candidate["rel_path"] for candidate in df_candidates} == {
        "Journals/2026/01/df-a.md",
        "Journals/2026/01/df-b.md",
    }

    # The same char is dropped once its document frequency across the pool is
    # no longer low (4 of 4 entries carry it; the threshold stays 3 here).
    common_pool = [
        _journal("Journals/2026/01/cf-a.md", "2026-01-05", tags=["熵源"]),
        _journal("Journals/2026/01/cf-b.md", "2026-01-06", tags=["熵汇"]),
        _journal("Journals/2026/01/cf-c.md", "2026-01-07", tags=["熵流"]),
        _journal("Journals/2026/01/cf-d.md", "2026-01-08", tags=["熵散"]),
    ]
    assert suggest_related_entries(df_current, common_pool, max_candidates=5) == []


def test_root_tag_overlap_excludes_exactly_matched_tags() -> None:
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["ai", "ml"])
    candidate = _journal("Journals/2026/01/mixed.md", "2026-01-05", tags=["ai", "ai/agents"])

    candidates = suggest_related_entries(current, [candidate], max_candidates=5)
    assert len(candidates) == 1
    # "ai" already matched exactly (+10); the "ai" part of "ai/agents" is
    # excluded from the root signal and nothing else overlaps.
    assert [item["score"] for item in candidates[0]["score_breakdown"]] == [10]
    assert candidates[0]["score"] == 10


# ---------------------------------------------------------------------------
# P0-2: fail-closed common-root path contract (same-root normalizes, foreign drops)
# ---------------------------------------------------------------------------


def test_same_root_absolute_candidate_rows_normalize_and_foreign_rows_drop(
    tmp_path, monkeypatch
) -> None:
    """Same-root absolute paths normalize to ``Journals/...``; foreign roots fail closed."""
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    same_slash = (tmp_path / "Journals" / "2026" / "02" / "same-slash.md").as_posix()
    same_native = str(tmp_path / "Journals" / "2026" / "03" / "same-native.md")
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["shared"])
    entries = [
        # Foreign relocated archive root (even though it contains /Journals/) MUST drop!
        _journal(
            "/Users/me/Old-Archive/Journals/2026/01/foreign-old-root.md",
            "2026-01-05",
            tags=["shared"],
        ),
        _journal(same_slash, "2026-02-10", tags=["shared"]),
        _journal(same_native, "2026-03-10", tags=["shared"]),
    ]

    candidates = suggest_related_entries(current, entries, max_candidates=5)

    assert {candidate["rel_path"] for candidate in candidates} == {
        "Journals/2026/02/same-slash.md",
        "Journals/2026/03/same-native.md",
    }
    for candidate in candidates:
        assert candidate["rel_path"].startswith("Journals/")
        assert "\\" not in candidate["rel_path"]


def test_absolute_candidate_without_common_root_is_dropped(tmp_path, monkeypatch) -> None:
    """Any host absolute path outside current data_dir fails closed and is dropped."""
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    current = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["shared"])
    leaked = _journal("C:/notes/archive/2026/leaked.md", "2026-04-01", tags=["shared"])
    foreign_journals = _journal(
        "C:/other-root/Journals/2026/04/foreign.md", "2026-04-02", tags=["shared"]
    )
    kept = _journal("Journals/2026/04/kept.md", "2026-04-01", tags=["shared"])

    candidates = suggest_related_entries(
        current, [leaked, foreign_journals, kept], max_candidates=5
    )

    assert [candidate["rel_path"] for candidate in candidates] == ["Journals/2026/04/kept.md"]


def test_same_root_absolute_current_path_self_excludes_normalized_candidate(
    tmp_path, monkeypatch
) -> None:
    """A same-root absolute current path still self-excludes against its relative form."""
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    current = _journal(
        str(tmp_path / "Journals" / "2026" / "04" / "current.md"),
        "2026-04-20",
        tags=["shared"],
    )
    same_file = _journal("Journals/2026/04/current.md", "2026-04-20", tags=["shared"])

    assert suggest_related_entries(current, [same_file], max_candidates=5) == []


def test_same_root_absolute_existing_relation_and_exclusion_normalize(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    current = _journal(
        "Journals/2026/04/current.md",
        "2026-04-20",
        tags=["shared"],
        related_entries=[str(tmp_path / "Journals" / "2026" / "01" / "already-linked.md")],
    )
    already_linked = _journal("Journals/2026/01/already-linked.md", "2026-01-05", tags=["shared"])
    excluded = _journal("Journals/2026/02/excluded.md", "2026-02-10", tags=["shared"])
    kept = _journal("Journals/2026/03/kept.md", "2026-03-10", tags=["shared"])

    candidates = suggest_related_entries(
        current,
        [already_linked, excluded, kept],
        max_candidates=5,
        excluded_rel_paths=[str(tmp_path / "Journals" / "2026" / "02" / "excluded.md")],
    )

    assert [candidate["rel_path"] for candidate in candidates] == ["Journals/2026/03/kept.md"]


def test_build_related_candidate_pool_normalizes_same_root_and_drops_foreign_rows(
    tmp_path, monkeypatch
) -> None:
    """The unified pool exit normalizes same-root rows (even with relative LIFE_INDEX_DATA_DIR)
    and drops foreign relocated-archive rows fail-closed."""
    from tools.digest import candidates as digest_candidates

    # Use a relative LIFE_INDEX_DATA_DIR (via monkeypatch.chdir) to exercise
    # resolve()-based common-root normalization against absolute cache rows.
    archive_dir = tmp_path / "my-archive"
    (archive_dir / "Journals" / "2026" / "01").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", "my-archive")

    same_root_row = str((archive_dir / "Journals" / "2026" / "01" / "same-root.md").resolve())
    metadata_entries = [
        {
            "rel_path": "/Users/me/Old-Archive/Journals/2026/01/foreign-old-root.md",
            "date": "2026-01-05",
            "title": "Foreign old root row",
            "abstract": "",
            "topic": [],
            "people": [],
            "project": "",
            "tags": ["pool"],
            "related_entries": [],
            "entry_kind": "journal",
        },
        {
            "rel_path": same_root_row,
            "date": "2026-02-10",
            "title": "Same root absolute row",
            "abstract": "",
            "topic": [],
            "people": [],
            "project": "",
            "tags": ["pool"],
            "related_entries": [],
            "entry_kind": "journal",
        },
        {
            "rel_path": "C:/somewhere/elsewhere.md",
            "date": "2026-03-10",
            "title": "Foreign non-journal row",
            "abstract": "",
            "topic": [],
            "people": [],
            "project": "",
            "tags": ["pool"],
            "related_entries": [],
            "entry_kind": "journal",
        },
    ]

    pool, diagnostics = digest_candidates.build_related_candidate_pool(
        metadata_entries=metadata_entries
    )

    assert [entry["rel_path"] for entry in pool] == ["Journals/2026/01/same-root.md"]
    assert diagnostics["pool_counts"]["journals"] == 1
