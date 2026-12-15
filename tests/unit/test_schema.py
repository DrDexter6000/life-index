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

from tools.lib.schema import (
    DIGEST_DESCRIPTIVE_FIELDS,
    DIGEST_LIST_DESCRIPTIVE_FIELDS,
    DIGEST_REQUIRED_FIELDS,
    DIGEST_SCALAR_DESCRIPTIVE_FIELDS,
    SCHEMA_VERSION,
    digest_descriptive_fields,
    fragment_date_problem,
    get_required_fields,
    run_migration_chain,
    validate_digest_metadata,
    validate_metadata,
)

VALID_ID = "5bad8594aa11bb22cc33dd44ee55ff66"
VALID_WRITTEN_BY = {"persona": "host-agent", "model": "example-model"}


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
            issue
            for issue in issues
            if "filename date is not a real calendar date" in issue["message"]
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


class TestDigestDescriptiveFields:
    """The nine optional descriptive fields of the closed digest key set."""

    def _metadata(self, **descriptive) -> dict:
        metadata = _complete_digest_metadata("2026-03-07")
        metadata["written_by"] = dict(VALID_WRITTEN_BY)
        metadata.update(descriptive)
        return metadata

    def test_the_field_sets_partition_the_nine_fields(self):
        assert DIGEST_SCALAR_DESCRIPTIVE_FIELDS == (
            "title",
            "abstract",
            "location",
            "weather",
            "project",
        )
        assert DIGEST_LIST_DESCRIPTIVE_FIELDS == ("topic", "mood", "tags", "people")
        assert len(DIGEST_DESCRIPTIVE_FIELDS) == 9

    def test_well_formed_descriptive_fields_pass(self):
        assert (
            validate_digest_metadata(
                self._metadata(
                    title="Monday reset",
                    abstract="One meeting moved.",
                    location="home office",
                    weather="小雨",
                    project="life-index",
                    topic=["work"],
                    mood=["calm"],
                    tags=["meeting"],
                    people=["李雷"],
                )
            )
            == []
        )

    @pytest.mark.parametrize(
        "field, value",
        [
            ("title", 7),
            ("title", True),
            ("title", None),
            ("title", ["Monday"]),
            ("title", ""),
            ("title", "   "),
            ("title", "two\nlines"),
            ("title", "carriage\rreturn"),
            ("location", ["home", "office"]),
            ("location", {}),
            ("weather", "rain\n"),
            ("project", 20260307),
        ],
    )
    def test_bad_scalar_values_are_bad_field_issues(self, field, value):
        issues = validate_digest_metadata(self._metadata(**{field: value}))
        matching = [issue for issue in issues if issue["field"] == field]
        assert matching, f"expected a {field} issue"
        assert all(issue["kind"] == "bad_field" for issue in matching)

    @pytest.mark.parametrize(
        "field, value",
        [
            ("mood", "happy"),
            ("tags", "meeting"),
            ("people", "李雷"),
            ("topic", "work"),
            ("mood", []),
            ("mood", [""]),
            ("mood", ["   "]),
            ("mood", ["two\nlines"]),
            ("mood", [7]),
            ("mood", [True]),
            ("mood", [None]),
            ("mood", ["ok", 7]),
            ("tags", {"tag": 1}),
            ("people", ["李雷", ""]),
        ],
    )
    def test_bad_list_values_are_bad_field_issues(self, field, value):
        issues = validate_digest_metadata(self._metadata(**{field: value}))
        matching = [issue for issue in issues if issue["field"] == field]
        assert matching, f"expected a {field} issue"
        assert all(issue["kind"] == "bad_field" for issue in matching)

    def test_topic_items_must_belong_to_valid_topics(self):
        issues = validate_digest_metadata(self._metadata(topic=["work", "astronomy"]))
        assert any(issue["kind"] == "bad_field" and issue["field"] == "topic" for issue in issues)

    def test_descriptive_fields_without_written_by_are_missing_fields(self):
        metadata = _complete_digest_metadata("2026-03-07")
        metadata["mood"] = ["calm"]
        issues = validate_digest_metadata(metadata)
        written_by_issues = [issue for issue in issues if issue["field"] == "written_by"]
        assert written_by_issues
        assert written_by_issues[0]["kind"] == "missing_fields"
        assert "descriptive" in written_by_issues[0]["message"]

    def test_invalid_written_by_with_descriptive_fields_is_reported(self):
        metadata = self._metadata(title="x")
        metadata["written_by"] = {"persona": "two\nlines"}
        issues = validate_digest_metadata(metadata)
        assert any(
            issue["kind"] == "bad_field" and issue["field"].startswith("written_by")
            for issue in issues
        )
        assert not any(
            issue["kind"] == "missing_fields" and issue["field"] == "written_by"
            for issue in issues
        )

    def test_legacy_ten_field_digest_without_descriptive_fields_allows_omitted_written_by(self):
        issues = validate_digest_metadata(_complete_digest_metadata("2026-03-07"))
        assert issues == []

    def test_descriptive_extraction_reports_only_present_keys(self):
        metadata = self._metadata(title="t", mood=["calm"])
        assert digest_descriptive_fields(metadata) == {"title": "t", "mood": ["calm"]}
        assert digest_descriptive_fields(_complete_digest_metadata("2026-03-07")) == {}
