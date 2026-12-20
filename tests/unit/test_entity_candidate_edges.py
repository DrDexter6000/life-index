"""Unit tests for ``tools/entity/candidate_edges.py`` extractors.

The entity graph absorbs journal-to-journal references only: a
``related_entries`` item that names a day digest
(``digest_YYYY-MM-DD.md``) is a day-level reference and must never leak
into the candidate edges. Everything here runs against sandbox paths —
the extractor itself is pure over the ``journals`` list it is handed.
"""

from __future__ import annotations

from pathlib import Path

from tools.entity.candidate_edges import (
    SCHEMA_VERSION,
    extract_candidates_from_people,
    extract_candidates_from_related_entries,
    run,
)

DIGEST_TARGET = "Journals/2026/03/digest_2026-03-07.md"
JOURNAL_TARGET = "Journals/2026/03/life-index_2026-03-01_001.md"

_SOURCE_REL = "Journals/2026/03/life-index_2026-03-07_001.md"


def _entry(related: list[object], people: list[str] | None = None) -> dict:
    entry: dict = {
        "_file": "Journals/2026/03/life-index_2026-03-07_001.md",
        "title": "Source",
        "related_entries": related,
    }
    if people is not None:
        entry["people"] = people
    return entry


class TestRelatedEntriesExtractor:
    def test_digest_targets_are_skipped_journal_targets_kept(self, tmp_path: Path):
        journals = [_entry([DIGEST_TARGET, JOURNAL_TARGET])]
        candidates = extract_candidates_from_related_entries(journals, tmp_path)
        assert [candidate["target"] for candidate in candidates] == [JOURNAL_TARGET]
        assert candidates[0]["type"] == "related_entry"
        assert candidates[0]["source"] == "Source"

    def test_only_digest_targets_produce_no_candidates(self, tmp_path: Path):
        journals = [_entry([DIGEST_TARGET])]
        assert extract_candidates_from_related_entries(journals, tmp_path) == []

    def test_any_month_day_digest_shape_is_skipped(self, tmp_path: Path):
        journals = [
            _entry(
                [
                    "Journals/2026/12/digest_2026-12-31.md",
                    "Journals/2026/02/digest_2026-02-28.md",
                    JOURNAL_TARGET,
                ]
            )
        ]
        candidates = extract_candidates_from_related_entries(journals, tmp_path)
        assert [candidate["target"] for candidate in candidates] == [JOURNAL_TARGET]

    def test_non_string_and_empty_targets_are_skipped(self, tmp_path: Path):
        journals = [_entry([DIGEST_TARGET, "", 3, JOURNAL_TARGET])]
        candidates = extract_candidates_from_related_entries(journals, tmp_path)
        assert [candidate["target"] for candidate in candidates] == [JOURNAL_TARGET]

    def test_evidence_paths_point_at_the_source(self, tmp_path: Path):
        journals = [_entry([JOURNAL_TARGET])]
        candidates = extract_candidates_from_related_entries(journals, tmp_path)
        assert candidates[0]["evidence_paths"] == [_SOURCE_REL]


class TestPeopleExtractorUnaffected:
    def test_people_pairs_still_extracted(self, tmp_path: Path):
        journals = [_entry([], people=["Alice", "Bob"])]
        candidates = extract_candidates_from_people(journals, tmp_path)
        assert candidates == [
            {
                "type": "people_cooccurrence",
                "source": "Alice",
                "target": "Bob",
                "evidence_paths": [_SOURCE_REL],
            }
        ]


class TestRunShape:
    def test_run_reports_success_without_digest_leakage(self, tmp_path: Path):
        source = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(
            "---\n"
            'title: "Source"\n'
            "date: 2026-03-07\n"
            f'related_entries: ["{DIGEST_TARGET}", "{JOURNAL_TARGET}"]\n'
            "---\n\n"
            "Body\n",
            encoding="utf-8",
        )
        payload = run(tmp_path / "Journals")
        assert payload["success"] is True
        assert payload["schema_version"] == SCHEMA_VERSION
        targets = [
            candidate["target"]
            for candidate in payload["candidates"]
            if candidate["type"] == "related_entry"
        ]
        assert targets == [JOURNAL_TARGET]
