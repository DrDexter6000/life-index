"""``verify``'s steward check (§5.2) and the audit revisions detector (§5.3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.steward_test_support import (
    EMPTY_SECTIONS,
    ITEM_A,
    fragment,
    marker_line,
    steward_text,
)
from tools.steward.files import (
    steward_body_region,
    steward_metadata,
    steward_path,
    render_steward,
)
from tools.verify.core import run_verify
from tools.maintenance.audit import _detect_revisions


def _write_stored(body_text: str, *, revision: int = 1) -> bytes:
    raw = render_steward(
        steward_metadata(
            revision=revision,
            written_at="2026-12-11T09:30:00+08:00",
            body_region=steward_body_region(body_text),
        ),
        body_text,
    )
    steward_path().write_bytes(raw)
    return raw


def _check(result: dict, name: str) -> dict:
    return next(check for check in result["checks"] if check["name"] == name)


def test_verify_passes_without_a_steward_file(isolated_data_dir: Path):
    result = run_verify()
    steward = _check(result, "steward_file")
    assert steward["status"] == "ok"
    assert steward["count"] == 0
    assert result["total_steward_files"] == 0


def test_verify_passes_with_a_valid_steward_file(isolated_data_dir: Path):
    _write_stored(steward_text())
    result = run_verify()
    steward = _check(result, "steward_file")
    assert steward["status"] == "ok"
    assert steward["count"] == 1
    assert result["total_steward_files"] == 1


def test_verify_warns_on_broken_steward_grammar(isolated_data_dir: Path):
    raw = _write_stored(steward_text(about=(marker_line(item_id=ITEM_A, text="条目。"),)))
    broken = raw.replace("## open\n".encode("utf-8"), "## open\n坏行\n".encode("utf-8"))
    steward_path().write_bytes(broken)
    result = run_verify()
    steward = _check(result, "steward_file")
    assert steward["status"] == "warning"
    assert any("stray_line" in issue for issue in steward["issues"])
    assert result["success"] is False


def test_verify_ignores_a_hand_edit_that_keeps_the_grammar(isolated_data_dir: Path):
    raw = _write_stored(steward_text(about=(marker_line(item_id=ITEM_A, text="条目。"),)))
    steward_path().write_bytes(
        raw.replace("条目。".encode("utf-8"), "条目，用户改过。".encode("utf-8"))
    )
    result = run_verify()
    steward = _check(result, "steward_file")
    assert steward["status"] == "ok"


def test_verify_warns_on_unreadable_steward_bytes(isolated_data_dir: Path):
    steward_path().write_bytes(b"\xff\xfe garbage")
    result = run_verify()
    steward = _check(result, "steward_file")
    assert steward["status"] == "warning"
    assert any("unreadable" in issue for issue in steward["issues"])


# ---------------------------------------------------------------------------
# §5.3: stored steward revisions are canonical, never loose junk
# ---------------------------------------------------------------------------


def test_audit_does_not_report_steward_revisions_as_loose(isolated_data_dir: Path):
    revisions = isolated_data_dir / ".revisions"
    revisions.mkdir(parents=True)
    _write_stored(EMPTY_SECTIONS, revision=1)
    raw = steward_path().read_bytes()
    (revisions / "alfred.rev1.md").write_bytes(raw)
    (revisions / "alfred.rev7.md").write_bytes(raw)  # a name/frontmatter mismatch stays canonical
    (revisions / "stray_20260308_101500_000000.md").write_bytes(b"old junk")
    (revisions / ".steward-abc.tmp").write_bytes(b"crash orphan")

    issues = _detect_revisions(isolated_data_dir)
    named = {
        issue["evidence"][0]["path"]
        for issue in issues
        if issue["type"] == "loose_revision_candidate"
    }
    assert ".revisions/alfred.rev1.md" not in named
    assert ".revisions/alfred.rev7.md" not in named
    assert ".revisions/alfred.rev2.abc123def456.md" not in named  # suffixed collision form
    # Crash-orphaned staging temps keep being reported.
    assert ".revisions/.steward-abc.tmp" in named
    assert ".revisions/stray_20260308_101500_000000.md" in named


# ---------------------------------------------------------------------------
# Correction 7: the resolve fast path skips files without the ids, honestly
# ---------------------------------------------------------------------------


def test_resolve_fragments_skips_unwanted_files_but_stays_honest(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    from tests.unit.digest_test_support import FRAGMENT_A_ID, FRAGMENT_B_ID, FRAGMENT_C_ID
    from tools.steward import files as steward_files

    fragment(isolated_data_dir, fragment_id=FRAGMENT_A_ID, text="想要的碎片。", seq=1)
    fragment(isolated_data_dir, fragment_id=FRAGMENT_B_ID, text="无关碎片甲。", seq=2)
    fragment(isolated_data_dir, fragment_id=FRAGMENT_C_ID, text="无关碎片乙。", seq=3)
    parsed_calls: list[str] = []
    real_parse = steward_files.parse_frontmatter

    def counting(content: str):
        parsed_calls.append(content[:20])
        return real_parse(content)

    monkeypatch.setattr(steward_files, "parse_frontmatter", counting)
    resolution = steward_files.resolve_fragments({FRAGMENT_A_ID})
    # The two unwanted fragments carry none of the wanted bytes and no
    # backslash, so their YAML is never parsed; the wanted one is.
    assert len(parsed_calls) == 1
    assert [hit.rel_path for hit in resolution.hits[FRAGMENT_A_ID]] == [
        "Journals/2026/03/life-index_2026-03-07_001.md"
    ]
    assert resolution.complete is True

    # A fragment whose frontmatter hides the id inside a YAML double-quoted
    # escape is still found (the backslash forces the full parse).
    from tests.unit.digest_test_support import write_fragment

    hidden_id = "1234567890abcdef1234567890abcdef"  # an id no plain file carries
    escaped = chr(92) + "x" + format(ord(hidden_id[0]), "02x") + hidden_id[1:]
    write_fragment(
        isolated_data_dir,
        wall_day="2026-03-08",
        seq=4,
        content=(
            "---\n"
            'kind: "fragment"\n'
            f'id: "{escaped}"\n'
            'date: "2026-03-08T09:15:00"\n'
            "---\n"
            "\n"
            "被转义隐藏的碎片。\n"
        ),
    )
    parsed_calls.clear()
    resolution = steward_files.resolve_fragments({hidden_id})
    assert [hit.rel_path for hit in resolution.hits[hidden_id]] == [
        "Journals/2026/03/life-index_2026-03-08_004.md"
    ]
    assert resolution.complete is True
    # Only the escaped fragment was parsed: the plain fragments carry none of
    # the wanted bytes and no backslash, so the fast path skipped their YAML
    # even on this pass, and the hidden id was still found.
    assert len(parsed_calls) == 1


# ---------------------------------------------------------------------------
# Correction 8: side-effect records and the data-root staging temp
# ---------------------------------------------------------------------------


def _shown_sha() -> str:
    from tools.steward.show import show_steward

    return show_steward()["file_sha256"]


def test_rewrite_emits_a_complete_revision_publish_record(isolated_data_dir: Path):
    from tests.unit.steward_test_support import write_payload
    from tools.steward.write import write_steward

    _write_stored(steward_text())
    result = write_steward(
        write_payload(
            steward_text(about=(marker_line(item_id=ITEM_A, text="第二条。"),)),
            _shown_sha(),
        )
    )
    assert result["success"] is True, result
    names = [record["name"] for record in result["side_effects"]]
    assert names == ["revision_publish", "file_commit", "search_index"]
    assert result["side_effects"][0]["status"] == "complete"
    assert result["side_effects"][0]["blocking"] is True


def test_audit_reports_a_data_root_staging_temp(isolated_data_dir: Path):
    (isolated_data_dir / ".steward-deadbeefdeadbeef.tmp").write_bytes(b"orphan")
    issues = _detect_revisions(isolated_data_dir)
    named = {issue["evidence"][0]["path"] for issue in issues}
    assert ".steward-deadbeefdeadbeef.tmp" in named
