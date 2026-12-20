#!/usr/bin/env python3
"""
Contract tests: write_journal response shape

Verifies that write_journal() output conforms to the contract
documented in docs/API.md and SKILL.md:
1. Success response contains all documented fields
2. Field types match documentation
3. Status field values are from documented enum sets
4. needs_confirmation follows the Save-First rule (only auto-filled or
   missing location/weather and candidate links ask the user)
5. Error cases return structured error responses
6. Missing date defaults to local today
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.write_journal.confirmation import _build_save_first_confirmation_message
from tools.write_journal.core import apply_confirmation_updates, write_journal

# ── Documented field contracts ──

REQUIRED_SUCCESS_FIELDS = {
    "success",
    "write_outcome",
    "journal_path",
    "updated_indices",
    "index_status",
    "side_effects_status",
    "side_effects",
    "attachments_processed",
    "location_used",
    "location_auto_filled",
    "weather_used",
    "weather_auto_filled",
    "needs_confirmation",
    "confirmation_message",
    "confirmation",
    "related_candidates",
    "new_entities_detected",
    "metrics",
}

VALID_INDEX_STATUS = {"complete", "degraded", "not_started"}
VALID_SIDE_EFFECTS_STATUS = {"complete", "degraded", "not_started"}
VALID_WRITE_OUTCOME = {
    "success",
    "success_pending_confirmation",
    "success_degraded",
    "failed",
}
VALID_SIDE_EFFECT_STATUS = {"complete", "queued", "skipped", "failed", "compensated"}


@pytest.fixture(autouse=True)
def mock_vector_update():
    """Isolate from vector index/model loading."""
    with patch("tools.write_journal.core.mark_pending"):
        yield


@pytest.fixture
def writable_env(tmp_path):
    """Set up a writable environment with all required directories."""
    journals_dir = tmp_path / "Journals"
    journals_dir.mkdir(parents=True)

    by_topic_dir = tmp_path / "by-topic"
    by_topic_dir.mkdir(parents=True)

    attachments_dir = tmp_path / "attachments"
    attachments_dir.mkdir(parents=True)

    cache_dir = tmp_path / ".cache"
    cache_dir.mkdir(parents=True)

    lock_path = cache_dir / "journals.lock"
    lock_path.touch()

    return {
        "journals_dir": journals_dir,
        "by_topic_dir": by_topic_dir,
        "attachments_dir": attachments_dir,
        "cache_dir": cache_dir,
        "lock_path": lock_path,
        "user_data_dir": tmp_path,
    }


def _run_write(
    data: dict,
    writable_env: dict,
    dry_run: bool = False,
    weather_return: str = "Sunny 25°C",
) -> dict:
    """Helper: run write_journal with all necessary mocks."""
    with patch(
        "tools.write_journal.core.get_journals_dir", return_value=writable_env["journals_dir"]
    ):
        with patch(
            "tools.write_journal.core.get_journals_lock_path",
            return_value=writable_env["lock_path"],
        ):
            with patch("tools.write_journal.core.get_year_month", return_value=(2026, 3)):
                with patch("tools.write_journal.core.get_next_sequence", return_value=1):
                    with patch(
                        "tools.write_journal.core.query_weather_for_location",
                        return_value=weather_return,
                    ):
                        with patch(
                            "tools.write_journal.core.update_topic_index",
                            return_value=[],
                        ):
                            with patch(
                                "tools.write_journal.core.update_project_index",
                                return_value=None,
                            ):
                                with patch(
                                    "tools.write_journal.core.update_tag_indices",
                                    return_value=[],
                                ):
                                    with patch(
                                        "tools.write_journal.core.update_monthly_abstract",
                                        return_value="abstract.md",
                                    ):
                                        return write_journal(data, dry_run=dry_run)


def _load_golden(name: str) -> dict:
    return json.loads((Path(__file__).parent / "goldens" / name).read_text(encoding="utf-8"))


def _normalize_write_snapshot(result: dict) -> dict:
    normalized = json.loads(json.dumps(result))
    allowed_fields = {
        "success",
        "write_outcome",
        "journal_path",
        "updated_indices",
        "index_status",
        "side_effects_status",
        "side_effects",
        "attachments_processed",
        "attachments_detected_count",
        "attachments_processed_count",
        "attachments_failed_count",
        "location_used",
        "location_auto_filled",
        "weather_used",
        "weather_auto_filled",
        "needs_confirmation",
        "confirmation_message",
        "confirmation",
        "related_candidates",
        "new_entities_detected",
        "error",
        "metrics",
    }
    normalized = {key: value for key, value in normalized.items() if key in allowed_fields}
    normalized["journal_path"] = "JOURNAL_PATH"
    auto_fields = []
    if normalized["location_auto_filled"]:
        auto_fields.append("location")
    if normalized["weather_auto_filled"]:
        auto_fields.append("weather")
    normalized["confirmation_message"] = _build_save_first_confirmation_message(
        journal_path="JOURNAL_PATH",
        location=normalized["location_used"],
        weather=normalized["weather_used"],
        auto_filled_fields=auto_fields,
        has_related_candidates=False,
        related_candidates=[],
    )
    confirmation = normalized.get("confirmation")
    if isinstance(confirmation, dict):
        confirmation["journal_path"] = "JOURNAL_PATH"
    normalized["related_candidates"] = []
    normalized["side_effects"] = [
        {
            key: record[key]
            for key in ("name", "phase", "status", "blocking", "reason")
            if key in record
        }
        for record in normalized["side_effects"]
    ]
    if isinstance(confirmation, dict):
        confirmation["related_candidates"] = []
    normalized["metrics"] = {}
    return normalized


def _normalize_confirm_snapshot(result: dict) -> dict:
    normalized = json.loads(json.dumps(result))
    normalized["journal_path"] = "JOURNAL_PATH"
    return normalized


class TestWriteJournalResponseShape:
    """write_journal() response contains all documented fields with correct types."""

    def test_success_response_has_all_required_fields(self, writable_env):
        """Successful write returns all fields documented in API.md."""
        data = {
            "date": "2026-03-14",
            "title": "Test Journal",
            "content": "Test content.",
            "topic": ["work"],
            "abstract": "Test abstract.",
            "mood": ["专注"],
            "tags": ["test"],
        }
        result = _run_write(data, writable_env)

        assert result["success"] is True
        for field in REQUIRED_SUCCESS_FIELDS:
            assert field in result, f"Missing required field: {field}"

    def test_success_field_types(self, writable_env):
        """Field types match API.md documentation."""
        data = {
            "date": "2026-03-14",
            "title": "Type Check",
            "content": "Content for type checking.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)

        assert isinstance(result["success"], bool)
        assert isinstance(result["journal_path"], str)
        assert isinstance(result["updated_indices"], list)
        assert isinstance(result["index_status"], str)
        assert isinstance(result["side_effects_status"], str)
        assert isinstance(result["side_effects"], list)
        assert isinstance(result["attachments_processed"], list)
        assert isinstance(result["location_used"], str)
        assert isinstance(result["location_auto_filled"], bool)
        assert isinstance(result["weather_used"], str)
        assert isinstance(result["weather_auto_filled"], bool)
        assert isinstance(result["needs_confirmation"], bool)
        assert isinstance(result["confirmation_message"], str)
        assert isinstance(result["confirmation"], dict)
        assert isinstance(result["related_candidates"], list)
        assert isinstance(result["new_entities_detected"], list)
        assert isinstance(result["metrics"], dict)

        for record in result["side_effects"]:
            assert {"name", "phase", "status", "blocking"} <= record.keys()
            assert record["status"] in VALID_SIDE_EFFECT_STATUS
            assert isinstance(record["blocking"], bool)

    def test_schema_exposes_side_effect_record_contract(self):
        """Tool discovery publishes the additive execution record shape."""
        schema = json.loads(
            (Path(__file__).parents[2] / "tools" / "write_journal" / "schema.json").read_text(
                encoding="utf-8"
            )
        )
        record_schema = schema["returns"]["properties"]["side_effects"]["items"]

        assert record_schema["required"] == ["name", "phase", "status", "blocking"]
        assert set(record_schema["properties"]["status"]["enum"]) == (VALID_SIDE_EFFECT_STATUS)

    def test_success_record_sequence_covers_transaction_pipeline(self, writable_env):
        """A normal write exposes every durable boundary in execution order."""
        result = _run_write(
            {
                "date": "2026-03-14",
                "title": "Execution Record",
                "content": "Synthetic contract content.",
                "topic": ["work"],
            },
            writable_env,
        )

        assert [item["name"] for item in result["side_effects"]] == [
            "attachments",
            "journal_stage",
            "journal_commit",
            "monthly_abstract",
            "legacy_indices",
            "metadata_relations",
            "metadata_cache_row",
            "fts_row",
            "mark_pending",
            "index_b",
            "entity_candidates",
            "confirmation_snapshot",
        ]


class TestWriteJournalStatusEnums:
    """Status fields use only documented enum values."""

    def test_index_status_is_valid_enum(self, writable_env):
        """index_status is one of: complete, degraded, not_started."""
        data = {
            "date": "2026-03-14",
            "title": "Enum Test",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)
        assert result["index_status"] in VALID_INDEX_STATUS

    def test_side_effects_status_is_valid_enum(self, writable_env):
        """side_effects_status is one of: complete, degraded, not_started."""
        data = {
            "date": "2026-03-14",
            "title": "Enum Test",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)
        assert result["side_effects_status"] in VALID_SIDE_EFFECTS_STATUS

    def test_failure_sets_not_started_statuses(self, writable_env):
        """On failure, index_status and side_effects_status are 'not_started'."""
        with patch(
            "tools.write_journal.core.current_local_date_iso",
            side_effect=RuntimeError("test date failure"),
        ):
            result = _run_write({}, writable_env)

        assert result["success"] is False
        assert result["index_status"] == "not_started"
        assert result["side_effects_status"] == "not_started"

    def test_write_outcome_is_valid_enum(self, writable_env):
        """write_outcome is one of the documented values."""
        data = {
            "date": "2026-03-14",
            "title": "Outcome Test",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)
        assert result["write_outcome"] in VALID_WRITE_OUTCOME

    def test_fts_write_through_keeps_normal_write_undegraded(self, writable_env):
        """A completed FTS write-through leaves nothing pending, so no degradation.

        The pending queue is now the failure-repair path only: mark_pending is
        recorded as skipped when the journal's FTS row was written through.
        """
        data = {
            "date": "2026-03-14",
            "title": "Pending Test",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)
        if result["success"]:
            assert result["needs_confirmation"] is True
            fts_records = [r for r in result["side_effects"] if r["name"] == "fts_row"]
            assert [r["status"] for r in fts_records] == ["complete"]
            pending_records = [r for r in result["side_effects"] if r["name"] == "mark_pending"]
            assert [r["status"] for r in pending_records] == ["skipped"]
            assert result["write_outcome"] == "success_pending_confirmation"
            assert result["index_status"] == "complete"
            assert result["side_effects_status"] == "complete"

    def test_failed_write_outcome_is_failed(self, writable_env):
        """Failed write → write_outcome is 'failed'."""
        with patch(
            "tools.write_journal.core.current_local_date_iso",
            side_effect=RuntimeError("test date failure"),
        ):
            result = _run_write({}, writable_env)
        assert result["success"] is False
        assert result["write_outcome"] == "failed"


class TestWriteJournalConfirmationContract:
    """needs_confirmation follows the Save-First rule from SKILL.md/API.md.

    The save itself is always durable first (`confirmation.persisted`); the
    confirmation ask is decoupled and only applies when something still needs
    the user's input: auto-filled defaults, a missing location/weather, or
    candidate links that require explicit opt-in.
    """

    def test_explicit_location_and_weather_skip_confirmation(self, writable_env):
        """Explicit location + explicit weather + no candidates: nothing to ask."""
        data = {
            "date": "2026-03-14",
            "title": "Fully Explicit",
            "content": "Content with explicit location and weather.",
            "location": "Beijing, China",
            "weather": "Sunny 25°C",
            "topic": ["work"],
            "abstract": "Fully explicit.",
            "mood": [],
            "tags": [],
        }
        with patch(
            "tools.write_journal.core.suggest_related_entries",
            return_value=[],
        ):
            result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["needs_confirmation"] is False
        assert result["write_outcome"] == "success"
        confirmation = result["confirmation"]
        assert confirmation["persisted"] is True
        assert confirmation["auto_filled_fields"] == []
        assert confirmation["pending_approval_candidates"] is False
        assert result["confirmation_message"].startswith("日志已正式落盘保存至：")
        assert "无需回复确认" in result["confirmation_message"]

    def test_auto_filled_location_and_weather_need_confirmation(self, writable_env):
        """Auto-filled location/weather keep the follow-up ask and name themselves."""
        data = {
            "date": "2026-03-14",
            "title": "Auto Location",
            "content": "No location mentioned.",
            "topic": ["life"],
            "abstract": "No location.",
            "mood": [],
            "tags": [],
            # Note: no 'location'/'weather' field → the configured default and
            # the weather lookup fill both.
        }
        with (
            patch(
                "tools.write_journal.core.get_default_location",
                return_value="Chongqing, China",
            ),
            patch(
                "tools.write_journal.core.suggest_related_entries",
                return_value=[],
            ),
        ):
            result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["location_auto_filled"] is True
        assert result["weather_auto_filled"] is True
        assert result["needs_confirmation"] is True
        assert result["write_outcome"] == "success_pending_confirmation"
        confirmation = result["confirmation"]
        assert confirmation["persisted"] is True
        assert confirmation["auto_filled_fields"] == ["location", "weather"]
        assert confirmation["pending_approval_candidates"] is False
        assert result["confirmation_message"].startswith("日志已正式落盘保存至：")
        assert "无需专门回复确认" in result["confirmation_message"]

    def test_related_candidates_need_explicit_opt_in(self, writable_env):
        """Candidate links apply only after explicit approval, never by default."""
        candidates = [
            {
                "rel_path": "Journals/2026/03/old.md",
                "title": "Old Entry",
                "date": "2026-03-13",
            }
        ]
        data = {
            "date": "2026-03-14",
            "title": "Candidate Opt-In",
            "content": "Content.",
            "location": "Beijing, China",
            "weather": "Sunny 25°C",
            "topic": ["work"],
            "abstract": "Candidates.",
            "mood": [],
            "tags": [],
        }
        with patch(
            "tools.write_journal.core.suggest_related_entries",
            return_value=candidates,
        ):
            result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["needs_confirmation"] is True
        assert result["write_outcome"] == "success_pending_confirmation"
        confirmation = result["confirmation"]
        assert confirmation["persisted"] is True
        assert confirmation["auto_filled_fields"] == []
        assert confirmation["pending_approval_candidates"] is True
        assert "不回复则默认不关联" in result["confirmation_message"]
        assert "Journals/2026/03/old.md" in result["confirmation_message"]

    def test_missing_weather_keeps_confirmation(self, writable_env):
        """Explicit location but no weather at all: the follow-up ask remains."""
        data = {
            "date": "2026-03-14",
            "title": "No Weather",
            "content": "Content.",
            "location": "Beijing, China",
            "weather": "",
            "topic": ["work"],
            "abstract": "No weather.",
            "mood": [],
            "tags": [],
        }
        with patch(
            "tools.write_journal.core.suggest_related_entries",
            return_value=[],
        ):
            result = _run_write(data, writable_env, weather_return="")

        assert result["success"] is True
        assert result["needs_confirmation"] is True
        assert result["confirmation"]["persisted"] is True
        assert result["confirmation"]["auto_filled_fields"] == []

    def test_auto_filled_location_triggers_confirmation(self, writable_env):
        """When location is auto-filled, needs_confirmation must be True."""
        data = {
            "date": "2026-03-14",
            "title": "Auto Location",
            "content": "No location mentioned.",
            "topic": ["life"],
            "abstract": "No location.",
            "mood": [],
            "tags": [],
            # Note: no 'location' field → the configured default auto-fills
        }
        with patch(
            "tools.write_journal.core.get_default_location",
            return_value="Default City, Country",
        ):
            result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["location_auto_filled"] is True
        assert result["needs_confirmation"] is True
        assert len(result["confirmation_message"]) > 0

    def test_explicit_location_with_queried_weather_requires_confirmation(self, writable_env):
        """Explicit location but auto-queried weather still asks the user."""
        data = {
            "date": "2026-03-14",
            "title": "Explicit Location",
            "content": "Content with explicit location.",
            "location": "Beijing, China",
            "topic": ["work"],
            "abstract": "Has location.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["location_auto_filled"] is False
        assert result["weather_auto_filled"] is True
        assert result["needs_confirmation"] is True
        assert "Beijing, China" in result["confirmation_message"]

    def test_auto_filled_or_missing_inputs_require_confirmation(self, writable_env):
        """Auto-filled or missing location keeps the follow-up ask."""
        for loc_value in [None, ""]:
            data = {
                "date": "2026-03-14",
                "title": "Confirmation Tracking",
                "content": "Content.",
                "topic": ["work"],
                "abstract": "Abstract.",
                "mood": [],
                "tags": [],
            }
            if loc_value:
                data["location"] = loc_value

            with patch(
                "tools.write_journal.core.suggest_related_entries",
                return_value=[],
            ):
                result = _run_write(data, writable_env)
            if result["success"]:
                assert result["needs_confirmation"] is True
                assert len(result["confirmation_message"]) > 0

    def test_confirmation_payload_is_structured(self, writable_env):
        data = {
            "date": "2026-03-14",
            "title": "Structured Confirmation",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["confirmation"]["location"] == result["location_used"]
        assert result["confirmation"]["weather"] == result["weather_used"]
        assert "related_candidates" in result["confirmation"]

    def test_confirmation_payload_supports_related_entry_approval(self, writable_env):
        data = {
            "date": "2026-03-14",
            "title": "Structured Confirmation",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["confirmation"]["supports_related_entry_approval"] is True

    def test_related_candidates_have_structured_fields(self, writable_env):
        data = {
            "date": "2026-03-14",
            "title": "Candidate Contract",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)

        assert result["success"] is True
        for candidate in result["related_candidates"]:
            assert "rel_path" in candidate
            assert "score" in candidate
            assert "match_reason" in candidate
            assert "reasons" in candidate
            assert "score_breakdown" in candidate


class TestConfirmWorkflowContract:
    def test_apply_confirmation_updates_returns_feedback_summary(self, tmp_path):
        from tools.write_journal.core import apply_confirmation_updates

        journal_path = tmp_path / "Journals" / "2026" / "03" / "source.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text(
            '---\ntitle: "Source"\ndate: 2026-03-14\nlocation: "Old City"\nweather: "Old Weather"\nrelated_entries: []\n---\n\n\nBody\n',  # noqa: E501
            encoding="utf-8",
        )

        with (
            patch("tools.edit_journal.edit_journal") as mock_edit,
            patch("tools.write_journal.core.init_metadata_cache") as mock_cache,
            patch(
                "tools.write_journal.core.build_journal_path_fields",
                return_value={
                    "path": "Journals/2026/03/source.md",
                    "rel_path": "Journals/2026/03/source.md",
                    "journal_route_path": "2026/03/source.md",
                },
            ),
            patch(
                "tools.write_journal.core.get_backlinked_by",
                side_effect=[[], []],
            ),
        ):
            mock_cache.return_value.close = lambda: None
            mock_edit.return_value = {
                "success": True,
                "changes": {
                    "location": {"old": "Old City", "new": "New City"},
                    "related_entries": {
                        "old": [],
                        "new": ["Journals/2026/03/target.md"],
                    },
                },
                "journal_path": str(journal_path),
            }
            result = apply_confirmation_updates(
                journal_path=journal_path,
                location="New City",
                approved_related_entries=["Journals/2026/03/target.md"],
            )

        assert result["success"] is True
        assert result["confirm_status"] == "complete"
        assert "applied_fields" in result
        assert "ignored_fields" in result
        assert "approved_related_entries" in result
        assert result["requested_related_entries"] == ["Journals/2026/03/target.md"]
        assert result["relation_summary"] == {
            "source_entry": {
                "rel_path": "Journals/2026/03/source.md",
                "related_entries": ["Journals/2026/03/target.md"],
                "backlinked_by": [],
            },
            "approved_related_context": [
                {
                    "rel_path": "Journals/2026/03/target.md",
                    "backlinked_by": [],
                }
            ],
        }

    def test_apply_confirmation_updates_returns_candidate_approval_summary(self, tmp_path):
        from tools.write_journal.core import apply_confirmation_updates

        journal_path = tmp_path / "Journals" / "2026" / "03" / "source.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text(
            '---\ntitle: "Source"\ndate: 2026-03-14\nlocation: "Old City"\nweather: "Old Weather"\nrelated_entries: []\n---\n\n\nBody\n',  # noqa: E501
            encoding="utf-8",
        )

        candidate_context = [
            {
                "candidate_id": 1,
                "rel_path": "Journals/2026/03/first.md",
                "title": "First",
            },
            {
                "candidate_id": 2,
                "rel_path": "Journals/2026/03/second.md",
                "title": "Second",
            },
        ]

        with patch("tools.edit_journal.edit_journal") as mock_edit:
            mock_edit.return_value = {
                "success": True,
                "changes": {
                    "related_entries": {
                        "old": [],
                        "new": ["Journals/2026/03/first.md"],
                    }
                },
                "journal_path": str(journal_path),
            }
            result = apply_confirmation_updates(
                journal_path=journal_path,
                approved_related_candidate_ids=[1],
                rejected_related_candidate_ids=[2],
                candidate_context=candidate_context,
            )

        assert result["success"] is True
        assert result["approved_candidate_ids"] == [1]
        assert result["rejected_candidate_ids"] == [2]
        assert result["approval_summary"] == {
            "approved": [
                {
                    "candidate_id": 1,
                    "rel_path": "Journals/2026/03/first.md",
                    "title": "First",
                }
            ],
            "rejected": [
                {
                    "candidate_id": 2,
                    "rel_path": "Journals/2026/03/second.md",
                    "title": "Second",
                }
            ],
        }


class TestWriteJournalGoldenSnapshots:
    def test_write_with_unconfigured_default_location_skips_weather_and_auto_fill(
        self, writable_env
    ):
        """No configured default location: empty location, no weather, no auto claim.

        With neither `LIFE_INDEX_DEFAULT_LOCATION` nor `config.yaml`
        `defaults.location`, there is no built-in city fallback: the journal
        saves cleanly with an empty location, the weather lookup is skipped,
        and `location_auto_filled` stays False (nothing was auto-filled).
        """
        data = {
            "date": "2026-03-14",
            "title": "No Default City",
            "content": "Body without a location.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }

        with (
            patch("tools.write_journal.core.get_default_location", return_value=""),
            patch("tools.write_journal.core.suggest_related_entries", return_value=[]),
            patch("tools.write_journal.core.load_entity_graph", return_value=[]),
        ):
            # `_run_write` stubs query_weather_for_location to "Sunny 25°C";
            # `weather_used == ""` below proves the lookup was skipped entirely
            # (a lookup would have recorded the stub's non-empty weather).
            result = _run_write(data, writable_env, dry_run=False)

        assert result["success"] is True
        assert result["write_outcome"] == "success_pending_confirmation"
        assert result["location_used"] == ""
        assert result["location_auto_filled"] is False
        assert result["weather_used"] == ""
        assert result["weather_auto_filled"] is False
        committed = Path(result["journal_path"])
        assert committed.is_file()
        # The location is stored empty, not substituted with any city.
        assert 'location: ""' in committed.read_text(encoding="utf-8")

    def test_write_result_matches_golden_snapshot(self, writable_env):
        data = {
            "date": "2026-03-14",
            "title": "Golden Write",
            "content": "Golden body.",
            "topic": ["work"],
            "abstract": "Golden abstract.",
            "mood": [],
            "tags": [],
        }

        with (
            patch(
                "tools.write_journal.core.get_default_location",
                return_value="Chongqing, China",
            ),
            patch(
                "tools.write_journal.core.normalize_location",
                return_value="Chongqing, China",
            ),
            patch(
                "tools.write_journal.core.suggest_related_entries",
                return_value=[],
            ),
            patch(
                "tools.write_journal.core.load_entity_graph",
                return_value=[],
            ),
        ):
            result = _run_write(data, writable_env, dry_run=False)

        assert _normalize_write_snapshot(result) == _load_golden("write_result.json")

        golden_records = _load_golden("write_result.json")["side_effects"]
        assert golden_records == [
            {
                key: record[key]
                for key in ("name", "phase", "status", "blocking", "reason")
                if key in record
            }
            for record in result["side_effects"]
        ]

    def test_confirm_result_matches_golden_snapshot(self, tmp_path):
        journal_path = tmp_path / "Journals" / "2026" / "03" / "source.md"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text(
            '---\ntitle: "Source"\ndate: 2026-03-14\nlocation: "Old City"\nweather: "Old Weather"\nrelated_entries: []\n---\n\n\nBody\n',  # noqa: E501
            encoding="utf-8",
        )

        candidate_context = [
            {
                "candidate_id": 1,
                "rel_path": "Journals/2026/03/approved.md",
                "title": "Approved",
            },
            {
                "candidate_id": 2,
                "rel_path": "Journals/2026/03/rejected.md",
                "title": "Rejected",
            },
        ]

        with (
            patch("tools.edit_journal.edit_journal") as mock_edit,
            patch("tools.write_journal.core.init_metadata_cache") as mock_cache,
            patch(
                "tools.write_journal.core.build_journal_path_fields",
                return_value={
                    "path": str(journal_path),
                    "rel_path": "Journals/2026/03/source.md",
                    "journal_route_path": "2026/03/source.md",
                },
            ),
            patch(
                "tools.write_journal.core.get_backlinked_by",
                side_effect=[[], ["Journals/2026/03/source.md"]],
            ),
        ):
            mock_cache.return_value.close = lambda: None
            mock_edit.return_value = {
                "success": True,
                "changes": {
                    "location": {"old": "Old City", "new": "New City"},
                    "related_entries": {
                        "old": [],
                        "new": ["Journals/2026/03/approved.md"],
                    },
                },
                "journal_path": str(journal_path),
                "error": None,
            }
            result = apply_confirmation_updates(
                journal_path=journal_path,
                location="New City",
                approved_related_candidate_ids=[1],
                rejected_related_candidate_ids=[2],
                candidate_context=candidate_context,
            )

        assert _normalize_confirm_snapshot(result) == _load_golden("confirm_result.json")


class TestWriteJournalAttachmentResultContract:
    def test_auto_detected_attachment_summary_exposed(self, writable_env, tmp_path):
        source_file = tmp_path / "design.png"
        source_file.write_text("image", encoding="utf-8")

        data = {
            "date": "2026-03-14",
            "title": "Attachment Summary",
            "content": f"日志附件：{source_file}",
            "topic": ["create"],
            "abstract": "Attachment contract.",
            "mood": [],
            "tags": [],
        }

        result = _run_write(data, writable_env)

        assert result["success"] is True
        assert result["attachments_detected_count"] == 1
        assert result["attachments_processed_count"] == 1
        assert result["attachments_failed_count"] == 0
        assert len(result["attachments_processed"]) == 1


class TestWriteJournalValidation:
    """Input validation matches API.md error codes."""

    def test_missing_date_defaults_to_today(self, writable_env, monkeypatch):
        """Missing 'date' field defaults to local today."""
        data = {
            "title": "No Date",
            "content": "Missing date field.",
        }
        monkeypatch.setattr("tools.write_journal.core.current_local_date_iso", lambda: "2026-06-29")
        result = _run_write(data, writable_env)
        assert result["success"] is True
        assert data["date"] == "2026-06-29"
        assert data["field_sources"]["date"] == "auto"

    def test_journal_path_is_string_on_success(self, writable_env):
        """On success, journal_path is a non-empty string."""
        data = {
            "date": "2026-03-14",
            "title": "Path Test",
            "content": "Content.",
            "topic": ["work"],
            "abstract": "Abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env)

        assert result["success"] is True
        assert isinstance(result["journal_path"], str)
        assert len(result["journal_path"]) > 0

    def test_journal_path_is_none_on_failure(self, writable_env):
        """On failure, journal_path remains None."""
        with patch(
            "tools.write_journal.core.current_local_date_iso",
            side_effect=RuntimeError("test date failure"),
        ):
            result = _run_write({}, writable_env)

        assert result["success"] is False
        assert result["journal_path"] is None


class TestWriteJournalDryRun:
    """Dry-run mode returns success without writing files."""

    def test_dry_run_returns_success_with_preview(self, writable_env):
        """Dry-run returns success=True and content_preview."""
        data = {
            "date": "2026-03-14",
            "title": "Dry Run Test",
            "content": "Dry run content.",
            "topic": ["work"],
            "abstract": "Dry run abstract.",
            "mood": [],
            "tags": [],
        }
        result = _run_write(data, writable_env, dry_run=True)

        assert result["success"] is True
        assert "content_preview" in result
        assert isinstance(result["content_preview"], str)
        assert result["write_outcome"] == "success"
        assert result["index_status"] == "not_started"
        assert [item["name"] for item in result["side_effects"]] == [
            "attachments",
            "write_preview",
        ]
