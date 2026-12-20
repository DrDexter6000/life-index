"""Phase 2B-2 end-to-end hot-path convergence tests.

Every default write hot path (``write``, ``fragment add``, ``edit``,
``digest write``/``link``) converges onto two always-active derived
projections — SQLite (``.index/``) and Index B (``.life-index/index-b/``) —
while the legacy human-readable Markdown indices (``INDEX.md``,
``index_YYYY.md``, ``index_YYYY-MM.md``, ``by-topic/*.md``) are demoted to
explicit on-demand generation via ``life-index generate-index``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    fragment_content,
    marker,
    write_fragment,
    write_payload,
)
from tools.digest.prepare import prepare_day
from tools.digest.write import write_digest

DAY = "2026-03-07"


def _index_tree_status(data: dict) -> str | None:
    """The ``index_tree`` check status of a health payload."""
    for check in data["data"]["checks"]:
        if check.get("name") == "index_tree":
            return check.get("status")
    return None


def _side_effects_by_name(result: dict) -> dict:
    return {item["name"]: item for item in result["side_effects"]}


def _assert_no_legacy_markdown(data_dir: Path) -> None:
    """No default write hot path may leave any legacy Markdown index behind."""
    journals = data_dir / "Journals"
    assert not (journals / "INDEX.md").exists()
    assert not list(journals.glob("*/index_*.md"))
    assert not list(journals.glob("*/*/index_*.md"))
    assert not (data_dir / "by-topic").exists()


# ---------------------------------------------------------------------------
# 1. write
# ---------------------------------------------------------------------------


def test_write_skips_legacy_markdown_and_keeps_derived_projections_fresh(
    isolated_data_dir: Path,
):
    """A default write refreshes Index B and only records the legacy skip."""
    from tools.health import build_health_payload
    from tools.write_journal.core import write_journal

    result = write_journal(
        {
            "date": "2026-03-14",
            "title": "Hot Path Write",
            "content": "Converged hot-path content.",
            "topic": ["work"],
            "project": "life-index",
            "tags": ["phase2b"],
            "abstract": "Hot path write.",
            "mood": [],
            "location": "Beijing, China",
            "weather": "Sunny 25C",
        }
    )
    assert result["success"] is True, result.get("error")

    effects = _side_effects_by_name(result)
    for name in ("monthly_abstract", "legacy_indices"):
        record = effects[name]
        assert record["phase"] == "post_commit"
        assert record["status"] == "skipped"
        assert record["blocking"] is False
        assert record["reason"] == "legacy_markdown_on_demand"
        assert "error" not in record
        assert "recovery_strategy" not in record
    # The active projections ran: SQLite rows plus Index B.
    assert effects["fts_row"]["status"] == "complete"
    assert effects["metadata_cache_row"]["status"] == "complete"
    assert effects["index_b"]["status"] == "complete"
    assert result["index_b_updated"]["success"] is True
    assert result["updated_indices"] == []

    _assert_no_legacy_markdown(isolated_data_dir)
    assert (isolated_data_dir / ".life-index" / "index-b" / "manifest.json").exists()

    health = build_health_payload()
    assert _index_tree_status(health) == "ok"
    assert not any(event["type"] == "monthly_review_due" for event in health["events"])


# ---------------------------------------------------------------------------
# 2. fragment add
# ---------------------------------------------------------------------------


def test_fragment_add_refreshes_index_b_and_skips_legacy_markdown(
    isolated_data_dir: Path,
):
    """A committed fragment refreshes Index B immediately after its own commit."""
    from tools.fragment.core import add_fragment
    from tools.health import build_health_payload

    result = add_fragment({"text": "the hot-path fragment words"})
    assert result["success"] is True, result.get("error")

    effects = _side_effects_by_name(result)
    generated = effects["generated_indexes"]
    assert generated["phase"] == "post_commit"
    assert generated["status"] == "skipped"
    assert generated["blocking"] is False
    assert generated["reason"] == "legacy_markdown_on_demand"
    index_b = effects["index_b"]
    assert index_b["phase"] == "post_commit"
    assert index_b["status"] == "complete"
    assert index_b["blocking"] is False
    assert result["index_b_updated"]["success"] is True

    _assert_no_legacy_markdown(isolated_data_dir)
    assert (isolated_data_dir / ".life-index" / "index-b" / "manifest.json").exists()

    health = build_health_payload()
    assert _index_tree_status(health) == "ok"


# ---------------------------------------------------------------------------
# 3. edit
# ---------------------------------------------------------------------------


def test_edit_skips_legacy_markdown_and_keeps_derived_projections_fresh(
    isolated_data_dir: Path,
):
    """A metadata edit refreshes Index B and only records the legacy skip."""
    from tools.edit_journal import edit_journal
    from tools.health import build_health_payload

    journal_path = isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    journal_path.write_text(
        "---\n"
        'title: "Edit Target"\n'
        "date: 2026-03-14\n"
        "topic: [work]\n"
        "project: old-project\n"
        "tags: [old]\n"
        "---\n\n"
        "Body words.\n",
        encoding="utf-8",
    )

    result = edit_journal(
        journal_path=journal_path,
        frontmatter_updates={"topic": ["learn"], "project": "new-project", "tags": ["new"]},
    )
    assert result["success"] is True, result.get("error")
    assert result["indices_updated"] == []
    assert result["index_b_updated"]["success"] is True

    # A degraded envelope is the one place the records stay visible; force it
    # by failing the still-hot Index B refresh.
    from unittest.mock import patch

    with patch(
        "tools.edit_journal.refresh_index_b",
        side_effect=OSError("synthetic index-b failure"),
    ):
        degraded = edit_journal(
            journal_path=journal_path,
            frontmatter_updates={"tags": ["newer"]},
        )
    assert degraded["success"] is True
    legacy_record = next(
        item for item in degraded["side_effects"] if item["name"] == "legacy_indices"
    )
    assert legacy_record["phase"] == "post_commit"
    assert legacy_record["status"] == "skipped"
    assert legacy_record["blocking"] is False
    assert legacy_record["reason"] == "legacy_markdown_on_demand"

    # Repair the injected Index B staleness with one more normal edit, so the
    # final health probe reflects the default hot path, not the fault.
    repaired = edit_journal(
        journal_path=journal_path,
        frontmatter_updates={"tags": ["newest"]},
    )
    assert repaired["success"] is True
    assert repaired["index_b_updated"]["success"] is True

    _assert_no_legacy_markdown(isolated_data_dir)
    assert (isolated_data_dir / ".life-index" / "index-b" / "manifest.json").exists()

    health = build_health_payload()
    assert _index_tree_status(health) == "ok"
    assert not any(event["type"] == "monthly_review_due" for event in health["events"])


# ---------------------------------------------------------------------------
# 4. digest write
# ---------------------------------------------------------------------------


def _first_body() -> str:
    return f"## The day in short\n\nThe meeting moved to Tuesday. {marker(FRAGMENT_A_ID)}\n"


def test_digest_write_skips_legacy_monthly_index_and_refreshes_index_b(
    isolated_data_dir: Path,
):
    """A committed digest write refreshes Index B, never the legacy month index."""
    from tools.health import build_health_payload

    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID,
            wall=f"{DAY}T09:15:00",
            text="The meeting moved to Tuesday.",
        ),
    )
    result = write_digest(write_payload(prepare_day(DAY), _first_body()))
    assert result["success"] is True, result.get("error")

    effects = _side_effects_by_name(result)
    legacy = effects["legacy_indices"]
    assert legacy["phase"] == "post_commit"
    assert legacy["status"] == "skipped"
    assert legacy["blocking"] is False
    assert legacy["reason"] == "legacy_markdown_on_demand"
    assert effects["index_b"]["status"] == "complete"
    assert effects["index_b"]["blocking"] is False

    assert not (isolated_data_dir / "Journals" / "2026" / "03" / "index_2026-03.md").exists()
    assert not (isolated_data_dir / "Journals" / "index_2026.md").exists()
    assert (isolated_data_dir / ".life-index" / "index-b" / "manifest.json").exists()

    health = build_health_payload()
    assert _index_tree_status(health) == "ok"


# ---------------------------------------------------------------------------
# 5. search --level 1 finds live fragments without any by-topic directory
# ---------------------------------------------------------------------------


def test_level1_search_serves_live_fragments_without_by_topic(isolated_data_dir: Path):
    """Filtered and unfiltered level-1 searches see the fresh live fragment."""
    from tools.edit_journal import edit_journal
    from tools.search_journals.core import hierarchical_search
    from tools.write_journal.core import write_journal

    written = write_journal(
        {
            "date": "2026-03-14",
            "title": "Live Search Target",
            "content": "Searchable body for the level-1 probe.",
            "topic": ["work"],
            "project": "life-index",
            "tags": ["phase2b"],
            "abstract": "Search target.",
            "mood": [],
            "location": "Beijing, China",
            "weather": "Sunny 25C",
        }
    )
    assert written["success"] is True, written.get("error")
    journal_path = Path(written["journal_path"])

    edited = edit_journal(
        journal_path=journal_path,
        frontmatter_updates={"tags": ["phase2b", "edited"]},
    )
    assert edited["success"] is True, edited.get("error")

    # No by-topic directory exists at all: the live tree is the only source.
    assert not (isolated_data_dir / "by-topic").exists()

    by_topic = hierarchical_search(level=1, topic="work")
    by_project = hierarchical_search(level=1, project="life-index")
    by_tag = hierarchical_search(level=1, tags=["edited"])
    unfiltered = hierarchical_search(level=1)

    for response, label in (
        (by_topic, "topic"),
        (by_project, "project"),
        (by_tag, "tag"),
        (unfiltered, "scan"),
    ):
        assert response["success"] is True, response.get("error")
        assert any(
            Path(item["path"]) == journal_path for item in response["l1_results"]
        ), f"level-1 {label} search missed the fresh live fragment"


# ---------------------------------------------------------------------------
# 6. monthly_review_due is no longer a default piggyback event
# ---------------------------------------------------------------------------


def test_monthly_review_due_is_not_registered_as_a_default_detector(
    isolated_data_dir: Path,
):
    """A journal-bearing month without its index file emits no default nag."""
    from tools.lib.event_detectors import check_monthly_review_due, register_all_detectors
    from tools.lib.events import detect_events

    check_date = datetime.now() - timedelta(days=30)
    month_str = f"{check_date.year}-{check_date.month:02d}"
    month_dir = isolated_data_dir / "Journals" / f"{check_date.year}" / f"{check_date.month:02d}"
    month_dir.mkdir(parents=True, exist_ok=True)
    (month_dir / f"life-index_{month_str}-15_001.md").write_text(
        "---\ntitle: test\n---\n", encoding="utf-8"
    )
    # The month deliberately has no index_YYYY-MM.md file.

    register_all_detectors()
    events = detect_events(
        context={
            "journals_dir": isolated_data_dir / "Journals",
            "data_dir": isolated_data_dir,
        }
    )
    assert not any(event.type == "monthly_review_due" for event in events)

    # The detector function itself stays intact for direct callers.
    direct = check_monthly_review_due({"journals_dir": isolated_data_dir / "Journals"})
    assert any(e.type == "monthly_review_due" for e in direct)


def test_level1_search_does_not_resurrect_stale_frozen_by_topic_pointer(
    isolated_data_dir: Path,
):
    """Editing topic away from 'work' must not ghost back via a frozen by-topic page."""
    from tools.edit_journal import edit_journal
    from tools.search_journals.l1_index import search_l1_index
    from tools.write_journal.core import write_journal

    written = write_journal(
        {
            "date": "2026-03-14",
            "title": "Reclassified Entry",
            "content": "Originally tagged work, later moved to life.",
            "topic": ["work"],
            "location": "Chongqing",
            "weather": "Sunny",
        }
    )
    journal_path = Path(written["journal_path"])
    rel_path = journal_path.relative_to(isolated_data_dir).as_posix()

    # Simulate a legacy frozen by-topic/主题_work.md left over from an older version.
    by_topic_dir = isolated_data_dir / "by-topic"
    by_topic_dir.mkdir(parents=True, exist_ok=True)
    (by_topic_dir / "主题_work.md").write_text(
        f"# 主题: work\n\n- [2026-03-14] [Reclassified Entry]({rel_path})\n",
        encoding="utf-8",
    )

    edited = edit_journal(
        journal_path=journal_path,
        frontmatter_updates={"topic": ["life"]},
    )
    assert edited["success"] is True

    work_hits = search_l1_index("topic", "work")
    life_hits = search_l1_index("topic", "life")
    assert not any(Path(item["path"]) == journal_path for item in work_hits)
    assert any(Path(item["path"]) == journal_path for item in life_hits)
