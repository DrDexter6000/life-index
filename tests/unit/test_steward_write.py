"""Unit tests for ``steward write`` (the whole-file transaction, §2.2 order).

Rows 1-4, 5, 10, 13-14, 21-23 of the test matrix, plus the L1-L4 rulings:
no revision-chain refusal, bare-line adoption, file-level hand-edit reporting,
optional request frontmatter.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.digest_test_support import FRAGMENT_B_ID
from tests.unit.steward_test_support import (
    EMPTY_SECTIONS,
    FAKE_SHA,
    FRAGMENT_A_ID,
    ITEM_A,
    ITEM_B,
    ITEM_C,
    first_write_payload,
    fragment,
    fragment_line,
    marker_line,
    pending_line,
    pointer_line,
    steward_text,
    write_payload,
)
from tools.steward.files import (
    read_steward_revisions,
    steward_body_region,
    steward_metadata,
    steward_path,
    steward_revision_path,
    steward_revisions_dir,
    render_steward,
)
from tools.steward.show import show_steward
from tools.steward.write import write_steward, request_body


def _first_write(body_text: str) -> dict:
    result = write_steward(first_write_payload(body_text))
    assert result["success"] is True, result
    return result


def _rewrite(text: str, expected: str, withdrawn: list[str] | None = None) -> dict:
    return write_steward(write_payload(text, expected, withdrawn))


# ---------------------------------------------------------------------------
# Payload shapes (E0001, outside the lock)
# ---------------------------------------------------------------------------


def test_unknown_keys_are_refused_by_name():
    result = write_steward(
        {"text": EMPTY_SECTIONS, "expected_sha256": None, "withdrawn": [], "frontmatter": {}}
    )
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert "frontmatter" in result["error"]["details"]["unknown_keys"]


def test_bad_field_shapes_are_refused_by_name():
    for payload, field in (
        ({"expected_sha256": None, "withdrawn": []}, "text"),
        ({"text": EMPTY_SECTIONS, "withdrawn": []}, "expected_sha256"),
        ({"text": EMPTY_SECTIONS, "expected_sha256": None}, "withdrawn"),
        ({"text": EMPTY_SECTIONS, "expected_sha256": None, "withdrawn": ["zzz"]}, "withdrawn[0]"),
        ({"text": EMPTY_SECTIONS, "expected_sha256": "xx", "withdrawn": []}, "expected_sha256"),
    ):
        result = write_steward(payload)
        assert result["success"] is False, payload
        assert result["error"]["code"] == "E0001"
        assert result["error"]["details"]["field"] == field


def test_request_frontmatter_is_optional_and_ignored():
    body, first_line = request_body('---\nrevision: 999\nwritten_at: "x"\n---\n\n' + EMPTY_SECTIONS)
    assert body.strip().startswith("## persona")
    assert first_line == 5  # the blank separator line after the block


# ---------------------------------------------------------------------------
# First write and the sha precondition (E1000)
# ---------------------------------------------------------------------------


def test_first_write_creates_the_file_at_revision_1(isolated_data_dir: Path):
    result = _first_write(steward_text())
    assert result["revision"] == 1
    assert result["revision_rel_path"] is None
    assert result["added"] == []
    assert result["replaced_hand_edited"] is False
    assert result["bare_lines_dropped"] == []
    assert result["deduplicated"] is False
    assert result["index_status"] == "not_started"
    names = [record["name"] for record in result["side_effects"]]
    assert names == ["revision_publish", "file_commit", "search_index"]
    assert result["side_effects"][0]["reason"] == "first write has no previous revision"
    assert result["side_effects"][2]["status"] == "skipped"
    assert steward_path().is_file()


def test_first_write_with_expected_sha_is_a_conflict(isolated_data_dir: Path):
    result = write_steward(write_payload(steward_text(), "0" * 64))
    assert result["error"]["code"] == "E1000"
    assert result["error"]["details"]["reason"] == "file_missing"


def test_second_first_write_is_a_conflict(isolated_data_dir: Path):
    _first_write(steward_text())
    result = write_steward(
        first_write_payload(steward_text(about=(marker_line(item_id=ITEM_A, text="x"),)))
    )
    assert result["error"]["code"] == "E1000"
    assert result["error"]["details"]["reason"] == "first_write_conflict"


def test_stale_sha_is_refused_and_nothing_changes(isolated_data_dir: Path):
    first = _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),)))
    second = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="第二版。"),)), first["file_sha256"]
    )
    assert second["revision"] == 2
    # Replay the FIRST request: its expected sha no longer matches.
    stale = write_steward(first_write_payload(steward_text()))
    assert stale["error"]["code"] == "E1000"
    assert stale["error"]["details"]["reason"] == "first_write_conflict"
    replay_first = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),)), first["file_sha256"]
    )
    assert replay_first["error"]["code"] == "E1000"
    assert replay_first["error"]["details"]["reason"] == "sha_changed"


# ---------------------------------------------------------------------------
# Stored-file grammar (E1001) and request grammar
# ---------------------------------------------------------------------------


def _stored_raw(body_text: str) -> bytes:
    return render_steward(
        steward_metadata(
            revision=1,
            written_at="2026-12-11T09:30:00+08:00",
            body_region=steward_body_region(body_text),
        ),
        body_text,
    )


def test_broken_stored_file_is_never_rewritten(isolated_data_dir: Path):
    raw = _stored_raw(steward_text())
    broken = raw.replace("## open\n".encode("utf-8"), "## open\n坏行\n".encode("utf-8"))
    steward_path().write_bytes(broken)
    import hashlib

    result = _rewrite(steward_text(), hashlib.sha256(broken).hexdigest())
    assert result["error"]["code"] == "E1001"
    assert result["error"]["details"]["path"] == "alfred.md"
    kinds = [problem["kind"] for problem in result["error"]["details"]["problems"]]
    assert "stray_line" in kinds
    assert steward_path().read_bytes() == broken  # never repaired


def test_request_with_stray_line_is_refused_with_request_line_numbers(isolated_data_dir: Path):
    first = _first_write(steward_text())
    bad_text = steward_text() + "这行是多余的\n"
    result = _rewrite(bad_text, first["file_sha256"])
    assert result["error"]["code"] == "E1001"
    assert result["error"]["details"]["field"] == "text"
    problems = result["error"]["details"]["problems"]
    assert problems and problems[-1]["kind"] == "stray_line"


def test_request_with_bare_line_is_refused_and_named(isolated_data_dir: Path):
    first = _first_write(steward_text())
    text = (
        "## persona\n\n## about\n- 用户刚手写的一行\n"
        "- " + ITEM_A + " 正式条目 ⤷ inferred\n## watch\n## rules\n## open\n"
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["code"] == "E1001"
    problems = result["error"]["details"]["problems"]
    assert [problem["kind"] for problem in problems] == ["bare_line"]


# ---------------------------------------------------------------------------
# Item-id integrity (E1002) and withdrawn equality (E1003)
# ---------------------------------------------------------------------------


def test_duplicate_id_in_request_is_refused(isolated_data_dir: Path):
    first = _first_write(steward_text())
    text = steward_text(
        about=(
            marker_line(item_id=ITEM_A, text="第一条。"),
            marker_line(item_id=ITEM_A, text="第二条。"),
        )
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "id_duplicate"
    assert result["error"]["details"]["item_id"] == ITEM_A


def test_withdrawn_must_exactly_match_the_removed_ids(isolated_data_dir: Path):
    first = _first_write(
        steward_text(
            about=(marker_line(item_id=ITEM_A, text="甲。"),),
            watch=(marker_line(item_id=ITEM_B, text="乙。"),),
        )
    )
    # Removed but not named:
    unnamed = steward_text(about=(marker_line(item_id=ITEM_A, text="甲。"),))
    result = _rewrite(unnamed, first["file_sha256"])
    assert result["error"]["code"] == "E1003"
    assert result["error"]["details"]["reason"] == "withdrawn_unnamed"
    assert result["error"]["details"]["missing"] == [ITEM_B]
    # Named but still present:
    still_present = steward_text(
        about=(marker_line(item_id=ITEM_A, text="甲。"),),
        watch=(marker_line(item_id=ITEM_B, text="乙。"),),
    )
    result = _rewrite(still_present, first["file_sha256"], withdrawn=[ITEM_B])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "id_reuse"
    # Named but never existed (all removals properly named, one extra name):
    result = _rewrite(unnamed, first["file_sha256"], withdrawn=[ITEM_B, ITEM_C])
    assert result["error"]["code"] == "E1003"
    assert result["error"]["details"]["reason"] == "withdrawn_unknown"
    assert result["error"]["details"]["unknown"] == [ITEM_C]
    # Exactly right:
    ok = _rewrite(unnamed, first["file_sha256"], withdrawn=[ITEM_B])
    assert ok["success"] is True
    assert ok["withdrawn"] == [ITEM_B]


# ---------------------------------------------------------------------------
# Source verification (E1002), new + changed items only
# ---------------------------------------------------------------------------


def test_paraphrased_quote_is_refused(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="今天开始散步。")
    first = _first_write(steward_text())
    text = steward_text(
        about=(fragment_line(item_id=ITEM_A, text="今天开始散步。", quote="今天开始散 步了。"),)
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["code"] == "E1002"
    details = result["error"]["details"]
    assert details["reason"] == "quote_not_found"
    assert details["fragment_id"] == FRAGMENT_A_ID


def test_quote_from_a_note_region_is_refused(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="原话在这里。")
    from tests.unit.digest_test_support import write_fragment

    boundary = "d" * 32
    fragment_path = write_fragment(
        isolated_data_dir,
        wall_day="2026-03-07",
        seq=2,
        content=(
            "---\n"
            'kind: "fragment"\n'
            f'id: "{FRAGMENT_B_ID}"\n'
            'date: "2026-03-07T09:15:00"\n'
            f'notes_boundary: "{boundary}"\n'
            "---\n"
            "\n"
            "原话在这里。\n"
            "\n"
            "<!-- life-index:note "
            + boundary
            + ' {"id":"'
            + "e" * 32
            + '","noted_at":"2026-03-07T10:00:00+08:00","by":"host-agent"} -->\n'
            "只有 note 里才有的句子。\n"
            "<!-- /life-index:note " + boundary + " -->\n"
        ),
    )
    assert fragment_path.is_file()
    first = _first_write(steward_text())
    text = steward_text(
        about=(
            fragment_line(
                item_id=ITEM_A,
                fragment_id=FRAGMENT_B_ID,
                text="原话在这里。",
                quote="只有 note 里才有的句子。",
            ),
        )
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "quote_not_found"


def test_verbatim_quote_with_pending_sha_is_stamped(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="今天开始散步。")
    first = _first_write(steward_text())
    text = steward_text(about=(pending_line(item_id=ITEM_A, text="今天开始散步。"),))
    result = _rewrite(text, first["file_sha256"])
    assert result["success"] is True, result
    import hashlib

    live_sha = hashlib.sha256(
        (
            isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md"
        ).read_bytes()
    ).hexdigest()
    stored = steward_path().read_text(encoding="utf-8")
    assert live_sha in stored  # the `-` placeholder was stamped
    assert FRAGMENT_A_ID in stored
    assert shown_pending_marker_not_stored(stored)


def shown_pending_marker_not_stored(stored: str) -> bool:
    # The request-only `-` sha slot never survives a stored write.
    from tests.unit.steward_test_support import SEPARATOR

    return (SEPARATOR + "-" + SEPARATOR) not in stored


def test_stale_caller_sha_is_source_sha_changed(isolated_data_dir: Path):
    fragment(isolated_data_dir, text="今天开始散步。")
    first = _first_write(steward_text())
    text = steward_text(
        about=(fragment_line(item_id=ITEM_A, sha256=FAKE_SHA, text="今天开始散步。"),)
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["code"] == "E1002"
    details = result["error"]["details"]
    assert details["reason"] == "source_sha_changed"
    assert details["expected"] == FAKE_SHA


def test_missing_and_ambiguous_fragment_sources(isolated_data_dir: Path):
    first = _first_write(steward_text())
    text = steward_text(
        about=(fragment_line(item_id=ITEM_A, fragment_id="0" * 32, text="x", quote="x"),)
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["details"]["reason"] == "source_missing"

    fragment(isolated_data_dir, fragment_id=FRAGMENT_B_ID, text="同名碎片甲。", seq=1)
    fragment(isolated_data_dir, fragment_id=FRAGMENT_B_ID, text="同名碎片乙。", seq=2)
    text = steward_text(
        about=(
            fragment_line(
                item_id=ITEM_A, fragment_id=FRAGMENT_B_ID, text="同名碎片甲。", quote="同名碎片甲。"
            ),
        )
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["error"]["details"]["reason"] == "source_ambiguous"
    assert len(result["error"]["details"]["rel_paths"]) == 2


def test_pointer_dangling_refuses(isolated_data_dir: Path):
    first = _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="甲。"),)))
    text = steward_text(watch=(pointer_line(item_id=ITEM_B, target_id=ITEM_C),))
    result = _rewrite(text, first["file_sha256"], withdrawn=[ITEM_A])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "pointer_dangling"
    # A pointer to an id withdrawn in the same request dangles too.
    text = steward_text(watch=(pointer_line(item_id=ITEM_B, target_id=ITEM_A),))
    result = _rewrite(text, first["file_sha256"], withdrawn=[ITEM_A])
    assert result["error"]["details"]["reason"] == "pointer_dangling"
    # A pointer to a live id is fine.
    text = steward_text(
        about=(marker_line(item_id=ITEM_A, text="甲。"),),
        watch=(pointer_line(item_id=ITEM_B, target_id=ITEM_A),),
    )
    ok = _rewrite(text, first["file_sha256"])
    assert ok["success"] is True


def test_unchanged_items_are_never_reverified(isolated_data_dir: Path):
    import hashlib

    fragment(isolated_data_dir, text="今天开始散步。")
    live_sha = hashlib.sha256(
        (
            isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md"
        ).read_bytes()
    ).hexdigest()
    first = _first_write(
        steward_text(about=(fragment_line(item_id=ITEM_A, sha256=live_sha, text="今天开始散步。"),))
    )
    # The fragment disappears: an unchanged item still writes fine.
    (isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-07_001.md").unlink()
    text = steward_text(
        about=(fragment_line(item_id=ITEM_A, sha256=live_sha, text="今天开始散步。"),)
    )
    result = _rewrite(text, first["file_sha256"])
    assert result["success"] is True, result
    # But a CHANGED item (new pending form = a kind change) is re-verified and
    # refuses on the now-missing fragment.
    text = steward_text(about=(pending_line(item_id=ITEM_A, text="今天开始散步。"),))
    result = _rewrite(text, result["file_sha256"])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "source_missing"


# ---------------------------------------------------------------------------
# `hand` adoption (L2) and bare-line reporting
# ---------------------------------------------------------------------------


def test_new_hand_item_requires_adoption(isolated_data_dir: Path):
    first = _first_write(steward_text())
    hand_text = steward_text(
        about=(marker_line(item_id=ITEM_A, text="凭空的手写条目", marker="hand"),)
    )
    result = _rewrite(hand_text, first["file_sha256"])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "hand_created"


def test_hand_adopts_a_stored_bare_line(isolated_data_dir: Path):
    _first_write(steward_text())
    # The user hand-writes a bare line.
    raw = steward_path().read_bytes()
    hand_line = "- 用户手写的一行\n".encode("utf-8")
    edited = raw.replace("## about\n".encode("utf-8"), "## about\n".encode("utf-8") + hand_line)
    steward_path().write_bytes(edited)
    # The steward adopts it: same text, fresh id, hand source.
    adopted = steward_text(
        about=(marker_line(item_id=ITEM_A, text="用户手写的一行", marker="hand"),)
    )
    result = _rewrite(adopted, __import__("hashlib").sha256(edited).hexdigest())
    assert result["success"] is True, result
    assert result["replaced_hand_edited"] is True  # L3: the file was hand-edited
    assert result["bare_lines_dropped"] == []
    stored = steward_path().read_text(encoding="utf-8")
    assert f"- {ITEM_A} 用户手写的一行 ⤷ hand" in stored
    assert ".revisions/alfred.rev1.md" == result["revision_rel_path"]
    assert steward_revision_path(1).read_bytes() == edited  # previous bytes kept


def test_dropped_bare_line_is_reported(isolated_data_dir: Path):
    _first_write(steward_text())
    raw = steward_path().read_bytes()
    edited = raw.replace(
        "## about\n".encode("utf-8"),
        "## about\n- 会消失的手写行\n".encode("utf-8"),
    )
    steward_path().write_bytes(edited)
    result = _rewrite(steward_text(), __import__("hashlib").sha256(edited).hexdigest())
    assert result["success"] is True
    assert result["bare_lines_dropped"] == ["会消失的手写行"]
    # The previous version (with the bare line) is stored; nothing is lost.
    assert "会消失的手写行" in steward_revision_path(1).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Replay (zero writes)
# ---------------------------------------------------------------------------


def test_identical_request_replays_with_zero_writes(isolated_data_dir: Path):
    body = steward_text(about=(marker_line(item_id=ITEM_A, text="条目。"),))
    first = _first_write(body)
    live = steward_path().read_bytes()
    stored_revisions_before = (
        sorted((isolated_data_dir / ".revisions").glob("*"))
        if (isolated_data_dir / ".revisions").exists()
        else []
    )
    result = _rewrite(body, first["file_sha256"])
    assert result["success"] is True
    assert result["deduplicated"] is True
    assert result["revision"] == first["revision"]
    assert result["file_sha256"] == first["file_sha256"]
    assert all(record["status"] == "skipped" for record in result["side_effects"][:2])
    assert steward_path().read_bytes() == live
    stored_revisions_after = (
        sorted((isolated_data_dir / ".revisions").glob("*"))
        if (isolated_data_dir / ".revisions").exists()
        else []
    )
    assert stored_revisions_after == stored_revisions_before


# ---------------------------------------------------------------------------
# Crash matrix (§4.3) and revision bookkeeping
# ---------------------------------------------------------------------------


def test_crash_after_revision_publish_is_retried_safely(isolated_data_dir: Path):
    first = _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),)))
    previous_bytes = steward_path().read_bytes()
    # Simulate: the previous revision was published, then the process died
    # before the replace. The live file is still revision 1.
    from tools.steward.files import publish_steward_revision

    publish_steward_revision(previous_bytes, 1)
    second = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="第二版。"),)), first["file_sha256"]
    )
    assert second["success"] is True, second
    assert second["revision"] == 2
    assert steward_revision_path(1).read_bytes() == previous_bytes


def test_revision_name_collision_never_blocks_a_write(isolated_data_dir: Path):
    """Correction 5 / ruling L1, the reviewer's case.

    After revision 2 exists, the old revision-1 bytes are copied over the
    live file and its persona is changed by hand; the next write publishes
    the previous bytes under the sha-suffixed name and succeeds.
    """
    import hashlib
    import shutil

    _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),)))
    shown = show_steward()
    second = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="第二版。"),)),
        shown["file_sha256"],
    )
    assert second["success"] is True, second
    rev1_bytes = steward_revision_path(1).read_bytes()  # the first version

    # The reviewer's corruption: rev1 copied over the live file, persona edited.
    shutil.copyfile(steward_revision_path(1), steward_path())
    raw = steward_path().read_bytes()
    assert "第一版。".encode("utf-8") in raw
    hand = raw.replace("语气平静、简短。".encode("utf-8"), "手改过的语气。".encode("utf-8"))
    assert hand != raw
    steward_path().write_bytes(hand)

    shown = show_steward()
    third = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="第三版。"),)),
        shown["file_sha256"],
    )
    assert third["success"] is True, third
    digest = hashlib.sha256(hand).hexdigest()[:12]
    assert third["revision_rel_path"] == f".revisions/alfred.rev1.{digest}.md"
    # The suffixed file holds the previous (hand-edited) bytes; the primary
    # rev1 file is untouched; the live file is the new revision.
    suffixed = steward_revisions_dir() / f"alfred.rev1.{digest}.md"
    assert suffixed.read_bytes() == hand
    assert steward_revision_path(1).read_bytes() == rev1_bytes
    assert "第三版。".encode("utf-8") in steward_path().read_bytes()
    assert shown["revision"] == 1  # discovery is by frontmatter, not by name
    # Both stored revision files are listed.
    listed = sorted(record.path.name for record in read_steward_revisions())
    assert listed == [f"alfred.rev1.{digest}.md", "alfred.rev1.md"]


def test_byte_different_file_at_a_suffixed_name_is_the_one_remaining_conflict(
    isolated_data_dir: Path,
):
    import hashlib

    first = _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="第一版。"),)))
    live_before = steward_path().read_bytes()
    # Foreign bytes at the primary name push the publisher to the suffixed
    # name; foreign bytes there too are the one remaining conflict cause.
    digest = hashlib.sha256(live_before).hexdigest()[:12]
    crafted = steward_revisions_dir() / f"alfred.rev1.{digest}.md"
    crafted.parent.mkdir(parents=True, exist_ok=True)
    steward_revision_path(1).write_bytes(b"someone else's bytes at the primary name")
    crafted.write_bytes(b"someone else's bytes at the suffixed name")
    result = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="第二版。"),)), first["file_sha256"]
    )
    assert result["error"]["code"] == "E1000"
    assert result["error"]["details"]["reason"] == "revision_sidecar_conflict"
    # The live file is untouched, and neither foreign file was overwritten.
    assert steward_path().read_bytes() == live_before
    assert crafted.read_bytes() == b"someone else's bytes at the suffixed name"
    assert steward_revision_path(1).read_bytes() == b"someone else's bytes at the primary name"


def test_revision_takes_max_of_live_and_stored(isolated_data_dir: Path):
    first = _first_write(steward_text())
    # A stored revision from an older lineage sits at a high number (L1: a
    # lost or hand-edited revision number never blocks a write).
    revision_dir = isolated_data_dir / ".revisions"
    revision_dir.mkdir(parents=True, exist_ok=True)
    old = render_steward(
        steward_metadata(
            revision=41,
            written_at="2026-12-01T09:30:00+08:00",
            body_region=steward_body_region(EMPTY_SECTIONS),
        ),
        EMPTY_SECTIONS,
    )
    (revision_dir / "alfred.rev41.md").write_bytes(old)
    second = _rewrite(
        steward_text(about=(marker_line(item_id=ITEM_A, text="新。"),)), first["file_sha256"]
    )
    assert second["revision"] == 42
    # The previous bytes publish under the live file's own number (1).
    assert second["revision_rel_path"] == ".revisions/alfred.rev1.md"


def test_crlf_request_writes_canonical_lf(isolated_data_dir: Path):
    crlf_text = steward_text().replace("\n", "\r\n")
    result = _first_write(crlf_text)
    assert result["success"] is True
    stored = steward_path().read_bytes()
    assert b"\r" not in stored
    assert stored.endswith(b"\n")


# ---------------------------------------------------------------------------
# Correction 1: a hand save during the write must not be lost
# ---------------------------------------------------------------------------


def test_hand_save_during_the_write_is_not_lost(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    import hashlib

    import tools.steward.write as write_module

    fragment(isolated_data_dir, text="我喜欢早上喝茶。")
    _first_write(steward_text())
    shown = show_steward()
    hand_line = "- 用户手写：周五去看牙\n"

    def racing(wanted_ids: set[str]):
        raw = steward_path().read_bytes()
        steward_path().write_bytes(
            raw.replace("## watch\n".encode("utf-8"), ("## watch\n" + hand_line).encode("utf-8"))
        )
        return original_resolve(wanted_ids)

    original_resolve = write_module.resolve_fragments
    monkeypatch.setattr(write_module, "resolve_fragments", racing)
    request_text = shown["text"].replace(
        "## open\n",
        "- bbbbbbb1 tea ⤷ 5bad8594aa11bb22cc33dd44ee55ff66 ⤷ - ⤷ 我喜欢早上喝茶。\n## open\n",
    )
    result = write_steward(
        {"text": request_text, "expected_sha256": shown["file_sha256"], "withdrawn": []}
    )
    # The publish-time re-read sees the hand save and refuses instead of
    # overwriting it.
    assert result["success"] is False
    assert result["error"]["code"] == "E1000"
    assert result["error"]["details"]["reason"] == "sha_changed"
    live = steward_path().read_text(encoding="utf-8")
    assert "周五去看牙" in live  # the hand edit survived, byte for byte
    assert "bbbbbbb1" not in live  # nothing from this request was written
    # The previous bytes were already stored under the revision name.
    assert hashlib.sha256(steward_revision_path(1).read_bytes()).hexdigest() == shown["file_sha256"]


# ---------------------------------------------------------------------------
# Correction 2: replay is decided on bytes, not parsed identities
# ---------------------------------------------------------------------------


def test_moving_an_item_to_another_section_is_a_real_write(isolated_data_dir: Path):
    _first_write(steward_text(about=(marker_line(item_id=ITEM_A, text="甲。"),)))
    shown = show_steward()
    moved = shown["text"].replace(
        "- " + ITEM_A + " 甲。 ⤷ inferred\n## watch",
        "## watch\n- " + ITEM_A + " 甲。 ⤷ inferred\n",
    )
    result = _rewrite(moved, shown["file_sha256"])
    assert result["success"] is True, result
    assert result["revision"] == 2  # a real write, not a replay
    shown = show_steward()
    assert shown["items"][0]["section"] == "watch"


def test_persona_blank_line_change_is_a_real_write(isolated_data_dir: Path):
    _first_write(steward_text())
    shown = show_steward()
    edited = shown["text"].replace("语气平静、简短。\n", "语气平静、简短。\n\n补充一行背景。\n")
    result = _rewrite(edited, shown["file_sha256"])
    assert result["success"] is True
    # A blank-line edit parses the same but stores different bytes.
    assert result["revision"] == 2
    assert "补充一行背景。" in steward_path().read_text(encoding="utf-8")


def test_pending_form_of_an_unchanged_fragment_replays(isolated_data_dir: Path):
    import re

    fragment(isolated_data_dir, text="今天开始散步。")
    first = _first_write(steward_text(about=(pending_line(item_id=ITEM_A, text="今天开始散步。"),)))
    shown = show_steward()
    # Re-send the stored item with the sha slot back in the `-` form; the
    # fragment is unchanged, so the stamped body region is byte-identical.
    pattern = "(" + re.escape(ITEM_A) + ".*⤷ )[0-9a-f]{64}( ⤷ )"
    pending_text = re.sub(pattern, r"\1-\2", shown["text"], count=1)
    assert " ⤷ - ⤷ " in pending_text
    result = _rewrite(pending_text, shown["file_sha256"])
    assert result["success"] is True
    assert result["deduplicated"] is True
    assert result["file_sha256"] == shown["file_sha256"]
    assert first["revision"] == result["revision"]


# ---------------------------------------------------------------------------
# Correction 3: every pointer is checked, unchanged ones included
# ---------------------------------------------------------------------------


def test_unchanged_pointer_to_a_withdrawn_target_refuses(isolated_data_dir: Path):
    _first_write(
        steward_text(
            about=(marker_line(item_id=ITEM_A, text="甲。"),),
            watch=(pointer_line(item_id=ITEM_C, target_id=ITEM_A),),
        )
    )
    shown = show_steward()
    without_target = "\n".join(
        line for line in shown["text"].split("\n") if not line.startswith("- " + ITEM_A + " ")
    )
    result = _rewrite(without_target, shown["file_sha256"], withdrawn=[ITEM_A])
    assert result["error"]["code"] == "E1002"
    assert result["error"]["details"]["reason"] == "pointer_dangling"
    assert result["error"]["details"]["item_id"] == ITEM_C


# ---------------------------------------------------------------------------
# Correction 6: a duplicated item id is reported without blocking a fix
# ---------------------------------------------------------------------------


def _store_with_duplicate(isolated_data_dir: Path) -> bytes:
    raw = _stored_raw(steward_text(about=(marker_line(item_id=ITEM_A, text="甲。"),)))
    duplicated = raw.replace(
        "## watch\n".encode("utf-8"),
        ("- " + ITEM_A + " 乙（重复的 id）。 ⤷ inferred\n## watch\n").encode("utf-8"),
    )
    steward_path().write_bytes(duplicated)
    return duplicated


def test_show_reports_duplicate_id_without_grammar_break(isolated_data_dir: Path):
    import hashlib

    duplicated = _store_with_duplicate(isolated_data_dir)
    shown = show_steward()
    entries = [p for p in shown["problems"] if p["kind"] == "duplicate_id"]
    assert len(entries) == 1
    assert entries[0]["lines"] == [entries[0]["line"], entries[0]["line"] + 1]
    assert shown["structure_valid"] is True  # not grammar-broken
    assert shown["items_total"] == 2
    assert shown["file_sha256"] == hashlib.sha256(duplicated).hexdigest()


def test_write_fixing_a_duplicate_id_is_accepted(isolated_data_dir: Path):
    import hashlib

    duplicated = _store_with_duplicate(isolated_data_dir)
    shown = show_steward()
    fixed = shown["text"].replace(
        "- " + ITEM_A + " 乙（重复的 id）。 ⤷ inferred",
        "- " + ITEM_B + " 乙（重复的 id）。 ⤷ inferred",
    )
    result = _rewrite(fixed, hashlib.sha256(duplicated).hexdigest())
    assert result["success"] is True, result
    # The kept id (whose stored twin carried the other text) counts as
    # changed; the fresh id is added.
    assert result["changed"] == [ITEM_A]
    assert result["added"] == [ITEM_B]
