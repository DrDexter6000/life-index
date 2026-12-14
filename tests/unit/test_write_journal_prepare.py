"""Unit tests for ``tools.write_journal.prepare`` — deterministic metadata prep.

``prepare_journal_metadata`` is the shared pre-write preparation step: rule
fallbacks for title/abstract, caller-owned topic, auto-filled date with its
``field_sources`` origin, and no caller-dict mutation (the caller's payload
dict is copied, never written back into).
"""

import pytest

from tools.write_journal.prepare import prepare_journal_metadata

BASE_PAYLOAD = {"content": "今天看到晴岚以前的照片。", "topic": "life"}


class TestRequiredInputs:
    def test_content_is_required(self):
        with pytest.raises(ValueError):
            prepare_journal_metadata({"topic": "life"})

    def test_empty_content_is_rejected(self):
        with pytest.raises(ValueError):
            prepare_journal_metadata({"content": "   ", "topic": "life"})

    def test_topic_is_required_deterministic_input(self):
        with pytest.raises(ValueError):
            prepare_journal_metadata({"content": "有内容，没有 topic。"})


class TestDateSource:
    def test_omitted_date_is_auto_and_the_callers_dict_is_not_mutated(self):
        raw = dict(BASE_PAYLOAD)

        result = prepare_journal_metadata(raw)

        assert result["field_sources"]["date"] == "auto"
        assert result["date"]
        # The caller's own payload gains neither the resolved date nor the
        # field_sources mapping: preparation works on a copy.
        assert "date" not in raw
        assert "field_sources" not in raw

    def test_provided_date_is_user(self):
        result = prepare_journal_metadata({**BASE_PAYLOAD, "date": "2026-03-29"})

        assert result["field_sources"]["date"] == "user"
        assert result["date"] == "2026-03-29"


class TestRuleFallbacks:
    def test_title_falls_back_to_first_content_line_and_is_marked_rule(self):
        result = prepare_journal_metadata(BASE_PAYLOAD)

        assert result["title"] == "今天看到晴岚以前的照片。"
        assert result["field_sources"]["title"] == "rule"

    def test_abstract_falls_back_to_content_and_is_marked_rule(self):
        result = prepare_journal_metadata(BASE_PAYLOAD)

        assert result["abstract"]
        assert result["field_sources"]["abstract"] == "rule"

    def test_user_title_is_never_overridden(self):
        result = prepare_journal_metadata({**BASE_PAYLOAD, "title": "用户给的标题"})

        assert result["title"] == "用户给的标题"
        assert result["field_sources"]["title"] == "user"


class TestLocationAndWeather:
    def test_empty_location_records_no_source_and_no_weather(self):
        result = prepare_journal_metadata(BASE_PAYLOAD)

        assert result["location"] == ""
        assert "location" not in result["field_sources"]
        assert "weather" not in result

    def test_user_location_is_marked_user(self):
        result = prepare_journal_metadata({**BASE_PAYLOAD, "location": "Chongqing, China"})

        assert result["location"] == "Chongqing, China"
        assert result["field_sources"]["location"] == "user"

    def test_auto_location_is_marked_auto(self, monkeypatch):
        from tools.write_journal.prepare import get_default_location

        monkeypatch.setattr(
            "tools.write_journal.prepare.get_default_location", lambda: "Default City"
        )
        result = prepare_journal_metadata(BASE_PAYLOAD)

        assert result["location"] == "Default City"
        assert result["field_sources"]["location"] == "auto"

    def test_offline_weather_query_leaves_no_weather_field(self, monkeypatch):
        monkeypatch.setattr(
            "tools.write_journal.prepare.query_weather_for_location", lambda _loc, _date: ""
        )
        result = prepare_journal_metadata(
            {**BASE_PAYLOAD, "location": "Chongqing, China"}
        )

        assert "weather" not in result
        assert "weather" not in result["field_sources"]

    def test_queried_weather_is_marked_auto(self, monkeypatch):
        monkeypatch.setattr(
            "tools.write_journal.prepare.query_weather_for_location",
            lambda _loc, _date: "晴 25°C",
        )
        result = prepare_journal_metadata(
            {**BASE_PAYLOAD, "location": "Chongqing, China"}
        )

        assert result["weather"] == "晴 25°C"
        assert result["field_sources"]["weather"] == "auto"


class TestCallerDictIsolation:
    def test_none_values_do_not_create_bogus_user_sources(self):
        result = prepare_journal_metadata(
            {**BASE_PAYLOAD, "location": None, "weather": None, "people": None}
        )

        assert result["field_sources"].get("location") is None
        assert result["field_sources"].get("weather") is None

    def test_list_fields_are_normalized(self):
        result = prepare_journal_metadata(
            {
                "content": "内容",
                "topic": "work",
                "tags": "a, b",
                "people": ["Alice"],
            }
        )

        assert result["tags"] == ["a", "b"]
        assert result["people"] == ["Alice"]
