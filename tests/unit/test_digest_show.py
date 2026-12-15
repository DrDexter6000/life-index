"""``digest show``: serving the stored digest, staleness on read and replies.

Contract test rows 36-44, adjusted by the LEAD ruling B1: ``show`` returns the
stored digest plus a staleness report computed now, the stored earlier
revisions, and the replies; an unreadable digest file is ``E0905``.
"""

from __future__ import annotations

import hashlib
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
from tools.digest.files import digest_path
from tools.digest.prepare import prepare_day
from tools.digest.show import show_digest
from tools.digest.write import write_digest
from tools.fragment.core import add_fragment
from tools.lib.paths import get_config_file

DAY = "2026-03-07"
DAY_2 = "2026-03-08"
FRAGMENT_TEXT = "The meeting moved to Tuesday."


def _fragment(
    data_dir: Path, *, day: str = DAY, seq: int = 1, fragment_id: str = FRAGMENT_A_ID
) -> Path:
    return write_fragment(
        data_dir,
        wall_day=day,
        seq=seq,
        content=fragment_content(
            fragment_id=fragment_id, wall=f"{day}T09:15:00", text=FRAGMENT_TEXT
        ),
    )


def _body(text: str = FRAGMENT_TEXT, *, fragment_id: str = FRAGMENT_A_ID) -> str:
    return f"## The day in short\n\n> {text} {marker(fragment_id)}\n"


def _write(data_dir: Path, body: str | None = None, *, day: str = DAY) -> dict:
    prepared = prepare_day(day)
    return write_digest(
        write_payload(prepared, body or _body(), snapshot=dict(prepared["snapshot"]))
    )


def _rewrite(data_dir: Path, body: str, *, day: str = DAY) -> dict:
    prepared = prepare_day(day)
    return write_digest(write_payload(prepared, body, snapshot=dict(prepared["snapshot"])))


def _reply(data_dir: Path, *, reply_to: list[dict], text: str = "It was Tuesday.") -> dict:
    return add_fragment(
        {
            "text": text,
            "expressed_at": f"{DAY_2}T08:40:00+08:00",
            "reply_to": reply_to,
        }
    )


def _kinds(result: dict) -> list[str]:
    return [reason["kind"] for reason in result["stale_reasons"]]


# ---------------------------------------------------------------------------
# Rows 36-38: the served digest and staleness on read
# ---------------------------------------------------------------------------


def test_show_serves_the_stored_digest(isolated_data_dir: Path):
    """The envelope carries the header, the body, the fingerprint and the scan."""
    fragment = _fragment(isolated_data_dir)
    written = _write(isolated_data_dir)
    assert written["success"] is True, written

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["schema_version"] == "m16.digest.v1"
    assert shown["displayed_revision"] == 1
    assert shown["error"] is None
    digest = shown["digest"]
    assert digest["id"] == written["id"]
    assert digest["date"] == DAY
    assert digest["level"] == "day"
    assert digest["revision"] == 1
    assert digest["revisions_available"] == [1]
    assert digest["rel_path"] == "Journals/2026/03/digest_2026-03-07.md"
    assert digest["file_sha256"] == hashlib.sha256(digest_path(DAY).read_bytes()).hexdigest()
    assert digest["day_boundary"] == "00:00"
    assert digest["inputs"] == [
        {
            "id": FRAGMENT_A_ID,
            "path": rel_path(isolated_data_dir, fragment),
            "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
        }
    ]
    assert digest["body"] == _body().strip()
    assert digest["parsed"] is True
    assert digest["problems"] == []
    assert digest["quotes"] == [
        {
            "body_line": 3,
            "claimed": True,
            "marker": FRAGMENT_A_ID[:8],
            "id": FRAGMENT_A_ID,
            "path": rel_path(isolated_data_dir, fragment),
            "text": FRAGMENT_TEXT,
            "verified": True,
        }
    ]
    assert shown["revisions"] == []
    assert shown["stale"] is False
    assert shown["stale_reasons"] == []
    assert shown["replies"] == []
    assert shown["replies_total"] == 0
    assert shown["scan"] == {
        "sources": {"complete": True, "unreadable_paths": [], "problems": []},
        "replies": {"complete": True, "unreadable_paths": [], "problems": []},
    }


def test_show_reports_an_added_fragment_as_stale(isolated_data_dir: Path):
    """A fragment attributed to the day after the write makes the digest stale."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    added = _fragment(isolated_data_dir, seq=2, fragment_id=FRAGMENT_B_ID)

    shown = show_digest(date_text=DAY)
    assert shown["stale"] is True
    assert _kinds(shown) == ["added"]
    assert shown["stale_reasons"][0]["path"] == rel_path(isolated_data_dir, added)
    # Nothing was deleted or re-pointed: the digest still names its original input.
    assert [item["id"] for item in shown["digest"]["inputs"]] == [FRAGMENT_A_ID]


def test_show_reports_a_changed_fragment_as_stale(isolated_data_dir: Path):
    """A note appended after the write changes the raw bytes and the answer."""
    from tools.fragment.note import add_note_to_fragment

    fragment = _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    rel = rel_path(isolated_data_dir, fragment)
    note = add_note_to_fragment(
        {
            "path": rel,
            "expect_id": FRAGMENT_A_ID,
            "text": "A correction.",
            "by": "host-agent",
            "based_on": [{"path": rel, "id": FRAGMENT_A_ID, "quote": FRAGMENT_TEXT}],
        }
    )
    assert note["success"] is True, note

    shown = show_digest(date_text=DAY)
    assert _kinds(shown) == ["content_changed"]
    assert shown["stale_reasons"][0]["expected"] != shown["stale_reasons"][0]["actual"]


def test_show_reports_a_changed_id_as_stale(isolated_data_dir: Path):
    """A fragment whose stored id changed is reported as ``id_changed``."""
    fragment = _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    text = fragment.read_text(encoding="utf-8").replace(FRAGMENT_A_ID, "f" * 32)
    fragment.write_text(text, encoding="utf-8", newline="")

    shown = show_digest(date_text=DAY)
    assert _kinds(shown) == ["id_changed"]
    assert shown["stale_reasons"][0]["expected"] == FRAGMENT_A_ID
    assert shown["stale_reasons"][0]["actual"] == "f" * 32


def test_show_reports_a_removed_source_as_stale(isolated_data_dir: Path):
    """A source that is gone is ``missing``; the digest is still served."""
    fragment = _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    before = digest_path(DAY).read_bytes()
    fragment.unlink()

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True
    assert _kinds(shown) == ["missing"]
    assert shown["stale_reasons"][0]["path"] == rel_path(isolated_data_dir, fragment)
    assert digest_path(DAY).read_bytes() == before


def test_all_sources_gone_digest_kept(isolated_data_dir: Path):
    """Every input deleted: the digest is still served, nothing is removed."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    for path in (isolated_data_dir / "Journals").rglob("life-index_*.md"):
        path.unlink()

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True
    assert shown["stale"] is True
    assert _kinds(shown) == ["missing"]
    assert shown["digest"]["quotes"][0]["verified"] == "source_missing"
    assert digest_path(DAY).is_file()


def test_show_judges_the_day_under_the_digests_own_boundary(isolated_data_dir: Path):
    """A leftover day-boundary setting cannot make a stored digest stale.

    The digest keeps the boundary it was written under (``00:00`` here): the
    retired ``digest.day_boundary`` setting is ignored on read, so nothing
    reports ``day_boundary_changed`` anymore.
    """
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    config = get_config_file()
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('digest:\n  day_boundary: "05:00"\n', encoding="utf-8")

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["stale"] is False
    assert shown["stale_reasons"] == []
    assert shown["digest"]["day_boundary"] == "00:00"


def test_show_serves_a_legacy_boundary_digest_under_its_own_boundary(
    isolated_data_dir: Path,
):
    """A stored ``04:00`` digest is served and judged under ``04:00``.

    A raw fragment at 02:00 on the next wall-clock day belongs to the legacy
    digest's day under that digest's own boundary: no false ``day_boundary_
    changed``, no false staleness, and no duplicate pending day for it.
    """
    from tests.unit.digest_test_support import DEFAULT_WRITTEN_BY, FRAGMENT_C_ID
    from tools.digest.files import digest_metadata, digest_path, render_digest
    from tools.digest.pending import pending_digests

    # Legacy world: the fragment is expressed at 02:00 on 2026-04-01 and a
    # ``04:00`` digest for 2026-03-31 covers it. The file is written directly
    # because a first write today can no longer store a ``04:00`` boundary.
    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-04-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_C_ID, wall="2026-04-01T02:00:00", text=FRAGMENT_TEXT
        ),
    )
    digest_id = "4444555566667777888899aaaabbbbcc"
    legacy_body = f"Night notes.\n\n> {FRAGMENT_TEXT} {marker(FRAGMENT_C_ID)}\n"
    legacy_inputs = [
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
                digest_id=digest_id,
                revision=1,
                day_boundary="04:00",
                inputs=legacy_inputs,
                written_by=dict(DEFAULT_WRITTEN_BY),
                written_at="2026-04-01T10:00:00+08:00",
            ),
            legacy_body,
        )
    )

    shown = show_digest(date_text="2026-03-31")
    assert shown["success"] is True, shown
    assert shown["digest"]["day_boundary"] == "04:00"
    assert shown["stale"] is False
    assert shown["stale_reasons"] == []
    # Historical revision N is validated under its own stored boundary too.
    historical = show_digest(date_text="2026-03-31", revision_text="1")
    assert historical["success"] is True
    assert historical["digest"]["quotes"][0]["verified"] is True

    # The already-covered fragment must not open a duplicate pending day on
    # 2026-04-01 under the natural-day rule, and the legacy day stays current.
    pending = pending_digests()
    assert pending["success"] is True, pending
    assert pending["pending"] == []
    assert pending["up_to_date_count"] == 1

    # An idempotent replay of the legacy write still succeeds: the payload is
    # what the original first write echoed (first write: existing = None).
    replay = write_digest(
        {
            "date": "2026-03-31",
            "body": legacy_body,
            "written_by": dict(DEFAULT_WRITTEN_BY),
            "snapshot": {
                "complete": True,
                "day_boundary": "04:00",
                "inputs": legacy_inputs,
                "existing": None,
            },
        }
    )
    assert replay["success"] is True, replay
    assert replay["deduplicated"] is True


# ---------------------------------------------------------------------------
# Rows 39-41: replies
# ---------------------------------------------------------------------------


def test_reply_without_version_is_unknown(isolated_data_dir: Path):
    """``reply_to: [{id}]`` answers an unknown revision, never a guessed one."""
    _fragment(isolated_data_dir)
    written = _write(isolated_data_dir)
    reply = _reply(isolated_data_dir, reply_to=[{"id": written["id"]}])
    assert reply["success"] is True, reply

    shown = show_digest(date_text=DAY)
    assert shown["replies_total"] == 1
    entry = shown["replies"][0]
    assert entry["id"] == reply["id"]
    assert entry["path"] == reply["rel_path"]
    assert entry["version"] is None
    assert entry["version_state"] == "version_unknown"
    assert entry["responds_to_revision"] is None
    assert entry["addressed_to_current_revision"] is False
    assert entry["text"] == "It was Tuesday."
    assert entry["quote"] is None
    assert entry["path_date"] == DAY_2


def test_reply_with_version_maps_to_revision(isolated_data_dir: Path):
    """A reply to revision 1 is reported with that number, never hidden."""
    _fragment(isolated_data_dir)
    written = _write(isolated_data_dir)
    _rewrite(isolated_data_dir, _body() + "\nA later paragraph.\n")
    assert show_digest(date_text=DAY)["digest"]["revision"] == 2

    old = _reply(
        isolated_data_dir,
        reply_to=[{"id": written["id"], "version": 1, "quote": FRAGMENT_TEXT}],
        text="It was Tuesday, not Monday.",
    )
    current = _reply(
        isolated_data_dir,
        reply_to=[{"id": written["id"], "version": 2}],
        text="Adding one more thought.",
    )
    unrecognized = _reply(
        isolated_data_dir,
        reply_to=[{"id": written["id"], "version": "draft"}],
        text="A version string the tool cannot read.",
    )
    assert old["success"] and current["success"] and unrecognized["success"]

    shown = show_digest(date_text=DAY)
    by_id = {entry["id"]: entry for entry in shown["replies"]}
    assert by_id[old["id"]]["version_state"] == "revision"
    assert by_id[old["id"]]["responds_to_revision"] == 1
    assert by_id[old["id"]]["addressed_to_current_revision"] is False
    assert by_id[old["id"]]["quote"] == FRAGMENT_TEXT
    assert by_id[current["id"]]["responds_to_revision"] == 2
    assert by_id[current["id"]]["addressed_to_current_revision"] is True
    assert by_id[unrecognized["id"]]["version_state"] == "version_unrecognized"
    assert by_id[unrecognized["id"]]["responds_to_revision"] is None
    assert shown["replies_total"] == 3


def test_prompt_reply_never_counts(isolated_data_dir: Path):
    """A ``{prompt, by}`` entry is conversation context, not a reply."""
    _fragment(isolated_data_dir)
    written = _write(isolated_data_dir)
    reply = _reply(
        isolated_data_dir,
        reply_to=[{"prompt": f"What about {written['id']}?", "by": "host-agent"}],
    )
    assert reply["success"] is True, reply

    shown = show_digest(date_text=DAY)
    assert shown["replies"] == []
    assert shown["replies_total"] == 0


def test_reply_to_another_digest_is_not_counted(isolated_data_dir: Path):
    """Only replies naming this digest's id count."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    other = "0123456789abcdef0123456789abcdef"
    reply = _reply(isolated_data_dir, reply_to=[{"id": other}])
    assert reply["success"] is True, reply
    assert show_digest(date_text=DAY)["replies_total"] == 0


# ---------------------------------------------------------------------------
# Rows 42-44: id lookup, revisions, unreadable file
# ---------------------------------------------------------------------------


def _copy_digest_to_day(data_dir: Path, *, source_day: str, target_day: str) -> Path:
    """A second valid day digest carrying the same id (test-only corruption)."""
    target = digest_path(target_day)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = digest_path(source_day).read_text(encoding="utf-8")
    content = content.replace(f"date: {source_day}", f"date: {target_day}", 1)
    target.write_text(content, encoding="utf-8", newline="")
    return target


def test_show_by_id_ambiguous(isolated_data_dir: Path):
    """Two day digests carrying one id are refused, naming both files."""
    _fragment(isolated_data_dir)
    written = _write(isolated_data_dir)
    duplicate = _copy_digest_to_day(isolated_data_dir, source_day=DAY, target_day=DAY_2)

    shown = show_digest(id_text=written["id"])
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0908"
    assert shown["error"]["details"]["id"] == written["id"]
    assert shown["error"]["details"]["rel_paths"] == [
        "Journals/2026/03/digest_2026-03-07.md",
        rel_path(isolated_data_dir, duplicate),
    ]


def test_show_by_id_lookup_incomplete(isolated_data_dir: Path):
    """No match plus an unreadable digest file is ``E0909``, never ``E0906``."""
    month = isolated_data_dir / "Journals" / "2026" / "03"
    month.mkdir(parents=True, exist_ok=True)
    monthly = month / f"digest_{DAY}.md"
    monthly.write_text("---\n- not a mapping\n---\n\nbroken\n", encoding="utf-8", newline="")

    shown = show_digest(id_text="a" * 32)
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0909"
    assert shown["error"]["details"]["unread_paths"] == 1
    assert shown["error"]["details"]["unreadable_paths"] == [f"Journals/2026/03/digest_{DAY}.md"]
    assert monthly.read_text(encoding="utf-8") == "---\n- not a mapping\n---\n\nbroken\n"


def test_show_by_id_single_match(isolated_data_dir: Path):
    """A unique id resolves the same digest a date selector would."""
    _fragment(isolated_data_dir)
    written = _write(isolated_data_dir)
    shown = show_digest(id_text=written["id"])
    assert shown["success"] is True
    assert shown["digest"]["rel_path"] == "Journals/2026/03/digest_2026-03-07.md"


def test_show_revision_historical_and_not_found(isolated_data_dir: Path):
    """``--revision`` serves the stored bytes, or refuses with ``E0907``."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    first_body = digest_path(DAY).read_bytes()
    _rewrite(isolated_data_dir, _body() + "\nA later paragraph.\n")

    shown = show_digest(date_text=DAY, revision_text="1")
    assert shown["success"] is True
    assert shown["displayed_revision"] == 1
    assert shown["digest"]["revision"] == 1
    assert shown["digest"]["body"] != _body().strip() + "\n\nA later paragraph."
    assert shown["digest"]["file_sha256"] == hashlib.sha256(first_body).hexdigest()
    # An old revision is history, not a claim about today.
    assert shown["stale"] is None
    assert shown["stale_reasons"] == []
    assert shown["revisions"] == [
        {
            "revision": 1,
            "rel_path": "Journals/2026/03/.revisions/digest_2026-03-07.rev1.md",
            "file_sha256": hashlib.sha256(first_body).hexdigest(),
            "problems": [],
        }
    ]

    missing = show_digest(date_text=DAY, revision_text="3")
    assert missing["success"] is False
    assert missing["error"]["code"] == "E0907"
    assert missing["error"]["details"] == {
        "date": DAY,
        "revision": 3,
        "revisions_available": [1, 2],
    }

    current = show_digest(date_text=DAY, revision_text="2")
    assert current["success"] is True
    assert current["displayed_revision"] == 2
    assert current["stale"] is False


def test_show_unreadable_digest_refused(isolated_data_dir: Path):
    """An existing file that is not a readable day digest is ``E0905`` (B1)."""
    target = digest_path(DAY)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("---\n- one\n- two\n---\n\nnot a digest\n", encoding="utf-8")
    before = target.read_bytes()

    shown = show_digest(date_text=DAY)
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0905"
    assert shown["error"]["details"]["problems"] == [{"kind": "unreadable_frontmatter"}]
    assert target.read_bytes() == before


def test_show_missing_digest_is_not_found(isolated_data_dir: Path):
    """A missing digest is a normal refusal naming the expected path."""
    shown = show_digest(date_text=DAY)
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0906"
    assert shown["error"]["details"] == {
        "date": DAY,
        "rel_path": "Journals/2026/03/digest_2026-03-07.md",
    }


def test_show_quote_verified_false_when_text_changed(isolated_data_dir: Path):
    """A stored quote that no longer matches the fragment is ``verified: false``."""
    fragment = _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    fragment.write_text(
        fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="Something else entirely."
        ),
        encoding="utf-8",
        newline="",
    )
    shown = show_digest(date_text=DAY)
    assert shown["digest"]["quotes"][0]["verified"] is False
    assert "content_changed" in _kinds(shown)


def test_show_quote_source_unknown(isolated_data_dir: Path):
    """A stored marker naming no input is reported, not guessed."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    target = digest_path(DAY)
    stored = target.read_text(encoding="utf-8")
    # Only the body carries the 8-character marker; the frontmatter carries the
    # full id, so replace the last occurrence.
    index = stored.rfind(FRAGMENT_A_ID[:8])
    target.write_text(
        stored[:index] + "deadbeef" + stored[index + 8 :], encoding="utf-8", newline=""
    )

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True
    assert shown["digest"]["quotes"][0]["verified"] == "source_unknown"
    assert shown["digest"]["quotes"][0]["marker"] == "deadbeef"
    assert shown["digest"]["quotes"][0]["id"] is None


def test_show_quote_source_ambiguous(isolated_data_dir: Path):
    """A stored marker matching several of the digest's inputs is ambiguous."""
    shared = "5bad8594"
    first = f"{shared}aaaaaaaaaaaaaaaaaaaaaaaa"
    second = f"{shared}bbbbbbbbbbbbbbbbbbbbbbbb"
    for seq, fragment_id in enumerate((first, second), start=1):
        write_fragment(
            isolated_data_dir,
            wall_day=DAY,
            seq=seq,
            content=fragment_content(
                fragment_id=fragment_id, wall=f"{DAY}T1{seq}:00:00", text=f"fragment {seq}"
            ),
        )
    prepared = prepare_day(DAY)
    body = f"> fragment 1 〔{first[:16]}〕\n"
    written = write_digest(write_payload(prepared, body, snapshot=dict(prepared["snapshot"])))
    assert written["success"] is True, written

    target = digest_path(DAY)
    stored = target.read_text(encoding="utf-8")
    index = stored.rfind(first[:16])
    target.write_text(stored[:index] + shared + stored[index + 16 :], encoding="utf-8", newline="")

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True
    assert shown["digest"]["quotes"][0]["verified"] == "source_ambiguous"


# ---------------------------------------------------------------------------
# Selector rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs, field",
    [
        ({}, "date"),
        ({"date_text": DAY, "id_text": "a" * 32}, "date"),
        ({"date_text": "2026-3-7"}, "date"),
        ({"id_text": "not-an-id"}, "id"),
        ({"id_text": "A" * 32}, "id"),
        ({"date_text": DAY, "revision_text": "0"}, "revision"),
        ({"date_text": DAY, "revision_text": "x"}, "revision"),
    ],
)
def test_show_selector_rules(isolated_data_dir: Path, kwargs: dict, field: str):
    """Exactly one valid selector, and an integer revision >= 1."""
    shown = show_digest(**kwargs)
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0001"
    assert shown["error"]["details"]["field"] == field


def test_show_creates_no_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """``show`` on a missing data directory creates nothing."""
    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    shown = show_digest(date_text=DAY)
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0906"
    assert not data_dir.exists()


def test_show_serves_revision_one_of_three(isolated_data_dir: Path):
    """Every stored revision stays reachable while the live file moves on."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    _rewrite(isolated_data_dir, _body() + "\nv2\n")
    _rewrite(isolated_data_dir, _body() + "\nv3\n")
    shown = show_digest(date_text=DAY, revision_text="1")
    assert shown["success"] is True
    assert shown["digest"]["revision"] == 1
    assert shown["digest"]["revisions_available"] == [1, 2, 3]
    assert show_digest(date_text=DAY)["displayed_revision"] == 3


# ---------------------------------------------------------------------------
# C6: serve the file the revision listing found, never one guessed by name
# ---------------------------------------------------------------------------


def _revisions_dir(data_dir: Path) -> Path:
    return data_dir / "Journals" / "2026" / "03" / ".revisions"


def test_show_serves_a_renamed_stored_revision(isolated_data_dir: Path):
    """A stored revision whose file name changed is still served by its number."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    _rewrite(isolated_data_dir, _body() + "\nv2\n")

    original = _revisions_dir(isolated_data_dir) / "digest_2026-03-07.rev1.md"
    renamed = original.with_name("digest_2026-03-07.rev1-keep.md")
    original.rename(renamed)

    listed = show_digest(date_text=DAY)
    assert listed["digest"]["revisions_available"] == [1, 2]
    assert [entry["rel_path"] for entry in listed["revisions"]] == [
        "Journals/2026/03/.revisions/digest_2026-03-07.rev1-keep.md"
    ]

    shown = show_digest(date_text=DAY, revision_text="1")
    assert shown["success"] is True, shown
    assert shown["displayed_revision"] == 1
    assert shown["digest"]["path"] == str(renamed)
    assert shown["digest"]["revision"] == 1
    assert shown["digest"]["body"] == _body().strip()


def test_show_refuses_a_duplicated_stored_revision(isolated_data_dir: Path):
    """Two stored files claiming one revision are both reported, never picked from."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    _rewrite(isolated_data_dir, _body() + "\nv2\n")

    revisions = _revisions_dir(isolated_data_dir)
    first = revisions / "digest_2026-03-07.rev1.md"
    second = revisions / "digest_2026-03-07.rev9.md"
    second.write_bytes(first.read_bytes())

    listed = show_digest(date_text=DAY)
    assert listed["success"] is True
    assert listed["digest"]["revisions_available"] == [1, 2]
    duplicates = [
        entry
        for entry in listed["revisions"]
        if entry["problems"] and entry["problems"][0]["kind"] == "duplicate_revision"
    ]
    assert len(duplicates) == 2
    problem = duplicates[0]["problems"][0]
    assert problem == {
        "kind": "duplicate_revision",
        "revision": 1,
        "rel_paths": [
            "Journals/2026/03/.revisions/digest_2026-03-07.rev1.md",
            "Journals/2026/03/.revisions/digest_2026-03-07.rev9.md",
        ],
    }
    assert duplicates[1]["problems"][0] == problem

    shown = show_digest(date_text=DAY, revision_text="1")
    assert shown["success"] is False
    assert shown["error"]["code"] == "E0905"
    assert shown["error"]["details"]["problems"] == [problem]
    # The current revision is still served.
    assert show_digest(date_text=DAY, revision_text="2")["success"] is True


# ---------------------------------------------------------------------------
# C7: one pass — every fragment and every stored revision is read at most once
# ---------------------------------------------------------------------------


def test_show_reads_each_file_at_most_once(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """``show`` derives the day and the replies from one archive pass."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    _rewrite(isolated_data_dir, _body() + "\nv2\n")
    _rewrite(isolated_data_dir, _body() + "\nv3\n")
    reply = _reply(isolated_data_dir, reply_to=[{"id": _digest_id(), "version": 1}])
    assert reply["success"] is True, reply

    counts: dict[Path, int] = {}
    original = Path.read_bytes

    def counting(self: Path) -> bytes:
        counts[self] = counts.get(self, 0) + 1
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", counting)
    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown

    fragments = [path for path in counts if path.name.startswith("life-index_")]
    revision_files = [path for path in counts if ".rev" in path.name]
    digest_files = [
        path for path in counts if path.name.startswith("digest_") and path not in revision_files
    ]
    assert fragments and revision_files and digest_files
    assert max(counts[path] for path in fragments) == 1
    assert max(counts[path] for path in revision_files) == 1
    assert max(counts[path] for path in digest_files) == 1
    assert shown["replies_total"] == 1


def test_show_revision_reads_each_file_at_most_once(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """Serving a stored revision replays no read either."""
    _fragment(isolated_data_dir)
    _write(isolated_data_dir)
    _rewrite(isolated_data_dir, _body() + "\nv2\n")
    _rewrite(isolated_data_dir, _body() + "\nv3\n")

    counts: dict[Path, int] = {}
    original = Path.read_bytes

    def counting(self: Path) -> bytes:
        counts[self] = counts.get(self, 0) + 1
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", counting)
    shown = show_digest(date_text=DAY, revision_text="1")
    assert shown["success"] is True, shown
    assert shown["displayed_revision"] == 1
    assert max(counts.values()) == 1


def _digest_id() -> str:
    """The id of the digest written for ``DAY`` by these helpers."""
    from tools.digest.files import read_digest_file

    return str(read_digest_file(digest_path(DAY)).id)


# ---------------------------------------------------------------------------
# M1-fix2: a digest named for a day that does not exist is a problem file —
# show refuses it with a structured envelope instead of crashing
# ---------------------------------------------------------------------------


def _plant_impossible_digest(data_dir: Path) -> str:
    """``digest_2026-02-30.md`` with valid-looking frontmatter (quoted date)."""
    digest_id = "5bad8594aa11bb22cc33dd44ee55ff66"
    target = data_dir / "Journals" / "2026" / "02" / "digest_2026-02-30.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    block = (
        "---\n"
        "schema_version: 3\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{digest_id}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        "inputs:\n"
        f"  - id: {digest_id}\n"
        "    path: Journals/2026/02/life-index_2026-02-28_001.md\n"
        "    sha256: " + "0" * 64 + "\n"
        'written_at: "2026-03-01T10:00:00+08:00"\n'
        'date: "2026-02-30"\n'
        "---\n"
        "\n"
        "A day that does not exist.\n"
    )
    target.write_bytes(block.encode("utf-8"))
    return digest_id


def test_show_by_id_refuses_an_impossible_day_digest_without_crashing(
    isolated_data_dir: Path,
):
    """The impossible day digest is a reported problem, never a matched digest."""
    digest_id = _plant_impossible_digest(isolated_data_dir)

    result = show_digest(id_text=digest_id)

    assert result["success"] is False
    # Structured refusal with no ValueError escaping.
    assert result["error"]["code"] == "E0909"  # DIGEST_LOOKUP_INCOMPLETE
    assert result["error"]["details"]["id"] == digest_id
    assert result["error"]["details"]["unreadable_paths"] == [
        "Journals/2026/02/digest_2026-02-30.md"
    ]


def test_show_by_date_refuses_an_impossible_day_as_invalid_input(
    isolated_data_dir: Path,
):
    from tools.lib.errors import ErrorCode

    _plant_impossible_digest(isolated_data_dir)

    result = show_digest(date_text="2026-02-30")

    assert result["success"] is False
    assert result["error"]["code"] == ErrorCode.INVALID_INPUT


def test_resolved_day_digest_guard_refuses_an_unresolvable_filename(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """Defensive: show returns a structured refusal, never a ValueError crash.

    Every matched digest already passes the filename shape, so the guard is
    unreachable through the normal path; this pins the promise directly.
    """
    from tools.digest.files import digest_path, read_digest_bytes
    from tools.lib.entry_id import new_entry_id

    day = "2026-03-07"
    target = digest_path(day)
    target.parent.mkdir(parents=True, exist_ok=True)
    block = (
        "---\n"
        "schema_version: 3\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{new_entry_id()}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        "inputs: []\n"
        'written_at: "2026-03-08T10:00:00+08:00"\n'
        f"date: {day}\n"
        "---\n"
        "\n"
        "body\n"
    )
    digest = read_digest_bytes(block.encode("utf-8"), target)

    def fake_find_by_id(digest_id):
        # Pretend the resolver matched a file whose filename day is not a
        # real calendar date: the guard must refuse instead of crashing.
        return read_digest_bytes(
            block.encode("utf-8"),
            isolated_data_dir / "Journals" / "2026" / "02" / "digest_2026-02-30.md",
        )

    monkeypatch.setattr("tools.digest.show._find_by_id", fake_find_by_id)

    result = show_digest(id_text=digest.id)

    assert result["success"] is False
    assert result["error"]["code"] == "E0905"  # DIGEST_FILE_INVALID


# ---------------------------------------------------------------------------
# M3 Slice A: the served digest carries the selected revision's descriptive
# metadata
# ---------------------------------------------------------------------------


def test_show_returns_the_stored_descriptive_fields(isolated_data_dir: Path):
    """``digest.descriptive`` is exactly the selected revision's metadata."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, _body(), snapshot=dict(prepared["snapshot"]))
    payload.update(
        {
            "title": "Monday reset",
            "abstract": "One meeting moved.",
            "location": "home office",
            "weather": "小雨",
            "project": "life-index",
            "topic": ["work"],
            "mood": ["calm"],
            "tags": ["meeting"],
            "people": ["李雷"],
        }
    )
    assert write_digest(payload)["success"] is True

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["digest"]["descriptive"] == {
        "title": "Monday reset",
        "abstract": "One meeting moved.",
        "location": "home office",
        "weather": "小雨",
        "project": "life-index",
        "topic": ["work"],
        "mood": ["calm"],
        "tags": ["meeting"],
        "people": ["李雷"],
    }


def test_show_of_a_legacy_digest_reports_empty_descriptive(isolated_data_dir: Path):
    """A 10-field digest (written_by included) shows ``descriptive == {}``."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    assert write_digest(
        write_payload(prepared, _body(), snapshot=dict(prepared["snapshot"]))
    )["success"] is True

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["digest"]["written_by"] is not None
    assert shown["digest"]["descriptive"] == {}


def test_show_revision_n_returns_that_revisions_descriptive(isolated_data_dir: Path):
    """``--revision N`` serves the metadata stored by that revision."""
    _fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    first_payload = write_payload(prepared, _body(), snapshot=dict(prepared["snapshot"]))
    first_payload.update({"mood": ["calm"], "title": "v1 title"})
    assert write_digest(first_payload)["success"] is True

    reprepared = prepare_day(DAY)
    second_payload = write_payload(
        reprepared, _body() + "\nv2\n", snapshot=dict(reprepared["snapshot"])
    )
    second_payload.update({"mood": ["focused"], "title": "v1 title"})
    assert write_digest(second_payload)["success"] is True

    shown_old = show_digest(date_text=DAY, revision_text="1")
    assert shown_old["success"] is True, shown_old
    assert shown_old["digest"]["descriptive"] == {"mood": ["calm"], "title": "v1 title"}
    shown_new = show_digest(date_text=DAY)
    assert shown_new["digest"]["descriptive"] == {"mood": ["focused"], "title": "v1 title"}
