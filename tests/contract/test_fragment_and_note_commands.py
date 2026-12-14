"""Contract tests for the fragment, note and edit commands.

The commands are executed through their real CLI entry points
(``tools.fragment.__main__`` and ``tools.edit_journal.__main__``) on an
isolated data directory. The flow pins the raw-fragment contract end to end:
``fragment add`` stores the user's words (replay-safe), ``edit`` refuses to
touch a fragment's own words and interpretation (``E0505``), accepts exactly
its factual fields without a weather coupling, and ``fragment note`` records
a user-confirmed correction beside the original words (replay-safe).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tools.edit_journal.__main__ import main as edit_main
from tools.fragment.__main__ import main as fragment_main
from tools.lib.fragment_notes import split_fragment_notes
from tools.lib.frontmatter import parse_frontmatter

EXPRESSED = "2026-04-01T09:15:00+08:00"


def _run_cli(monkeypatch: pytest.MonkeyPatch, capsys, cli_main, *argv: str) -> tuple[int, dict]:
    monkeypatch.setattr(sys, "argv", ["life-index", *argv])
    with pytest.raises(SystemExit) as exc_info:
        cli_main()
    payload = json.loads(capsys.readouterr().out)
    return exc_info.value.code, payload


def _add_fragment(monkeypatch, capsys, text: str, message_id: str) -> dict:
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": text,
                "expressed_at": EXPRESSED,
                "source": {"channel": "cli", "message_id": message_id},
            }
        ),
    )
    assert payload["success"] is True, payload
    return payload


# ---------------------------------------------------------------------------
# fragment add: the words land verbatim, the replay is free
# ---------------------------------------------------------------------------


def test_fragment_add_stores_the_words_verbatim(isolated_data_dir: Path, monkeypatch, capsys):
    payload = _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")

    rel = payload["rel_path"]
    assert rel.startswith("Journals/")
    path = isolated_data_dir / rel
    metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
    assert metadata["kind"] == "fragment"
    assert metadata["id"] == payload["id"]
    notes = split_fragment_notes(metadata, _body)
    assert notes.original_text == "The meeting was on Monday."
    assert notes.notes == ()


def test_fragment_add_replay_is_free(isolated_data_dir: Path, monkeypatch, capsys):
    _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")

    payload = _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")

    assert payload["deduplicated"] is True
    journals = list((isolated_data_dir / "Journals").rglob("life-index_*.md"))
    assert len(journals) == 1


# ---------------------------------------------------------------------------
# edit: a raw fragment keeps its words; its factual fields stay editable
# ---------------------------------------------------------------------------


def test_edit_cli_refuses_to_touch_a_fragments_words(
    isolated_data_dir: Path, monkeypatch, capsys
):
    added = _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")
    path = isolated_data_dir / added["rel_path"]
    before = path.read_bytes()

    code, payload = _run_cli(
        monkeypatch,
        capsys,
        edit_main,
        "--journal",
        str(path),
        "--append-content",
        "my own addition",
    )

    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0505"
    assert path.read_bytes() == before


def test_edit_cli_sets_location_without_weather_on_a_fragment(
    isolated_data_dir: Path, monkeypatch, capsys
):
    added = _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")
    path = isolated_data_dir / added["rel_path"]

    code, payload = _run_cli(
        monkeypatch,
        capsys,
        edit_main,
        "--journal",
        str(path),
        "--set-location",
        "Beijing, China",
    )

    assert code == 0
    assert payload["success"] is True
    metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
    assert metadata["location"] == "Beijing, China"
    assert "weather" not in metadata


def test_edit_cli_refuses_a_non_calendar_date_on_a_fragment(
    isolated_data_dir: Path, monkeypatch, capsys
):
    added = _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")
    path = isolated_data_dir / added["rel_path"]
    before = path.read_bytes()

    code, payload = _run_cli(
        monkeypatch,
        capsys,
        edit_main,
        "--journal",
        str(path),
        "--set-date",
        "2026-02-30",
    )

    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0001"
    assert payload["error"]["details"]["field"] == "date"
    assert path.read_bytes() == before


# ---------------------------------------------------------------------------
# fragment note: a user-confirmed correction lands beside the original words
# ---------------------------------------------------------------------------


def test_fragment_note_records_the_correction_and_replays_free(
    isolated_data_dir: Path, monkeypatch, capsys
):
    target = _add_fragment(monkeypatch, capsys, "The meeting was on Monday.", "m1")
    basis = _add_fragment(monkeypatch, capsys, "he said Monday in the call", "m2")

    note_payload = {
        "path": target["rel_path"],
        "expect_id": target["id"],
        "text": "用户确认：其实是周二。",
        "by": "host-agent",
        "based_on": [
            {"path": basis["rel_path"], "id": basis["id"], "quote": "he said Monday in the call"}
        ],
    }
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "note",
        "--data",
        json.dumps(note_payload),
    )

    assert code == 0
    assert payload["success"] is True
    assert payload["deduplicated"] is False

    path = isolated_data_dir / target["rel_path"]
    metadata, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    notes = split_fragment_notes(metadata, body)
    assert notes.original_text == "The meeting was on Monday."
    assert len(notes.notes) == 1
    assert notes.notes[0].text == "用户确认：其实是周二。"

    # The identical note request replays free: no second note block.
    code, replay = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "note",
        "--data",
        json.dumps(note_payload),
    )
    assert code == 0
    assert replay["deduplicated"] is True
    _metadata, body_after = parse_frontmatter(path.read_text(encoding="utf-8"))
    assert split_fragment_notes(_metadata, body_after).notes == notes.notes
