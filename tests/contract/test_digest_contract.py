"""Contract tests for ``digest prepare`` / ``digest write``.

Rows 11-25 and 57 of the digest test matrix. The stored form, the snapshot
problems and the transaction order are stated in ``docs/ARCHITECTURE.md`` and
``docs/API.md``.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    FRAGMENT_B_ID,
    fragment_content,
    marker,
    rel_path,
    snapshot_payload,
    write_fragment,
    write_payload,
)
from tools.digest.files import digest_path, read_digest_file
from tools.digest.prepare import prepare_day
from tools.digest.show import show_digest
from tools.digest.write import write_digest
from tools.lib.revisions import digest_revision_path, list_digest_revisions

DAY = "2026-03-07"
DIGEST_REL = "Journals/2026/03/digest_2026-03-07.md"

BODY = (
    "## The day in short\n"
    "\n"
    "Two things happened; only one of them was planned.\n"
    "\n"
    "> The meeting moved to Tuesday.\n"
    f"> I told them I would bring the notes. {marker(FRAGMENT_A_ID)}\n"
    "\n"
    "> This block has no source marker, so it is ordinary Markdown.\n"
    "\n"
    "A note on formatting:\n"
    "\n"
    "```text\n"
    f"> this line is inside a fence, not a blockquote {marker(FRAGMENT_A_ID)}\n"
    "```\n"
)

FRAGMENT_TEXT = "The meeting moved to Tuesday.\nI told them I would bring the notes."
WRITTEN_BY = {"persona": "host-agent", "harness": "example-harness", "model": "example-model"}


def _fragment(data_dir: Path, *, seq: int = 1, fragment_id: str = FRAGMENT_A_ID) -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=seq,
        content=fragment_content(
            fragment_id=fragment_id, wall=f"{DAY}T09:15:00", text=FRAGMENT_TEXT
        ),
    )


def _write(data_dir: Path, body: str = BODY) -> dict:
    prepared = prepare_day(DAY)
    return write_digest(write_payload(prepared, body))


# ---------------------------------------------------------------------------
# Row 11: prepare envelope
# ---------------------------------------------------------------------------


def test_prepare_envelope_shape(isolated_data_dir: Path):
    """One prepare envelope: a write-ready snapshot, reading material, scan."""
    fragment = _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)

    assert prepared["success"] is True
    assert prepared["schema_version"] == "m16.digest.v1"
    assert prepared["error"] is None
    assert prepared["date"] == DAY
    assert prepared["day_boundary"] == "00:00"
    assert prepared["existing"] is None
    assert prepared["scan"] == {"complete": True, "unreadable_paths": [], "problems": []}
    assert prepared["problems"] == []
    assert prepared["inputs_total"] == 1

    raw = fragment.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    # ``snapshot`` is exactly the object ``digest write`` accepts.
    assert prepared["snapshot"] == {
        "complete": True,
        "day_boundary": "00:00",
        "inputs": [
            {"id": FRAGMENT_A_ID, "path": rel_path(isolated_data_dir, fragment), "sha256": sha256}
        ],
        "existing": None,
    }
    # ``fragments`` is the same list, with the reading material.
    assert len(prepared["fragments"]) == 1
    item = prepared["fragments"][0]
    assert item == {
        "id": FRAGMENT_A_ID,
        "path": rel_path(isolated_data_dir, fragment),
        "sha256": sha256,
        "date": f"{DAY}T09:15:00",
        "expressed_at": f"{DAY}T09:15:00+08:00",
        "instant_utc": f"{DAY}T01:15:00Z",
        "attribution": {
            "rule": "expressed_at",
            "instant_source": "offset",
            "has_offset": True,
            "wall_clock": f"{DAY}T09:15:00",
            "file_date": DAY,
            "folder_month": "2026/03",
        },
        "location": None,
        "place": None,
        "weather": None,
        "attachments": [],
        "text": FRAGMENT_TEXT,
        "notes": [],
        "reply_to": None,
    }


def test_prepare_exposes_stored_factual_fields(isolated_data_dir: Path):
    """``fragments[]`` carries the fragment's stored location/place/weather.

    The factual fields are reported exactly as stored (missing = ``null``,
    never guessed), while ``snapshot.inputs`` stays the strict
    ``{id, path, sha256}`` triple.
    """
    from tests.unit.digest_test_support import FRAGMENT_C_ID

    fragment_id = FRAGMENT_C_ID
    path = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{fragment_id}"\n'
            f"date: {DAY}T09:15:00\n"
            'expressed_at: "' + f"{DAY}T09:15:00+08:00" + '"\n'
            'location: "Chongqing, China"\n'
            'place: "home"\n'
            'weather: "小雨"\n'
            "---\n"
            "\n"
            f"{FRAGMENT_TEXT}\n"
        ),
    )
    prepared = prepare_day(DAY)
    assert prepared["success"] is True, prepared
    item = prepared["fragments"][0]
    assert item["location"] == "Chongqing, China"
    assert item["place"] == "home"
    assert item["weather"] == "小雨"
    assert prepared["snapshot"]["inputs"] == [
        {"id": fragment_id, "path": rel_path(isolated_data_dir, path), "sha256": item["sha256"]}
    ]


def test_prepare_snapshot_is_accepted_by_write_verbatim(isolated_data_dir: Path):
    """The playbook rule: send ``snapshot`` back unchanged and it is a write."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = {
        "date": prepared["date"],
        "body": BODY,
        "written_by": WRITTEN_BY,
        "snapshot": prepared["snapshot"],
    }
    result = write_digest(payload)
    assert result["success"] is True, result
    assert result["revision"] == 1


def test_prepare_reports_the_existing_digest(isolated_data_dir: Path):
    """``existing`` carries the current revision, its body and its problems."""
    _fragment(isolated_data_dir)
    first = _write(isolated_data_dir)
    prepared = prepare_day(DAY)
    existing = prepared["existing"]
    assert existing["id"] == first["id"]
    assert existing["revision"] == 1
    assert existing["revisions_available"] == [1]
    assert existing["rel_path"] == DIGEST_REL
    assert existing["file_sha256"] == first["file_sha256"]
    assert existing["written_by"] == WRITTEN_BY
    assert existing["body"] == BODY.strip()
    assert existing["problems"] == []


# ---------------------------------------------------------------------------
# Row 12: exact bytes of the first revision
# ---------------------------------------------------------------------------


def test_write_first_revision_bytes_are_exact(isolated_data_dir: Path):
    """The written file is the documented stored form, byte for byte."""
    fragment = _fragment(isolated_data_dir)
    result = _write(isolated_data_dir)
    assert result["success"] is True, result
    assert result["revision"] == 1
    assert result["revision_rel_path"] is None
    assert result["rel_path"] == DIGEST_REL
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", result["written_at"])

    raw = digest_path(DAY).read_bytes()
    expected = (
        "---\n"
        "schema_version: 3\n"
        f"date: {DAY}\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{result["id"]}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        'inputs: [{"id": "%s", "path": "%s", "sha256": "%s"}]\n'
        "written_by:\n"
        "  persona: host-agent\n"
        "  harness: example-harness\n"
        "  model: example-model\n"
        f'written_at: "{result["written_at"]}"\n'
        "---\n"
        "\n"
        f"{BODY.strip()}\n"
    ) % (
        FRAGMENT_A_ID,
        rel_path(isolated_data_dir, fragment),
        hashlib.sha256(fragment.read_bytes()).hexdigest(),
    )
    assert raw == expected.encode("utf-8")
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    assert b"\r" not in raw
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert result["file_sha256"] == hashlib.sha256(raw).hexdigest()

    stored = read_digest_file(digest_path(DAY))
    assert stored.problems == ()
    assert stored.metadata["revision"] == 1
    assert stored.metadata["inputs"] == [
        {
            "id": FRAGMENT_A_ID,
            "path": rel_path(isolated_data_dir, fragment),
            "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
        }
    ]


# ---------------------------------------------------------------------------
# Rows 13-14: revisions
# ---------------------------------------------------------------------------


def test_write_rewrite_bumps_revision_and_stores_previous(isolated_data_dir: Path):
    """Revision 2 stores the exact previous bytes beside the digest."""
    _fragment(isolated_data_dir)
    first = _write(isolated_data_dir)
    previous_bytes = digest_path(DAY).read_bytes()

    prepared = prepare_day(DAY)
    second = write_digest(write_payload(prepared, BODY + "\nA later paragraph.\n"))
    assert second["success"] is True, second
    assert second["revision"] == 2
    assert second["id"] == first["id"]
    assert second["revision_rel_path"] == "Journals/2026/03/.revisions/digest_2026-03-07.rev1.md"

    stored_revision = digest_revision_path(digest_path(DAY), 1)
    assert stored_revision.read_bytes() == previous_bytes
    assert read_digest_file(stored_revision).metadata["revision"] == 1
    assert prepare_day(DAY)["existing"]["revisions_available"] == [1, 2]


def test_previous_revision_found_by_frontmatter_not_name(isolated_data_dir: Path):
    """A renamed copy is found by the revision it stores; the name is ignored."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    write_digest(write_payload(prepare_day(DAY), BODY + "\nSecond revision.\n"))

    target = digest_path(DAY)
    original = digest_revision_path(target, 1)
    renamed = original.with_name("digest_2026-03-07.rev7.md")
    original.rename(renamed)
    assert list_digest_revisions(target) == [(1, renamed)]

    # A file whose name claims revision 5 but whose frontmatter stores 3 is
    # listed as revision 3: discovery never trusts the name.
    mismatched = target.parent / ".revisions" / "digest_2026-03-07.rev5.md"
    mismatched.write_bytes(renamed.read_bytes().replace(b"revision: 1", b"revision: 3", 1))
    listed = dict(list_digest_revisions(target))
    assert sorted(listed) == [1, 3]
    assert listed[1] == renamed
    assert listed[3] == mismatched


# ---------------------------------------------------------------------------
# Row 15: create-only first write
# ---------------------------------------------------------------------------


def test_first_write_is_create_only(isolated_data_dir: Path):
    """A second, different first write never overwrites the stored digest."""
    _fragment(isolated_data_dir)
    first = _write(isolated_data_dir)
    before = digest_path(DAY).read_bytes()

    prepared = prepare_day(DAY)
    stale_snapshot = dict(snapshot_payload(prepared))
    stale_snapshot["existing"] = None
    result = write_digest(
        write_payload(prepared, "A different narrative.\n", snapshot=stale_snapshot)
    )
    assert result["success"] is False
    assert result["error"]["code"] == "E0902"
    assert result["error"]["details"]["reason"] == "digest_already_exists"
    assert result["error"]["details"]["current_id"] == first["id"]
    assert result["error"]["details"]["current_revision"] == 1
    assert digest_path(DAY).read_bytes() == before


# ---------------------------------------------------------------------------
# Rows 16-18: interrupted rewrites
# ---------------------------------------------------------------------------


def test_interrupt_before_revision_publish(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """A failure before the sidecar leaves the digest untouched; retry works."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    prepared = prepare_day(DAY)
    before = digest_path(DAY).read_bytes()
    payload = write_payload(prepared, BODY + "\nSecond revision.\n")

    def _boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("tools.digest.write.publish_digest_revision", _boom)
    failed = write_digest(payload)
    assert failed["success"] is False
    assert failed["error"]["code"] == "E0200"
    assert digest_path(DAY).read_bytes() == before
    assert not (digest_path(DAY).parent / ".revisions").exists()

    monkeypatch.undo()
    retried = write_digest(payload)
    assert retried["success"] is True, retried
    assert retried["revision"] == 2
    assert digest_revision_path(digest_path(DAY), 1).read_bytes() == before


def test_interrupt_after_revision_publish_before_replace(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """A published sidecar is reused on retry; no duplicate, no lost revision."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    prepared = prepare_day(DAY)
    before = digest_path(DAY).read_bytes()
    payload = write_payload(prepared, BODY + "\nSecond revision.\n")

    def _boom(*_args, **_kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr("tools.digest.write.publish_replace", _boom)
    failed = write_digest(payload)
    assert failed["success"] is False
    assert failed["error"]["code"] == "E0200"
    assert digest_path(DAY).read_bytes() == before
    sidecar = digest_revision_path(digest_path(DAY), 1)
    assert sidecar.read_bytes() == before

    monkeypatch.undo()
    retried = write_digest(payload)
    assert retried["success"] is True, retried
    assert retried["revision"] == 2
    sidecars = sorted(p.name for p in (digest_path(DAY).parent / ".revisions").iterdir())
    assert sidecars == ["digest_2026-03-07.rev1.md"]


def test_revision_sidecar_conflict(isolated_data_dir: Path):
    """A different stored revision refuses the rewrite and keeps the digest."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    prepared = prepare_day(DAY)
    before = digest_path(DAY).read_bytes()

    sidecar = digest_revision_path(digest_path(DAY), 1)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_bytes(b"something else entirely\n")

    result = write_digest(write_payload(prepared, BODY + "\nSecond revision.\n"))
    assert result["success"] is False
    assert result["error"]["code"] == "E0903"
    assert result["error"]["details"]["reason"] == "revision_sidecar_conflict"
    assert digest_path(DAY).read_bytes() == before
    assert sidecar.read_bytes() == b"something else entirely\n"


# ---------------------------------------------------------------------------
# Rows 19-20: the day moved after the snapshot
# ---------------------------------------------------------------------------


def test_fragment_added_after_snapshot_refuses(isolated_data_dir: Path):
    """A fragment added after prepare refuses the write with ``added``."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    added = _fragment(isolated_data_dir, seq=2, fragment_id=FRAGMENT_B_ID)

    result = write_digest(write_payload(prepared, BODY, snapshot=snapshot_payload(prepared)))
    assert result["success"] is False
    assert result["error"]["code"] == "E0901"
    differences = result["error"]["details"]["differences"]
    assert differences[0]["kind"] == "added"
    assert differences[0]["path"] == rel_path(isolated_data_dir, added)
    assert not digest_path(DAY).exists()


def test_note_added_after_snapshot_refuses(isolated_data_dir: Path):
    """A note appended after prepare changes the raw bytes and refuses the write."""
    from tools.fragment.note import add_note_to_fragment

    fragment = _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    rel = rel_path(isolated_data_dir, fragment)
    note = add_note_to_fragment(
        {
            "path": rel,
            "expect_id": FRAGMENT_A_ID,
            "text": "A correction the user confirmed.",
            "by": "host-agent",
            "based_on": [
                {"path": rel, "id": FRAGMENT_A_ID, "quote": "The meeting moved to Tuesday."}
            ],
        }
    )
    assert note["success"] is True, note

    result = write_digest(write_payload(prepared, BODY))
    assert result["success"] is False
    assert result["error"]["code"] == "E0901"
    differences = result["error"]["details"]["differences"]
    assert [item["kind"] for item in differences] == ["content_changed"]
    assert differences[0]["path"] == rel
    assert differences[0]["expected"] != differences[0]["actual"]
    assert not digest_path(DAY).exists()


# ---------------------------------------------------------------------------
# Rows 21-25: snapshot problems
# ---------------------------------------------------------------------------


def _payload_with_complete_lie(prepared: dict, body: str) -> dict:
    """A payload that claims a complete snapshot the tool must re-check."""
    snapshot = snapshot_payload(prepared)
    inputs = snapshot["inputs"]
    if not inputs:
        # Shape-legal single input so the request reaches the in-lock re-read.
        inputs = [
            {
                "id": FRAGMENT_A_ID,
                "path": "Journals/2026/03/life-index_2026-03-07_001.md",
                "sha256": "0" * 64,
            }
        ]
    return {
        "date": prepared["date"],
        "body": body,
        "snapshot": {
            "complete": True,
            "day_boundary": prepared["day_boundary"],
            "inputs": inputs,
            "existing": None,
        },
    }


def test_missing_id_marks_snapshot_incomplete(isolated_data_dir: Path):
    """A fragment without an id blocks the day and refuses the write (E0900)."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=f'---\nschema_version: 3\nkind: "fragment"\ndate: {DAY}\n---\n\nno id\n',
    )
    valid = _fragment(isolated_data_dir, seq=2, fragment_id=FRAGMENT_B_ID)
    prepared = prepare_day(DAY)
    assert prepared["snapshot"]["complete"] is False
    kinds = [problem["kind"] for problem in prepared["problems"]]
    assert "missing_id" in kinds

    payload = _payload_with_complete_lie(prepared, BODY)
    payload["snapshot"]["inputs"] = [
        {
            "id": FRAGMENT_B_ID,
            "path": rel_path(isolated_data_dir, valid),
            "sha256": hashlib.sha256(valid.read_bytes()).hexdigest(),
        }
    ]
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0900"
    assert "missing_id" in [problem["kind"] for problem in result["error"]["details"]["problems"]]
    assert not digest_path(DAY).exists()


def test_malformed_id(isolated_data_dir: Path):
    """A malformed stored id is reported, never repaired."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=f'---\nschema_version: 3\nkind: "fragment"\nid: "nope"\ndate: {DAY}\n---\n\nx\n',
    )
    problems = prepare_day(DAY)["problems"]
    assert {problem["kind"] for problem in problems} == {"malformed_id"}
    assert problems[0]["id"] == "nope"


def test_duplicate_id_lists_both_paths(isolated_data_dir: Path):
    """Two fragments of one day sharing an id are reported with both paths."""
    first = _fragment(isolated_data_dir, seq=1)
    second = _fragment(isolated_data_dir, seq=2)
    problems = prepare_day(DAY)["problems"]
    assert problems == [
        {
            "kind": "duplicate_id",
            "id": FRAGMENT_A_ID,
            "paths": [
                rel_path(isolated_data_dir, first),
                rel_path(isolated_data_dir, second),
            ],
        }
    ]


def test_unreadable_fragment_marks_incomplete(isolated_data_dir: Path):
    """Non-UTF-8 bytes are reported as ``unreadable/not_utf8``."""
    month = isolated_data_dir / "Journals" / "2026" / "03"
    month.mkdir(parents=True, exist_ok=True)
    (month / f"life-index_{DAY}_001.md").write_bytes(b"---\ndate: 2026-03-07\n---\n\n\xff\xfe\n")
    prepared = prepare_day(DAY)
    assert prepared["snapshot"]["complete"] is False
    assert prepared["problems"] == [
        {
            "kind": "unreadable",
            "path": f"Journals/2026/03/life-index_{DAY}_001.md",
            "detail": "not_utf8",
        }
    ]


def test_unlisted_directory_marks_scan_incomplete(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """A folder the walks cannot list makes the answer explicitly partial.

    The conflict scan walks the same archive: with the journals root hidden
    behind an unlistable directory, the day's digest state is unknown too, so
    `existing` is never null and the day is never reported as cleanly
    writable (M1-fix2: fail closed on a partial conflict scan).
    """
    import tools.digest.prepare as prepare_module

    _fragment(isolated_data_dir)
    real_iter = prepare_module.iter_journal_files_of_kind

    def _walk(folder, kinds, unreadable=None):
        if unreadable is not None:
            unreadable.append(folder)
        return iter(())

    monkeypatch.setattr(prepare_module, "iter_journal_files_of_kind", _walk)
    prepared = prepare_day(DAY)
    monkeypatch.setattr(prepare_module, "iter_journal_files_of_kind", real_iter)

    assert prepared["snapshot"]["complete"] is False
    assert prepared["snapshot"]["existing"] is None
    assert prepared["scan"]["complete"] is False
    assert prepared["scan"]["unreadable_paths"] == ["Journals", "Journals/2026/03"]
    assert prepared["existing"] is not None
    assert prepared["existing"]["id"] is None
    assert prepared["existing"]["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals"]},
    ]
    incomplete = {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals"]}
    assert prepared["problems"] == [
        {"kind": "unreadable_directory", "path": "Journals/2026/03"},
        incomplete,
    ]


def test_empty_day_prepare_then_write_refused(isolated_data_dir: Path):
    """An empty day prepares complete and its write is refused as empty input."""
    prepared = prepare_day(DAY)
    assert prepared["snapshot"] == {
        "complete": True,
        "day_boundary": "00:00",
        "inputs": [],
        "existing": None,
    }
    assert prepared["fragments"] == []
    assert prepared["inputs_total"] == 0
    payload = {
        "date": DAY,
        "body": BODY,
        "snapshot": {
            "complete": True,
            "day_boundary": prepared["day_boundary"],
            "inputs": [],
            "existing": None,
        },
    }
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"] == {
        "field": "snapshot.inputs",
        "reason": "empty_inputs",
    }
    assert not digest_path(DAY).exists()


def test_boundary_changed_between_prepare_and_write(isolated_data_dir: Path, tmp_path: Path):
    """A stale snapshot boundary refuses with ``E0901``.

    The setting is retired, so the mismatch is manufactured at the payload: a
    write whose echoed ``snapshot.day_boundary`` differs from the boundary the
    day is actually evaluated under (first write: ``00:00``) is refused.
    """
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    config = isolated_data_dir / ".life-index" / "config.yaml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('digest:\n  day_boundary: "05:00"\n', encoding="utf-8")

    # A leftover setting cannot change the effective boundary; only a payload
    # echoing a different boundary can disagree with it.
    payload = write_payload(prepared, BODY)
    payload["snapshot"]["day_boundary"] = "05:00"
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0901"
    assert result["error"]["details"]["differences"] == [
        {"kind": "day_boundary_changed", "expected": "05:00", "actual": "00:00"}
    ]
    assert not digest_path(DAY).exists()


# ---------------------------------------------------------------------------
# Row 57: search exclusion
# ---------------------------------------------------------------------------


def test_search_exclusion(isolated_data_dir: Path):
    """A digest is never searched, cached or listed as a journal."""
    import sqlite3

    from tools.build_index import build_all
    from tools.journal.__main__ import _handle_list, _parse_args
    from tools.search_journals.core import hierarchical_search

    word = "zebrafinch"
    fragment = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text=f"{word} in the fragment"
        ),
    )
    result = _write(isolated_data_dir, body=f"## {word}\n\nThe digest body says {word}.\n")
    assert result["success"] is True, result
    assert word in digest_path(DAY).read_text(encoding="utf-8")

    assert build_all(incremental=False)["success"] is True
    hits = hierarchical_search(query=word, level=3)["merged_results"]
    assert [Path(hit["path"]).name for hit in hits] == [fragment.name]

    conn = sqlite3.connect(str(isolated_data_dir / ".index" / "journals_fts.db"))
    try:
        fts_names = sorted(Path(row[0]).name for row in conn.execute("SELECT path FROM journals"))
    finally:
        conn.close()
    assert fts_names == [fragment.name]

    listed = json.loads(json.dumps(_handle_list(_parse_args(["list", "--recent"])), default=str))
    assert isinstance(listed, dict)
    listed_names = {
        Path(entry["path"]).name for entry in listed.get("journals", listed.get("results", []))
    }
    assert listed_names <= {fragment.name}
    assert digest_path(DAY).name not in listed_names


# ---------------------------------------------------------------------------
# M3 Slice A: optional day-level descriptive metadata, end to end
# ---------------------------------------------------------------------------

DESCRIPTIVE_FIELDS: dict = {
    "title": "Monday reset",
    "abstract": "One meeting moved; the rest held.",
    "location": "home office",
    "weather": "小雨",
    "project": "life-index",
    "topic": ["work", "learn"],
    "mood": ["calm", "focused"],
    "tags": ["meeting"],
    "people": ["李雷"],
}


def test_write_with_descriptive_fields_stores_the_documented_bytes(
    isolated_data_dir: Path,
):
    """The descriptive keys are flat front-matter keys in serializer order."""
    fragment = _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, BODY)
    payload.update(DESCRIPTIVE_FIELDS)
    result = write_digest(payload)
    assert result["success"] is True, result

    raw = digest_path(DAY).read_bytes()
    expected = (
        "---\n"
        "schema_version: 3\n"
        'title: "Monday reset"\n'
        f"date: {DAY}\n"
        'location: "home office"\n'
        'weather: "小雨"\n'
        'mood: ["calm", "focused"]\n'
        'people: ["李雷"]\n'
        'tags: ["meeting"]\n'
        'project: "life-index"\n'
        'topic: ["work", "learn"]\n'
        'abstract: "One meeting moved; the rest held."\n'
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{result["id"]}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        'inputs: [{"id": "%s", "path": "%s", "sha256": "%s"}]\n'
        "written_by:\n"
        "  persona: host-agent\n"
        "  harness: example-harness\n"
        "  model: example-model\n"
        f'written_at: "{result["written_at"]}"\n'
        "---\n"
        "\n"
        f"{BODY.strip()}\n"
    ) % (
        FRAGMENT_A_ID,
        rel_path(isolated_data_dir, fragment),
        hashlib.sha256(fragment.read_bytes()).hexdigest(),
    )
    assert raw == expected.encode("utf-8")

    stored = read_digest_file(digest_path(DAY))
    assert stored.problems == ()
    assert stored.descriptive == DESCRIPTIVE_FIELDS


def test_write_with_a_descriptive_subset_round_trips(isolated_data_dir: Path):
    """Any subset stores; only the supplied keys land in the frontmatter."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, BODY)
    payload.update({"mood": ["calm"], "topic": "life"})
    result = write_digest(payload)
    assert result["success"] is True, result

    raw = digest_path(DAY).read_bytes()
    assert b"title:" not in raw
    assert b'mood: ["calm"]' in raw
    assert b'topic: ["life"]' in raw

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["digest"]["descriptive"] == {"mood": ["calm"], "topic": ["life"]}

    # The replay of the exact payload stays idempotent, and prepare reports
    # the stored metadata back for a body-only rewrite.
    assert write_digest(payload)["deduplicated"] is True
    reprepared = prepare_day(DAY)
    assert reprepared["existing"]["descriptive"] == {"mood": ["calm"], "topic": ["life"]}


def test_legacy_ten_field_digest_still_shows_prepares_and_rewrites(
    isolated_data_dir: Path,
):
    """A hand-planted legacy digest with no descriptive fields keeps working."""
    from tools.lib.schema import SCHEMA_VERSION

    fragment = _fragment(isolated_data_dir)
    inputs = json.dumps(
        [
            {
                "id": FRAGMENT_A_ID,
                "path": rel_path(isolated_data_dir, fragment),
                "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
            }
        ]
    )
    target = digest_path(DAY)
    target.parent.mkdir(parents=True, exist_ok=True)
    legacy = (
        "---\n"
        "schema_version: 3\n"
        f"date: {DAY}\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{FRAGMENT_B_ID}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        f"inputs: {inputs}\n"
        'written_at: "2026-03-08T10:00:00+08:00"\n'
        "---\n"
        "\n"
        f"{BODY.strip()}\n"
    ).encode("utf-8")
    target.write_bytes(legacy)

    # Validates: prepare reports it as a clean existing digest.
    prepared = prepare_day(DAY)
    existing = prepared["existing"]
    assert existing is not None
    assert existing["problems"] == []
    assert existing["id"] == FRAGMENT_B_ID
    assert existing["descriptive"] == {}
    assert existing["written_by"] is None

    # Shows.
    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["digest"]["revision"] == 1
    assert shown["digest"]["descriptive"] == {}
    assert shown["stale"] is False

    # Rewrites cleanly; SCHEMA_VERSION stays 3.
    assert SCHEMA_VERSION == 3
    rewrite = write_digest(write_payload(prepared, BODY + "\nLegacy rewrite.\n"))
    assert rewrite["success"] is True, rewrite
    assert rewrite["revision"] == 2
    stored = read_digest_file(digest_path(DAY))
    assert stored.problems == ()
    assert stored.descriptive == {}
    assert stored.written_by == WRITTEN_BY
    assert target.read_bytes().startswith(b"---\nschema_version: 3\n")


def test_legacy_ten_field_digest_with_written_by_rewrites_and_replays(
    isolated_data_dir: Path,
):
    """The same legacy shape with written_by keeps its idempotent replay."""
    fragment = _fragment(isolated_data_dir)
    inputs = json.dumps(
        [
            {
                "id": FRAGMENT_A_ID,
                "path": rel_path(isolated_data_dir, fragment),
                "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
            }
        ]
    )
    target = digest_path(DAY)

    # Prepare while the day has no digest, then plant a legacy revision 1:
    # the retry of that payload is then the documented idempotent replay.
    prepared = prepare_day(DAY)
    assert prepared["snapshot"]["existing"] is None
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(
        (
            "---\n"
            "schema_version: 3\n"
            f"date: {DAY}\n"
            'kind: "digest"\n'
            'level: "day"\n'
            f'id: "{FRAGMENT_B_ID}"\n'
            "revision: 1\n"
            'day_boundary: "00:00"\n'
            f"inputs: {inputs}\n"
            "written_by:\n"
            "  persona: legacy-agent\n"
            'written_at: "2026-03-08T10:00:00+08:00"\n'
            "---\n"
            "\n"
            f"{BODY.strip()}\n"
        ).encode("utf-8")
    )

    payload = write_payload(prepared, BODY, written_by={"persona": "legacy-agent"})
    result = write_digest(payload)
    assert result["success"] is True, result
    assert result["revision"] == 1  # identical request: an idempotent replay
    assert result["deduplicated"] is True

    # A rewrite of the legacy digest works too, carrying the attribution.
    reprepared = prepare_day(DAY)
    assert reprepared["existing"]["problems"] == []
    rewrite = write_digest(
        write_payload(
            reprepared, BODY + "\nLegacy rewrite.\n", written_by={"persona": "legacy-agent"}
        )
    )
    assert rewrite["success"] is True, rewrite
    assert rewrite["revision"] == 2
    stored = read_digest_file(digest_path(DAY))
    assert stored.problems == ()
    assert stored.written_by == {"persona": "legacy-agent"}
    assert stored.descriptive == {}


# ---------------------------------------------------------------------------
# M3 Slice B (C3/D4): post-commit refresh envelope contract
# ---------------------------------------------------------------------------


def test_write_envelope_reports_non_blocking_post_commit_refresh(
    isolated_data_dir: Path,
):
    """A committed write refreshes derived projections non-blockingly."""
    _fragment(isolated_data_dir)
    result = _write(isolated_data_dir)

    assert result["success"] is True
    assert result["deduplicated"] is False
    assert result["write_outcome"] == "success"
    names = [item["name"] for item in result["side_effects"]]
    assert names == [
        "revision_publish",
        "journal_commit",
        "search_index",
        "legacy_indices",
        "index_b",
        "metadata_relations",
    ]
    # Phase 2B-2: the legacy human-readable Markdown indexes are on-demand
    # only; the write reports the shared honest skip instead of rebuilding.
    legacy_record = result["side_effects"][-3]
    assert legacy_record["phase"] == "post_commit"
    assert legacy_record["status"] == "skipped"
    assert legacy_record["blocking"] is False
    assert legacy_record["reason"] == "legacy_markdown_on_demand"
    assert "error" not in legacy_record
    assert "recovery_strategy" not in legacy_record
    refresh_records = result["side_effects"][-2:]
    for record in refresh_records:
        assert record["phase"] == "post_commit"
        assert record["status"] == "complete"
        assert record["blocking"] is False
        assert "recovery_strategy" not in record
    # The rebuildable derived artifacts exist; the legacy month index does not.
    assert not (isolated_data_dir / "Journals/2026/03/index_2026-03.md").exists()
    assert (isolated_data_dir / ".life-index/index-b/manifest.json").exists()
    # The relation projection stores the digest's outgoing links.
    from tools.lib.metadata_cache import query_backlinked_by_readonly

    backlinks, status = query_backlinked_by_readonly([DIGEST_REL])
    assert status == "ok"
    assert backlinks is not None


def test_replay_envelope_contract_is_unchanged_by_the_refresh(
    isolated_data_dir: Path,
):
    """A replay stays zero-write: no refresh records, index_status not_started."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    first = _write(isolated_data_dir)
    assert first["success"] is True

    replay = write_digest(write_payload(prepared, BODY))

    assert replay["success"] is True
    assert replay["deduplicated"] is True
    assert replay["write_outcome"] == "success"
    assert replay["index_status"] == "not_started"
    assert replay["side_effects_status"] == "complete"
    names = [item["name"] for item in replay["side_effects"]]
    assert names == ["revision_publish", "journal_commit", "search_index"]
    assert all(item["status"] == "skipped" for item in replay["side_effects"])


def test_prepare_exposes_stored_attachments_with_exif(isolated_data_dir: Path):
    """``fragments[].attachments`` carries the stored per-photo EXIF/GPS facts.

    The facts are the fragment's stored attachment entries verbatim (missing
    attachments = ``[]``); photo GPS reaches the digest as attachment evidence
    and ``snapshot.inputs`` stays the strict ``{id, path, sha256}`` triple.
    """
    from tests.unit.digest_test_support import FRAGMENT_C_ID

    fragment_id = FRAGMENT_C_ID
    path = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=(
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{fragment_id}"\n'
            f"date: {DAY}T09:15:00\n"
            'expressed_at: "' + f"{DAY}T09:15:00+08:00" + '"\n'
            "attachments: [{filename: p.jpg, rel_path: ../../../attachments/2026/03/p.jpg, "
            'description: "", exif: {capture_time: "2026-03-07T09:00:00+08:00", '
            "gps: {lat: 29.5625, lon: 106.553333}}}]\n"
            "---\n"
            "\n"
            f"{FRAGMENT_TEXT}\n"
        ),
    )
    prepared = prepare_day(DAY)
    assert prepared["success"] is True, prepared
    item = prepared["fragments"][0]
    assert item["attachments"] == [
        {
            "filename": "p.jpg",
            "rel_path": "../../../attachments/2026/03/p.jpg",
            "description": "",
            "exif": {
                "capture_time": "2026-03-07T09:00:00+08:00",
                "gps": {"lat": 29.5625, "lon": 106.553333},
            },
        }
    ]
    assert item["attachments"][0]["exif"]["gps"] == {"lat": 29.5625, "lon": 106.553333}
    # snapshot.inputs stays the strict triple, unaffected by attachments.
    assert prepared["snapshot"]["inputs"] == [
        {"id": fragment_id, "path": rel_path(isolated_data_dir, path), "sha256": item["sha256"]}
    ]
