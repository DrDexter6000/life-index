"""Day attribution and in-day ordering for digest sources.

Rows 1-10 of the digest test matrix. The rules are stated in
``docs/ARCHITECTURE.md`` (*Day attribution and ordering*).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    FRAGMENT_B_ID,
    fragment_content,
    marker,
    rel_path,
    write_fragment,
    write_payload,
)
from tools.digest.attribution import attribute_fragment
from tools.digest.files import digest_path
from tools.digest.prepare import prepare_day
from tools.digest.write import write_digest
from tools.lib.frontmatter import parse_frontmatter

DAY = "2026-03-07"


def _attribute(path: Path, boundary: str = "04:00"):
    metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
    return attribute_fragment(path, metadata, boundary)


def test_boundary_0359_belongs_to_previous_day(isolated_data_dir: Path):
    """``03:59`` belongs to the previous day; ``04:00`` starts the new one."""
    before = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T03:59:00", text="almost morning"
        ),
    )
    at_boundary = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=2,
        content=fragment_content(
            fragment_id=FRAGMENT_B_ID, wall=f"{DAY}T04:00:00", text="the day starts"
        ),
    )

    assert _attribute(before).day == "2026-03-06"
    assert _attribute(at_boundary).day == DAY
    assert _attribute(before).rule == "expressed_at"


def test_next_calendar_day_folder_fragment_attributed_back(isolated_data_dir: Path):
    """Under a legacy ``04:00`` boundary a 02:30 wall clock belongs to D.

    The pure attribution rule keeps the shift for stored legacy boundaries;
    ``prepare`` itself always scans under the natural-day rule (``00:00``), so
    the fragment is material of its own wall-clock day there.
    """
    path = write_fragment(
        isolated_data_dir,
        wall_day="2026-03-08",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall="2026-03-08T02:30:00", text="late night"
        ),
    )
    assert _attribute(path).day == DAY

    today = prepare_day(DAY)
    tomorrow = prepare_day("2026-03-08")
    assert today["fragments"] == []
    assert [item["path"] for item in tomorrow["fragments"]] == [rel_path(isolated_data_dir, path)]


def test_month_rollover_fragment_in_next_month_folder(isolated_data_dir: Path):
    """A legacy ``04:00`` boundary pulls 2026-03-01T02:00 into 2026-02-28.

    Under the natural-day rule the same fragment stays on 2026-03-01 and is
    read from its own single month folder (2026/03).
    """
    path = write_fragment(
        isolated_data_dir,
        wall_day="2026-03-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID,
            wall="2026-03-01T02:00:00",
            text="month rollover",
            offset="+09:00",
        ),
    )
    assert _attribute(path).day == "2026-02-28"

    snapshot = prepare_day("2026-03-01")
    assert [item["path"] for item in snapshot["fragments"]] == [rel_path(isolated_data_dir, path)]
    assert snapshot["fragments"][0]["attribution"]["folder_month"] == "2026/03"
    assert prepare_day("2026-02-28")["fragments"] == []


def test_year_rollover_fragment_in_next_year_folder(isolated_data_dir: Path):
    """A legacy ``04:00`` boundary pulls 2026-01-01T03:00 into 2025-12-31.

    Under the natural-day rule the fragment is material of 2026-01-01 and the
    digest lands in its own 2026/01 folder.
    """
    path = write_fragment(
        isolated_data_dir,
        wall_day="2026-01-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID,
            wall="2026-01-01T03:00:00",
            text="year rollover",
            offset="+00:00",
        ),
    )
    assert _attribute(path).day == "2025-12-31"

    prepared = prepare_day("2026-01-01")
    assert [item["path"] for item in prepared["fragments"]] == [rel_path(isolated_data_dir, path)]
    body = f"> year rollover {marker(FRAGMENT_A_ID)}"
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    assert result["rel_path"] == "Journals/2026/01/digest_2026-01-01.md"
    assert digest_path("2026-01-01").is_file()


def test_legacy_time_without_offset_uses_wall_clock(isolated_data_dir: Path):
    """``date`` + legacy ``time`` uses the wall clock and the boundary."""
    early = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_A_ID}"\n'
            f"date: {DAY}\n"
            'time: "03:30"\n'
            "---\n"
            "\n"
            "legacy early\n"
        ),
    )
    late = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=2,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_B_ID}"\n'
            f"date: {DAY}\n"
            'time: "23:45"\n'
            "---\n"
            "\n"
            "legacy late\n"
        ),
    )
    early_attribution = _attribute(early)
    assert (early_attribution.rule, early_attribution.day) == ("date_plus_time", "2026-03-06")
    assert (early_attribution.instant_source, early_attribution.has_offset) == ("wall_clock", False)
    assert early_attribution.wall_clock == "2026-03-07T03:30:00"

    late_attribution = _attribute(late)
    assert (late_attribution.rule, late_attribution.day) == ("date_plus_time", DAY)


def test_legacy_integer_time_uses_the_shared_reader(isolated_data_dir: Path):
    """An integer ``time`` is minutes (<= 1439) or seconds, exactly as aggregate reads it."""
    minutes = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_A_ID}"\n'
            f"date: {DAY}\n"
            "time: 90\n"
            "---\n"
            "\n"
            "minutes\n"
        ),
    )
    assert _attribute(minutes).wall_clock == "2026-03-07T01:30:00"
    assert _attribute(minutes).day == "2026-03-06"


def test_legacy_date_only_not_boundary_shifted(isolated_data_dir: Path):
    """A plain date with no time is that date, never shifted by the boundary."""
    path = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_A_ID}"\n'
            f"date: {DAY}\n"
            "---\n"
            "\n"
            "date only\n"
        ),
    )
    attribution = _attribute(path)
    assert attribution.rule == "date_only"
    assert attribution.day == DAY
    assert attribution.instant_source == "day_start"
    assert attribution.instant_utc == f"{DAY}T00:00:00Z"
    assert attribution.wall_clock is None


def test_legacy_datetime_in_date_field(isolated_data_dir: Path):
    """A date-time stored in ``date`` is read as a wall clock (rule ``date_time``)."""
    path = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_A_ID}"\n'
            f"date: {DAY}T02:00:00\n"
            "---\n"
            "\n"
            "datetime in date\n"
        ),
    )
    attribution = _attribute(path)
    assert (attribution.rule, attribution.day) == ("date_time", "2026-03-06")
    assert attribution.has_offset is False


def test_repeated_wall_clock_orders_by_instant(isolated_data_dir: Path):
    """The same wall clock at two offsets keeps one day and orders by instant."""
    first = write_fragment(
        isolated_data_dir,
        wall_day="2026-10-25",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID,
            wall="2026-10-25T02:30:00",
            text="first pass",
            offset="+02:00",
        ),
    )
    second = write_fragment(
        isolated_data_dir,
        wall_day="2026-10-25",
        seq=2,
        content=fragment_content(
            fragment_id=FRAGMENT_B_ID,
            wall="2026-10-25T02:30:00",
            text="second pass",
            offset="+01:00",
        ),
    )
    assert _attribute(first).day == "2026-10-24"
    assert _attribute(second).day == "2026-10-24"

    inputs = prepare_day("2026-10-25")["fragments"]
    assert [item["path"] for item in inputs] == [
        rel_path(isolated_data_dir, first),
        rel_path(isolated_data_dir, second),
    ]
    assert [item["instant_utc"] for item in inputs] == [
        "2026-10-25T00:30:00Z",
        "2026-10-25T01:30:00Z",
    ]


def test_missing_date_falls_back_to_filename(isolated_data_dir: Path):
    """With no usable date field the filename date attributes the fragment."""
    path = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_A_ID}"\n'
            "---\n"
            "\n"
            "no date field\n"
        ),
    )
    attribution = _attribute(path)
    assert (attribution.rule, attribution.day) == ("filename_date", DAY)
    assert attribution.instant_source == "day_start"
    assert attribution.file_date == DAY


def test_an_unparsable_date_value_falls_through_to_the_filename(isolated_data_dir: Path):
    """A date that does not parse never refuses the day; it falls through."""
    path = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_A_ID}"\n'
            'date: "last tuesday"\n'
            "---\n"
            "\n"
            "garbled date\n"
        ),
    )
    attribution = _attribute(path)
    assert (attribution.rule, attribution.day) == ("filename_date", DAY)


def test_day_order_ties_break_by_rel_path(isolated_data_dir: Path):
    """Equal instants order by ``rel_path`` (a string, so every OS agrees)."""
    first = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="first file"
        ),
    )
    second = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=2,
        content=fragment_content(
            fragment_id=FRAGMENT_B_ID, wall=f"{DAY}T09:15:00", text="second file"
        ),
    )
    inputs = prepare_day(DAY)["fragments"]
    assert [item["path"] for item in inputs] == [
        rel_path(isolated_data_dir, first),
        rel_path(isolated_data_dir, second),
    ]
    assert inputs[0]["instant_utc"] == inputs[1]["instant_utc"]


def test_empty_day_is_complete_and_lists_nothing(isolated_data_dir: Path):
    """A day with no fragments is a legal, complete, empty snapshot."""
    prepared = prepare_day(DAY)
    assert prepared["snapshot"] == {
        "complete": True,
        "day_boundary": "00:00",
        "inputs": [],
        "existing": None,
    }
    assert prepared["fragments"] == []
    assert prepared["problems"] == []
    assert prepared["inputs_total"] == 0
    assert prepared["existing"] is None
    assert prepared["scan"] == {"complete": True, "unreadable_paths": [], "problems": []}


@pytest.mark.parametrize("bad", ["2026-3-7", "2026-03-32", "2026-02-30", "", "yesterday", None])
def test_prepare_refuses_a_non_calendar_day(isolated_data_dir: Path, bad):
    """``--date`` accepts nothing but a calendar ``YYYY-MM-DD``."""
    prepared = prepare_day(bad)
    assert prepared["success"] is False
    assert prepared["error"]["code"] == "E0001"
    assert prepared["error"]["details"]["field"] == "date"


# ---------------------------------------------------------------------------
# M1-fix2: the folder month is judged from the FULL path relative to the
# journals tree — only Journals/YYYY/MM/<file> is the canonical YYYY/MM key
# ---------------------------------------------------------------------------


class TestFolderMonthOfFullRelativePath:
    """``Journals/import/2026/04/file.md`` is NOT the canonical ``2026/04``."""

    def test_canonical_depth_yields_the_month_key(self, isolated_data_dir):
        from tools.digest.attribution import folder_month_of

        path = isolated_data_dir / "Journals" / "2026" / "04" / "life-index_2026-04-01_001.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")

        assert folder_month_of(path) == "2026/04"

    def test_prefix_directory_is_the_full_relative_folder(self, isolated_data_dir):
        from tools.digest.attribution import folder_month_of

        path = (
            isolated_data_dir
            / "Journals"
            / "import"
            / "2026"
            / "04"
            / "life-index_2026-04-01_001.md"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")

        assert folder_month_of(path) == "import/2026/04"

    def test_nested_subdirectory_is_the_full_relative_folder(self, isolated_data_dir):
        from tools.digest.attribution import folder_month_of

        path = (
            isolated_data_dir
            / "Journals"
            / "2026"
            / "04"
            / "import"
            / "life-index_2026-04-01_001.md"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")

        assert folder_month_of(path) == "2026/04/import"

    def test_file_directly_in_journals_has_no_folder_key(self, isolated_data_dir):
        from tools.digest.attribution import folder_month_of

        path = isolated_data_dir / "Journals" / "loose-file.md"
        path.write_text("x\n", encoding="utf-8")

        assert folder_month_of(path) == ""

    def test_explicit_journals_dir_overrides_the_resolved_root(self, tmp_path):
        from tools.digest.attribution import folder_month_of

        root = tmp_path / "Other-Journals"
        path = root / "2026" / "04" / "life-index_2026-04-01_001.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")

        assert folder_month_of(path, journals_dir=root) == "2026/04"
        # An absolute path outside the declared root keeps the legacy
        # two-segment fallback (unchanged contract for out-of-tree callers).
        assert folder_month_of(path, journals_dir=tmp_path / "Elsewhere") == "2026/04"

    def test_bare_relative_three_segment_path_resolves_as_a_month_key(self):
        """Isolated callers passing ``2026/04/file.md`` keep the old reading."""
        from tools.digest.attribution import folder_month_of

        assert folder_month_of(Path("2026/04/life-index_2026-04-01_001.md")) == "2026/04"

    def test_bare_relative_deeper_path_keeps_its_full_parent(self):
        from tools.digest.attribution import folder_month_of

        assert (
            folder_month_of(Path("import/2026/04/life-index_2026-04-01_001.md")) == "import/2026/04"
        )


class TestAttributionAgreesWithTheFullRelativePath:
    """Every attribution of a buried fragment carries the non-canonical key."""

    def test_buried_fragment_folder_month_is_non_canonical(self, isolated_data_dir):
        from tests.unit.digest_test_support import write_fragment

        fragment = write_fragment(
            isolated_data_dir,
            wall_day="2026-04-01",
            seq=1,
            content=fragment_content(
                fragment_id=FRAGMENT_A_ID, wall="2026-04-01T09:15:00", text="buried"
            ),
            folder_month="import/2026/04",
        )
        metadata, _body = parse_frontmatter(fragment.read_text(encoding="utf-8"))

        attribution = attribute_fragment(fragment, metadata, "00:00")

        assert attribution.folder_month == "import/2026/04"
        assert attribution.day == "2026-04-01"


# ---------------------------------------------------------------------------
# Explicit archive `date` (Wave B1): a `date` on a DIFFERENT calendar day from
# `expressed_at`'s wall clock wins the attribution; the same-day case keeps
# the unchanged expressed_at rule.
# ---------------------------------------------------------------------------


def _explicit_date_fragment(
    isolated_data_dir: Path,
    *,
    date_value: str,
    expressed_at: str,
    time_value: str | None = None,
    fragment_id: str = FRAGMENT_A_ID,
    wall_day: str = "2026-05-15",
    seq: int = 1,
) -> Path:
    time_line = f'time: "{time_value}"\n' if time_value is not None else ""
    return write_fragment(
        isolated_data_dir,
        wall_day=wall_day,
        seq=seq,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{fragment_id}"\n'
            f"date: {date_value}\n" + time_line + f'expressed_at: "{expressed_at}"\n'
            "---\n"
            "\n"
            "backfilled words\n"
        ),
    )


class TestExplicitArchiveDateWinsOverExpressedAt:
    """An explicit archive `date` outside expressed_at's day attributes to itself."""

    def test_plain_date_on_another_day_attributes_unshifted(self, isolated_data_dir):
        """`date` != expressed day: the plain date wins, no boundary subtraction."""
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value="2026-05-15",
            expressed_at="2026-06-01T23:30:00+08:00",
        )
        attribution = _attribute(path)
        assert (attribution.rule, attribution.day) == ("date_only", "2026-05-15")
        assert attribution.instant_source == "day_start"
        assert attribution.instant_utc == "2026-05-15T00:00:00Z"

    def test_plain_date_on_another_day_keeps_unshifted_under_legacy_boundary(
        self, isolated_data_dir
    ):
        """The date-only winner is never shifted, even by a legacy `04:00` boundary."""
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value="2026-05-15",
            expressed_at="2026-05-16T02:00:00+08:00",
        )
        attribution = _attribute(path, boundary="04:00")
        assert (attribution.rule, attribution.day) == ("date_only", "2026-05-15")

    def test_datetime_date_on_another_day_uses_the_boundary(self, isolated_data_dir):
        """`date` as a date-time on another day attributes shifted by the boundary."""
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value="2026-05-15T02:00:00",
            expressed_at="2026-06-01T23:30:00+08:00",
        )
        attribution = _attribute(path, boundary="04:00")
        assert (attribution.rule, attribution.day) == ("date_time", "2026-05-14")
        assert attribution.has_offset is False
        assert attribution.wall_clock == "2026-05-15T02:00:00"

    def test_plain_date_with_legacy_time_on_another_day_uses_date_plus_time(
        self, isolated_data_dir
    ):
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value="2026-05-15",
            expressed_at="2026-06-01T23:30:00+08:00",
            time_value="03:30",
        )
        attribution = _attribute(path, boundary="04:00")
        assert (attribution.rule, attribution.day) == ("date_plus_time", "2026-05-14")
        assert attribution.wall_clock == "2026-05-15T03:30:00"

    def test_same_day_explicit_date_keeps_the_expressed_at_rule(self, isolated_data_dir):
        """100% of existing fragments: same-day `date` never changes rule 1."""
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value="2026-05-15",
            expressed_at="2026-05-15T23:30:00+08:00",
        )
        attribution = _attribute(path, boundary="04:00")
        assert (attribution.rule, attribution.day) == ("expressed_at", "2026-05-15")
        assert attribution.has_offset is True
        assert attribution.instant_utc == "2026-05-15T15:30:00Z"
        assert attribution.wall_clock == "2026-05-15T23:30:00"

    def test_same_day_plain_date_with_legacy_time_still_prefers_expressed_at(
        self, isolated_data_dir
    ):
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value="2026-05-15",
            expressed_at="2026-05-15T10:00:00+08:00",
            time_value="03:30",
        )
        attribution = _attribute(path, boundary="04:00")
        assert (attribution.rule, attribution.day) == ("expressed_at", "2026-05-15")

    def test_unparsable_explicit_date_falls_through_to_expressed_at(self, isolated_data_dir):
        """A `date` that parses for neither shape falls through; rule 1 stands."""
        path = _explicit_date_fragment(
            isolated_data_dir,
            date_value='"not a date"',
            expressed_at="2026-05-15T23:30:00+08:00",
        )
        attribution = _attribute(path, boundary="04:00")
        assert (attribution.rule, attribution.day) == ("expressed_at", "2026-05-15")


class TestPrepareSeesBackfilledFragmentInItsArchiveMonth:
    """A backfilled fragment files under its archive date's month and is the
    material of its archive day under the natural-day boundary."""

    def test_prepare_reads_the_archive_day_not_the_expressed_day(self, isolated_data_dir):
        path = write_fragment(
            isolated_data_dir,
            wall_day="2026-05-15",
            seq=1,
            content=(
                "---\n"
                "schema_version: 3\n"
                'kind: "fragment"\n'
                f'id: "{FRAGMENT_A_ID}"\n'
                "date: 2026-05-15\n"
                'expressed_at: "2026-06-01T23:30:00+08:00"\n'
                "---\n"
                "\n"
                "backfilled words\n"
            ),
        )
        prepared = prepare_day("2026-05-15")
        assert prepared["success"] is True, prepared
        assert [item["path"] for item in prepared["fragments"]] == [
            rel_path(isolated_data_dir, path)
        ]
        item = prepared["fragments"][0]
        assert item["attribution"]["rule"] == "date_only"
        assert item["instant_utc"] == "2026-05-15T00:00:00Z"
        assert item["expressed_at"] == "2026-06-01T23:30:00+08:00"
        # The expressed day does not claim the fragment: its window (2026/06)
        # holds nothing.
        assert prepare_day("2026-06-01")["fragments"] == []
