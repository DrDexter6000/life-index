"""``digest pending``: the archive-wide work list.

Contract row 45 plus the LEAD rulings B2 (missing / stale / misfiled, ``--range``,
the current day reported like any other day) and R4 from B2a.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    FRAGMENT_B_ID,
    FRAGMENT_C_ID,
    fragment_content,
    marker,
    rel_path,
    write_fragment,
    write_payload,
)
from tools.digest.pending import pending_digests
from tools.digest.prepare import prepare_day
from tools.digest.write import write_digest
from tools.lib.paths import get_config_file

DAY = "2026-03-07"
OTHER_DAY = "2026-03-09"
FRAGMENT_TEXT = "The meeting moved to Tuesday."


def _fragment(
    data_dir: Path,
    *,
    day: str = DAY,
    seq: int = 1,
    fragment_id: str = FRAGMENT_A_ID,
    folder_month: str | None = None,
) -> Path:
    return write_fragment(
        data_dir,
        wall_day=day,
        seq=seq,
        folder_month=folder_month,
        content=fragment_content(
            fragment_id=fragment_id, wall=f"{day}T09:15:00", text=FRAGMENT_TEXT
        ),
    )


def _write_digest(data_dir: Path, *, day: str = DAY) -> dict:
    prepared = prepare_day(day)
    body = f"> {FRAGMENT_TEXT} {marker(FRAGMENT_A_ID)}\n"
    return write_digest(write_payload(prepared, body, snapshot=dict(prepared["snapshot"])))


def _by_date(items: list[dict]) -> dict[str, dict]:
    return {item["date"]: item for item in items}


# ---------------------------------------------------------------------------
# Row 45: pending and stale
# ---------------------------------------------------------------------------


def test_pending_lists_days_and_stale(isolated_data_dir: Path):
    """A day with fragments and no digest is pending; one with a digest is current."""
    _fragment(isolated_data_dir, day=DAY)
    written = _write_digest(isolated_data_dir, day=DAY)
    assert written["success"] is True, written
    _fragment(isolated_data_dir, day=OTHER_DAY, fragment_id=FRAGMENT_B_ID)

    result = pending_digests()
    assert result["success"] is True, result
    assert result["schema_version"] == "m16.digest.v1"
    assert result["pending_count"] == 1
    pending = _by_date(result["pending"])
    assert list(pending) == [OTHER_DAY]
    assert pending[OTHER_DAY]["fragment_count"] == 1
    assert pending[OTHER_DAY]["writable"] is True
    assert pending[OTHER_DAY]["problems"] == []
    assert result["stale"] == []
    assert result["stale_count"] == 0
    assert result["up_to_date_count"] == 1
    assert result["misfiled"] == []
    assert result["digest_problems"] == []
    assert result["scan"]["complete"] is True
    assert result["scan"]["fragment_files_seen"] == 2
    assert result["scan"]["digest_files_seen"] == 1


def test_pending_lists_a_stale_digest(isolated_data_dir: Path):
    """A digest whose day moved on is listed as stale with the reasons."""
    _fragment(isolated_data_dir, day=DAY)
    written = _write_digest(isolated_data_dir, day=DAY)
    assert written["success"] is True, written
    added = _fragment(isolated_data_dir, day=DAY, seq=2, fragment_id=FRAGMENT_B_ID)

    result = pending_digests()
    assert result["pending_count"] == 0
    assert result["up_to_date_count"] == 0
    assert result["stale_count"] == 1
    stale = result["stale"][0]
    assert stale["date"] == DAY
    assert stale["id"] == written["id"]
    assert stale["revision"] == 1
    assert stale["rel_path"] == "Journals/2026/03/digest_2026-03-07.md"
    assert [reason["kind"] for reason in stale["reasons"]] == ["added"]
    assert stale["reasons"][0]["path"] == rel_path(isolated_data_dir, added)


def test_pending_non_writable_day_reports_problems(isolated_data_dir: Path):
    """A day whose fragments cannot be snapshotted is listed as not writable."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=f'---\nschema_version: 3\nkind: "fragment"\ndate: {DAY}\n---\n\nno id\n',
    )
    result = pending_digests()
    assert result["pending_count"] == 1
    entry = result["pending"][0]
    assert entry["writable"] is False
    assert [problem["kind"] for problem in entry["problems"]] == ["missing_id"]


def test_pending_current_day_is_reported_like_any_other(isolated_data_dir: Path):
    """Today is a pending day like any other; the tool adds no timing rule."""
    now = datetime.now().replace(microsecond=0)
    current_day = (now - timedelta(hours=4)).date().isoformat()
    write_fragment(
        isolated_data_dir,
        wall_day=current_day,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=now.isoformat(), text="said just now"
        ),
    )
    result = pending_digests()
    assert result["current_day"] == current_day
    assert _by_date(result["pending"])[current_day]["fragment_count"] == 1


# ---------------------------------------------------------------------------
# B2: range, misfiled fragments, unreadable files, digest problems
# ---------------------------------------------------------------------------


def test_pending_range_limits_every_list(isolated_data_dir: Path):
    """``--range A..B`` filters the day lists (inclusive) but never the scan."""
    _fragment(isolated_data_dir, day="2026-03-01", fragment_id=FRAGMENT_A_ID)
    _fragment(isolated_data_dir, day="2026-03-05", seq=1, fragment_id=FRAGMENT_B_ID)
    _fragment(isolated_data_dir, day="2026-03-20", seq=1, fragment_id="c" * 32)

    full = pending_digests()
    assert [entry["date"] for entry in full["pending"]] == [
        "2026-03-01",
        "2026-03-05",
        "2026-03-20",
    ]
    assert full["range"] is None

    windowed = pending_digests("2026-03-02..2026-03-10")
    assert [entry["date"] for entry in windowed["pending"]] == ["2026-03-05"]
    assert windowed["range"] == {"from": "2026-03-02", "to": "2026-03-10"}
    assert windowed["scan"]["fragment_files_seen"] == 3

    # Inclusive on both ends.
    assert [entry["date"] for entry in pending_digests("2026-03-01..2026-03-05")["pending"]] == [
        "2026-03-01",
        "2026-03-05",
    ]


def test_pending_reports_a_misfiled_fragment(isolated_data_dir: Path):
    """A fragment filed outside its attributed day's own folders is reported.

    The two-folder scan of ``digest prepare`` cannot see it, so it is **not** a
    fragment of the day for ``pending`` either: it appears only in ``misfiled``
    (ruling C3), which keeps the three commands agreeing about the day.
    """
    misfiled = _fragment(isolated_data_dir, day=DAY, folder_month="2025/12")
    assert prepare_day(DAY)["fragments"] == []

    result = pending_digests()
    assert result["misfiled_count"] == 1
    assert result["misfiled"] == [
        {
            "path": rel_path(isolated_data_dir, misfiled),
            "attributed_day": DAY,
            "folder_month": "2025/12",
        }
    ]
    # It is not part of the day: no pending entry, and the scan still saw it.
    assert result["pending"] == []
    assert result["pending_count"] == 0
    assert result["scan"]["fragment_files_seen"] == 1


def test_pending_does_not_report_a_normally_filed_fragment(isolated_data_dir: Path):
    """A fragment in D or D+1's folder is not misfiled."""
    _fragment(isolated_data_dir, day=DAY)
    assert pending_digests()["misfiled"] == []


# ---------------------------------------------------------------------------
# C3: pending, show and write agree about a day
# ---------------------------------------------------------------------------


def test_pending_and_show_agree_about_an_added_fragment(isolated_data_dir: Path):
    """A day that moved on reports the same difference set to both readers."""
    from tools.digest.show import show_digest

    _fragment(isolated_data_dir, day=DAY)
    assert _write_digest(isolated_data_dir, day=DAY)["success"] is True
    _fragment(isolated_data_dir, day=DAY, seq=2, fragment_id=FRAGMENT_B_ID)

    pending = pending_digests()
    shown = show_digest(date_text=DAY)
    stale = _by_date(pending["stale"])[DAY]
    assert stale["reasons"] == shown["stale_reasons"]
    assert [reason["kind"] for reason in stale["reasons"]] == ["added"]
    assert shown["stale"] is True


def test_pending_and_show_agree_when_a_fragment_is_misfiled(isolated_data_dir: Path):
    """A misfiled fragment changes neither the day's digest nor its staleness."""
    from tools.digest.show import show_digest

    _fragment(isolated_data_dir, day=DAY)
    assert _write_digest(isolated_data_dir, day=DAY)["success"] is True
    # Attributed to DAY, but filed in a month folder DAY never scans.
    _fragment(isolated_data_dir, day=DAY, seq=2, fragment_id=FRAGMENT_B_ID, folder_month="2026/05")

    pending = pending_digests()
    shown = show_digest(date_text=DAY)
    assert pending["stale"] == []
    assert pending["stale_count"] == 0
    assert pending["up_to_date_count"] == 1
    assert pending["misfiled_count"] == 1
    assert shown["stale"] is False
    assert shown["stale_reasons"] == []
    assert prepare_day(DAY)["fragments"] and len(prepare_day(DAY)["fragments"]) == 1


def test_a_day_with_only_a_misfiled_fragment_is_not_pending(isolated_data_dir: Path):
    """``prepare`` sees nothing for that day, so ``pending`` must not call it writable."""
    _fragment(isolated_data_dir, day=OTHER_DAY, fragment_id=FRAGMENT_B_ID, folder_month="2026/05")
    prepared = prepare_day(OTHER_DAY)
    assert prepared["snapshot"]["inputs"] == []
    assert prepared["snapshot"]["complete"] is True

    pending = pending_digests()
    assert pending["pending"] == []
    assert [entry["attributed_day"] for entry in pending["misfiled"]] == [OTHER_DAY]


# ---------------------------------------------------------------------------
# C4: pending.writable matches prepare for an unreadable file in the day's folders
# ---------------------------------------------------------------------------


def _write_bad_fragment(data_dir: Path, *, day: str = DAY, seq: int = 2) -> Path:
    path = data_dir / "Journals" / day[:7].replace("-", "/") / f"life-index_{day}_{seq:03d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"---\nid: x\n---\n\xff\xfe bad bytes\n")
    return path


def test_pending_writable_matches_prepare_for_an_unreadable_fragment(
    isolated_data_dir: Path,
):
    """An unreadable file in the day's folders makes the day unwritable in both."""
    from tools.digest.show import show_digest

    _fragment(isolated_data_dir, day=DAY)
    bad = _write_bad_fragment(isolated_data_dir)
    bad_rel = rel_path(isolated_data_dir, bad)

    prepared = prepare_day(DAY)
    pending = pending_digests()
    entry = _by_date(pending["pending"])[DAY]
    assert prepared["snapshot"]["complete"] is False
    assert prepared["problems"] == [{"kind": "unreadable", "path": bad_rel, "detail": "not_utf8"}]
    assert entry["problems"] == prepared["problems"]
    assert entry["writable"] is False
    assert show_digest(date_text=DAY)["error"]["code"] == "E0906"


def test_pending_stale_entry_carries_the_unreadable_problem(isolated_data_dir: Path):
    """A digest day whose folder holds an unreadable file is reported, not certified."""
    from tools.digest.show import show_digest

    _fragment(isolated_data_dir, day=DAY)
    assert _write_digest(isolated_data_dir, day=DAY)["success"] is True
    bad = _write_bad_fragment(isolated_data_dir)
    bad_rel = rel_path(isolated_data_dir, bad)

    pending = pending_digests()
    entry = _by_date(pending["stale"])[DAY]
    assert entry["problems"] == [{"kind": "unreadable", "path": bad_rel, "detail": "not_utf8"}]
    assert entry["reasons"] == []
    assert pending["up_to_date_count"] == 0
    # The reader reports the same incompleteness (and no invented stale reason).
    shown = show_digest(date_text=DAY)
    assert shown["stale"] is False
    assert shown["stale_reasons"] == []
    assert shown["scan"]["sources"]["complete"] is False
    assert shown["scan"]["sources"]["unreadable_paths"] == [bad_rel]


# ---------------------------------------------------------------------------
# C5: an unattributable fragment is reported, never a traceback
# ---------------------------------------------------------------------------


def _write_unattributable(data_dir: Path) -> Path:
    """A fragment-shaped file with an impossible filename date and no date field."""
    path = data_dir / "Journals" / "2026" / "02" / "life-index_2026-02-30_001.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '---\nschema_version: 3\nkind: "fragment"\n' f'id: "{FRAGMENT_C_ID}"\n---\n\ntext\n',
        encoding="utf-8",
        newline="",
    )
    return path


def test_pending_reports_an_unattributable_fragment(isolated_data_dir: Path):
    """An impossible filename date is a reported scan problem, with and without a range."""
    bad = _write_unattributable(isolated_data_dir)
    bad_rel = rel_path(isolated_data_dir, bad)
    _fragment(isolated_data_dir, day=DAY)

    for window in (None, "2026-02-01..2026-02-28"):
        result = pending_digests(window)
        assert result["success"] is True, result
        assert result["scan"]["problems"] == [{"path": bad_rel}]
        assert result["scan"]["complete"] is False
        assert bad_rel in result["scan"]["unreadable_paths"]
    assert [entry["date"] for entry in pending_digests()["pending"]] == [DAY]
    assert pending_digests()["misfiled"] == []


def test_prepare_write_and_show_report_an_unattributable_fragment(isolated_data_dir: Path):
    """``prepare`` marks the day incomplete, ``write`` refuses, ``show`` reports it."""
    from tools.digest.show import show_digest

    # A digest written before the bad file appears stays readable afterwards.
    _fragment(isolated_data_dir, day="2026-02-28", fragment_id=FRAGMENT_A_ID)
    assert _write_digest(isolated_data_dir, day="2026-02-28")["success"] is True
    bad = _write_unattributable(isolated_data_dir)
    bad_rel = rel_path(isolated_data_dir, bad)

    prepared = prepare_day("2026-02-28")
    assert prepared["problems"] == [{"kind": "unattributable", "path": bad_rel}]
    assert prepared["snapshot"]["complete"] is False
    assert prepared["scan"]["problems"] == [{"kind": "unattributable", "path": bad_rel}]
    assert prepared["scan"]["complete"] is False

    payload = {
        "date": "2026-02-28",
        "body": "正文\n",
        "snapshot": {**prepared["snapshot"], "complete": True},
    }
    refused = write_digest(payload)
    assert refused["success"] is False
    assert refused["error"]["code"] == "E0900"
    assert refused["error"]["details"]["problems"] == [{"kind": "unattributable", "path": bad_rel}]

    shown = show_digest(date_text="2026-02-28")
    assert shown["success"] is True, shown
    assert shown["scan"]["sources"]["complete"] is False
    assert shown["scan"]["sources"]["problems"] == [{"kind": "unattributable", "path": bad_rel}]
    assert shown["stale"] is False
    assert show_digest(date_text="2026-02-27")["error"]["code"] == "E0906"


def test_pending_reports_unreadable_fragments(isolated_data_dir: Path):
    """An unreadable fragment is named, and the scan is explicitly incomplete."""
    month = isolated_data_dir / "Journals" / "2026" / "03"
    month.mkdir(parents=True, exist_ok=True)
    broken = month / f"life-index_{DAY}_001.md"
    broken.write_bytes(b"---\ndate: 2026-03-07\n---\n\n\xff\xfe\n")
    valid = _fragment(isolated_data_dir, day=OTHER_DAY, fragment_id=FRAGMENT_B_ID)

    result = pending_digests()
    assert result["scan"]["complete"] is False
    assert result["scan"]["unreadable_paths"] == [rel_path(isolated_data_dir, broken)]
    assert [entry["date"] for entry in result["pending"]] == [OTHER_DAY]
    assert result["scan"]["fragment_files_seen"] == 1
    assert valid.is_file()


def test_pending_reports_an_unreadable_digest(isolated_data_dir: Path):
    """A digest file that is not a day digest is reported, not guessed about."""
    _fragment(isolated_data_dir, day=DAY)
    target = isolated_data_dir / "Journals" / "2026" / "03" / f"digest_{DAY}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("---\n- one\n- two\n---\n\nnot a digest\n", encoding="utf-8", newline="")

    result = pending_digests()
    assert result["pending"] == []
    assert result["stale"] == []
    assert result["up_to_date_count"] == 0
    assert result["digest_problem_count"] == 1
    assert result["digest_problems"] == [
        {
            "date": DAY,
            "path": f"Journals/2026/03/digest_{DAY}.md",
            "problems": [{"kind": "unreadable_frontmatter"}],
        }
    ]


def test_pending_ignores_a_digest_without_a_day_in_its_name(isolated_data_dir: Path):
    """A ``digest_*.md`` that is not a day digest is not counted as one."""
    month = isolated_data_dir / "Journals" / "2026" / "03"
    month.mkdir(parents=True, exist_ok=True)
    non_day = month / "digest_2026-03.md"
    non_day.write_text("---\nkind: digest\n---\n\nmonthly\n", encoding="utf-8")
    _fragment(isolated_data_dir, day=DAY)

    result = pending_digests()
    assert result["scan"]["digest_files_seen"] == 0
    assert [entry["date"] for entry in result["pending"]] == [DAY]


# ---------------------------------------------------------------------------
# Refusals and read-only behaviour
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value", ["2026-03-01", "2026-03-01..", "..2026-03-01", "a..b", "2026-03-05..2026-03-01", ""]
)
def test_pending_refuses_a_bad_range(isolated_data_dir: Path, value: str):
    """``--range`` accepts only two inclusive calendar days in order."""
    result = pending_digests(value)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == "range"


def test_pending_refuses_a_bad_config(isolated_data_dir: Path):
    """A malformed day boundary refuses ``pending`` with ``E0003``."""
    config = get_config_file()
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('digest:\n  day_boundary: "2am"\n', encoding="utf-8")
    result = pending_digests()
    assert result["success"] is False
    assert result["error"]["code"] == "E0003"


def test_pending_creates_no_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """``pending`` on a missing data directory creates nothing."""
    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    result = pending_digests()
    assert result["success"] is True
    assert result["pending"] == []
    assert not data_dir.exists()


def test_pending_is_deterministic(isolated_data_dir: Path):
    """Two calls on an unchanged archive return the same answer."""
    _fragment(isolated_data_dir, day="2026-03-01")
    _fragment(isolated_data_dir, day="2026-03-05", fragment_id=FRAGMENT_B_ID)
    first = pending_digests()
    second = pending_digests()
    assert first["pending"] == second["pending"]
    assert first["current_day"] == second["current_day"]
