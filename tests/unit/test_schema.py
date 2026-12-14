"""Unit tests for ``tools.lib.schema`` — the shared validation boundary.

Two M1-fix2 rules live here as the single implementations the tools share:

- ``validate_digest_metadata`` calendar-checks both the stored ``date`` and
  the filename date, so a digest named for a day that does not exist is a
  reported problem file, never a digest the tools match on;
- ``fragment_date_problem`` is the one value rule for a fragment's only
  required ``date`` field (``edit`` refuses deletions and non-calendar
  values with it, inside the file lock).
"""

from __future__ import annotations

import pytest

from tools.lib.entry_id import new_entry_id
from tools.lib.schema import (
    DIGEST_REQUIRED_FIELDS,
    SCHEMA_VERSION,
    fragment_date_problem,
    get_required_fields,
    run_migration_chain,
    validate_digest_metadata,
    validate_metadata,
)

VALID_ID = "5bad8594aa11bb22cc33dd44ee55ff66"


def _complete_digest_metadata(stored_date: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "digest",
        "level": "day",
        "id": VALID_ID,
        "revision": 1,
        "date": stored_date,
        "day_boundary": "00:00",
        "inputs": [
            {
                "id": VALID_ID,
                "path": "Journals/2026/03/life-index_2026-03-07_001.md",
                "sha256": "0" * 64,
            }
        ],
        "written_at": "2026-03-08T10:00:00+08:00",
    }


class TestDigestDateCalendarValidation:
    def test_real_calendar_date_and_matching_filename_pass(self):
        issues = validate_digest_metadata(
            _complete_digest_metadata("2026-03-07"), filename_date="2026-03-07"
        )
        assert issues == []

    def test_impossible_stored_date_is_a_date_mismatch(self):
        issues = validate_digest_metadata(_complete_digest_metadata("2026-02-30"))
        date_issues = [issue for issue in issues if issue["kind"] == "date_mismatch"]
        assert len(date_issues) == 1
        assert date_issues[0]["level"] == "error"
        assert date_issues[0]["field"] == "date"
        assert "not a real calendar date" in date_issues[0]["message"]
        assert "2026-02-30" in date_issues[0]["message"]

    def test_stored_date_equal_to_impossible_filename_date_reports_once(self):
        issues = validate_digest_metadata(
            _complete_digest_metadata("2026-02-30"), filename_date="2026-02-30"
        )
        date_issues = [issue for issue in issues if issue["kind"] == "date_mismatch"]
        assert len(date_issues) == 1
        assert "not a real calendar date" in date_issues[0]["message"]

    def test_impossible_filename_date_is_reported_when_it_differs(self):
        issues = validate_digest_metadata(
            _complete_digest_metadata("2026-03-01"), filename_date="2026-02-30"
        )
        date_issues = [issue for issue in issues if issue["kind"] == "date_mismatch"]
        assert len(date_issues) == 2
        messages = " | ".join(issue["message"] for issue in date_issues)
        assert "does not match the filename date" in messages
        assert "filename date is not a real calendar date" in messages

    def test_impossible_filename_date_is_reported_without_a_stored_date(self):
        issues = validate_digest_metadata({}, filename_date="2026-02-30")
        filename_issues = [
            issue for issue in issues if "filename date is not a real calendar date" in issue["message"]
        ]
        assert len(filename_issues) == 1
        assert filename_issues[0]["kind"] == "date_mismatch"

    def test_valid_filename_date_with_missing_stored_date_still_missing_field(self):
        issues = validate_digest_metadata({}, filename_date="2026-03-07")
        assert [issue for issue in issues if issue["kind"] == "date_mismatch"] == []
        assert any(issue["kind"] == "missing_fields" for issue in issues)


class TestFragmentDateProblem:
    """The one value rule ``edit`` applies to a fragment's ``date`` field."""

    @pytest.mark.parametrize(
        "value", ["", "   ", None, 20260401, True, ["2026-01-05"], {"day": "2026-01-05"}]
    )
    def test_deletion_and_non_string_values_have_a_problem(self, value):
        assert fragment_date_problem(value) is not None

    @pytest.mark.parametrize(
        "value", ["not-a-date", "2026-02-30", "2026-13-01", "2026-1-5", "2026/01/05"]
    )
    def test_non_calendar_or_malformed_values_have_a_problem(self, value):
        assert fragment_date_problem(value) is not None

    def test_bad_time_portion_has_a_problem(self):
        assert fragment_date_problem("2026-01-05T25:99") is not None
        assert fragment_date_problem("2026-01-05T10:61") is not None

    @pytest.mark.parametrize(
        "value",
        [
            "2026-01-05",
            "  2026-01-05  ",
            "2026-01-05T10:30",
            "2026-01-05T10:30:00",
            "2026-01-05T10:30:00.5",
            "2026-01-05 10:30:00",
            "2026-01-05T10:30:00+08:00",
            "2026-01-05T10:30:00Z",
            "2024-02-29",
        ],
    )
    def test_valid_date_and_datetime_values_pass(self, value):
        assert fragment_date_problem(value) is None


class TestRequiredFields:
    def test_fragment_requires_only_date(self):
        assert get_required_fields() == ["date"]
        assert get_required_fields(None) == ["date"]

    def test_digest_requires_the_closed_field_set(self):
        assert get_required_fields("digest") == DIGEST_REQUIRED_FIELDS

    def test_unknown_kind_raises(self):
        with pytest.raises(ValueError):
            get_required_fields("derived_index")


class TestValidateMetadata:
    def test_missing_required_date_is_an_error(self):
        issues = validate_metadata({}, kind=None)
        assert any(issue["level"] == "error" and issue["field"] == "date" for issue in issues)

    def test_bad_date_shape_is_a_warning_not_an_error(self):
        issues = validate_metadata({"date": "20260105"}, kind=None)
        date_issues = [issue for issue in issues if issue["field"] == "date"]
        assert date_issues and all(issue["level"] == "warning" for issue in date_issues)

    def test_entities_must_be_strings(self):
        issues = validate_metadata({"date": "2026-01-05", "entities": [1]}, kind=None)
        assert any(issue["level"] == "error" and issue["field"] == "entities" for issue in issues)


class TestMigrationChain:
    def test_current_version_is_a_no_op(self):
        result = run_migration_chain({"schema_version": SCHEMA_VERSION})
        assert result.metadata == {"schema_version": SCHEMA_VERSION}
        assert result.deterministic_changes == []

    def test_v1_migrates_to_current(self):
        result = run_migration_chain({"date": "2026-01-05"})
        assert result.metadata["schema_version"] == SCHEMA_VERSION
        assert result.metadata["entities"] == []


class TestDigestIssueShape:
    def test_every_issue_carries_level_field_message_kind(self):
        issues = validate_digest_metadata({"id": "nope", "extra": 1})
        assert issues, "expected at least one issue"
        for issue in issues:
            assert set(issue) == {"level", "field", "message", "kind"}
            assert issue["level"] == "error"

    def test_bad_id_is_reported(self):
        issues = validate_digest_metadata({"id": "nope"})
        assert any(issue["kind"] == "bad_id" for issue in issues)
