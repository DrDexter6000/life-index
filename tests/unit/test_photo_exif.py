#!/usr/bin/env python3
"""Unit tests for shared photo/EXIF helpers (tools/lib/photo_exif.py) and the
native HEIC/HEIF photo adapter integration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import tools.ingest.adapters._exif_common as exif_common
from tools.ingest.adapters import photo_timeline
from tools.lib import photo_exif
from tools.lib.photo_exif import (
    HEIF_EXTENSIONS,
    JPEG_EXTENSIONS,
    ORIENTATION_MAP,
    SUPPORTED_PHOTO_EXTENSIONS,
    UNSUPPORTED_RAW_PHOTO_EXTENSIONS,
    canonical_photo_extension,
    canonicalize_gps,
    compute_metadata_hash,
    decode_exif_text,
    exif_date_to_iso,
    extract_exif_facts,
    gps_to_decimal,
    gps_to_fingerprint_string,
    guess_media_content_type,
    inspect_image_file,
    normalize_exif_offset,
    normalize_orientation,
    parse_capture_time,
    read_exif_offset,
    register_heif_support,
)


def _make_photo(
    path: Path,
    fmt: str = "HEIF",
    *,
    size: tuple[int, int] = (24, 32),
    color: tuple[int, int, int] = (10, 20, 30),
    make: str = "Apple",
    model: str = "iPhone 15 Pro",
    date_original: str = "2026:09:06 13:28:45",
    offset_original: str = "+08:00",
    with_gps: bool = True,
    orientation: int | None = 1,
) -> Path:
    from PIL import Image

    if fmt == "HEIF":
        import pillow_heif

        pillow_heif.register_heif_opener()
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    exif = Image.Exif()
    if make:
        exif[271] = make
    if model:
        exif[272] = model
    if orientation is not None:
        exif[274] = orientation
    if date_original:
        exif.get_ifd(0x8769)[36867] = date_original
    if offset_original:
        exif.get_ifd(0x8769)[0x9011] = offset_original
    if with_gps:
        gps_ifd = exif.get_ifd(0x8825)
        gps_ifd[1] = "N"
        gps_ifd[2] = (29.0, 33.0, 45.0)
        gps_ifd[3] = "E"
        gps_ifd[4] = (106.0, 33.0, 12.0)
        gps_ifd[5] = 0
        gps_ifd[6] = 250.0
    has_tags = bool(make or model or date_original or offset_original or with_gps or orientation)
    save_kwargs: dict[str, Any] = {"format": fmt}
    if has_tags:
        save_kwargs["exif"] = exif.tobytes()
    img.save(path, **save_kwargs)
    return path


# ---------------------------------------------------------------------------
# Constants + content-type / extension SSOT
# ---------------------------------------------------------------------------


def test_format_extension_constants() -> None:
    assert JPEG_EXTENSIONS == frozenset({".jpg", ".jpeg"})
    assert HEIF_EXTENSIONS == frozenset({".heic", ".heif"})
    assert SUPPORTED_PHOTO_EXTENSIONS == JPEG_EXTENSIONS | HEIF_EXTENSIONS
    assert {".dng", ".cr2", ".nef", ".arw"} <= UNSUPPORTED_RAW_PHOTO_EXTENSIONS
    assert ORIENTATION_MAP[1] == "normal"
    assert ORIENTATION_MAP[6] == "rotate_90_cw"


@pytest.mark.parametrize(
    "path, expected",
    [
        ("photo.heic", "image/heic"),
        ("photo.HEIC", "image/heic"),
        ("photo.heif", "image/heif"),
        ("photo.jpg", "image/jpeg"),
        ("photo.jpeg", "image/jpeg"),
        ("photo.png", "image/png"),
        ("photo.webp", "image/webp"),
        ("photo.gif", "image/gif"),
        ("photo.bmp", "image/bmp"),
        ("photo.svg", "image/svg+xml"),
        ("photo.tif", "image/tiff"),
        ("photo.tiff", "image/tiff"),
        ("notes.txt", "text/plain"),
    ],
)
def test_guess_media_content_type_explicit_and_fallback(path: str, expected: str) -> None:
    assert guess_media_content_type(path) == expected
    assert guess_media_content_type(Path(path)) == expected


def test_guess_media_content_type_unknown_returns_none() -> None:
    assert guess_media_content_type("file.unknownext") is None


@pytest.mark.parametrize(
    "media_type, source_rel_path, expected",
    [
        ("image/heic", "", ".heic"),
        (".heic", "", ".heic"),
        ("", "photos/IMG_0001.heic", ".heic"),
        ("image/heif", "", ".heif"),
        (".heif", "", ".heif"),
        ("", "photos/IMG_0001.heif", ".heif"),
        ("image/jpeg", "photo.jpg", ".jpg"),
        ("image/png", "photo.png", ".jpg"),
        ("", "", ".jpg"),
    ],
)
def test_canonical_photo_extension(media_type: str, source_rel_path: str, expected: str) -> None:
    assert canonical_photo_extension(media_type, source_rel_path) == expected


# ---------------------------------------------------------------------------
# Pure EXIF helpers
# ---------------------------------------------------------------------------


def test_gps_helpers_accept_rational_tuples_and_floats() -> None:
    assert gps_to_decimal(((29, 1), (33, 1), (45, 1))) == pytest.approx(29.5625)
    assert gps_to_decimal((29.0, 33.0, 45.0)) == pytest.approx(29.5625)
    assert gps_to_decimal(((29, 0), (33, 1), (45, 1))) is None
    assert gps_to_decimal((1, 2)) is None

    gps = canonicalize_gps(
        {
            1: "N",
            2: ((29, 1), (33, 1), (45, 1)),
            3: "W",
            4: ((106, 1), (33, 1), (12, 1)),
            5: 1,
            6: (10, 1),
        }
    )
    assert gps is not None
    assert gps["latitude"] == pytest.approx(29.5625)
    assert gps["longitude"] == pytest.approx(-106.5533333)
    assert gps["altitude"] == pytest.approx(-10.0)
    assert gps["source"] == "exif.GPSInfo"

    pillowed = canonicalize_gps(
        {
            1: "N",
            2: (29.0, 33.0, 45.0),
            3: "E",
            4: (106.0, 33.0, 12.0),
            5: b"\x00",
            6: 250.0,
        }
    )
    assert pillowed is not None
    assert pillowed["latitude"] == pytest.approx(29.5625)
    assert pillowed["altitude"] == pytest.approx(250.0)
    assert canonicalize_gps({}) is None


def test_gps_fingerprint_and_metadata_hash() -> None:
    assert gps_to_fingerprint_string(None) == ""
    gps = canonicalize_gps(
        {
            1: "N",
            2: (29.0, 33.0, 45.0),
            3: "E",
            4: (106.0, 33.0, 12.0),
            6: 250.0,
        }
    )
    assert gps_to_fingerprint_string(gps) == "29.562500,106.553333,250.0"

    h1 = compute_metadata_hash("2026-09-06T13:28:45", gps, "Apple", "iPhone 15 Pro", 1)
    h2 = compute_metadata_hash("2026-09-06T13:28:45", gps, "Apple", "iPhone 15 Pro", 1)
    h3 = compute_metadata_hash("2026-09-06T13:28:45", gps, "Apple", "iPhone 15 Pro", 6)
    assert h1 == h2
    assert h1.startswith("sha256:") and len(h1) == len("sha256:") + 64
    assert h1 != h3


def test_parse_capture_time_returns_four_tuple_with_offset_authority() -> None:
    result = parse_capture_time(
        {
            "DateTimeOriginal": "2024:06:15 10:30:00",
            "DateTimeDigitized": "2024:06:15 09:00:00",
            "DateTime": "2024:06:15 08:00:00",
            "OffsetTimeOriginal": "+05:30",
        }
    )
    assert isinstance(result, tuple) and len(result) == 4
    iso, tag, conflicts, authority = result
    assert iso == "2024-06-15T10:30:00"
    assert tag == "DateTimeOriginal"
    assert conflicts == []
    assert authority == "exif_offset"

    _iso, _tag, _conflicts, naive_authority = parse_capture_time(
        {"DateTimeOriginal": "2024:06:15 10:30:00"}
    )
    assert naive_authority == "exif_naive"

    _iso, _tag, _conflicts, sibling_authority = parse_capture_time(
        {
            "DateTimeOriginal": "2024:06:15 10:30:00",
            "OffsetTimeDigitized": "+05:30",
        }
    )
    assert sibling_authority == "exif_naive"

    missing_iso, missing_tag, missing_conflicts, missing_authority = parse_capture_time({})
    assert missing_iso is None
    assert missing_tag is None
    assert missing_authority is None
    assert any(c.get("code") == "PHOTO_CAPTURE_TIME_MISSING" for c in missing_conflicts)


def test_parse_capture_time_ambiguous_dates_conflict() -> None:
    iso, tag, conflicts, authority = parse_capture_time(
        {
            "DateTimeOriginal": "2024:06:15 10:30:00",
            "DateTimeDigitized": "2025:01:01 00:00:00",
        }
    )
    assert iso == "2024-06-15T10:30:00"
    assert tag == "DateTimeOriginal"
    assert any(c.get("code") == "PHOTO_CAPTURE_TIME_AMBIGUOUS" for c in conflicts)
    assert authority == "exif_naive"


def test_exif_offset_date_orientation_and_text_helpers() -> None:
    assert normalize_exif_offset("+05:30") == "+05:30"
    assert normalize_exif_offset("+0530") == "+05:30"
    assert normalize_exif_offset("0500") is None
    assert normalize_exif_offset("+14:00") == "+14:00"
    assert normalize_exif_offset("+14:30") is None
    assert (
        read_exif_offset(
            {"DateTimeOriginal": "2024:06:15 10:30:00", "OffsetTimeOriginal": "+05:30"},
            "DateTimeOriginal",
        )
        == "+05:30"
    )
    assert (
        read_exif_offset(
            {"DateTimeOriginal": "2024:06:15 10:30:00", "OffsetTimeDigitized": "+05:30"},
            "DateTimeOriginal",
        )
        is None
    )
    assert exif_date_to_iso("2024:06:15 10:30:00") == "2024-06-15T10:30:00"
    assert exif_date_to_iso("short") is None

    orientation, warnings = normalize_orientation({})
    assert orientation is None
    assert warnings[0]["code"] == "PHOTO_ORIENTATION_MISSING"
    orientation, warnings = normalize_orientation({"Orientation": 6})
    assert orientation == {"exif_value": 6, "display_hint": "rotate_90_cw"}
    assert warnings == []

    assert decode_exif_text(None) == ""
    assert decode_exif_text(b"Apple") == "Apple"
    assert decode_exif_text(123) == "123"


def test_exif_common_reexports_shared_helpers() -> None:
    assert exif_common.ADAPTER_ID == photo_exif.ADAPTER_ID
    assert exif_common.ADAPTER_VERSION == photo_exif.ADAPTER_VERSION
    assert exif_common.ORIENTATION_MAP is photo_exif.ORIENTATION_MAP
    assert exif_common.gps_to_decimal is photo_exif.gps_to_decimal
    assert exif_common.canonicalize_gps is photo_exif.canonicalize_gps
    assert exif_common.gps_to_fingerprint_string is photo_exif.gps_to_fingerprint_string
    assert exif_common.compute_metadata_hash is photo_exif.compute_metadata_hash
    assert exif_common.parse_capture_time is photo_exif.parse_capture_time
    assert exif_common.normalize_orientation is photo_exif.normalize_orientation
    assert exif_common._read_exif_offset is photo_exif.read_exif_offset
    assert exif_common._normalise_exif_offset is photo_exif.normalize_exif_offset
    assert exif_common._exif_date_to_iso is photo_exif.exif_date_to_iso
    assert exif_common._text_ref is photo_exif.text_ref
    assert exif_common._rational_to_float is photo_exif.rational_to_float


# ---------------------------------------------------------------------------
# HEIF decoder seam
# ---------------------------------------------------------------------------


def test_heif_registration_is_idempotent() -> None:
    assert register_heif_support() is True
    assert photo_exif.is_heif_available() is True
    assert register_heif_support() is True


def test_register_heif_support_returns_false_when_import_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "pillow_heif" or name.startswith("pillow_heif."):
            raise ImportError("pillow_heif missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(photo_exif, "_heif_registration_attempted", False)
    monkeypatch.setattr(photo_exif, "_heif_registered", False)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert photo_exif.register_heif_support() is False
    assert photo_exif.is_heif_available() is False


def test_scan_heic_fallback_when_heif_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "photos"
    _make_photo(src / "shot.jpg", "JPEG", color=(1, 2, 3))
    _make_photo(src / "a.heic", "HEIF", color=(4, 5, 6))
    _make_photo(src / "b.heif", "HEIF", color=(7, 8, 9))
    monkeypatch.setattr(photo_exif, "is_heif_available", lambda: False)

    result = photo_timeline.scan_photo_directory(src)

    assert len(result["records"]) == 1
    assert result["records"][0]["attachments"][0]["source_rel_path"] == "shot.jpg"
    warnings = [w for w in result["warnings"] if w.get("code") == "PHOTO_UNSUPPORTED_FORMAT"]
    assert len(warnings) == 2
    assert {w.get("format") for w in warnings} == {".heic", ".heif"}
    assert all(w.get("runnable") is False for w in warnings)
    assert all(w.get("preview_available") is False for w in warnings)


def test_scan_heic_fallback_when_adapter_seam_patched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "photos"
    _make_photo(src / "a.heic", "HEIF")
    monkeypatch.setattr(photo_timeline, "is_heif_available", lambda: False)

    result = photo_timeline.scan_photo_directory(src)

    assert result["records"] == []
    assert any(
        w.get("code") == "PHOTO_UNSUPPORTED_FORMAT" and w.get("format") == ".heic"
        for w in result["warnings"]
    )


def test_scan_raw_formats_emit_unsupported_format(tmp_path: Path) -> None:
    src = tmp_path / "photos"
    src.mkdir()
    (src / "raw.dng").write_bytes(b"dng")
    (src / "raw.cr2").write_bytes(b"cr2")

    result = photo_timeline.scan_photo_directory(src)

    assert result["records"] == []
    warnings = [w for w in result["warnings"] if w.get("code") == "PHOTO_UNSUPPORTED_FORMAT"]
    assert len(warnings) == 2
    assert {w.get("format") for w in warnings} == {".dng", ".cr2"}
    assert all(w.get("runnable") is False for w in warnings)
    assert all(w.get("preview_available") is False for w in warnings)


# ---------------------------------------------------------------------------
# Native HEIC/HEIF facts + graceful degradation + inspect
# ---------------------------------------------------------------------------


def test_extract_exif_facts_returns_additive_keys_for_heic(tmp_path: Path) -> None:
    photo = _make_photo(tmp_path / "iphone.heic", "HEIF")

    facts, conflicts, warnings = extract_exif_facts(photo, "iphone.heic")

    assert conflicts == []
    assert warnings == []
    assert facts["decodable"] is True
    assert facts["image_format"] == "HEIF"
    assert facts["width"] == 24
    assert facts["height"] == 32
    assert facts["has_exif"] is True
    assert facts["exif_tag_count"] > 0
    assert facts["exif_readable"] is True
    assert facts["capture_time_iso"] == "2026-09-06T13:28:45"
    assert facts["capture_source_tag"] == "DateTimeOriginal"
    assert facts["timezone_authority"] == "exif_offset"
    assert facts["offset"] == "+08:00"
    assert facts["camera_make"] == "Apple"
    assert facts["camera_model"] == "iPhone 15 Pro"
    assert facts["orientation"] == 1
    assert facts["orientation_hint"] == "normal"
    assert facts["gps"]["source"] == "exif.GPSInfo"
    assert facts["gps"]["latitude"] == pytest.approx(29.5625)


def test_scan_native_heic_heif_first_class_and_rederive(tmp_path: Path) -> None:
    src = tmp_path / "photos"
    heic = _make_photo(src / "iphone.heic", "HEIF", color=(1, 2, 3))
    heif = _make_photo(src / "tablet.heif", "HEIF", color=(4, 5, 6))

    result = photo_timeline.scan_photo_directory(src)

    assert len(result["records"]) == 2
    assert "PHOTO_UNSUPPORTED_FORMAT" not in [w.get("code") for w in result["warnings"]]
    by_src = {record["attachments"][0]["source_rel_path"]: record for record in result["records"]}
    assert by_src["iphone.heic"]["attachments"][0]["media_type"] == "image/heic"
    assert by_src["iphone.heic"]["attachments"][0]["target_rel_path"].endswith(".heic")
    assert by_src["iphone.heic"]["source_facts"]["media_type"] == "image/heic"
    assert by_src["iphone.heic"]["source_facts"]["capture_time"]["timezone_authority"] == (
        "exif_offset"
    )
    assert by_src["tablet.heif"]["attachments"][0]["media_type"] == "image/heif"
    assert by_src["tablet.heif"]["attachments"][0]["target_rel_path"].endswith(".heif")
    assert by_src["tablet.heif"]["source_facts"]["media_type"] == "image/heif"

    rederived_heic = photo_timeline.rederive_source_facts(heic)
    rederived_heif = photo_timeline.rederive_source_facts(heif)
    assert rederived_heic is not None
    assert rederived_heif is not None
    assert rederived_heic["metadata_hash"] == by_src["iphone.heic"]["source_facts"]["metadata_hash"]
    assert rederived_heic["capture_time"]["value"] == "2026-09-06T13:28:45"
    assert rederived_heif["metadata_hash"] == by_src["tablet.heif"]["source_facts"]["metadata_hash"]


def test_extract_exif_facts_degrades_on_corrupt_file(tmp_path: Path) -> None:
    corrupt = tmp_path / "broken.heic"
    corrupt.write_bytes(b"not actually a heic")

    facts, conflicts, warnings = extract_exif_facts(corrupt, "broken.heic")

    assert facts["decodable"] is False
    assert facts["exif_readable"] is False
    assert facts["capture_time_iso"] is None
    assert any(w.get("code") == "PHOTO_EXIF_UNREADABLE" for w in warnings)
    assert any(c.get("code") == "PHOTO_CAPTURE_TIME_MISSING" for c in conflicts)


def test_inspect_image_file_flags_stripped_and_non_image(tmp_path: Path) -> None:
    stripped = _make_photo(
        tmp_path / "stripped.jpg",
        "JPEG",
        make="",
        model="",
        date_original="",
        offset_original="",
        with_gps=False,
        orientation=None,
    )
    probe = inspect_image_file(stripped)
    assert probe["image"]["is_image"] is True
    assert probe["image"]["decodable"] is True
    assert probe["image"]["format"] == "JPEG"
    assert probe["exif"]["has_exif"] is False
    assert probe["exif"]["exif_stripped_suspected"] is True
    assert any(w.get("code") == "PHOTO_EXIF_STRIPPED_SUSPECTED" for w in probe["warnings"])
    assert any(c.get("code") == "PHOTO_CAPTURE_TIME_MISSING" for c in probe["conflicts"])

    text = tmp_path / "notes.txt"
    text.write_text("plain text", encoding="utf-8")
    text_probe = inspect_image_file(text)
    assert text_probe["image"]["is_image"] is False
    assert text_probe["image"]["decodable"] is False
    assert text_probe["image"]["format"] is None
    assert text_probe["exif"]["exif_stripped_suspected"] is False


# ---------------------------------------------------------------------------
# Journal attachment helpers
# ---------------------------------------------------------------------------


def test_looks_like_file_path_supports_heic_and_heif() -> None:
    from tools.write_journal.attachments import looks_like_file_path

    assert looks_like_file_path("image.heic") is True
    assert looks_like_file_path("image.heif") is True
    assert looks_like_file_path("C:\\Users\\test\\IMG_0001.HEIC") is True
    assert looks_like_file_path("noextension") is False


def test_attachment_metadata_uses_shared_content_types(tmp_path: Path) -> None:
    from tools.lib.attachment import normalize_attachment_entries
    from tools.write_journal.attachments import _get_attachment_metadata

    heic = tmp_path / "IMG_0001.HEIC"
    heic.write_bytes(b"heic")
    heif = tmp_path / "IMG_0002.heif"
    heif.write_bytes(b"heif")

    assert _get_attachment_metadata(str(heic))["content_type"] == "image/heic"
    assert _get_attachment_metadata(str(heif))["content_type"] == "image/heif"

    stored = normalize_attachment_entries(
        [
            {"rel_path": "attachments/2026/09/IMG_0001.HEIC"},
            "attachments/2026/09/IMG_0002.heif",
        ],
        mode="stored_metadata",
    )
    assert [entry["content_type"] for entry in stored] == ["image/heic", "image/heif"]
