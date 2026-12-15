"""Unit tests for ``tools.digest.files`` — the shared digest reading boundary.

Every digest command reads a digest file through :func:`read_digest_file`, so
this boundary decides what counts as a day digest. A file named for a day
that does not exist (``digest_2026-02-30.md``) is a problem file here, never
a digest the tools match on (M1-fix2).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.digest.files import (
    DigestFileReadError,
    closed_key_violations,
    digest_filename,
    digest_metadata,
    digest_month_parts,
    digest_path,
    parse_calendar_day,
    read_digest_bytes,
    read_digest_file,
    render_digest,
    verify_rendered_digest,
)
from tools.lib.entry_id import new_entry_id

VALID_ID = "5bad8594aa11bb22cc33dd44ee55ff66"


class TestParseCalendarDay:
    def test_accepts_real_calendar_days(self):
        assert parse_calendar_day("2026-03-07") == "2026-03-07"
        assert parse_calendar_day("2024-02-29") == "2024-02-29"

    @pytest.mark.parametrize("value", ["2026-02-30", "2026-13-01", "2026-3-7", "not-a-date", 7])
    def test_refuses_non_calendar_days(self, value):
        from tools.digest.files import InvalidDigestInput

        with pytest.raises(InvalidDigestInput):
            parse_calendar_day(value)


class TestPlacementHelpers:
    def test_digest_month_parts_and_filename(self):
        assert digest_month_parts("2026-03-07") == ("2026", "03")
        assert digest_filename("2026-03-07") == "digest_2026-03-07.md"
        assert digest_path("2026-03-07").name == "digest_2026-03-07.md"


class TestReadDigestFile:
    def _write_digest(self, data_dir, *, day: str, stored_date: str | None = None):
        if stored_date is None or stored_date == day:
            target = digest_path(day)
        else:
            # A filename whose day has no month folder (an impossible date)
            # cannot be resolved by digest_path: hand-place the file in the
            # folder its name spells, like a real misplaced file would be.
            year, month = day[:4], day[5:7]
            target = data_dir / "Journals" / year / month / f"digest_{day}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        metadata = digest_metadata(
            day=stored_date or day,
            digest_id=VALID_ID,
            revision=1,
            day_boundary="00:00",
            inputs=[
                {
                    "id": VALID_ID,
                    "path": "Journals/2026/03/life-index_2026-03-07_001.md",
                    "sha256": "0" * 64,
                }
            ],
            written_by=None,
            written_at="2026-03-08T10:00:00+08:00",
        )
        target.write_bytes(render_digest(metadata, "A day.\n"))
        return target

    def _write_raw_digest(self, data_dir, *, day: str, stored_date: str) -> Path:
        """Hand-write digest bytes with a quoted (string) date.

        ``render_digest`` cannot render an impossible day — the serializer
        itself refuses — so a file carrying one must be hand-crafted, exactly
        like a file a caller would plant.
        """
        year, month = day[:4], day[5:7]
        target = data_dir / "Journals" / year / month / f"digest_{day}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        block = (
            "---\n"
            "schema_version: 3\n"
            'kind: "digest"\n'
            'level: "day"\n'
            f'id: "{VALID_ID}"\n'
            "revision: 1\n"
            'day_boundary: "00:00"\n'
            "inputs:\n"
            "  - id: " + VALID_ID + "\n"
            "    path: Journals/2026/03/life-index_2026-03-07_001.md\n"
            "    sha256: " + "0" * 64 + "\n"
            'written_at: "2026-03-08T10:00:00+08:00"\n'
            f'date: "{stored_date}"\n'
            "---\n"
            "\n"
            "A day.\n"
        )
        target.write_bytes(block.encode("utf-8"))
        return target

    def test_well_formed_digest_has_no_problems(self, isolated_data_dir):
        target = self._write_digest(isolated_data_dir, day="2026-03-07")

        digest = read_digest_file(target)

        assert digest.problems == ()
        assert digest.id == VALID_ID
        assert digest.revision == 1
        assert digest.date == "2026-03-07"

    def test_impossible_filename_date_is_a_problem_file(self, isolated_data_dir):
        """``digest_2026-02-30.md`` repeating the impossible day: reported, never matched."""
        target = self._write_raw_digest(
            isolated_data_dir, day="2026-02-30", stored_date="2026-02-30"
        )

        digest = read_digest_file(target)

        kinds = [problem["kind"] for problem in digest.problems]
        assert "date_mismatch" in kinds
        # Exactly one date problem: the stored date equals the filename date.
        date_problems = [
            problem for problem in digest.problems if problem["kind"] == "date_mismatch"
        ]
        assert date_problems == [{"kind": "date_mismatch", "fields": ["date"]}]

    def test_mismatched_stored_and_filename_dates_are_both_checked(self, isolated_data_dir):
        target = self._write_raw_digest(
            isolated_data_dir, day="2026-02-30", stored_date="2026-03-01"
        )

        digest = read_digest_file(target)

        kinds = [problem["kind"] for problem in digest.problems]
        assert kinds.count("date_mismatch") == 1
        # Both the stored date and the filename date are named in the grouped
        # problem (the stored date mismatches the filename date, and the
        # filename date itself is not a real calendar day).
        assert digest.problems[0]["fields"] == ["date", "date"]

    def test_unreadable_bytes_are_reported(self, isolated_data_dir):
        target = digest_path("2026-03-07")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\xff\xfe not utf-8")

        digest = read_digest_file(target)

        assert digest.problems == ({"kind": "unreadable_file"},)
        assert digest.body == ""

    def test_missing_file_raises_DigestFileReadError(self, isolated_data_dir):
        with pytest.raises(DigestFileReadError):
            read_digest_file(digest_path("2026-03-07"))


class TestRenderRoundTrip:
    def test_rendered_digest_verifies_and_reads_back(self):
        metadata = digest_metadata(
            day="2026-03-07",
            digest_id=VALID_ID,
            revision=1,
            day_boundary="00:00",
            inputs=[
                {
                    "id": VALID_ID,
                    "path": "Journals/2026/03/life-index_2026-03-07_001.md",
                    "sha256": "0" * 64,
                }
            ],
            written_by=None,
            written_at="2026-03-08T10:00:00+08:00",
        )
        body = "## The day\n\nText.\n"
        new_bytes = render_digest(metadata, body)

        assert verify_rendered_digest(new_bytes, metadata, body) is None
        digest = read_digest_bytes(new_bytes, digest_path("2026-03-07"))
        assert digest.problems == ()
        assert digest.body == body.strip()


class TestClosedKeys:
    def test_unknown_keys_are_violations(self):
        metadata = digest_metadata(
            day="2026-03-07",
            digest_id=new_entry_id(),
            revision=1,
            day_boundary="00:00",
            inputs=[],
            written_by=None,
            written_at="2026-03-08T10:00:00+08:00",
        )
        assert closed_key_violations(metadata) == []

        metadata["extra"] = "nope"
        assert closed_key_violations(metadata) == ["extra"]


DESCRIPTIVE_INPUTS = [
    {
        "id": VALID_ID,
        "path": "Journals/2026/03/life-index_2026-03-07_001.md",
        "sha256": "0" * 64,
    }
]


def _base_metadata_kwargs() -> dict:
    return {
        "day": "2026-03-07",
        "digest_id": VALID_ID,
        "revision": 1,
        "day_boundary": "00:00",
        "inputs": DESCRIPTIVE_INPUTS,
        "written_by": {"persona": "host-agent"},
        "written_at": "2026-03-08T10:00:00+08:00",
    }


class TestDescriptiveSerialization:
    """``digest_metadata`` carries the optional descriptive fields verbatim."""

    def test_no_descriptive_fields_keeps_the_ten_field_layout(self):
        plain = digest_metadata(**_base_metadata_kwargs())
        text = render_digest(plain, "A day.\n").decode("utf-8")
        assert text.startswith(
            "---\n"
            "schema_version: 3\n"
            "date: 2026-03-07\n"
            'kind: "digest"\n'
            'level: "day"\n'
            f'id: "{VALID_ID}"\n'
            "revision: 1\n"
        )

    def test_present_keys_are_emitted_flat_in_serializer_order(self):
        metadata = digest_metadata(
            **_base_metadata_kwargs(),
            descriptive={
                "topic": ["work"],
                "title": "Monday reset",
                "mood": ["calm", "focused"],
                "people": ["李雷"],
                "abstract": "One meeting moved.",
            },
        )
        text = render_digest(metadata, "A day.\n").decode("utf-8")
        # The shared serializer's FIELD_ORDER decides placement: the
        # descriptive keys sit between schema_version/title and date/kind.
        block = text.split("---\n")[1]
        order = [
            line.split(":", 1)[0]
            for line in block.splitlines()
            if line and not line.startswith(" ")
        ]
        assert order == [
            "schema_version",
            "title",
            "date",
            "mood",
            "people",
            "topic",
            "abstract",
            "kind",
            "level",
            "id",
            "revision",
            "day_boundary",
            "inputs",
            "written_by",
            "written_at",
        ]
        assert "location:" not in text
        assert "weather:" not in text
        assert 'mood: ["calm", "focused"]' in text

    def test_rendered_descriptive_digest_round_trips_and_reads_back(self):
        descriptive = {
            "title": "Monday reset",
            "location": "home office",
            "weather": "小雨",
            "project": "life-index",
            "topic": ["work", "learn"],
            "mood": ["calm"],
            "tags": ["meeting"],
            "people": ["李雷"],
            "abstract": "One meeting moved.",
        }
        metadata = digest_metadata(**_base_metadata_kwargs(), descriptive=descriptive)
        body = "## The day\n\nText.\n"
        new_bytes = render_digest(metadata, body)

        assert verify_rendered_digest(new_bytes, metadata, body) is None
        digest = read_digest_bytes(new_bytes, digest_path("2026-03-07"))
        assert digest.problems == ()
        assert digest.body == body.strip()
        assert digest.descriptive == descriptive

    def test_digestfile_descriptive_reports_exactly_the_stored_keys(self):
        raw = render_digest(
            digest_metadata(**_base_metadata_kwargs(), descriptive={"mood": ["calm"]}),
            "A day.\n",
        )
        digest = read_digest_bytes(raw, digest_path("2026-03-07"))
        assert digest.descriptive == {"mood": ["calm"]}
        assert digest.metadata["mood"] == ["calm"]
        assert "title" not in digest.descriptive
