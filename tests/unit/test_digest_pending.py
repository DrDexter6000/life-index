"""``digest pending``: the archive-wide work list.

Contract row 45 plus the LEAD rulings B2 (missing / stale / misfiled, ``--range``,
the current day reported like any other day) and R4 from B2a.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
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
from tools.digest.files import digest_metadata, digest_path, render_digest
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
        content=(
            f'---\nschema_version: 3\nkind: "fragment"\nid: "not-a-valid-id"\n'
            f"date: {DAY}\n---\n\nbad id\n"
        ),
    )
    result = pending_digests()
    assert result["pending_count"] == 1
    entry = result["pending"][0]
    assert entry["writable"] is False
    assert [problem["kind"] for problem in entry["problems"]] == ["malformed_id"]


def test_a_day_with_only_an_idless_kind_fragment_is_not_pending(isolated_data_dir: Path):
    """A ``kind: fragment`` file without a usable id is not a raw fragment.

    ``is_new_form_fragment`` requires a non-empty ``id``, so a day whose only
    file carries ``kind: fragment`` but no ``id`` has no raw fragment and
    never enters ``pending``.
    """
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=f'---\nschema_version: 3\nkind: "fragment"\ndate: {DAY}\n---\n\nno id\n',
    )
    result = pending_digests()
    assert result["pending"] == []
    assert result["pending_count"] == 0


def test_a_structured_write_day_is_not_pending(isolated_data_dir: Path):
    """A day holding only a structured ``write`` journal never enters pending."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        # A structured write journal: an id but no ``kind`` field at all.
        content=(
            "---\nschema_version: 3\ntitle: A day at work\n"
            f"id: \"{FRAGMENT_A_ID}\"\ndate: {DAY}\ntopic: [work]\n---\n\n"
            "Structured journal body.\n"
        ),
    )
    result = pending_digests()
    assert result["pending"] == []
    assert result["pending_count"] == 0
    # The day is still material for an explicit prepare/write.
    prepared = prepare_day(DAY)
    assert prepared["inputs_total"] == 1
    assert prepared["snapshot"]["complete"] is True


def test_a_mixed_day_pends_on_its_raw_fragments(isolated_data_dir: Path):
    """A raw fragment + a structured ``write`` journal: one pending day.

    ``fragment_count`` stays the whole snapshot-input count (what ``prepare``
    reads for that day); ``raw_fragment_count`` counts the raw fragments only.
    """
    _fragment(isolated_data_dir, day=DAY)
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=2,
        content=(
            "---\nschema_version: 3\ntitle: Structured\n"
            f'id: "{FRAGMENT_B_ID}"\ndate: {DAY}\n---\n\n'
            "Structured journal body.\n"
        ),
    )
    result = pending_digests()
    assert result["pending_count"] == 1
    entry = result["pending"][0]
    assert entry["date"] == DAY
    assert entry["fragment_count"] == 2
    assert entry["raw_fragment_count"] == 1
    assert entry["writable"] is True


# ---------------------------------------------------------------------------
# M1A: misplaced and duplicate day digests are reported, never resolved
# ---------------------------------------------------------------------------


def _place_digest(data_dir: Path, *, day: str, folder_month: str) -> Path:
    """A syntactically valid day-digest file dropped in another month folder."""
    target = data_dir / "Journals" / folder_month / f"digest_{day}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "---\n"
        "schema_version: 3\n"
        f"date: {day}\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{FRAGMENT_C_ID}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        "inputs: []\n"
        f'written_at: "{day}T10:00:00+08:00"\n'
        "---\n\n"
        "body\n",
        encoding="utf-8",
        newline="",
    )
    return target


def test_a_misplaced_digest_is_a_reported_problem(isolated_data_dir: Path):
    """A day digest outside its canonical ``Journals/YYYY/MM/`` folder."""
    _fragment(isolated_data_dir, day=DAY)
    misplaced = _place_digest(isolated_data_dir, day=DAY, folder_month="2026/04")

    result = pending_digests()
    assert result["digest_problem_count"] == 1
    entry = result["digest_problems"][0]
    assert entry["date"] == DAY
    assert entry["path"] == rel_path(isolated_data_dir, misplaced)
    assert entry["problems"] == [
        {
            "kind": "misplaced_digest",
            "paths": [rel_path(isolated_data_dir, misplaced)],
            "expected": f"Journals/{DAY[:4]}/{DAY[5:7]}/digest_{DAY}.md",
        }
    ]
    # The day is undecidable: neither pending (a write would create a second
    # file for the day) nor stale.
    assert result["pending"] == []
    assert result["stale"] == []
    # The walk still saw the file.
    assert result["scan"]["digest_files_seen"] == 1


def test_duplicate_day_digests_are_reported_not_picked(isolated_data_dir: Path):
    """Two ``digest_YYYY-MM-DD.md`` files for one day are both named."""
    _fragment(isolated_data_dir, day=DAY)
    canonical = _place_digest(isolated_data_dir, day=DAY, folder_month=f"{DAY[:4]}/{DAY[5:7]}")
    misplaced = _place_digest(isolated_data_dir, day=DAY, folder_month="2026/04")

    result = pending_digests()
    assert result["digest_problem_count"] == 1
    entry = result["digest_problems"][0]
    assert entry["date"] == DAY
    assert entry["path"] == rel_path(isolated_data_dir, canonical)
    kinds = {problem["kind"] for problem in entry["problems"]}
    assert kinds == {"misplaced_digest", "duplicate_day_digest"}
    duplicate = next(p for p in entry["problems"] if p["kind"] == "duplicate_day_digest")
    assert duplicate["paths"] == [
        rel_path(isolated_data_dir, canonical),
        rel_path(isolated_data_dir, misplaced),
    ]
    assert result["pending"] == []
    assert result["stale"] == []


def test_a_duplicate_in_a_distant_month_is_still_reported(isolated_data_dir: Path):
    """A misplaced copy alone in the archive is reported for its own day."""
    _place_digest(isolated_data_dir, day=DAY, folder_month="2025/12")

    result = pending_digests()
    assert result["digest_problem_count"] == 1
    assert result["digest_problems"][0]["date"] == DAY


# ---------------------------------------------------------------------------
# M1A: a raw fragment covered by a legacy digest does not duplicate pending
# ---------------------------------------------------------------------------


def test_a_legacy_covered_fragment_does_not_trigger_pending(isolated_data_dir: Path):
    """The 2026-04-01T02:00 fragment of a legacy 04:00 digest stays covered.

    A valid legacy digest for ``D`` (``"04:00"``) already covered the
    ``00:00..03:59`` fragment of ``D+1`` under its own boundary, so
    ``pending`` must not open a duplicate day entry for ``D+1`` under the
    natural-day rule — and the legacy day itself stays ``up_to_date``.
    """
    from tools.digest.files import digest_metadata, digest_path, render_digest

    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-04-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_C_ID, wall="2026-04-01T02:00:00", text=FRAGMENT_TEXT
        ),
    )
    inputs = [
        {
            "id": FRAGMENT_C_ID,
            "path": rel_path(isolated_data_dir, fragment),
            "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
        }
    ]
    target = digest_path("2026-03-31")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(
        render_digest(
            digest_metadata(
                day="2026-03-31",
                digest_id="4444555566667777888899aaaabbbbcc",
                revision=1,
                day_boundary="04:00",
                inputs=inputs,
                written_by=None,
                written_at="2026-04-01T10:00:00+08:00",
            ),
            "Night notes.\n",
        )
    )

    result = pending_digests()
    assert result["success"] is True, result
    assert result["pending"] == []
    assert result["pending_count"] == 0
    assert result["up_to_date_count"] == 1
    assert result["stale"] == []
    # The fragment is not misfiled either: its folder is the legacy digest's
    # own cross-month window and its natural-day folder alike.
    assert result["misfiled"] == []


def test_a_misfiled_fragment_covered_by_a_legacy_digest_says_so(isolated_data_dir: Path):
    """A legacy window misfile is distinguished from a real misfile.

    The fragment is a date-only fragment of 2026-03-31 filed in 2026/04 —
    outside its natural-day folder — but the legacy ``04:00`` digest of
    2026-03-31 names it in ``inputs``, so ``covered_by_legacy_digest`` names
    that digest instead of a bare ``null``.
    """
    import hashlib as _hashlib

    from tools.digest.files import digest_metadata, digest_path, render_digest

    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-04-01",
        seq=1,
        content=(
            "---\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_C_ID}"\n'
            "date: 2026-03-31\n"
            "---\n\n"
            f"{FRAGMENT_TEXT}\n"
        ),
    )
    target = digest_path("2026-03-31")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(
        render_digest(
            digest_metadata(
                day="2026-03-31",
                digest_id="4444555566667777888899aaaabbbbcc",
                revision=1,
                day_boundary="04:00",
                inputs=[
                    {
                        "id": FRAGMENT_C_ID,
                        "path": rel_path(isolated_data_dir, fragment),
                        "sha256": _hashlib.sha256(fragment.read_bytes()).hexdigest(),
                    }
                ],
                written_by=None,
                written_at="2026-04-01T10:00:00+08:00",
            ),
            "Night notes.\n",
        )
    )

    result = pending_digests()
    assert result["success"] is True, result
    assert result["misfiled_count"] == 1
    entry = result["misfiled"][0]
    assert entry["attributed_day"] == "2026-03-31"
    assert entry["folder_month"] == "2026/04"
    assert entry["covered_by_legacy_digest"] == {
        "date": "2026-03-31",
        "day_boundary": "04:00",
        "rel_path": "Journals/2026/03/digest_2026-03-31.md",
    }
    # The legacy digest's staleness pass sees the fragment under 04:00 and
    # the day stays current.
    assert result["stale"] == []
    assert result["up_to_date_count"] == 1


def test_pending_current_day_is_reported_like_any_other(isolated_data_dir: Path):
    """Today is a pending day like any other; the tool adds no timing rule.

    The current day is computed by the same rule the tool uses (the natural
    day boundary "00:00", no shift), so the test holds at any wall-clock hour.
    """
    now = datetime.now().replace(microsecond=0)
    current_day = now.date().isoformat()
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
            "covered_by_legacy_digest": None,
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


def test_pending_ignores_a_bad_config(isolated_data_dir: Path):
    """A malformed leftover day-boundary setting is ignored, never an ``E0003``."""
    config = get_config_file()
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('digest:\n  day_boundary: "2am"\n', encoding="utf-8")
    _fragment(isolated_data_dir, day=DAY)
    result = pending_digests()
    assert result["success"] is True, result
    assert result["day_boundary"] == "00:00"
    assert result["pending_count"] == 1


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


# ---------------------------------------------------------------------------
# sol audit 1: strict legacy coverage — path AND id, re-attributed under the
# digest's own stored boundary
# ---------------------------------------------------------------------------


def _write_legacy_digest(
    data_dir: Path, *, day: str, fragment: Path, fragment_id: str
) -> Path:
    """A valid legacy ``04:00`` digest for ``day`` naming exactly one fragment."""
    target = digest_path(day)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(
        render_digest(
            digest_metadata(
                day=day,
                digest_id="4444555566667777888899aaaabbbbcc",
                revision=1,
                day_boundary="04:00",
                inputs=[
                    {
                        "id": fragment_id,
                        "path": rel_path(data_dir, fragment),
                        "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
                    }
                ],
                written_by=None,
                written_at=f"{day}T10:00:00+08:00",
            ),
            "Night notes.\n",
        )
    )
    return target


def test_a_legacy_covered_fragment_with_a_new_id_pends_again(isolated_data_dir: Path):
    """Coverage names the fragment by path AND id: a new id is a new record."""
    from tools.digest.files import digest_path

    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-04-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_C_ID, wall="2026-04-01T02:00:00", text=FRAGMENT_TEXT
        ),
    )
    _write_legacy_digest(
        isolated_data_dir, day="2026-03-31", fragment=fragment, fragment_id=FRAGMENT_C_ID
    )
    assert pending_digests()["pending"] == []

    # Same path, same time — but a different stored id.
    fragment.write_text(
        fragment_content(
            fragment_id=FRAGMENT_B_ID, wall="2026-04-01T02:00:00", text=FRAGMENT_TEXT
        ),
        encoding="utf-8",
        newline="",
    )
    assert digest_path("2026-03-31").exists()

    result = pending_digests()
    assert [entry["date"] for entry in result["pending"]] == ["2026-04-01"]
    assert result["misfiled"] == []


def test_a_legacy_covered_fragment_moved_out_of_the_legacy_day_pends_again(
    isolated_data_dir: Path,
):
    """The 02:00 fragment edited to 08:00 leaves the legacy digest's own day."""
    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-04-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_C_ID, wall="2026-04-01T02:00:00", text=FRAGMENT_TEXT
        ),
    )
    _write_legacy_digest(
        isolated_data_dir, day="2026-03-31", fragment=fragment, fragment_id=FRAGMENT_C_ID
    )
    assert pending_digests()["pending"] == []

    # Same path and id, but 08:00 now: re-attributed under 04:00 it lands on
    # 2026-04-01, not on the legacy digest's day.
    fragment.write_text(
        fragment_content(
            fragment_id=FRAGMENT_C_ID, wall="2026-04-01T08:00:00", text=FRAGMENT_TEXT
        ),
        encoding="utf-8",
        newline="",
    )

    result = pending_digests()
    assert [entry["date"] for entry in result["pending"]] == ["2026-04-01"]
    # The legacy digest no longer sees its named source under its own
    # boundary either: it turns stale (missing) instead of silently keeping
    # the moved fragment, and the fragment pends on its natural day.
    assert [entry["date"] for entry in result["stale"]] == ["2026-03-31"]
    assert [reason["kind"] for reason in result["stale"][0]["reasons"]] == ["missing"]
    assert result["misfiled"] == []


def test_an_orphaned_fragment_of_a_legacy_boundary_day_is_reported(isolated_data_dir: Path):
    """A new 02:00 fragment on a legacy-04:00 day is named, never silent.

    The day has a digest (so no pending entry) and the digest's own 04:00
    window excludes the 02:00 fragment (so no stale reason) — exactly the
    shape that used to vanish. It is reported in ``scan.problems`` and the
    scan answers ``complete: false``.
    """
    day = "2026-03-31"
    covered = write_fragment(
        isolated_data_dir,
        wall_day=day,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_C_ID, wall=f"{day}T09:00:00", text=FRAGMENT_TEXT
        ),
    )
    _write_legacy_digest(isolated_data_dir, day=day, fragment=covered, fragment_id=FRAGMENT_C_ID)
    clean = pending_digests()
    assert clean["scan"]["complete"] is True
    assert clean["scan"]["problems"] == []
    assert clean["up_to_date_count"] == 1

    orphan = write_fragment(
        isolated_data_dir,
        wall_day=day,
        seq=2,
        content=fragment_content(
            fragment_id=FRAGMENT_B_ID, wall=f"{day}T02:00:00", text=FRAGMENT_TEXT
        ),
    )

    result = pending_digests()
    assert result["pending"] == []  # the day has a digest
    problems = result["scan"]["problems"]
    assert [problem["kind"] for problem in problems] == ["orphaned_by_legacy_boundary"]
    assert problems[0]["path"] == rel_path(isolated_data_dir, orphan)
    assert problems[0]["date"] == day
    assert problems[0]["legacy_digest_date"] == day
    assert result["scan"]["complete"] is False
    # The day still evaluates under its own boundary; the orphan is the
    # scan-level report that keeps the fragment from disappearing silently.
    assert result["stale"] == []
    assert result["up_to_date_count"] == 1


# ---------------------------------------------------------------------------
# sol audit 4: a digest filename with an impossible calendar date
# ---------------------------------------------------------------------------


def test_a_digest_with_an_impossible_filename_date_is_reported(isolated_data_dir: Path):
    """``digest_2026-02-30.md`` is a digest problem, not a crash."""
    bad = isolated_data_dir / "Journals" / "2026" / "02" / "digest_2026-02-30.md"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text(
        "---\n"
        "schema_version: 3\n"
        "date: 2026-02-30\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{FRAGMENT_C_ID}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        "inputs: []\n"
        'written_at: "2026-03-01T10:00:00+08:00"\n'
        "---\n\n"
        "body\n",
        encoding="utf-8",
        newline="",
    )
    _fragment(isolated_data_dir, day=DAY)

    result = pending_digests()
    assert result["success"] is True, result
    assert result["digest_problem_count"] == 1
    entry = result["digest_problems"][0]
    assert entry["date"] == "2026-02-30"
    assert entry["path"] == "Journals/2026/02/digest_2026-02-30.md"
    assert entry["problems"] == [
        {
            "kind": "invalid_digest_filename_date",
            "path": "Journals/2026/02/digest_2026-02-30.md",
            "filename_date": "2026-02-30",
        }
    ]
    # Every other day is still scanned cleanly.
    assert [item["date"] for item in result["pending"]] == [DAY]
    assert result["misfiled"] == []
    assert result["stale"] == []
    assert result["scan"]["digest_files_seen"] == 1


# ---------------------------------------------------------------------------
# sol audit 5: a fragment in a nested subfolder of the month folder is
# excluded by prepare AND reported misfiled by pending — both agree
# ---------------------------------------------------------------------------


def test_a_nested_fragment_is_excluded_and_reported_misfiled(isolated_data_dir: Path):
    """``Journals/2026/03/import/`` is not the day's canonical month folder."""
    nested = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text=FRAGMENT_TEXT
        ),
        folder_month=f"{DAY[:7].replace('-', '/')}/import",
    )
    prepared = prepare_day(DAY)
    assert prepared["fragments"] == []
    assert prepared["inputs_total"] == 0
    assert prepared["snapshot"]["inputs"] == []

    result = pending_digests()
    assert result["misfiled_count"] == 1
    entry = result["misfiled"][0]
    assert entry["path"] == rel_path(isolated_data_dir, nested)
    assert entry["attributed_day"] == DAY
    assert result["pending"] == []
    assert result["scan"]["fragment_files_seen"] == 1


# ---------------------------------------------------------------------------
# sol audit 6: a kind: fragment file without a usable id is never silent
# ---------------------------------------------------------------------------


def test_an_idless_kind_fragment_is_a_reported_scan_problem(isolated_data_dir: Path):
    """A ``kind: fragment`` file without an ``id`` is named in scan.problems."""
    broken = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=f'---\nschema_version: 3\nkind: "fragment"\ndate: {DAY}\n---\n\nno id\n',
    )
    result = pending_digests()
    assert result["pending"] == []
    assert result["scan"]["problems"] == [
        {
            "kind": "raw_fragment_invalid_id",
            "path": rel_path(isolated_data_dir, broken),
            "reason": "missing",
        }
    ]
    assert result["scan"]["complete"] is False


def test_a_malformed_id_kind_fragment_is_a_reported_scan_problem(isolated_data_dir: Path):
    """A blank or malformed id on a ``kind: fragment`` file is named too."""
    broken = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\nschema_version: 3\nkind: \"fragment\"\nid: \"   \"\n"
            f"date: {DAY}\n---\n\nblank id\n"
        ),
    )
    result = pending_digests()
    assert result["scan"]["problems"] == [
        {
            "kind": "raw_fragment_invalid_id",
            "path": rel_path(isolated_data_dir, broken),
            "reason": "missing",
        }
    ]
    assert result["scan"]["complete"] is False
