"""Unit tests for the strictly read-only ``life-index brief`` command (``brief.v1``).

Covers session parity, the day view's cross-month/cross-year seven-day window,
weekday facts, standing-item ages, digest backlog status, archive activity
anchored to ``--date``, prior-year on-this-day matches, the strict physical
read-only boundary, error envelopes, and the zero-policy-field guarantee.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from tests.unit.digest_test_support import FRAGMENT_A_ID, fragment_content, write_fragment
from tools.lib.c8_documents import STEWARD, USER_PROFILE
from tools.steward.files import (
    render_steward,
    steward_body_region,
    steward_metadata,
    steward_path,
)
from tools.steward.show import show_steward
from tools.user_profile.show import show_user_profile

SEPARATOR = " ⤷ "

POLICY_FIELDS = ("should_knock", "silence_cadence_hit", "sunday_sweep", "recommended_action")

DIGEST_ID = "a" * 32


# ---------------------------------------------------------------------------
# Seeding helpers (hand-written bytes, isolated data dirs only)
# ---------------------------------------------------------------------------


def _utf8_env() -> dict[str, str]:
    return {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def _write_fragment(
    data_dir: Path,
    wall_day: str,
    seq: int = 1,
    text: str = "一段用户原话。",
    fragment_id: str = FRAGMENT_A_ID,
    folder_month: str | None = None,
) -> Path:
    return write_fragment(
        data_dir,
        wall_day=wall_day,
        seq=seq,
        content=fragment_content(fragment_id=fragment_id, wall=f"{wall_day}T09:15:00", text=text),
        folder_month=folder_month,
    )


def _write_journal(data_dir: Path, day: str, seq: int = 1, title: str = "标题日志") -> Path:
    year, month = day[:4], day[5:7]
    path = data_dir / "Journals" / year / month / f"life-index_{day}_{seq:03d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        f'title: "{title}"\n'
        f"date: {day}\n"
        'topic: ["work"]\n'
        'mood: ["calm"]\n'
        "---\n"
        "\n"
        f"# {title}\n"
        "\n"
        "正文。\n",
        encoding="utf-8",
    )
    return path


def _write_digest(data_dir: Path, day: str, *, revision: int = 1, title: str | None = None) -> Path:
    year, month = day[:4], day[5:7]
    target = data_dir / "Journals" / year / month / f"digest_{day}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    title_line = f'title: "{title}"\n' if title is not None else ""
    block = (
        "---\n"
        "schema_version: 3\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{DIGEST_ID}"\n'
        f"revision: {revision}\n"
        'day_boundary: "00:00"\n'
        "inputs: []\n"
        'written_at: "2026-03-08T10:00:00+08:00"\n'
        f'date: "{day}"\n'
        f"{title_line}"
        "---\n"
        "\n"
        "一天的整理稿。\n"
    )
    target.write_bytes(block.encode("utf-8"))
    return target


def _write_c8_document(spec, body_text: str, *, revision: int = 1) -> Path:
    metadata = steward_metadata(
        revision=revision,
        written_at="2026-12-11T09:30:00+08:00",
        body_region=steward_body_region(body_text),
    )
    path = steward_path(spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render_steward(metadata, body_text))
    return path


def _snapshot(root: Path) -> dict[str, str]:
    state: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        state[f"{relative}/" if path.is_dir() else relative] = (
            "directory" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest()
        )
    return state


def _find_values(payload: Any, names: tuple[str, ...]) -> list[str]:
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in names:
                    found.append(str(key))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return found


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    return data_dir


@pytest.fixture
def day_sandbox(sandbox: Path) -> Path:
    """An archive seeded around 2026-03-08 with cross-month window material."""
    _write_fragment(sandbox, "2026-03-07", seq=1, text="昨天的原话。", fragment_id="1" * 32)
    _write_journal(sandbox, "2026-03-09", seq=1, title="三月九日")
    _write_digest(sandbox, "2026-03-08", revision=2)
    _write_fragment(sandbox, "2026-02-20", seq=1, text="二月底的原话一。", fragment_id="2" * 32)
    _write_fragment(sandbox, "2026-02-21", seq=1, text="二月底的原话二。", fragment_id="3" * 32)
    _write_fragment(sandbox, "2025-03-08", seq=1, text="去年的今天。", fragment_id="4" * 32)
    _write_c8_document(
        STEWARD,
        "## persona\n\n## about\n## watch\n"
        f"- a1b2c3d4 复查牙医{SEPARATOR}hand\n"
        "## rules\n## open\n"
        f"- b2c3d4e5 修水管{SEPARATOR}hand\n",
    )
    _write_c8_document(
        USER_PROFILE,
        "## identity\n## preferences\n## wellbeing\n## focus\n"
        f"- c3d4e5f6 每天散步三十分钟{SEPARATOR}2026-03-01{SEPARATOR}hand\n",
    )
    return sandbox


# ---------------------------------------------------------------------------
# Session view
# ---------------------------------------------------------------------------


class TestSessionView:
    def test_session_matches_the_steward_and_user_profile_session_payloads(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="session")

        assert result["success"] is True
        assert result["command"] == "brief"
        assert result["schema_version"] == "brief.v1"
        assert result["view"] == "session"

        steward = deepcopy(result["steward"])
        profile = deepcopy(result["user_profile"])
        # `current_time` is each reader's own now; parity is asserted for the
        # whole rest of the payload.
        expected_steward = {
            key: value
            for key, value in show_steward("session").items()
            if key != "success" and key != "current_time"
        }
        expected_profile = {
            key: value
            for key, value in show_user_profile("session").items()
            if key != "success" and key != "current_time"
        }
        assert {key: value for key, value in steward.items() if key != "current_time"} == (
            expected_steward
        )
        assert {key: value for key, value in profile.items() if key != "current_time"} == (
            expected_profile
        )
        assert profile["schema_version"] == "m16.user_profile.v1"
        assert steward["exists"] is True
        assert [item["section"] for item in steward["items"]] == ["watch", "open"]

    def test_session_on_an_empty_archive_reports_missing_documents(self, sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="session")

        assert result["success"] is True
        assert result["steward"]["exists"] is False
        assert result["user_profile"]["exists"] is False
        assert result["steward"]["items"] == []
        assert result["user_profile"]["items"] == []
        assert not sandbox.exists()

    def test_day_view_contains_everything_the_session_view_carries(self, day_sandbox):
        from tools.brief.core import run_brief

        session = run_brief(view="session", date_str="2026-03-08")
        day = run_brief(view="day", date_str="2026-03-08")

        assert day["success"] is True
        for key, value in session.items():
            if key == "view":
                assert day[key] == "day"
                continue
            if key == "current_time" or (isinstance(value, dict) and "current_time" in value):
                continue
            assert day.get(key) == value, f"day view drifted from session on {key}"
        for section in (
            "calendar",
            "standing_ages",
            "digest_status",
            "recent_7_days",
            "archive_activity",
            "on_this_day",
        ):
            assert section in day


# ---------------------------------------------------------------------------
# Day view: calendar and standing ages
# ---------------------------------------------------------------------------


class TestDayCalendarAndStandingAges:
    def test_calendar_reports_iso_weekday_and_sunday_fact(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-12-20")

        assert result["date"] == "2026-12-20"
        assert result["calendar"] == {
            "date": "2026-12-20",
            "yesterday": "2026-12-19",
            "weekday": 7,
            "weekday_name": "Sunday",
            "is_sunday": True,
        }

    def test_monday_is_weekday_one_and_not_sunday(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-12-21")

        assert result["calendar"]["weekday"] == 1
        assert result["calendar"]["weekday_name"] == "Monday"
        assert result["calendar"]["is_sunday"] is False

    def test_standing_ages_compute_days_against_the_anchor_date(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-03-08")
        ages = result["standing_ages"]

        assert sorted(ages) == ["focus", "open", "watch"]
        assert ages["open"] == [
            {
                "id": "b2c3d4e5",
                "text": "修水管",
                "date": None,
                "age_days": None,
                "source_kind": "hand",
            }
        ]
        assert ages["watch"] == [
            {
                "id": "a1b2c3d4",
                "text": "复查牙医",
                "date": None,
                "age_days": None,
                "source_kind": "hand",
            }
        ]
        assert ages["focus"] == [
            {
                "id": "c3d4e5f6",
                "text": "每天散步三十分钟",
                "date": "2026-03-01",
                "age_days": 7,
                "source_kind": "hand",
            }
        ]

    def test_standing_ages_follow_the_requested_date_not_today(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-03-11")

        assert result["standing_ages"]["focus"][0]["age_days"] == 10


# ---------------------------------------------------------------------------
# Day view: recent_7_days
# ---------------------------------------------------------------------------


class TestRecentSevenDays:
    def test_window_crosses_month_and_year_boundaries(self, sandbox):
        from tools.brief.core import run_brief

        _write_fragment(sandbox, "2025-12-30", seq=1, text="去年最后一天。", fragment_id="1" * 32)
        _write_journal(sandbox, "2026-01-01", seq=1, title="新年")
        _write_fragment(sandbox, "2026-01-02", seq=1, text="今天的话。", fragment_id="2" * 32)
        _write_digest(sandbox, "2025-12-29", revision=1, title="十二月末")
        # Outside the window: must not enter the counts.
        _write_fragment(sandbox, "2025-12-27", seq=1, text="窗口前一天。", fragment_id="3" * 32)
        _write_journal(sandbox, "2026-01-04", seq=1, title="窗口后一天")

        result = run_brief(view="day", date_str="2026-01-03")
        recent = result["recent_7_days"]

        assert recent["window_from"] == "2025-12-28"
        assert recent["window_to"] == "2026-01-03"
        assert recent["months_scanned"] == ["2025-12", "2026-01"]
        assert recent["scan_complete"] is True
        assert recent["unreadable_paths"] == []
        assert recent["counts"] == {
            "total": 4,
            "fragments": 2,
            "journals": 1,
            "digests": 1,
        }
        assert [(entry["date"], entry["entry_kind"]) for entry in recent["entries"]] == [
            ("2025-12-29", "digest"),
            ("2025-12-30", "fragment"),
            ("2026-01-01", "journal"),
            ("2026-01-02", "fragment"),
        ]
        for entry in recent["entries"]:
            assert set(entry) == {
                "date",
                "rel_path",
                "entry_kind",
                "title",
                "display_label",
                "topic",
                "mood",
                "tags",
            }
            assert entry["rel_path"].startswith("Journals/")
            assert "\\" not in entry["rel_path"]
        digest_entry = recent["entries"][0]
        assert digest_entry["title"] == "十二月末"
        fragment_entry = recent["entries"][1]
        assert fragment_entry["title"] == ""
        assert fragment_entry["display_label"] == "去年最后一天。"
        journal_entry = recent["entries"][2]
        assert journal_entry["title"] == "新年"
        assert journal_entry["topic"] == ["work"]
        assert journal_entry["mood"] == ["calm"]

    def test_single_month_window_scans_only_one_month(self, sandbox):
        from tools.brief.core import run_brief

        _write_fragment(sandbox, "2026-03-05", seq=1, text="窗口内。", fragment_id="1" * 32)

        result = run_brief(view="day", date_str="2026-03-08")

        assert result["recent_7_days"]["months_scanned"] == ["2026-03"]
        assert result["recent_7_days"]["counts"]["fragments"] == 1


# ---------------------------------------------------------------------------
# Day view: digest_status
# ---------------------------------------------------------------------------


class TestDigestStatus:
    def test_today_yesterday_and_backlog_are_reported(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-03-08")
        status = result["digest_status"]

        assert status["today"] == {
            "date": "2026-03-08",
            "pending": False,
            "stale": False,
            "has_digest": True,
            "digest_revision": 2,
            "fragment_count": 0,
        }
        assert status["yesterday"] == {
            "date": "2026-03-07",
            "pending": True,
            "stale": False,
            "has_digest": False,
            "digest_revision": None,
            "fragment_count": 1,
        }
        assert status["backlog_pending_count"] == 3
        assert status["backlog_pending_dates"] == ["2026-02-21", "2026-02-20", "2025-03-08"]
        assert status["stale_dates"] == []
        assert status["scan_complete"] is True
        assert status["scan_problems"] == []
        assert status["unreadable_paths"] == []

    def test_a_broken_digest_file_is_present_but_reports_no_revision(self, sandbox):
        from tools.brief.core import run_brief

        broken = sandbox / "Journals" / "2026" / "03" / "digest_2026-03-08.md"
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_bytes(b'---\nkind: "digest"\n---\n\nbroken\n')

        result = run_brief(view="day", date_str="2026-03-08")

        assert result["digest_status"]["today"]["has_digest"] is True
        assert result["digest_status"]["today"]["digest_revision"] is None

    def test_backlog_dates_are_capped_at_20_with_the_exact_count(self, sandbox):
        from tools.brief.core import run_brief

        for day_index in range(1, 26):
            _write_fragment(
                sandbox,
                f"2026-02-{day_index:02d}",
                seq=1,
                text=f"二月{day_index}日。",
                fragment_id=f"{day_index:02d}" * 16,
            )

        result = run_brief(view="day", date_str="2026-03-08")
        status = result["digest_status"]

        assert status["backlog_pending_count"] == 25
        assert len(status["backlog_pending_dates"]) == 20
        assert status["backlog_pending_dates"][0] == "2026-02-25"
        assert status["backlog_pending_dates"] == sorted(
            status["backlog_pending_dates"], reverse=True
        )

    def test_a_stale_digest_day_is_named(self, sandbox):
        from tools.brief.core import run_brief

        _write_fragment(
            sandbox, "2026-03-05", seq=1, text="整理稿后又补的话。", fragment_id="1" * 32
        )
        _write_digest(sandbox, "2026-03-05", revision=1)

        result = run_brief(view="day", date_str="2026-03-08")

        assert result["digest_status"]["stale_dates"] == ["2026-03-05"]

    def test_recently_touched_and_ingested_today_count_cover_pending_stale_and_notes(self, sandbox):
        from tools.brief.core import run_brief
        from tools.digest.pending import pending_digests

        def _seed_fragment(
            wall_day: str,
            fragment_id: str,
            *,
            ingested_at: str | None = None,
            noted_at: str | None = None,
        ) -> Path:
            year, month = wall_day[:4], wall_day[5:7]
            path = sandbox / "Journals" / year / month / f"life-index_{wall_day}_001.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                "---",
                "schema_version: 3",
                'kind: "fragment"',
                f'id: "{fragment_id}"',
                f'date: "{wall_day}T09:15:00"',
                f'expressed_at: "{wall_day}T09:15:00+08:00"',
            ]
            if ingested_at is not None:
                lines.append(f'ingested_at: "{ingested_at}"')
            body = "一段历史原话。\n"
            if noted_at is not None:
                from tools.lib.fragment_notes import render_note_block

                boundary = "a" * 32
                lines.append(f'notes_boundary: "{boundary}"')
                note_header = {
                    "id": "b" * 32,
                    "noted_at": noted_at,
                    "by": "alfred",
                    "based_on": [
                        {
                            "path": f"Journals/{year}/{month}/life-index_{wall_day}_001.md",
                            "id": fragment_id,
                            "quote": "一段历史原话。",
                            "sha256": "c" * 64,
                        }
                    ],
                }
                body += "\n" + render_note_block(boundary, note_header, "补记更正").decode("utf-8")
            lines.append("---")
            path.write_text("\n".join(lines) + "\n\n" + body, encoding="utf-8")
            return path

        # 1. Historical pending day backfilled on anchor day (2026-03-08)
        _seed_fragment("2017-03-26", "1" * 32, ingested_at="2026-03-08T22:10:00+01:00")
        # 2. Historical pending day backfilled yesterday (2026-03-07)
        _seed_fragment("2025-05-01", "2" * 32, ingested_at="2026-03-07T20:00:00+08:00")
        # 3. Aged backlog pending day (ingested years ago) -> NOT in recently_touched
        _seed_fragment("2024-01-01", "3" * 32, ingested_at="2024-01-01T10:00:00+08:00")
        # 4. Pending day ingested AFTER anchor day -> excluded for brief --date 2026-03-08
        _seed_fragment("2023-06-15", "4" * 32, ingested_at="2026-03-09T08:00:00+08:00")
        # 5. Stale historical day where new fragment was ingested on anchor day
        _seed_fragment("2025-08-10", "5" * 32, ingested_at="2026-03-08T21:00:00+01:00")
        _write_digest(sandbox, "2025-08-10", revision=1)
        # 6. Stale historical day where old fragment received a fragment note on anchor day
        _seed_fragment(
            "2025-09-10",
            "6" * 32,
            ingested_at="2025-09-10T10:00:00+08:00",
            noted_at="2026-03-08T21:30:00+01:00",
        )
        _write_digest(sandbox, "2025-09-10", revision=1)

        pending_payload = pending_digests()
        pending_by_day = {item["date"]: item for item in pending_payload["pending"]}
        assert pending_by_day["2017-03-26"]["latest_ingested_date"] == "2026-03-08"
        assert pending_by_day["2024-01-01"]["latest_ingested_date"] == "2024-01-01"

        result = run_brief(view="day", date_str="2026-03-08")
        status = result["digest_status"]

        # Existing backlog_pending_count/dates contract stays completely untouched
        assert status["backlog_pending_count"] == 4
        assert status["backlog_pending_dates"] == [
            "2025-05-01",
            "2024-01-01",
            "2023-06-15",
            "2017-03-26",
        ]
        # recently_touched covers pending ∪ stale in [target-1, target], excluding >target & aged
        assert status["recently_touched"] == [
            {"date": "2025-09-10", "status": "stale", "latest_activity_date": "2026-03-08"},
            {"date": "2025-08-10", "status": "stale", "latest_activity_date": "2026-03-08"},
            {"date": "2025-05-01", "status": "pending", "latest_activity_date": "2026-03-07"},
            {"date": "2017-03-26", "status": "pending", "latest_activity_date": "2026-03-08"},
        ]
        # 2017-03-26 (ingested), 2025-08-10 (ingested), 2025-09-10 (noted) all touched on 2026-03-08
        assert status["ingested_today_count"] == 3


# ---------------------------------------------------------------------------
# Day view: archive_activity and on_this_day
# ---------------------------------------------------------------------------


class TestArchiveActivity:
    def test_activity_ignores_entries_dated_after_the_anchor(self, sandbox):
        from tools.brief.core import run_brief

        _write_journal(sandbox, "2026-03-05", seq=1, title="五日")
        _write_journal(sandbox, "2026-03-10", seq=1, title="十日")

        anchored = run_brief(view="day", date_str="2026-03-08")
        assert anchored["archive_activity"]["last_entry_date"] == "2026-03-05"
        assert anchored["archive_activity"]["days_since_last_journal"] == 3

        after = run_brief(view="day", date_str="2026-03-12")
        assert after["archive_activity"]["last_entry_date"] == "2026-03-10"
        assert after["archive_activity"]["days_since_last_journal"] == 2

    def test_activity_counts_fragments_and_digests_and_handles_empty_archive(self, sandbox):
        from tools.brief.core import run_brief

        empty = run_brief(view="day", date_str="2026-03-08")
        assert empty["archive_activity"] == {
            "last_entry_date": None,
            "days_since_last_journal": None,
            "scan_complete": True,
            "unreadable_paths": [],
        }

        _write_fragment(sandbox, "2026-03-01", seq=1, text="碎片。", fragment_id="1" * 32)
        _write_digest(sandbox, "2026-03-06", revision=1)

        mixed = run_brief(view="day", date_str="2026-03-08")
        assert mixed["archive_activity"]["last_entry_date"] == "2026-03-06"
        assert mixed["archive_activity"]["days_since_last_journal"] == 2


class TestOnThisDaySection:
    def test_prior_year_matches_are_served(self, day_sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-03-08")
        on_this_day = result["on_this_day"]

        assert on_this_day["total"] == 1
        match = on_this_day["matches"][0]
        assert match["date"] == "2025-03-08"
        assert match["years_ago"] == 1
        assert "\\" not in match["path"]
        assert not os.path.isabs(match["path"])


# ---------------------------------------------------------------------------
# Error envelopes
# ---------------------------------------------------------------------------


class TestErrorEnvelopes:
    @pytest.mark.parametrize("bad_date", ["not-a-date", "2026-02-30", "20260308", "2026-3-8"])
    def test_invalid_date_returns_e0001_envelope(self, sandbox, bad_date):
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str=bad_date)

        assert result["success"] is False
        assert result["command"] == "brief"
        assert result["schema_version"] == "brief.v1"
        assert result["error"]["code"] == "E0001"
        assert result["error"]["details"]["field"] == "date"

    def test_invalid_view_returns_e0001_envelope(self, sandbox):
        from tools.brief.core import run_brief

        result = run_brief(view="full")

        assert result["success"] is False
        assert result["error"]["code"] == "E0001"
        assert result["error"]["details"]["field"] == "view"

    def test_omitted_date_defaults_to_the_local_today(self, sandbox):
        import re
        from datetime import datetime

        from tools.brief.core import run_brief

        result = run_brief(view="day")
        today = datetime.now().astimezone().date()

        assert result["success"] is True
        assert result["date"] == today.isoformat()
        assert re.fullmatch(r"[+-]\d{2}:\d{2}", result["timezone"])
        assert result["as_of"].startswith(result["date"])


# ---------------------------------------------------------------------------
# Zero policy fields
# ---------------------------------------------------------------------------


class TestPureFactsBoundary:
    def test_no_policy_field_appears_anywhere_in_the_payload(self, day_sandbox):
        from tools.brief.core import run_brief

        for view, kwargs in (
            ("session", {}),
            ("day", {}),
            ("day", {"date_str": "2026-03-08"}),
        ):
            result = run_brief(view=view, **kwargs)
            assert _find_values(result, POLICY_FIELDS) == []

    def test_no_policy_shaped_key_is_emitted(self, day_sandbox):
        """Backlog facts are counts and dates only — no cadence arithmetic keys.

        Keys are structural (unlike payload text, they can never carry a test
        path), so a forbidden stem inside any nested key is a real violation.
        """
        from tools.brief.core import run_brief

        result = run_brief(view="day", date_str="2026-03-08")

        forbidden_stems = ("cadence", "sweep", "knock", "recommended", "advice")

        def walk_keys(node: object) -> None:
            if isinstance(node, dict):
                for key, value in node.items():
                    lowered = str(key).lower()
                    assert not any(stem in lowered for stem in forbidden_stems), key
                    walk_keys(value)
            elif isinstance(node, list):
                for item in node:
                    walk_keys(item)

        walk_keys(result)


# ---------------------------------------------------------------------------
# Strict physical read-only boundary
# ---------------------------------------------------------------------------


class TestStrictReadOnly:
    def test_nonexistent_data_dir_stays_nonexistent(self, tmp_path, monkeypatch):
        from tools.brief.core import run_brief

        parent = tmp_path / "brief-sandbox"
        data_dir = parent / "absent"
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))

        for view in ("session", "day"):
            result = run_brief(view=view, date_str="2026-03-08")
            assert result["success"] is True

        assert not data_dir.exists()
        assert list(parent.iterdir()) == [] if parent.exists() else not parent.exists()

    def test_existing_archive_is_byte_identical_after_a_day_view(self, day_sandbox):
        from tools.brief.core import run_brief

        before = _snapshot(day_sandbox)
        assert before

        for view in ("session", "day"):
            result = run_brief(view=view, date_str="2026-03-08")
            assert result["success"] is True

        assert _snapshot(day_sandbox) == before


# ---------------------------------------------------------------------------
# CLI surface
# ---------------------------------------------------------------------------


class TestCliSurface:
    def _invoke(self, *extra_args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "tools", "brief", *extra_args],
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            env=_utf8_env(),
        )

    def test_session_view_exits_zero_with_one_json_object(self, day_sandbox):
        result = self._invoke("--json")

        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert payload["success"] is True
        assert payload["command"] == "brief"
        assert payload["schema_version"] == "brief.v1"
        assert payload["view"] == "session"

    def test_day_view_with_date_and_json_flag_exits_zero(self, day_sandbox):
        result = self._invoke("--view", "day", "--date", "2026-03-08", "--json")

        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert payload["success"] is True
        assert payload["view"] == "day"
        assert payload["date"] == "2026-03-08"
        assert payload["calendar"] == {
            "date": "2026-03-08",
            "yesterday": "2026-03-07",
            "weekday": 7,
            "weekday_name": "Sunday",
            "is_sunday": True,
        }

    def test_invalid_date_exits_one_with_structured_e0001(self, sandbox):
        result = self._invoke("--date", "not-a-date")

        assert result.returncode == 1
        payload = json.loads(result.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "E0001"

    def test_invalid_view_exits_one_with_structured_e0001(self, sandbox):
        result = self._invoke("--view", "bogus")

        assert result.returncode == 1
        payload = json.loads(result.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == "E0001"

    def test_help_documents_the_read_only_boundary(self):
        result = subprocess.run(
            [sys.executable, "-m", "tools.brief", "--help"],
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            env=_utf8_env(),
        )

        assert result.returncode == 0, result.stderr
        assert "Strictly read-only" in result.stdout
        assert "life-index brief" in result.stdout
        assert "--view" in result.stdout

    def test_unreadable_file_in_recent_7_days_marks_scan_incomplete(self, sandbox):
        from tools.brief.core import run_brief

        bad_file = sandbox / "Journals" / "2026" / "03" / "life-index_2026-03-08_001.md"
        bad_file.parent.mkdir(parents=True, exist_ok=True)
        bad_file.write_bytes(b"\xff\xfe\xfd")

        result = run_brief(view="day", date_str="2026-03-08")

        assert result["success"] is True
        recent = result["recent_7_days"]
        assert recent["scan_complete"] is False
        assert "Journals/2026/03/life-index_2026-03-08_001.md" in recent["unreadable_paths"]
        assert recent["entries"] == []
