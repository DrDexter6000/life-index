"""Unit tests for ``steward show`` (read-only surface and source states)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.unit.steward_test_support import (
    FAKE_SHA,
    ITEM_A,
    ITEM_B,
    fragment,
    fragment_line,
    marker_line,
    pointer_line,
    steward_text,
)
from tools.steward.files import (
    steward_path,
    steward_body_region,
    steward_metadata,
    render_steward,
)
from tools.steward.show import show_steward


def _write_stored(data_dir: Path, body_text: str, *, revision: int = 1) -> bytes:
    metadata = steward_metadata(
        revision=revision,
        written_at="2026-12-11T09:30:00+08:00",
        body_region=steward_body_region(body_text),
    )
    raw = render_steward(metadata, body_text)
    steward_path().write_bytes(raw)
    return raw


def _shown_bytes(shown: dict) -> bytes:
    from pathlib import Path as _Path

    return _Path(shown["path"]).read_bytes()


def _items_by_id(shown: dict) -> dict[str, dict]:
    return {item["id"]: item for item in shown["items"]}


def _first_write(data_dir: Path, body_text: str) -> dict:
    from tools.steward.write import write_steward
    from tests.unit.steward_test_support import first_write_payload

    result = write_steward(first_write_payload(body_text))
    assert result["success"] is True, result
    return result


# ---------------------------------------------------------------------------
# Missing file: the normal pre-first-write state
# ---------------------------------------------------------------------------


def test_show_on_empty_directory_creates_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "sandbox"
    data_dir.mkdir()
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    shown = show_steward()
    assert shown["success"] is True
    assert shown["schema_version"] == "m16.steward.v1"
    assert shown["exists"] is False
    assert shown["text"] is None
    assert shown["revision"] is None
    assert shown["long"] is False
    assert shown["written_bytes_verified"] is None
    assert shown["items"] == []
    assert shown["problems"] == []
    assert shown["items_total"] == 0
    assert "current_time" in shown
    # Nothing was created: no alfred.md, no .revisions/, no directories at all.
    assert list(data_dir.iterdir()) == []


# ---------------------------------------------------------------------------
# Present file: envelope, integrity fact, items
# ---------------------------------------------------------------------------


def test_show_envelope_of_a_valid_file(isolated_data_dir: Path):
    raw = _write_stored(
        isolated_data_dir,
        steward_text(
            about=(fragment_line(item_id=ITEM_A),),
            watch=(pointer_line(item_id=ITEM_B, target_id=ITEM_A),),
        ),
        revision=2,
    )
    shown = show_steward()
    assert shown["success"] is True
    assert shown["exists"] is True
    assert shown["revision"] == 2
    assert shown["written_at"] == "2026-12-11T09:30:00+08:00"
    assert shown["rel_path"] == "alfred.md"
    assert shown["file_sha256"] == __import__("hashlib").sha256(raw).hexdigest()
    assert shown["has_bom"] is False
    assert shown["crlf"] is False
    assert shown["long"] is False
    assert shown["long_reference"] == 200
    assert shown["written_bytes_verified"] is True
    assert shown["structure_valid"] is True
    assert shown["problems"] == []
    assert shown["text"] == raw.decode("utf-8")  # raw decoded text, verbatim
    assert shown["items_total"] == 2


def test_fragment_item_source_states(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="今天开始散步。")
    body = steward_text(
        about=(fragment_line(item_id=ITEM_A, sha256=FAKE_SHA, text="今天开始散步。"),)
    )
    _write_stored(isolated_data_dir, body)
    shown = show_steward()
    item = _items_by_id(shown)[ITEM_A]
    # The stored sha is a stand-in, so the live fragment counts as changed.
    assert item["source"]["kind"] == "fragment"
    assert item["source_state"] == "changed"
    assert item["source_path"] == "Journals/2026/03/life-index_2026-03-07_001.md"
    assert shown["sources_complete"] is True
    assert shown["unreadable_paths"] == []

    # Now store the real current sha: the item reports unchanged.
    import hashlib

    real_sha = hashlib.sha256(
        (
            isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md"
        ).read_bytes()
    ).hexdigest()
    real = steward_text(
        about=(fragment_line(item_id=ITEM_A, sha256=real_sha, text="今天开始散步。"),)
    )
    _write_stored(isolated_data_dir, real)
    shown = show_steward()
    assert _items_by_id(shown)[ITEM_A]["source_state"] == "unchanged"


def test_missing_fragment_reports_missing_when_scan_complete(isolated_data_dir: Path):
    body = steward_text(about=(fragment_line(item_id=ITEM_A),))
    _write_stored(isolated_data_dir, body)
    shown = show_steward()
    item = _items_by_id(shown)[ITEM_A]
    assert item["source_state"] == "missing"
    assert item["source_path"] is None
    assert shown["sources_complete"] is True
    assert shown["problems"] == []


def test_pointer_reports_target_presence(isolated_data_dir: Path):
    body = steward_text(
        about=(marker_line(item_id=ITEM_A, text="被指的目标。"),),
        watch=(pointer_line(item_id=ITEM_B, target_id=ITEM_A),),
    )
    _write_stored(isolated_data_dir, body)
    shown = show_steward()
    assert _items_by_id(shown)[ITEM_B]["target_present"] is True
    assert _items_by_id(shown)[ITEM_B]["source"] == {"kind": "pointer", "target_id": ITEM_A}
    assert _items_by_id(shown)[ITEM_A]["source_state"] is None  # inferred: nothing to check

    dangling = steward_text(watch=(pointer_line(item_id=ITEM_B, target_id="ffffffff"),))
    _write_stored(isolated_data_dir, dangling)
    shown = show_steward()
    assert _items_by_id(shown)[ITEM_B]["target_present"] is False


def test_bare_lines_are_listed_separately(isolated_data_dir: Path):
    body = (
        "## persona\n\n## about\n- 用户手写的一行\n- "
        + ITEM_A
        + " 正式条目 ⤷ inferred\n## watch\n## rules\n## open\n"
    )
    _write_stored(isolated_data_dir, body)
    shown = show_steward()
    # Whole-file line numbers: 6 frontmatter lines, blank line 7, "## persona"
    # 8, blank 9, "## about" 10, the bare line 11.
    assert shown["bare_lines"] == [{"section": "about", "line": 11, "text": "用户手写的一行"}]
    assert shown["items_total"] == 1
    assert shown["structure_valid"] is True


def test_grammar_broken_file_still_serves_with_named_lines(isolated_data_dir: Path):
    raw = _write_stored(isolated_data_dir, steward_text())
    broken = raw.replace(
        "## open\n".encode("utf-8"),
        "## open\n这行不是列表行也不是散文区\n".encode("utf-8"),
    )
    steward_path().write_bytes(broken)
    shown = show_steward()
    assert shown["success"] is True
    assert shown["structure_valid"] is False
    kinds = {(problem["kind"], problem["line"]) for problem in shown["problems"]}
    # The stray line sits directly under the last heading ("## open" is line 14).
    assert ("stray_line", 15) in kinds
    assert shown["text"] == broken.decode("utf-8")


def test_not_utf8_file_reports_one_problem_and_the_byte_sha(
    isolated_data_dir: Path,
):
    steward_path().write_bytes(b"\xff\xfe garbage")
    shown = show_steward()
    assert shown["success"] is True
    assert shown["exists"] is True
    assert shown["text"] is None
    assert [problem["kind"] for problem in shown["problems"]] == ["unreadable_file"]
    import hashlib

    assert shown["file_sha256"] == hashlib.sha256(b"\xff\xfe garbage").hexdigest()
    assert shown["written_bytes_verified"] is None


def test_hand_edited_file_reports_unverified(isolated_data_dir: Path):
    _first_write(
        isolated_data_dir, steward_text(about=(marker_line(item_id=ITEM_A, text="条目。"),))
    )
    raw = steward_path().read_bytes()
    hand_edited = raw.replace("条目。".encode("utf-8"), "条目，被手改了。".encode("utf-8"))
    steward_path().write_bytes(hand_edited)
    shown = show_steward()
    assert shown["written_bytes_verified"] is False
    assert shown["structure_valid"] is True  # a hand edit is not a grammar problem


def test_long_file_reports_the_reference_hint(isolated_data_dir: Path):
    persona = "\n".join(f"第{i}行。" for i in range(1, 210))
    _write_stored(
        isolated_data_dir, f"## persona\n{persona}\n\n## about\n## watch\n## rules\n## open\n"
    )
    shown = show_steward()
    assert shown["long"] is True
    # 6 frontmatter lines + blank + "## persona" + 209 persona lines + blank
    # + the four remaining headings.
    assert shown["line_count"] == 222
    assert shown["long_reference"] == 200


# ---------------------------------------------------------------------------
# Stored revisions listing
# ---------------------------------------------------------------------------


def test_show_lists_stored_revisions(isolated_data_dir: Path):
    _first_write(
        isolated_data_dir, steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),))
    )
    first = steward_path().read_bytes()
    shown = show_steward()
    revision_one_sha = shown["file_sha256"]
    # Second write stores the previous bytes under .revisions/.
    from tools.steward.write import write_steward
    from tests.unit.steward_test_support import write_payload

    second = write_steward(
        write_payload(
            steward_text(about=(marker_line(item_id=ITEM_A, text="第二版。"),)),
            shown["file_sha256"],
        )
    )
    assert second["success"] is True, second
    shown = show_steward()
    assert [entry["revision"] for entry in shown["revisions"]] == [1]
    entry = shown["revisions"][0]
    assert entry["rel_path"] == ".revisions/alfred.rev1.md"
    assert entry["file_sha256"] == revision_one_sha
    assert entry["problems"] == []
    assert first != steward_path().read_bytes()


# ---------------------------------------------------------------------------
# Cost contract: no fragment scan when nothing cites a fragment
# ---------------------------------------------------------------------------


def test_show_skips_the_fragment_scan_without_cited_ids(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    fragment(isolated_data_dir)
    body = steward_text(about=(marker_line(item_id=ITEM_A, text="只推断，无来源。"),))
    _write_stored(isolated_data_dir, body)
    opened: list[Path] = []
    real_read_bytes = Path.read_bytes

    def counting_read_bytes(self: Path) -> bytes:
        opened.append(self)
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", counting_read_bytes)
    shown = show_steward()
    assert shown["success"] is True
    fragment_opens = [path for path in opened if "Journals" in str(path)]
    assert fragment_opens == []
    assert shown["sources_complete"] is True


def test_session_view_skips_fragment_and_revision_scans(isolated_data_dir, monkeypatch):
    from tools.steward import show
    from tests.unit.steward_test_support import fragment_line, ITEM_A, steward_text

    def forbidden(*args):
        raise AssertionError("session invoked an archive scan")

    monkeypatch.setattr(show, "read_steward_revisions", forbidden)
    monkeypatch.setattr(show, "resolve_fragments", forbidden)
    assert show.show_steward("session")["persona"] == ""
    assert show.show_steward("session")["file_sha256"] is None
    body = steward_text(persona="calm", about=(fragment_line(item_id=ITEM_A),))
    from tools.steward.files import render_steward, steward_body_region, steward_metadata

    metadata = steward_metadata(revision=1, written_at="now", body_region=steward_body_region(body))
    raw_bytes = render_steward(metadata, body)
    (isolated_data_dir / "alfred.md").write_bytes(raw_bytes)
    shown = show.show_steward("session")
    assert shown["persona"] == "calm"
    assert shown["file_sha256"] == hashlib.sha256(raw_bytes).hexdigest()
    assert set(shown["items"][0]) == {"id", "section", "text", "source_kind"}
    assert not {"text", "revisions"} & shown.keys()
