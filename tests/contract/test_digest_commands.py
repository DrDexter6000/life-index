"""Contract tests for the digest commands (``life-index digest ...``).

The commands are executed through their real CLI entry point
(``tools.digest.__main__``) and through the shared command functions, on an
isolated data directory. One end-to-end scenario pins the M1-fix2 folder
rule: a fragment buried in ``Journals/import/2026/04/`` is ``misfiled`` for
``pending``, excluded by ``prepare``, and never a permanent staleness for
``show`` — the three commands agree because they share one canonical-path
judgment.
"""

from __future__ import annotations

import json
import sys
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
from tools.digest.__main__ import main as digest_main
from tools.digest.prepare import prepare_day
from tools.digest.show import show_digest
from tools.digest.write import write_digest

DAY = "2026-04-01"
FRAGMENT_TEXT = "The meeting moved to Tuesday."
BURIED_FOLDER = "import/2026/04"


def _canonical_fragment(data_dir: Path, *, seq: int = 1, fragment_id: str = FRAGMENT_A_ID) -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=seq,
        content=fragment_content(fragment_id=fragment_id, wall=f"{DAY}T09:15:00", text=FRAGMENT_TEXT),
    )


def _buried_fragment(data_dir: Path, *, seq: int = 2, fragment_id: str = FRAGMENT_B_ID) -> Path:
    """A fragment sitting in ``Journals/import/2026/04/`` — extra folder prefix."""
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=seq,
        content=fragment_content(fragment_id=fragment_id, wall=f"{DAY}T10:30:00", text="buried"),
        folder_month=BURIED_FOLDER,
    )


def _write_day_digest(data_dir: Path, body: str) -> dict:
    prepared = prepare_day(DAY)
    result = write_digest(write_payload(prepared, body))
    assert result["success"] is True, result
    return result


def _run_cli(monkeypatch: pytest.MonkeyPatch, capsys, *argv: str) -> tuple[int, dict]:
    monkeypatch.setattr(sys, "argv", ["life-index digest", *argv])
    with pytest.raises(SystemExit) as exc_info:
        digest_main()
    payload = json.loads(capsys.readouterr().out)
    return exc_info.value.code, payload


# ---------------------------------------------------------------------------
# CLI: pending on a clean archive
# ---------------------------------------------------------------------------


def test_cli_pending_clean_archive(isolated_data_dir: Path, monkeypatch, capsys):
    _canonical_fragment(isolated_data_dir)
    code, payload = _run_cli(monkeypatch, capsys, "pending")

    # `pending` is a report: it succeeds (exit 0) even with pending work.
    assert code == 0
    assert payload["success"] is True
    assert [item["date"] for item in payload["pending"]] == [DAY]
    assert payload["misfiled"] == []
    assert payload["scan"]["complete"] is True


# ---------------------------------------------------------------------------
# M1-fix2 end to end: a buried fragment is misfiled, excluded and never stale
# ---------------------------------------------------------------------------


def test_buried_fragment_is_misfiled_and_excluded_without_a_digest(
    isolated_data_dir: Path,
):
    """No digest: ``pending`` lists the buried fragment and the day waits."""
    _buried_fragment(isolated_data_dir)

    pending = pytest.importorskip("tools.digest.pending")
    result = pending.pending_digests()

    assert result["success"] is True
    assert result["pending"] == []  # the day scan cannot see the buried fragment
    assert result["misfiled_count"] == 1
    entry = result["misfiled"][0]
    assert entry["attributed_day"] == DAY
    assert entry["folder_month"] == BURIED_FOLDER

    prepared = prepare_day(DAY)
    assert prepared["fragments"] == []
    assert prepared["inputs_total"] == 0


def test_buried_fragment_is_misfiled_never_stale_and_never_a_rewrite_blocker(
    isolated_data_dir: Path,
):
    """With a valid digest: not stale, and a rewrite stays possible."""
    _canonical_fragment(isolated_data_dir)
    first = _write_day_digest(
        isolated_data_dir, f"## The day\n\n{FRAGMENT_TEXT} {marker(FRAGMENT_A_ID)}\n"
    )
    buried = _buried_fragment(isolated_data_dir)

    from tools.digest.pending import pending_digests

    result = pending_digests()
    assert result["success"] is True
    assert result["pending"] == []
    assert result["stale"] == []
    assert result["up_to_date_count"] == 1
    assert result["misfiled_count"] == 1
    assert result["misfiled"][0]["path"] == rel_path(isolated_data_dir, buried)
    assert result["misfiled"][0]["covered_by_legacy_digest"] is None

    # prepare excludes the buried fragment from the day's reading material.
    prepared = prepare_day(DAY)
    assert [fragment["path"] for fragment in prepared["fragments"]] == [
        rel_path(isolated_data_dir, _canonical_fragment_path(isolated_data_dir))
    ]
    assert prepared["scan"]["complete"] is True

    # show does not report the buried fragment as an added input.
    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["stale"] is False
    assert shown["stale_reasons"] == []

    # A rewrite from the new snapshot still works, and stays non-stale.
    reprepared = prepare_day(DAY)
    rewritten = write_digest(
        write_payload(reprepared, f"## Rewritten\n\n{FRAGMENT_TEXT} {marker(FRAGMENT_A_ID)}\n")
    )
    assert rewritten["success"] is True, rewritten
    assert rewritten["revision"] == 2
    shown_after = show_digest(date_text=DAY)
    assert shown_after["stale"] is False
    assert shown_after["scan"]["sources"]["complete"] is True


def _canonical_fragment_path(data_dir: Path) -> Path:
    return data_dir / "Journals" / "2026" / "04" / f"life-index_{DAY}_001.md"


def test_cli_pending_reports_the_buried_fragment_as_misfiled(
    isolated_data_dir: Path, monkeypatch, capsys
):
    _canonical_fragment(isolated_data_dir)
    _buried_fragment(isolated_data_dir)

    code, payload = _run_cli(monkeypatch, capsys, "pending")

    assert payload["success"] is True
    assert payload["misfiled_count"] == 1
    assert payload["misfiled"][0]["folder_month"] == BURIED_FOLDER
    # The buried fragment is not the day's pending work either: the day's
    # pending entry counts only the canonically placed fragment.
    assert [item["date"] for item in payload["pending"]] == [DAY]
    assert payload["pending"][0]["fragment_count"] == 1


# ---------------------------------------------------------------------------
# CLI: the conflict-scan fail-closed rule of digest write (E0900)
# ---------------------------------------------------------------------------


def test_cli_write_refused_when_conflict_scan_is_incomplete(
    isolated_data_dir: Path, monkeypatch, capsys
):
    import tools.digest.prepare as prepare_module

    _canonical_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, f"## The day\n\n{FRAGMENT_TEXT} {marker(FRAGMENT_A_ID)}\n")
    payload_file = isolated_data_dir / "payload.json"
    payload_file.write_text(json.dumps(payload), encoding="utf-8")

    real_iter = prepare_module.iter_journal_files_of_kind
    locked_dir = isolated_data_dir / "Journals" / "locked"

    def flaky(journals_dir, kinds=(prepare_module.JournalFileKind.FRAGMENT,), unreadable=None):
        if prepare_module.JournalFileKind.DIGEST in frozenset(kinds):
            if unreadable is not None:
                unreadable.append(locked_dir)
            return iter(())
        return real_iter(journals_dir, kinds, unreadable)

    monkeypatch.setattr(prepare_module, "iter_journal_files_of_kind", flaky)

    code, result = _run_cli(
        monkeypatch, capsys, "write", "--data-file", str(payload_file)
    )

    assert code == 1
    assert result["success"] is False
    assert result["error"]["code"] == "E0900"
    assert result["error"]["details"]["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals/locked"]}
    ]
    assert list((isolated_data_dir / "Journals").rglob("digest_*.md")) == []
