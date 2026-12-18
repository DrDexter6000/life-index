#!/usr/bin/env python3
"""Contract tests for the public attachment read/export CLI surface."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def _run_attachment(data_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-m", "tools", "attachment", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        encoding="utf-8",
    )


def _seed_attachment(data_dir: Path, rel_path: str, content: bytes) -> Path:
    path = data_dir / "attachments" / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_export_returns_base64_content_for_attachment_ref(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    content = b"hello attachment\n"
    _seed_attachment(data_dir, "2026/05/photo.txt", content)

    result = _run_attachment(data_dir, "--export", "2026/05/photo.txt")

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["schema_version"] == "m16.attachment.v0"
    assert payload["error"] is None

    data = payload["data"]
    assert data["rel_path"] == "attachments/2026/05/photo.txt"
    assert data["filename"] == "photo.txt"
    assert data["content_type"] == "text/plain"
    assert data["size"] == len(content)
    assert data["sha256"] == hashlib.sha256(content).hexdigest()
    assert base64.b64decode(data["content_base64"]) == content


def test_info_accepts_stored_frontmatter_rel_path_without_content(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "Life-Index"
    content = b"%PDF-1.4"
    _seed_attachment(data_dir, "2026/05/report.pdf", content)

    result = _run_attachment(
        data_dir,
        "--info",
        "../../../attachments/2026/05/report.pdf",
    )

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["schema_version"] == "m16.attachment.v0"

    data = payload["data"]
    assert data["rel_path"] == "attachments/2026/05/report.pdf"
    assert data["filename"] == "report.pdf"
    assert data["content_type"] == "application/pdf"
    assert data["size"] == len(content)
    assert "content_base64" not in data


def test_export_rejects_path_traversal_outside_attachments(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    data_dir.mkdir(parents=True, exist_ok=True)
    secret = data_dir / "secret.txt"
    secret.write_text("not an attachment", encoding="utf-8")

    result = _run_attachment(data_dir, "--export", "../secret.txt")

    assert result.returncode != 0
    payload = json.loads(result.stdout)
    assert payload["success"] is False
    assert payload["schema_version"] == "m16.attachment.v0"
    assert payload["data"] is None
    assert payload["error"]["code"] == "ATTACHMENT_PATH_INVALID"


def test_export_reports_missing_attachment_as_json_error(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"

    result = _run_attachment(
        data_dir,
        "--export",
        "attachments/2026/05/missing.png",
    )

    assert result.returncode != 0
    payload = json.loads(result.stdout)
    assert payload["success"] is False
    assert payload["schema_version"] == "m16.attachment.v0"
    assert payload["data"] is None
    assert payload["error"]["code"] == "ATTACHMENT_NOT_FOUND"


# ---------------------------------------------------------------------------
# attachment inspect — read-only single-image EXIF probe (m18.attachment-inspect.v1)
# ---------------------------------------------------------------------------


def _make_probe_image(
    path: Path,
    fmt: str = "JPEG",
    *,
    size: tuple[int, int] = (24, 32),
    color: tuple[int, int, int] = (10, 20, 30),
    stripped: bool = False,
) -> Path:
    from PIL import Image

    if fmt == "HEIF":
        import pillow_heif

        pillow_heif.register_heif_opener()
    img = Image.new("RGB", size, color)
    path.parent.mkdir(parents=True, exist_ok=True)
    if stripped:
        img.save(path, format=fmt)
        return path
    exif = Image.Exif()
    exif[271] = "Apple"
    exif[272] = "iPhone 15 Pro"
    exif[274] = 1
    exif.get_ifd(0x8769)[36867] = "2026:09:06 13:28:45"
    exif.get_ifd(0x8769)[0x9011] = "+08:00"
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (29.0, 33.0, 45.0)
    gps_ifd[3] = "E"
    gps_ifd[4] = (106.0, 33.0, 12.0)
    gps_ifd[5] = 0
    gps_ifd[6] = 250.0
    img.save(path, format=fmt, exif=exif.tobytes())
    return path


def _assert_rich_exif_probe(data: dict) -> None:
    exif = data["exif"]
    assert exif["has_exif"] is True
    assert exif["exif_readable"] is True
    assert exif["exif_stripped_suspected"] is False
    assert exif["capture_time_iso"] == "2026-09-06T13:28:45"
    assert exif["capture_date"] == "2026-09-06"
    assert exif["capture_source_tag"] == "DateTimeOriginal"
    assert exif["timezone_authority"] == "exif_offset"
    assert exif["offset"] == "+08:00"
    assert exif["gps"]["source"] == "exif.GPSInfo"
    assert abs(exif["gps"]["latitude"] - 29.5625) < 1e-6
    assert abs(exif["gps"]["longitude"] - 106.5533333) < 1e-4
    assert exif["gps"]["altitude"] == 250.0
    assert exif["camera_make"] == "Apple"
    assert exif["camera_model"] == "iPhone 15 Pro"
    assert exif["orientation"] == 1
    assert exif["orientation_hint"] == "normal"
    assert data["conflicts"] == []
    assert data["warnings"] == []


def test_inspect_local_jpeg_reports_exif_offset_and_gps(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = _make_probe_image(tmp_path / "local.jpg", "JPEG")
    content = local.read_bytes()

    result = _run_attachment(data_dir, "inspect", str(local), "--json")

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["schema_version"] == "m18.attachment-inspect.v1"
    assert payload["error"] is None

    data = payload["data"]
    file_info = data["file"]
    assert file_info["scope"] == "local"
    assert file_info["rel_path"] is None
    assert file_info["filename"] == "local.jpg"
    assert file_info["extension"] == ".jpg"
    assert file_info["content_type"] == "image/jpeg"
    assert file_info["size"] == len(content)
    assert file_info["sha256"] == hashlib.sha256(content).hexdigest()

    image = data["image"]
    assert image["is_image"] is True
    assert image["decodable"] is True
    assert image["format"] == "JPEG"
    assert image["width"] == 24
    assert image["height"] == 32
    assert image["heif_decoder_available"] is True
    _assert_rich_exif_probe(data)


def test_inspect_local_heic_reports_heif_format_and_exif(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = _make_probe_image(tmp_path / "iphone.heic", "HEIF")
    content = local.read_bytes()

    result = _run_attachment(data_dir, "inspect", str(local))

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["schema_version"] == "m18.attachment-inspect.v1"
    data = payload["data"]
    assert data["file"]["scope"] == "local"
    assert data["file"]["rel_path"] is None
    assert data["file"]["extension"] == ".heic"
    assert data["file"]["content_type"] == "image/heic"
    assert data["file"]["size"] == len(content)
    assert data["file"]["sha256"] == hashlib.sha256(content).hexdigest()
    assert data["image"]["is_image"] is True
    assert data["image"]["decodable"] is True
    assert data["image"]["format"] == "HEIF"
    assert data["image"]["width"] == 24
    assert data["image"]["height"] == 32
    assert data["image"]["heif_decoder_available"] is True
    _assert_rich_exif_probe(data)


def test_inspect_exif_stripped_jpeg_is_flagged(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = _make_probe_image(tmp_path / "stripped.jpg", "JPEG", stripped=True)

    result = _run_attachment(data_dir, "inspect", str(local))

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == "m18.attachment-inspect.v1"
    data = payload["data"]
    assert data["image"]["decodable"] is True
    assert data["image"]["format"] == "JPEG"
    exif = data["exif"]
    assert exif["has_exif"] is False
    assert exif["exif_stripped_suspected"] is True
    assert exif["capture_time_iso"] is None
    assert exif["capture_date"] is None
    warning_codes = [w.get("code") for w in data["warnings"]]
    assert "PHOTO_EXIF_STRIPPED_SUSPECTED" in warning_codes
    conflict_codes = [c.get("code") for c in data["conflicts"]]
    assert "PHOTO_CAPTURE_TIME_MISSING" in conflict_codes


def test_inspect_archived_attachment_ref_and_frontmatter_form(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = _make_probe_image(tmp_path / "archived.jpg", "JPEG")
    _seed_attachment(data_dir, "2026/09/archived.jpg", local.read_bytes())

    for ref in (
        "attachments/2026/09/archived.jpg",
        "2026/09/archived.jpg",
        "../../../attachments/2026/09/archived.jpg",
    ):
        result = _run_attachment(data_dir, "inspect", ref)
        assert result.returncode == 0, f"{ref}: stdout: {result.stdout}\nstderr: {result.stderr}"
        payload = json.loads(result.stdout)
        assert payload["success"] is True
        assert payload["schema_version"] == "m18.attachment-inspect.v1"
        data = payload["data"]
        assert data["file"]["scope"] == "archive"
        assert data["file"]["rel_path"] == "attachments/2026/09/archived.jpg"
        assert data["file"]["filename"] == "archived.jpg"
        assert data["file"]["content_type"] == "image/jpeg"
        _assert_rich_exif_probe(data)


def test_inspect_non_image_file_is_not_decodable(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = tmp_path / "notes.txt"
    local.write_text("not an image\n", encoding="utf-8")

    result = _run_attachment(data_dir, "inspect", str(local))

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    data = payload["data"]
    assert data["file"]["scope"] == "local"
    assert data["file"]["content_type"] == "text/plain"
    assert data["image"]["is_image"] is False
    assert data["image"]["decodable"] is False
    assert data["image"]["format"] is None
    assert data["exif"]["has_exif"] is False
    assert data["exif"]["exif_stripped_suspected"] is False


def test_inspect_reports_missing_and_invalid_paths_as_json_errors(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    missing = tmp_path / "does-not-exist.heic"

    missing_result = _run_attachment(data_dir, "inspect", str(missing))
    assert missing_result.returncode != 0
    payload = json.loads(missing_result.stdout)
    assert payload["success"] is False
    assert payload["schema_version"] == "m18.attachment-inspect.v1"
    assert payload["data"] is None
    assert payload["error"]["code"] == "ATTACHMENT_NOT_FOUND"

    empty_result = _run_attachment(data_dir, "inspect", "")
    assert empty_result.returncode != 0
    empty_payload = json.loads(empty_result.stdout)
    assert empty_payload["success"] is False
    assert empty_payload["schema_version"] == "m18.attachment-inspect.v1"
    assert empty_payload["error"]["code"] == "ATTACHMENT_PATH_INVALID"

    # A single *existing* directory is no longer an error: it is the read-only
    # batch scan (m18.attachment-inspect-batch.v1, pinned by the batch tests
    # below). Missing and traversal paths still fail with top-level errors.
    traversal_result = _run_attachment(data_dir, "inspect", "../secret.txt")
    assert traversal_result.returncode != 0
    traversal_payload = json.loads(traversal_result.stdout)
    assert traversal_payload["error"]["code"] == "ATTACHMENT_PATH_INVALID"

    archive_traversal = _run_attachment(data_dir, "inspect", "attachments/../secret.txt")
    assert archive_traversal.returncode != 0
    assert json.loads(archive_traversal.stdout)["error"]["code"] == "ATTACHMENT_PATH_INVALID"


def test_info_reports_heic_content_type(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = _make_probe_image(tmp_path / "iphone.heic", "HEIF")
    _seed_attachment(data_dir, "2026/09/iphone.heic", local.read_bytes())

    result = _run_attachment(data_dir, "--info", "attachments/2026/09/iphone.heic")

    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    data = json.loads(result.stdout)["data"]
    assert data["content_type"] == "image/heic"


# ---------------------------------------------------------------------------
# attachment inspect — directory / multi-path batch (m18.attachment-inspect-batch.v1)
# ---------------------------------------------------------------------------


def _inspect_json(data_dir: Path, *args: str) -> tuple[int, dict]:
    result = _run_attachment(data_dir, "inspect", *args)
    return result.returncode, json.loads(result.stdout)


def test_inspect_local_directory_returns_sorted_non_recursive_batch(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    folder = tmp_path / "photos"
    folder.mkdir()
    _make_probe_image(folder / "b.jpg", "JPEG")  # rich EXIF + GPS
    _make_probe_image(folder / "a.jpg", "JPEG", stripped=True)
    (folder / "sub").mkdir()
    _make_probe_image(folder / "sub" / "inner.jpg", "JPEG")  # must be skipped
    (folder / "c.txt").write_text("x", encoding="utf-8")

    code, payload = _inspect_json(data_dir, str(folder))

    assert code == 0
    assert payload["success"] is True
    assert payload["schema_version"] == "m18.attachment-inspect-batch.v1"
    data = payload["data"]
    assert data["mode"] == "batch"
    names = [Path(item["path"]).name for item in data["items"]]
    assert names == ["a.jpg", "b.jpg", "c.txt"]  # casefold-sorted, non-recursive
    assert all(item["ok"] for item in data["items"])
    rich = data["items"][1]["data"]
    assert rich["file"]["scope"] == "local"
    assert rich["file"]["filename"] == "b.jpg"
    assert rich["exif"]["capture_time_iso"] == "2026-09-06T13:28:45"
    assert data["summary"] == {
        "total": 3,
        "inspected": 3,
        "images": 2,
        "with_exif": 1,
        "with_gps": 1,
        "exif_stripped_suspected": 1,
        "errors": 0,
        "skipped_dirs": 1,
    }
    assert data["truncated"] is False
    assert data["total_candidates"] == 3
    assert data["limit"] == 50


def test_inspect_directory_limit_truncates(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    folder = tmp_path / "photos"
    folder.mkdir()
    _make_probe_image(folder / "b.jpg", "JPEG")
    _make_probe_image(folder / "a.jpg", "JPEG")
    _make_probe_image(folder / "c.jpg", "JPEG")

    code, payload = _inspect_json(data_dir, str(folder), "--limit", "2")

    assert code == 0
    data = payload["data"]
    assert [Path(item["path"]).name for item in data["items"]] == ["a.jpg", "b.jpg"]
    assert data["truncated"] is True
    assert data["total_candidates"] == 3
    assert data["limit"] == 2
    assert data["summary"]["inspected"] == 2


def test_inspect_multi_path_mixed_valid_and_missing(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    good = _make_probe_image(tmp_path / "a.jpg", "JPEG")
    text = tmp_path / "c.txt"
    text.write_text("x", encoding="utf-8")
    missing = str(tmp_path / "missing.jpg")

    code, payload = _inspect_json(data_dir, str(good), missing, str(text))

    assert code == 0  # the batch answers; per-item failures stay inside items[]
    assert payload["schema_version"] == "m18.attachment-inspect-batch.v1"
    data = payload["data"]
    assert len(data["items"]) == 3
    assert data["items"][0]["ok"] is True
    assert data["items"][0]["path"] == str(good)
    assert data["items"][1]["ok"] is False
    assert data["items"][1]["path"] == missing
    assert data["items"][1]["error"]["code"] == "ATTACHMENT_NOT_FOUND"
    assert data["items"][2]["ok"] is True
    assert data["summary"]["errors"] == 1
    assert data["summary"]["inspected"] == 2


def test_inspect_archived_directory_batch(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    local = _make_probe_image(tmp_path / "archived.jpg", "JPEG")
    _seed_attachment(data_dir, "2026/09/archived.jpg", local.read_bytes())
    _seed_attachment(data_dir, "2026/09/notes.txt", b"text")

    code, payload = _inspect_json(data_dir, "attachments/2026/09")

    assert code == 0
    data = payload["data"]
    assert [item["path"] for item in data["items"]] == [
        "attachments/2026/09/archived.jpg",
        "attachments/2026/09/notes.txt",
    ]
    assert data["items"][0]["data"]["file"]["scope"] == "archive"
    assert data["items"][0]["data"]["file"]["rel_path"] == "attachments/2026/09/archived.jpg"


def test_inspect_single_missing_path_in_multi_call_is_an_item_not_a_top_error(
    tmp_path: Path,
) -> None:
    """One bad path among several never crashes the batch, unlike a lone path."""
    data_dir = tmp_path / "Life-Index"
    good = _make_probe_image(tmp_path / "ok.jpg", "JPEG")

    lone_code, lone_payload = _inspect_json(data_dir, str(tmp_path / "missing.jpg"))
    assert lone_code != 0
    assert lone_payload["success"] is False
    assert lone_payload["schema_version"] == "m18.attachment-inspect.v1"
    assert lone_payload["error"]["code"] == "ATTACHMENT_NOT_FOUND"

    batch_code, batch_payload = _inspect_json(data_dir, str(tmp_path / "missing.jpg"), str(good))
    assert batch_code == 0
    assert batch_payload["success"] is True
    assert batch_payload["data"]["summary"]["errors"] == 1
    assert batch_payload["data"]["summary"]["inspected"] == 1
    assert batch_payload["data"]["truncated"] is False


def test_inspect_batch_errors_respect_limit_and_do_not_falsely_truncate(tmp_path: Path) -> None:
    """Errors count against --limit and never set truncated=True when no candidate was skipped."""
    data_dir = tmp_path / "Life-Index"
    good = _make_probe_image(tmp_path / "ok.jpg", "JPEG")
    missing_paths = [str(tmp_path / f"missing_{i}.jpg") for i in range(4)]

    # Under generous --limit, errors must NOT falsely flip truncated to True.
    code_ok, payload_ok = _inspect_json(data_dir, str(good), missing_paths[0], "--limit", "50")
    assert code_ok == 0
    data_ok = payload_ok["data"]
    assert data_ok["summary"]["inspected"] == 1
    assert data_ok["summary"]["errors"] == 1
    assert data_ok["total_candidates"] == 2
    assert data_ok["truncated"] is False

    # Under tight --limit 2 with 4 missing items, at most 2 items are attempted and truncated=True.
    code_lim, payload_lim = _inspect_json(data_dir, *missing_paths, "--limit", "2")
    assert code_lim == 0
    data_lim = payload_lim["data"]
    assert len(data_lim["items"]) == 2
    assert data_lim["summary"]["errors"] == 2
    assert data_lim["summary"]["inspected"] == 0
    assert data_lim["total_candidates"] == 4
    assert data_lim["truncated"] is True
