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


def test_edit_cli_refuses_to_touch_a_fragments_words(isolated_data_dir: Path, monkeypatch, capsys):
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


# ---------------------------------------------------------------------------
# fragment add: explicit archive `date` (Wave B1)
# ---------------------------------------------------------------------------


def test_fragment_add_explicit_date_files_into_history_month(
    isolated_data_dir: Path, monkeypatch, capsys
):
    """`date` controls filing; `expressed_at` stays the honest speaking time."""
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "历史补录的一句话",
                "date": "2026-05-15",
                "expressed_at": "2026-06-01T23:30:00+08:00",
            },
            ensure_ascii=False,
        ),
    )
    assert code == 0
    assert payload["success"] is True, payload
    assert payload["date"] == "2026-05-15"
    assert payload["expressed_at"] == "2026-06-01T23:30:00+08:00"
    assert payload["rel_path"].startswith("Journals/2026/05/life-index_2026-05-15_")

    metadata, _body = parse_frontmatter(
        (isolated_data_dir / payload["rel_path"]).read_text(encoding="utf-8")
    )
    assert metadata["date"] == "2026-05-15"
    assert metadata["expressed_at"] == "2026-06-01T23:30:00+08:00"


def test_fragment_add_datetime_date_stores_naive_wall_clock(
    isolated_data_dir: Path, monkeypatch, capsys
):
    """A date-time `date` strips its offset to the wall clock, never converts."""
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({"text": "x", "date": "2026-09-08T18:45+02:00"}),
    )
    assert code == 0
    assert payload["success"] is True, payload
    assert payload["date"] == "2026-09-08T18:45:00"
    assert payload["rel_path"].startswith("Journals/2026/09/life-index_2026-09-08_")


def test_fragment_add_refuses_impossible_archive_date(isolated_data_dir: Path, monkeypatch, capsys):
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({"text": "x", "date": "2026-02-30"}),
    )
    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0001"
    assert payload["error"]["details"]["field"] == "date"
    assert list((isolated_data_dir / "Journals").rglob("life-index_*.md")) == []


def test_fragment_add_attachments_follow_the_archive_date(
    isolated_data_dir: Path, monkeypatch, capsys, tmp_path: Path
):
    source = tmp_path / "backfill.txt"
    source.write_bytes(b"backfill-bytes")
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "带附件的历史补录",
                "date": "2026-05-15",
                "expressed_at": "2026-06-01T23:30:00+08:00",
                "attachments": [{"source_path": str(source)}],
            }
        ),
    )
    assert code == 0
    assert payload["success"] is True, payload
    assert payload["attachments"][0].startswith("../../../attachments/2026/05/")
    published = isolated_data_dir / "attachments" / "2026" / "05"
    assert [entry.name for entry in published.iterdir()] == ["backfill.txt"]


def test_fragment_add_dedupe_window_follows_the_archive_date(
    isolated_data_dir: Path, monkeypatch, capsys
):
    """Retries land in the archive date's month window, not expressed_at's."""
    base = {"text": "同一句话", "source": {"channel": "cli", "message_id": "backfill-1"}}
    first = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({**base, "date": "2026-05-15", "expressed_at": "2026-06-01T09:00:00+08:00"}),
    )[1]
    assert first["success"] is True, first

    # Same archive month (May +/- 1 covers June retries), same words: dedupe.
    replay = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({**base, "date": "2026-05-25", "expressed_at": "2026-06-03T09:00:00+08:00"}),
    )[1]
    assert replay["deduplicated"] is True, replay
    assert replay["date"] == "2026-05-15"

    # A retry filed in July scans July +/- 1: the May fragment is out of window.
    outside = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({**base, "date": "2026-07-10", "expressed_at": "2026-07-10T09:00:00+08:00"}),
    )[1]
    assert outside["success"] is True and outside["deduplicated"] is False, outside


# ---------------------------------------------------------------------------
# fragment add: per-photo EXIF/GPS facts on attachments (Wave B2)
# ---------------------------------------------------------------------------


def _make_exif_photo(
    path: Path,
    *,
    with_offset: bool = True,
    with_gps: bool = True,
    with_camera: bool = True,
) -> Path:
    from PIL import Image

    exif = Image.Exif()
    if with_camera:
        exif[271] = "Apple"
        exif[272] = "iPhone 15 Pro"
    exif.get_ifd(0x8769)[36867] = "2026:09:08 18:45:00"
    if with_offset:
        exif.get_ifd(0x8769)[0x9011] = "+08:00"
    if with_gps:
        gps_ifd = exif.get_ifd(0x8825)
        gps_ifd[1] = "N"
        gps_ifd[2] = (29.0, 33.0, 45.0)
        gps_ifd[3] = "E"
        gps_ifd[4] = (106.0, 33.0, 12.0)
        gps_ifd[5] = 0
        gps_ifd[6] = 250.0
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8)).save(path, format="JPEG", exif=exif.tobytes())
    return path


def test_fragment_add_stores_photo_exif_on_the_attachment(
    isolated_data_dir: Path, monkeypatch, capsys, tmp_path: Path
):
    photo = _make_exif_photo(tmp_path / "dinner.jpg")
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "晚饭的照片",
                "date": "2026-09-08",
                "attachments": [{"source_path": str(photo), "description": "晚饭"}],
            }
        ),
    )
    assert code == 0
    assert payload["success"] is True, payload
    assert payload["attachments"][0].endswith("dinner.jpg")
    exif = payload["attachment_exif"]
    assert len(exif) == 1
    assert exif[0]["rel_path"] == payload["attachments"][0]
    assert exif[0]["exif"]["capture_time"] == "2026-09-08T18:45:00+08:00"
    assert exif[0]["exif"]["gps"] == {"lat": 29.5625, "lon": 106.553333, "altitude": 250.0}
    assert exif[0]["exif"]["camera"] == "iPhone 15 Pro"

    metadata, _body = parse_frontmatter(
        (isolated_data_dir / payload["rel_path"]).read_text(encoding="utf-8")
    )
    stored_attachment = metadata["attachments"][0]
    assert stored_attachment["exif"] == exif[0]["exif"]
    # Photo GPS stays an attachment fact: never promoted to the fragment.
    assert "place" not in metadata
    assert "location" not in metadata


def test_fragment_add_naive_capture_time_is_stored_naive(
    isolated_data_dir: Path, monkeypatch, capsys, tmp_path: Path
):
    photo = _make_exif_photo(tmp_path / "naive.jpg", with_offset=False, with_camera=False)
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "无时区的照片",
                "date": "2026-09-08",
                "attachments": [{"source_path": str(photo)}],
            }
        ),
    )
    assert code == 0
    exif = payload["attachment_exif"]
    assert exif[0]["exif"]["capture_time"] == "2026-09-08T18:45:00"
    assert "+" not in exif[0]["exif"]["capture_time"]
    assert "camera" not in exif[0]["exif"]


def test_fragment_add_non_image_attachment_has_no_exif(
    isolated_data_dir: Path, monkeypatch, capsys, tmp_path: Path
):
    plain = tmp_path / "notes.txt"
    plain.write_text("not an image\n", encoding="utf-8")
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "纯文本附件",
                "date": "2026-09-08",
                "attachments": [{"source_path": str(plain)}],
            }
        ),
    )
    assert code == 0
    assert payload["success"] is True, payload
    assert payload["attachment_exif"] == []
    metadata, _body = parse_frontmatter(
        (isolated_data_dir / payload["rel_path"]).read_text(encoding="utf-8")
    )
    assert "exif" not in metadata["attachments"][0]


def test_fragment_add_compact_degraded_write_keeps_full_diagnostics(
    isolated_data_dir: Path, monkeypatch, capsys
):
    """A degraded write never collapses into the lean envelope under --compact."""
    from tools.fragment import core as fragment_core

    def _boom(*args, **kwargs):
        raise RuntimeError("fts exploded")

    monkeypatch.setattr(fragment_core, "_after_publish", _boom)
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({"text": "降级也要全诊断", "date": "2026-05-16"}),
        "--compact",
    )
    assert code == 0  # a committed fragment never turns into a failure
    assert payload["success"] is True
    assert payload["write_outcome"] == "success_degraded"
    assert payload["index_status"] == "degraded"
    assert "side_effects" in payload and "error" in payload and "events" in payload
    assert "stored_text" not in payload


def test_fragment_add_rejects_invalid_iso_offset_on_archive_date(
    isolated_data_dir: Path, monkeypatch, capsys
):
    """Impossible ISO offsets on archive date (e.g. +99:99) must be refused with E0001."""
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps({"text": "非法时区偏移测试", "date": "2026-05-15T10:00+99:99"}),
    )
    assert code == 1
    assert payload["success"] is False
    assert payload["error"]["code"] == "E0001"
    assert payload["error"]["details"]["field"] == "date"


def test_fragment_add_compact_incomplete_dedupe_keeps_full_diagnostics(
    isolated_data_dir: Path, monkeypatch, capsys
):
    """An incomplete dedupe scan is never hidden by --compact."""
    from tools.fragment import core as fragment_core

    def _incomplete_matches(*args, **kwargs):
        return [], 1

    monkeypatch.setattr(fragment_core, "_candidate_matches", _incomplete_matches)
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "去重窗口有不可读文件",
                "date": "2026-05-17",
                "source": {"channel": "test", "message_id": "m-inc-1"},
            }
        ),
        "--compact",
    )
    assert code == 0
    assert payload["success"] is True
    assert payload["dedupe_check"] == "incomplete"
    assert payload["dedupe_unreadable_count"] == 1
    assert "side_effects" in payload
    assert "stored_text" not in payload


def test_fragment_add_probes_exif_from_staged_bytes_on_space_tolerant_path(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch, capsys
):
    """Space-tolerant resolved attachments still retain per-photo EXIF from staged bytes."""
    from PIL import Image

    photo_dir = tmp_path / "photos"
    photo_dir.mkdir()
    real_photo = photo_dir / "川西合影2026.jpg"
    img = Image.new("RGB", (32, 24), color=(80, 120, 160))
    exif = Image.Exif()
    exif[0x0110] = "TestCam"
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[0x9003] = "2026:09:08 18:45:00"
    exif_ifd[0x9011] = "+08:00"
    img.save(real_photo, format="JPEG", exif=exif)

    # Pass a path with an extra CJK/digit space so attachment staging resolves via space-tolerance.
    spaced_input = str(photo_dir / "川西合影 2026.jpg")
    code, payload = _run_cli(
        monkeypatch,
        capsys,
        fragment_main,
        "add",
        "--data",
        json.dumps(
            {
                "text": "川西空格容错路径EXIF测试",
                "date": "2026-09-08",
                "attachments": [{"source_path": spaced_input}],
            }
        ),
    )
    assert code == 0
    assert payload["success"] is True, payload
    assert len(payload["attachment_exif"]) == 1
    assert payload["attachment_exif"][0]["exif"]["capture_time"] == "2026-09-08T18:45:00+08:00"
    assert payload["attachment_exif"][0]["exif"]["camera"] == "TestCam"
