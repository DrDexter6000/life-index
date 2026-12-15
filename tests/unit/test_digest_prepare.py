"""``digest prepare`` transaction-adjacent rules (M1-fix2).

The digest conflict scan walks the whole archive for the day's digest files.
When a directory cannot be listed, a misplaced digest may be hidden behind it
and reappear later, so the day's digest state is unknown: ``prepare`` reports
``conflict_scan_incomplete`` instead of pretending the day is free to write.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    fragment_content,
    rel_path,
    write_fragment,
)
from tools.digest.prepare import (
    DigestConflictScan,
    find_day_digest_conflicts,
    prepare_day,
    scan_day_digest_conflicts,
)

DAY = "2026-03-07"
FRAGMENT_TEXT = "The meeting moved to Tuesday."


def _one_fragment(data_dir: Path) -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text=FRAGMENT_TEXT
        ),
    )


def _patch_digest_walk_to_fail(monkeypatch: pytest.MonkeyPatch, locked_dir: Path) -> None:
    """Every digest-kind walk reports ``locked_dir`` unreadable and sees nothing."""
    import tools.digest.prepare as prepare_module

    real_iter = prepare_module.iter_journal_files_of_kind

    def flaky(journals_dir, kinds=(prepare_module.JournalFileKind.FRAGMENT,), unreadable=None):
        if prepare_module.JournalFileKind.DIGEST in frozenset(kinds):
            if unreadable is not None:
                unreadable.append(locked_dir)
            return iter(())
        return real_iter(journals_dir, kinds, unreadable)

    monkeypatch.setattr(prepare_module, "iter_journal_files_of_kind", flaky)


def test_prepare_fails_closed_when_the_conflict_walk_cannot_list(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """An unlistable directory hides digest state: unknown, never free to write."""
    _one_fragment(isolated_data_dir)
    locked_dir = isolated_data_dir / "Journals" / "locked"
    _patch_digest_walk_to_fail(monkeypatch, locked_dir)

    prepared = prepare_day(DAY)

    # The day's fragments scanned cleanly, but the day is never reported as
    # cleanly writable: the digest state itself is unknown.
    assert prepared["snapshot"]["complete"] is True
    assert prepared["existing"] is not None
    assert prepared["existing"]["id"] is None
    assert prepared["existing"]["revision"] is None
    assert prepared["existing"]["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals/locked"]},
    ]
    # The problem is named in the top-level problems too.
    assert prepared["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals/locked"]},
    ]
    # A half-usable digest is never a rewrite precondition.
    assert prepared["snapshot"]["existing"] is None
    # The conflict walk's unreadable path is merged into the scan report.
    assert prepared["scan"]["complete"] is False
    assert prepared["scan"]["unreadable_paths"] == ["Journals/locked"]


def test_prepare_reports_a_clean_day_when_the_conflict_walk_is_complete(
    isolated_data_dir: Path,
):
    """No unreadable directory and no digest file: the day stays free to write."""
    _one_fragment(isolated_data_dir)

    prepared = prepare_day(DAY)

    assert prepared["snapshot"]["complete"] is True
    assert prepared["existing"] is None
    assert prepared["snapshot"]["existing"] is None
    assert prepared["problems"] == []
    assert prepared["scan"] == {"complete": True, "unreadable_paths": [], "problems": []}


def test_existing_digest_gains_the_incomplete_problem_when_it_exists(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """A readable digest plus an unreadable directory: problems is non-empty."""
    _one_fragment(isolated_data_dir)
    from tools.digest.write import write_digest
    from tests.unit.digest_test_support import marker, write_payload

    prepared = prepare_day(DAY)
    body = f"## The day\n\n{FRAGMENT_TEXT} {marker(FRAGMENT_A_ID)}\n"
    written = write_digest(write_payload(prepared, body))
    assert written["success"] is True, written

    locked_dir = isolated_data_dir / "Journals" / "locked"
    _patch_digest_walk_to_fail(monkeypatch, locked_dir)
    reprepared = prepare_day(DAY)

    assert reprepared["existing"] is not None
    assert reprepared["existing"]["id"] == written["id"]
    # The stored digest's own problems are empty, so the only problem is the
    # incomplete conflict scan — and `snapshot.existing` is then None: the
    # unverified precondition must not be reused.
    assert reprepared["existing"]["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals/locked"]},
    ]
    assert reprepared["snapshot"]["existing"] is None


def test_find_day_digest_conflicts_delegates_to_the_scan(isolated_data_dir: Path):
    """The backward-compatible helper still reports placement conflicts."""
    from tools.digest.files import digest_metadata, render_digest

    _one_fragment(isolated_data_dir)
    misplaced_dir = isolated_data_dir / "Journals" / "2026" / "04"
    misplaced_dir.mkdir(parents=True, exist_ok=True)
    misplaced = misplaced_dir / f"digest_{DAY}.md"
    misplaced.write_bytes(
        render_digest(
            digest_metadata(
                day=DAY,
                digest_id="4444555566667777888899aaaabbbbcc",
                revision=1,
                day_boundary="00:00",
                inputs=[
                    {
                        "id": FRAGMENT_A_ID,
                        "path": rel_path(isolated_data_dir, _one_fragment_path(isolated_data_dir)),
                        "sha256": "0" * 64,
                    }
                ],
                written_by=None,
                written_at="2026-03-08T10:00:00+08:00",
            ),
            "Misplaced.\n",
        )
    )

    scan = scan_day_digest_conflicts(DAY)
    assert isinstance(scan, DigestConflictScan)
    assert scan.complete is True
    assert scan.unreadable_paths == ()
    assert [problem["kind"] for problem in scan.conflicts] == ["misplaced_digest"]

    # The list-only helper is exactly the scan's conflicts.
    assert find_day_digest_conflicts(DAY) == list(scan.conflicts)


def _one_fragment_path(data_dir: Path) -> Path:
    return data_dir / "Journals" / "2026" / "03" / f"life-index_{DAY}_001.md"


# ---------------------------------------------------------------------------
# M3 Slice A: the existing report carries the stored descriptive metadata
# ---------------------------------------------------------------------------


def test_existing_report_carries_the_stored_descriptive_fields(isolated_data_dir: Path):
    """``existing.descriptive`` is exactly what the digest stores, so a
    body-only rewrite can preserve the day's metadata instead of dropping it."""
    from tools.digest.write import write_digest
    from tests.unit.digest_test_support import marker, write_payload

    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    assert prepared["existing"] is None  # no digest yet: nothing to report

    payload = write_payload(prepared, f"## The day\n\n{FRAGMENT_TEXT} {marker(FRAGMENT_A_ID)}\n")
    payload.update({"title": "A kept title", "mood": ["calm"], "topic": ["work"]})
    assert write_digest(payload)["success"] is True

    reprepared = prepare_day(DAY)
    existing = reprepared["existing"]
    assert existing is not None
    assert existing["problems"] == []
    assert existing["descriptive"] == {
        "title": "A kept title",
        "mood": ["calm"],
        "topic": ["work"],
    }
    # The strict write precondition stays the {id, revision, file_sha256} triple.
    assert reprepared["snapshot"]["existing"] == {
        "id": existing["id"],
        "revision": existing["revision"],
        "file_sha256": existing["file_sha256"],
    }


def test_existing_report_descriptive_is_empty_without_a_digest(isolated_data_dir: Path):
    """The no-digest and unreadable-file reports carry an empty mapping."""
    _one_fragment(isolated_data_dir)
    from tools.digest.write import write_digest
    from tests.unit.digest_test_support import marker, write_payload

    # A digest exists, then its frontmatter is made unreadable.
    payload = write_payload(prepare_day(DAY), f"## The day\n\n{marker(FRAGMENT_A_ID)}\n")
    assert write_digest(payload)["success"] is True
    target = (
        isolated_data_dir / "Journals" / "2026" / "03" / f"digest_{DAY}.md"
    )
    target.write_bytes(b"\xff\xfe not utf-8")

    reprepared = prepare_day(DAY)
    existing = reprepared["existing"]
    assert existing is not None
    assert {"kind": "unreadable_file"} in [
        {key: problem[key] for key in ("kind",) if key in problem}
        for problem in existing["problems"]
    ]
    assert existing["descriptive"] == {}
