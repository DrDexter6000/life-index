"""Slice 2 unit tests: unified cross-kind candidate pool and ``digest candidates``.

Everything runs against per-test sandbox data directories (the session
fixture sets ``LIFE_INDEX_DATA_DIR``); the real user data directory is never
touched. Digest files are rendered with the public stored-form helpers, and
fragment bytes are written by hand so the fingerprints stay known.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    FRAGMENT_B_ID,
    fragment_content,
    write_fragment,
)
from tools.digest.__main__ import main as digest_main
from tools.digest.candidates import (
    build_related_candidate_pool,
    candidates_all_missing,
    candidates_for_date,
    candidates_for_draft,
)
from tools.digest.files import (
    digest_metadata,
    digest_path,
    read_digest_file,
    render_digest,
)
from tools.lib.entry_id import new_entry_id
from tools.lib.metadata_cache import init_metadata_cache, parse_and_cache_journal
from tools.lib.paths import get_metadata_db_path
from tools.write_journal.__main__ import _project_compact_write_result
from tools.write_journal.confirmation import (
    _build_approval_summary,
    _read_confirmation_candidate_snapshot,
)
from tools.write_journal.core import write_journal

DAY = "2026-03-07"
DAY2 = "2026-03-10"
OLD_DAY = "2026-01-05"
WRITTEN_BY = {"persona": "host-agent", "harness": "harness", "model": "model"}
DIGEST_DESCRIPTIVE = {
    "title": "熵之日",
    "abstract": "关于熵与秩序的一天",
    "tags": ["熵"],
    "topic": ["think"],
}


# ---------------------------------------------------------------------------
# File builders (sandbox only)
# ---------------------------------------------------------------------------


def _fragment(data_dir: Path, *, day: str, seq: int, fragment_id: str) -> Path:
    return write_fragment(
        data_dir,
        wall_day=day,
        seq=seq,
        content=fragment_content(fragment_id=fragment_id, wall=f"{day}T09:15:00", text="原话。"),
    )


def _fragment_input(data_dir: Path, fragment: Path, fragment_id: str) -> dict[str, str]:
    import hashlib

    return {
        "id": fragment_id,
        "path": fragment.relative_to(data_dir).as_posix(),
        "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
    }


def _write_journal_file(
    data_dir: Path,
    *,
    day: str,
    seq: int,
    title: str = "",
    tags: list[str] | None = None,
    topic: list[str] | None = None,
    abstract: str = "",
) -> Path:
    """A structured ``write`` journal (no ``kind`` field, so entry_kind journal)."""
    month = day[:7].replace("-", "/")
    path = data_dir / "Journals" / month / f"life-index_{day}_{seq:03d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", "schema_version: 3", f'date: "{day}T10:00:00+08:00"']
    if title:
        lines.append(f'title: "{title}"')
    if tags:
        lines.append("tags: [" + ", ".join(f'"{tag}"' for tag in tags) + "]")
    if topic:
        lines.append("topic: [" + ", ".join(f'"{item}"' for item in topic) + "]")
    if abstract:
        lines.append(f'abstract: "{abstract}"')
    lines.append("---")
    path.write_text("\n".join(lines) + "\n\n结构化日记正文。\n", encoding="utf-8", newline="")
    return path


def _write_digest_file(
    data_dir: Path,
    day: str,
    *,
    inputs: list[dict[str, str]] | None = None,
    day_boundary: str = "00:00",
    descriptive: dict[str, Any] | None = None,
    related_entries: list[str] | None = None,
    body: str = "一天的叙述。",
) -> str:
    """Render one digest file with the public stored form; return its rel_path."""
    metadata = digest_metadata(
        day=day,
        digest_id=new_entry_id(),
        revision=1,
        day_boundary=day_boundary,
        inputs=inputs or [],
        written_by=WRITTEN_BY if descriptive else None,
        written_at=f"{day}T23:00:00+00:00",
        descriptive=descriptive,
        related_entries=related_entries,
    )
    path = digest_path(day, journals_dir=data_dir / "Journals")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render_digest(metadata, body))
    return path.relative_to(data_dir).as_posix()


def _pool_rel_paths(pool: list[dict[str, Any]]) -> list[str]:
    return [str(entry.get("rel_path")) for entry in pool]


def _run_digest_cli(
    argv: list[str], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> tuple[int, dict[str, Any]]:
    # Invoking tools.digest.__main__.main() directly: argv[1:] is already
    # inside the digest group, so no leading "digest" token.
    monkeypatch.setattr(sys, "argv", ["life-index digest", *argv])
    with pytest.raises(SystemExit) as excinfo:
        digest_main()
    captured = capsys.readouterr()
    return excinfo.value.code, json.loads(captured.out)


# ---------------------------------------------------------------------------
# Pool assembly: folding, coexistence, read-only guarantees
# ---------------------------------------------------------------------------


def test_pool_folds_covered_fragment_and_keeps_same_day_write_journal(
    isolated_data_dir: Path,
) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    journal = _write_journal_file(
        isolated_data_dir, day=DAY, seq=2, title="同日结构化日记", tags=["熵"]
    )
    digest_rel = _write_digest_file(
        isolated_data_dir,
        DAY,
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        descriptive=dict(DIGEST_DESCRIPTIVE),
    )

    pool, diagnostics = build_related_candidate_pool()

    # The covered raw fragment is folded; the same-day structured write
    # journal coexists with the digest; the digest itself enters the pool.
    assert _pool_rel_paths(pool) == [journal.relative_to(isolated_data_dir).as_posix(), digest_rel]
    digest_entry = next(entry for entry in pool if entry["rel_path"] == digest_rel)
    assert digest_entry["entry_kind"] == "digest"
    assert digest_entry["title"] == DIGEST_DESCRIPTIVE["title"]
    assert digest_entry["tags"] == DIGEST_DESCRIPTIVE["tags"]
    assert digest_entry["related_entries"] == []
    journal_entry = next(entry for entry in pool if entry["entry_kind"] == "journal")
    assert journal_entry["title"] == "同日结构化日记"
    assert diagnostics["digest_scan_complete"] is True
    assert diagnostics["digest_skipped"] == []
    assert diagnostics["pool_counts"] == {
        "journals": 1,
        "fragments": 0,
        "digests": 1,
        "folded_fragments": 1,
    }


def test_uncovered_and_modified_fragments_stay_discoverable(isolated_data_dir: Path) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    _write_digest_file(
        isolated_data_dir,
        DAY,
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        descriptive=dict(DIGEST_DESCRIPTIVE),
    )
    later = _fragment(isolated_data_dir, day=DAY2, seq=1, fragment_id=FRAGMENT_B_ID)

    pool, diagnostics = build_related_candidate_pool()
    assert later.relative_to(isolated_data_dir).as_posix() in _pool_rel_paths(pool)
    assert diagnostics["pool_counts"]["fragments"] == 1

    # Editing the fragment's id after the digest was written leaves that
    # digest's coverage: the same path becomes uncovered work again.
    rewritten = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_B_ID)
    assert rewritten == fragment
    pool, diagnostics = build_related_candidate_pool()
    assert fragment.relative_to(isolated_data_dir).as_posix() in _pool_rel_paths(pool)
    assert diagnostics["pool_counts"]["folded_fragments"] == 0


def test_legacy_boundary_digest_folds_cross_month_fragment(isolated_data_dir: Path) -> None:
    # 02:00 on 2026-03-01 attributes to 2026-02-28 under the legacy 04:00
    # boundary, and the fragment's folder (2026/03) is inside that day's
    # cross-month window — so the legacy digest strictly covers it.
    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-03-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall="2026-03-01T02:00:00", text="原话。"
        ),
    )
    digest_rel = _write_digest_file(
        isolated_data_dir,
        "2026-02-28",
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        day_boundary="04:00",
    )

    pool, diagnostics = build_related_candidate_pool()

    assert _pool_rel_paths(pool) == [digest_rel]
    assert diagnostics["pool_counts"] == {
        "journals": 0,
        "fragments": 0,
        "digests": 1,
        "folded_fragments": 1,
    }


def test_pool_is_readonly_and_never_creates_the_cache_db(isolated_data_dir: Path) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    _write_digest_file(
        isolated_data_dir,
        DAY,
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        descriptive=dict(DIGEST_DESCRIPTIVE),
    )
    assert not get_metadata_db_path().exists()

    pool, _diagnostics = build_related_candidate_pool()

    assert pool  # the digest entry is there via the read-only admission scan
    assert not get_metadata_db_path().exists()
    assert list(isolated_data_dir.rglob("*.db")) == []


def test_pool_uses_caller_metadata_entries_and_defaults_to_journal(
    isolated_data_dir: Path,
) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    digest_rel = _write_digest_file(
        isolated_data_dir,
        DAY,
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        descriptive=dict(DIGEST_DESCRIPTIVE),
    )
    fragment_rel = fragment.relative_to(isolated_data_dir).as_posix()
    entries = [
        {"rel_path": fragment_rel, "entry_kind": "fragment"},
        # A legacy dict without entry_kind reads as a journal and is kept.
        {"rel_path": "Journals/2026/01/legacy.md", "title": "无种类条目"},
    ]

    pool, diagnostics = build_related_candidate_pool(metadata_entries=entries)

    assert _pool_rel_paths(pool) == ["Journals/2026/01/legacy.md", digest_rel]
    assert diagnostics["pool_counts"]["folded_fragments"] == 1
    assert diagnostics["pool_counts"]["journals"] == 1


def test_pool_reads_cache_rows_when_the_db_exists(isolated_data_dir: Path) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    conn = init_metadata_cache()
    try:
        assert parse_and_cache_journal(conn, fragment) is not None
    finally:
        conn.close()

    pool, diagnostics = build_related_candidate_pool()
    assert diagnostics["pool_counts"]["fragments"] == 1

    _write_digest_file(
        isolated_data_dir,
        DAY,
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        descriptive=dict(DIGEST_DESCRIPTIVE),
    )
    pool, diagnostics = build_related_candidate_pool()
    # Folding still runs on the live files even when rows come from the cache.
    assert diagnostics["pool_counts"]["folded_fragments"] == 1
    assert diagnostics["pool_counts"]["digests"] == 1


# ---------------------------------------------------------------------------
# ``digest candidates --date``
# ---------------------------------------------------------------------------


def test_candidates_for_date_envelope_and_exclusions(isolated_data_dir: Path) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    linked = _write_journal_file(
        isolated_data_dir, day=OLD_DAY, seq=1, title="已链接日志", tags=["熵"]
    )
    fresh = _write_journal_file(
        isolated_data_dir, day="2026-01-06", seq=1, title="熵与秩序", tags=["熵"]
    )
    linked_rel = linked.relative_to(isolated_data_dir).as_posix()
    digest_rel = _write_digest_file(
        isolated_data_dir,
        DAY,
        inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)],
        descriptive=dict(DIGEST_DESCRIPTIVE),
        related_entries=[linked_rel],
    )
    stored = read_digest_file(digest_path(DAY, journals_dir=isolated_data_dir / "Journals"))

    envelope = candidates_for_date(DAY, limit=8)

    assert envelope["success"] is True
    expected_keys = {
        "mode",
        "date",
        "id",
        "revision",
        "file_sha256",
        "rel_path",
        "title",
        "existing_related_entries",
        "evidence_status",
        "candidates",
        "scan",
        "pool_counts",
    }
    assert expected_keys <= set(envelope)
    assert envelope["mode"] == "date"
    assert envelope["id"] == stored.id
    assert envelope["revision"] == stored.revision
    assert envelope["file_sha256"] == stored.file_sha256
    assert envelope["rel_path"] == digest_rel
    assert envelope["title"] == DIGEST_DESCRIPTIVE["title"]
    assert envelope["existing_related_entries"] == [linked_rel]
    assert envelope["evidence_status"] == "ok"
    candidate_paths = [candidate["rel_path"] for candidate in envelope["candidates"]]
    # Excludes itself, its stored related_entries and its own covered raw
    # fragment; the other thematically-matching journal is recommended.
    assert candidate_paths == [fresh.relative_to(isolated_data_dir).as_posix()]
    assert envelope["candidates"][0]["entry_kind"] == "journal"
    assert envelope["scan"] == {"complete": True, "unreadable_paths": []}
    assert envelope["pool_counts"] == {
        "journals": 2,
        "fragments": 0,
        "digests": 1,
        "folded_fragments": 1,
    }


def test_candidates_for_date_legacy_digest_reports_insufficient_metadata(
    isolated_data_dir: Path,
) -> None:
    fragment = _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    _write_digest_file(
        isolated_data_dir, DAY, inputs=[_fragment_input(isolated_data_dir, fragment, FRAGMENT_A_ID)]
    )
    _write_journal_file(isolated_data_dir, day=OLD_DAY, seq=1, title="别的记录", tags=["杂项"])

    envelope = candidates_for_date(DAY, limit=8)

    assert envelope["success"] is True
    assert envelope["evidence_status"] == "insufficient_metadata"
    assert envelope["candidates"] == []
    assert envelope["title"] == ""


def test_candidates_for_date_missing_broken_and_conflicted(isolated_data_dir: Path) -> None:
    missing = candidates_for_date(DAY, limit=8)
    assert missing["success"] is False
    assert missing["error"]["code"] == "E0906"

    # An invalid digest file (readable but problem-bearing) is E0905, named.
    broken_path = digest_path(DAY, journals_dir=isolated_data_dir / "Journals")
    broken_path.parent.mkdir(parents=True, exist_ok=True)
    broken_path.write_bytes(b'---\nkind: "digest"\n---\n\nbroken\n')
    invalid = candidates_for_date(DAY, limit=8)
    assert invalid["success"] is False
    assert invalid["error"]["code"] == "E0905"
    assert invalid["error"]["details"]["skipped"][0]["reason"] == "invalid_digest"

    # A misplaced second file claiming the same day conflicts the day: E0905.
    broken_path.unlink()
    _write_digest_file(isolated_data_dir, DAY, descriptive=dict(DIGEST_DESCRIPTIVE))
    conflicted = digest_path(DAY, journals_dir=isolated_data_dir / "Journals")
    conflicted_data = conflicted.read_bytes()
    stray = isolated_data_dir / "Journals" / "2026" / "04" / f"digest_{DAY}.md"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(conflicted_data)
    conflict = candidates_for_date(DAY, limit=8)
    assert conflict["success"] is False
    assert conflict["error"]["code"] == "E0905"


def test_candidates_for_draft_excludes_own_date_fragments(isolated_data_dir: Path) -> None:
    _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    digest_rel = _write_digest_file(
        isolated_data_dir, OLD_DAY, descriptive={"title": "熵的秩序", "tags": ["熵"]}
    )

    envelope = candidates_for_draft(
        {
            "date": DAY,
            "title": "新的摘要",
            "abstract": "关于熵",
            "tags": ["熵"],
            "topic": ["think"],
        },
        limit=8,
    )

    assert envelope["success"] is True
    assert envelope["mode"] == "draft"
    assert envelope["date"] == DAY
    assert envelope["evidence_status"] == "ok"
    # The raw fragment attributed to the draft's own day is excluded (it will
    # be covered once the digest is written); the older digest is recommended.
    assert [candidate["rel_path"] for candidate in envelope["candidates"]] == [digest_rel]
    assert envelope["candidates"][0]["entry_kind"] == "digest"


def test_candidates_for_draft_validates_payload(isolated_data_dir: Path) -> None:
    missing_date = candidates_for_draft({"tags": ["熵"]}, limit=8)
    assert missing_date["success"] is False
    assert missing_date["error"]["code"] == "E0001"

    impossible = candidates_for_draft({"date": "2026-02-30"}, limit=8)
    assert impossible["success"] is False
    assert impossible["error"]["code"] == "E0001"

    not_an_object = candidates_for_draft(["2026-03-07"], limit=8)
    assert not_an_object["success"] is False
    assert not_an_object["error"]["code"] == "E0001"


# ---------------------------------------------------------------------------
# ``digest candidates --all-missing``
# ---------------------------------------------------------------------------


def test_candidates_all_missing_compact_items_and_skipped(isolated_data_dir: Path) -> None:
    linked = _write_journal_file(isolated_data_dir, day=OLD_DAY, seq=1, title="已链接", tags=["熵"])
    linked_rel = linked.relative_to(isolated_data_dir).as_posix()
    linked_digest_rel = _write_digest_file(
        isolated_data_dir,
        DAY,
        descriptive=dict(DIGEST_DESCRIPTIVE),
        related_entries=[linked_rel],
    )
    missing_digest_rel = _write_digest_file(
        isolated_data_dir,
        DAY2,
        descriptive={"title": "未链接之日", "tags": ["熵"]},
    )
    broken_path = digest_path("2026-03-09", journals_dir=isolated_data_dir / "Journals")
    broken_path.parent.mkdir(parents=True, exist_ok=True)
    broken_path.write_bytes(b'---\nkind: "digest"\n---\n\nbroken\n')

    envelope = candidates_all_missing(limit=8)

    assert envelope["success"] is True
    assert envelope["mode"] == "all_missing"
    assert envelope["total_admitted_digests"] == 2
    assert envelope["missing_count"] == 1
    assert [item["rel_path"] for item in envelope["items"]] == [missing_digest_rel]
    item = envelope["items"][0]
    assert set(item) == {
        "date",
        "rel_path",
        "id",
        "revision",
        "file_sha256",
        "title",
        "abstract",
        "existing_related_entries",
        "evidence_status",
        "candidates",
    }
    assert item["date"] == DAY2
    assert item["existing_related_entries"] == []
    assert item["evidence_status"] == "ok"
    # Compact items never carry body bytes or the full inputs list.
    assert "body" not in item
    assert "inputs" not in item
    assert item["title"] == "未链接之日"
    # The digest excludes itself; another day's digest is a legal candidate.
    assert all(candidate["rel_path"] != missing_digest_rel for candidate in item["candidates"])
    assert linked_digest_rel not in [item2["rel_path"] for item2 in envelope["items"]]
    # The corrupt digest is reported, never silently dropped.
    assert {
        "path": "Journals/2026/03/digest_2026-03-09.md",
        "reason": "invalid_digest",
    } in envelope["skipped"]
    assert envelope["scan"]["complete"] is True

    limited = candidates_all_missing(limit=1)
    assert limited["missing_count"] == 1
    assert len(limited["items"][0]["candidates"]) <= 1


def test_candidates_all_missing_on_empty_archive(isolated_data_dir: Path) -> None:
    envelope = candidates_all_missing(limit=8)
    assert envelope["success"] is True
    assert envelope["items"] == []
    assert envelope["missing_count"] == 0
    assert envelope["total_admitted_digests"] == 0
    assert envelope["skipped"] == []
    assert envelope["scan"] == {"complete": True, "unreadable_paths": []}
    assert envelope["pool_counts"] == {
        "journals": 0,
        "fragments": 0,
        "digests": 0,
        "folded_fragments": 0,
    }


# ---------------------------------------------------------------------------
# CLI surface (in-process): mode flags, limit bounds, payload loading
# ---------------------------------------------------------------------------


def test_cli_all_missing_succeeds_on_empty_archive(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    code, envelope = _run_digest_cli(["candidates", "--all-missing"], capsys, monkeypatch)
    assert code == 0
    assert envelope["success"] is True
    assert envelope["mode"] == "all_missing"


def test_cli_requires_exactly_one_mode_flag(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    code, envelope = _run_digest_cli(["candidates"], capsys, monkeypatch)
    assert code == 1
    assert envelope["error"]["code"] == "E0001"

    code, envelope = _run_digest_cli(
        ["candidates", "--all-missing", "--date", DAY], capsys, monkeypatch
    )
    assert code == 1
    assert envelope["error"]["code"] == "E0001"
    assert sorted(envelope["error"]["details"]["selected"]) == ["--all-missing", "--date"]


def test_cli_rejects_out_of_range_limit(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    code, envelope = _run_digest_cli(
        ["candidates", "--all-missing", "--limit", "0"], capsys, monkeypatch
    )
    assert code == 1
    assert envelope["error"]["code"] == "E0001"

    code, envelope = _run_digest_cli(
        ["candidates", "--all-missing", "--limit", "51"], capsys, monkeypatch
    )
    assert code == 1
    assert envelope["error"]["code"] == "E0001"


def test_cli_draft_payload_from_file_and_missing_file(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    payload_path = isolated_data_dir / "draft.json"
    payload_path.write_text(
        json.dumps({"date": DAY, "tags": ["熵"]}, ensure_ascii=False), encoding="utf-8"
    )
    code, envelope = _run_digest_cli(
        ["candidates", "--data-file", str(payload_path)], capsys, monkeypatch
    )
    assert code == 0
    assert envelope["success"] is True
    assert envelope["mode"] == "draft"
    assert envelope["evidence_status"] == "ok"

    code, envelope = _run_digest_cli(
        ["candidates", "--data-file", str(isolated_data_dir / "nope.json")], capsys, monkeypatch
    )
    assert code == 1
    assert envelope["error"]["code"] == "E0100"


def test_cli_draft_payload_from_stdin(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.digest import __main__ as digest_cli

    _fragment(isolated_data_dir, day=DAY, seq=1, fragment_id=FRAGMENT_A_ID)
    monkeypatch.setattr(
        digest_cli, "read_stdin_utf8", lambda: json.dumps({"date": DAY, "tags": ["熵"]})
    )
    code, envelope = _run_digest_cli(["candidates", "--data", "-"], capsys, monkeypatch)
    assert code == 0
    assert envelope["success"] is True
    assert envelope["mode"] == "draft"


# ---------------------------------------------------------------------------
# ``write`` / ``write --dry-run`` / ``write --compact`` integration
# ---------------------------------------------------------------------------


def _seed_entropy_archive(data_dir: Path) -> str:
    """An old entropy journal + one admitted digest; returns the digest rel_path."""
    _write_journal_file(
        data_dir, day=OLD_DAY, seq=1, title="熵与秩序", tags=["熵"], topic=["think"]
    )
    conn = init_metadata_cache()
    try:
        for path in sorted((data_dir / "Journals").rglob("life-index_*.md")):
            parse_and_cache_journal(conn, path)
    finally:
        conn.close()
    return _write_digest_file(
        data_dir,
        "2026-02-10",
        descriptive={
            "title": "熵的秩序",
            "abstract": "熵的讨论与记录",
            "tags": ["熵"],
            "topic": ["think"],
        },
    )


_WRITE_PAYLOAD: dict[str, Any] = {
    "date": "2026-04-20",
    "title": "低熵体的思考",
    "content": "今天想到了低熵体。",
    "tags": ["低熵体"],
    "topic": ["think"],
    "location": "Testville",
    "weather": "Sunny 25°C",
}


def test_write_recommends_admitted_digests_with_entry_kind(isolated_data_dir: Path) -> None:
    digest_rel = _seed_entropy_archive(isolated_data_dir)

    result = write_journal(dict(_WRITE_PAYLOAD), dry_run=True)

    assert result["success"] is True, result.get("error")
    candidates = result["related_candidates"]
    assert candidates, "the write should recommend the historical digest and journal"
    assert candidates[0]["rel_path"] == digest_rel
    assert candidates[0]["entry_kind"] == "digest"
    assert any(
        reason["type"] == "lexical_overlap" for reason in candidates[0]["reasons"]
    ), "the cross-month recommendation must use the title/tags lexical evidence"
    assert any(
        candidate["entry_kind"] == "journal"
        for candidate in candidates[1:]
        if candidate["rel_path"].endswith("_001.md")
    )
    # A preview commits nothing, so its payload never claims persistence.
    assert result["confirmation"]["persisted"] is False


def test_write_compact_projection_preserves_entry_kind(isolated_data_dir: Path) -> None:
    _seed_entropy_archive(isolated_data_dir)

    result = write_journal(dict(_WRITE_PAYLOAD), dry_run=True)
    compact = _project_compact_write_result(result, dry_run=True)

    assert compact is not result
    compact_items = compact["related_candidates"]
    allowed_keys = {
        "candidate_id",
        "rel_path",
        "title",
        "display_label",
        "date",
        "entry_kind",
        "match_reason",
    }
    assert all(set(item) <= allowed_keys for item in compact_items)
    assert compact_items[0]["entry_kind"] == "digest"
    assert compact["dry_run"] is True
    assert "content_preview" in compact


def test_write_persists_confirmation_snapshot_with_entry_kind(isolated_data_dir: Path) -> None:
    _seed_entropy_archive(isolated_data_dir)

    result = write_journal(dict(_WRITE_PAYLOAD))

    assert result["success"] is True, result.get("error")
    journal_path = Path(result["journal_path"])
    snapshot = _read_confirmation_candidate_snapshot(journal_path)
    assert snapshot is not None
    digest_rows = [row for row in snapshot if row["rel_path"].startswith("Journals/2026/02/")]
    assert digest_rows and digest_rows[0]["entry_kind"] == "digest"

    summary = _build_approval_summary(approved_candidates=snapshot, rejected_candidates=[])
    assert summary["approved"][0]["entry_kind"] == "digest"
    assert summary["rejected"] == []
