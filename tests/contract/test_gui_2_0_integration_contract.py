#!/usr/bin/env python3
"""End-to-end contract tests for the GUI 2.0 integration contract.

Executes the commands, payload shapes, and error codes pinned by
``docs/GUI_2_0_CONTRACT.md`` against the real CLI (subprocess
``sys.executable -m tools ...``) in isolated ``tmp_path`` sandboxes
(``LIFE_INDEX_DATA_DIR``), so the handoff contract cannot drift from actual
CLI behavior. Every quoted schema version, field, and error code below is
asserted against live output, never against fixtures.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DOC = REPO_ROOT / "docs" / "GUI_2_0_CONTRACT.md"
SUBPROCESS_TIMEOUT = 120

DAY = "2026-09-06"
TEXT = "今天在海边拍的照片，浪很大，孩子玩得不肯走。"
DEVICE_PLACE = {
    "lat": 30.657,
    "lon": 104.065,
    "from": "device",
    "observed_at": "2026-09-06T13:28:45+08:00",
}
# Photo EXIF facts, baked into the synthetic JPEGs (see _exif_object).
EXIF_CAPTURE_TIME = "2026-09-06T13:28:45+08:00"
EXIF_COMPACT = {
    "capture_time": EXIF_CAPTURE_TIME,
    "gps": {"lat": 29.5625, "lon": 106.553333, "altitude": 250.0},
    "camera": "iPhone 15 Pro",
}


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------


def _run_cli(data_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=REPO_ROOT,
        timeout=SUBPROCESS_TIMEOUT,
        check=False,
    )


def _run_cli_bytes(data_dir: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        capture_output=True,
        text=False,
        env=env,
        cwd=REPO_ROOT,
        timeout=SUBPROCESS_TIMEOUT,
        check=False,
    )


def _write_payload(path: Path, payload: dict) -> Path:
    """UTF-8 without BOM, exactly what ``--data-file`` requires."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _json_ok(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    return json.loads(result.stdout)


def _stderr_error(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode != 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    return json.loads(result.stderr)


# ---------------------------------------------------------------------------
# Synthetic photos (same pattern as the attachment contract tests)
# ---------------------------------------------------------------------------


def _exif_object():
    from PIL import Image

    exif = Image.Exif()
    exif[271] = "Apple"  # Make
    exif[272] = "iPhone 15 Pro"  # Model
    exif[274] = 1  # Orientation
    exif.get_ifd(0x8769)[36867] = "2026:09:06 13:28:45"  # DateTimeOriginal
    exif.get_ifd(0x8769)[0x9011] = "+08:00"  # OffsetTimeOriginal
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (29.0, 33.0, 45.0)  # 29.5625
    gps_ifd[3] = "E"
    gps_ifd[4] = (106.0, 33.0, 12.0)  # 106.5533333...
    gps_ifd[5] = 0
    gps_ifd[6] = 250.0
    return exif


def _make_exif_jpeg(path: Path, size: tuple[int, int] = (240, 180)) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color=(18, 96, 160)).save(
        path, format="JPEG", exif=_exif_object().tobytes()
    )
    return path


def _make_exif_heic(path: Path) -> Path:
    import pillow_heif
    from PIL import Image

    pillow_heif.register_heif_opener()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (240, 180), color=(18, 96, 160)).save(
        path, format="HEIF", exif=_exif_object().tobytes()
    )
    return path


def _make_plain_jpeg(path: Path, color: tuple[int, int, int]) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 240), color=color).save(path, format="JPEG")
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _archive_media_ref(stored_rel: str) -> str:
    """The stored attachment ``rel_path`` is relative to the journal file
    (``../../../attachments/YYYY/MM/<file>``); ``attachment media`` /
    ``inspect`` take the archive reference form ``attachments/YYYY/MM/<file>``."""
    parts = PurePosixPath(stored_rel).parts
    tail = parts[parts.index("attachments") + 1 :]
    return "attachments/" + "/".join(tail)


# ---------------------------------------------------------------------------
# Sandbox builders
# ---------------------------------------------------------------------------


def _capture_payload(photo_path: Path, *, message_id: str) -> dict:
    return {
        "text": TEXT,
        "expressed_at": "2026-09-06T13:28:45+08:00",
        "date": DAY,
        "place": dict(DEVICE_PLACE),
        "source": {"channel": "wechat", "message_id": message_id},
        "attachments": [{"source_path": str(photo_path), "description": "海边照片"}],
    }


def _commit_payload(
    data_dir: Path,
    tmp_path: Path,
    name: str,
    payload: dict,
    *,
    compact: bool = True,
) -> dict:
    payload_file = _write_payload(tmp_path / "payloads" / f"{name}.json", payload)
    args = ["fragment", "add", "--data-file", str(payload_file), "--json"]
    if compact:
        args.append("--compact")
    return _json_ok(_run_cli(data_dir, *args))


def _commit_fragment_with_photo(
    data_dir: Path,
    tmp_path: Path,
    photo: Path,
    *,
    message_id: str,
    compact: bool = True,
) -> dict:
    return _commit_payload(
        data_dir,
        tmp_path,
        message_id,
        _capture_payload(photo, message_id=message_id),
        compact=compact,
    )


def _write_direct_fragment(data_dir: Path) -> str:
    """A pre-existing archive fragment, written before any CLI write ran."""
    rel_path = f"Journals/2026/09/life-index_{DAY}_001.md"
    path = data_dir / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        "kind: fragment\n"
        'id: "9f1c3a5e2b7d4c6f8a9b0c1d2e3f4a5b"\n'
        f'date: "{DAY}"\n'
        'expressed_at: "2026-09-06T13:28:45+08:00"\n'
        'ingested_at: "2026-09-06T13:29:00+08:00"\n'
        "---\n"
        "\n"
        "在阳台上晒了一下午太阳，风很舒服。\n",
        encoding="utf-8",
    )
    return rel_path


def _prepare_digest_snapshot(data_dir: Path, day: str) -> dict:
    result = _json_ok(_run_cli(data_dir, "digest", "prepare", "--date", day))
    assert result["success"] is True, result
    assert result["problems"] == [], result
    return result["snapshot"]


def _write_digest(
    data_dir: Path,
    tmp_path: Path,
    day: str,
    snapshot: dict,
    body: str,
    related_entries: list[str] | None,
    *,
    tag: str,
) -> dict:
    payload: dict = {"date": day, "body": body, "snapshot": snapshot}
    if related_entries is not None:
        payload["related_entries"] = related_entries
    payload_file = _write_payload(tmp_path / "payloads" / f"digest-{tag}.json", payload)
    result = _json_ok(_run_cli(data_dir, "digest", "write", "--data-file", str(payload_file)))
    assert result["success"] is True, result
    return result


def _digest_reading_sandbox(tmp_path: Path) -> dict:
    """Sandbox with one covered day fragment, its day digest, and a link target.

    ``digest write`` / ``digest link`` refuse to link a raw fragment the
    digest already covers (a same-day raw fragment), so the structural
    relation target is a fragment from the following day.
    """
    data_dir = tmp_path / "Life-Index"
    photo = _make_plain_jpeg(tmp_path / "photos" / "IMG_0001.jpg", color=(30, 120, 200))
    added = _commit_fragment_with_photo(
        data_dir, tmp_path, photo, message_id="msg-reading-1", compact=False
    )
    assert added["success"] is True, added
    link_photo = _make_plain_jpeg(tmp_path / "photos" / "IMG_0002.jpg", color=(90, 90, 200))
    linked = _commit_payload(
        data_dir,
        tmp_path,
        "msg-reading-2",
        {
            "text": "第二天去了水族馆，孩子看鲨鱼看呆了。",
            "expressed_at": "2026-09-07T10:00:00+08:00",
            "date": "2026-09-07",
            "source": {"channel": "wechat", "message_id": "msg-reading-2"},
            "attachments": [{"source_path": str(link_photo)}],
        },
        compact=False,
    )
    assert linked["success"] is True, linked
    body = "这一天在海边：风大，孩子玩得不肯走。"
    first_snapshot = _prepare_digest_snapshot(data_dir, DAY)
    written = _write_digest(
        data_dir,
        tmp_path,
        DAY,
        first_snapshot,
        body,
        [linked["rel_path"]],
        tag="1",
    )
    digest_rel = written["rel_path"]
    return {
        "data_dir": data_dir,
        "tmp_path": tmp_path,
        "frag_rel": added["rel_path"],
        "link_rel": linked["rel_path"],
        "body": body,
        "digest_rel": digest_rel,
        "first_snapshot": first_snapshot,
    }


# ---------------------------------------------------------------------------
# 1. Doc-to-contract lock
# ---------------------------------------------------------------------------


def test_contract_doc_exists_and_pins_schemas_fields_and_error_codes() -> None:
    assert CONTRACT_DOC.exists(), "the GUI 2.0 handoff contract document is missing"
    doc = CONTRACT_DOC.read_text(encoding="utf-8")

    schema_versions = (
        "brief.v1",
        "m16.journal.v1",
        "m16.digest.v1",
        "m16.health.v0",
        "m16.attachment.v0",
        "m17.attachment-media.v1",
        "m18.attachment-inspect.v1",
        "m18.attachment-inspect-batch.v1",
    )
    fields = (
        "package_version",
        "repo_version",
        "onboarding_schema_version",
        "expressed_at",
        "place",
        "attachments[].exif",
        "source_path",
        "stored_text",
        "unapplied_attachments_count",
        "unapplied_attachments",
        "dedupe_check",
        "dedupe_warning",
        "entry_kind",
        "backlinked_by",
        "relation_index_status",
        "related_entries",
        "revision_change_kind",
        "expected-revision",
        "expected-file-sha256",
    )
    commands = (
        "version --json",
        "health --json",
        "fragment add",
        "--data-file",
        "--compact",
        "attachment inspect",
        "attachment media",
        "journal get",
        "journal list --recent",
        "digest show",
        "digest link",
        "brief --view",
        "index-tree",
        "life-index index",
    )
    error_codes = (
        "E0905",
        "E0903",
        "E0206",
        "ATTACHMENT_RANGE_INVALID",
        "ATTACHMENT_UNSUPPORTED_MEDIA",
        "ATTACHMENT_DECODE_FAILED",
        "JOURNAL_PATH_INVALID",
    )
    for pinned in (*schema_versions, *fields, *commands, *error_codes):
        assert pinned in doc, f"contract doc no longer pins {pinned!r}"

    # Cross-references required by the handoff contract.
    for link in ("./API.md", "./ARCHITECTURE.md", "../CHARTER.md"):
        assert f"]({link})" in doc, f"contract doc must link {link}"

    # Two-sided lock: every pinned schema version is still the value the code
    # actually emits, and the onboarding schema version is the manifest's.
    owners = {
        "brief.v1": REPO_ROOT / "tools" / "brief" / "core.py",
        "m16.journal.v1": REPO_ROOT / "tools" / "journal" / "__main__.py",
        "m16.digest.v1": REPO_ROOT / "tools" / "digest" / "__init__.py",
        "m16.health.v0": REPO_ROOT / "tools" / "health" / "__init__.py",
        "m16.attachment.v0": REPO_ROOT / "tools" / "attachment" / "__main__.py",
        "m17.attachment-media.v1": REPO_ROOT / "tools" / "attachment" / "__main__.py",
        "m18.attachment-inspect.v1": REPO_ROOT / "tools" / "attachment" / "__main__.py",
    }
    for version, owner in owners.items():
        assert version in owner.read_text(
            encoding="utf-8"
        ), f"{version} is pinned in the contract doc but no longer emitted by {owner.name}"
    manifest = json.loads((REPO_ROOT / "bootstrap-manifest.json").read_text(encoding="utf-8"))
    assert manifest["onboarding_schema_version"] == "2.0"


# ---------------------------------------------------------------------------
# 2. Startup version handshake
# ---------------------------------------------------------------------------


def test_startup_version_handshake_and_health_on_empty_sandbox(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"

    version = _json_ok(_run_cli(data_dir, "version", "--json"))
    assert isinstance(version["package_version"], str) and version["package_version"]
    assert isinstance(version["commit"], str)
    manifest = version["bootstrap_manifest"]
    assert isinstance(manifest["repo_version"], str) and manifest["repo_version"]
    # The onboarding schema version belongs to the onboarding flow, not to the
    # product release train; the handshake reads both as distinct fields.
    assert manifest["onboarding_schema_version"] == "2.0"

    health = _json_ok(_run_cli(data_dir, "health", "--json"))
    assert health["success"] is True
    assert health["schema_version"] == "m16.health.v0"
    assert health["data"]["status"] in {"healthy", "degraded", "unhealthy"}
    assert health["data"]["checks"], "health must report its named checks"
    assert all("name" in check for check in health["data"]["checks"])


# ---------------------------------------------------------------------------
# 3. Mobile quick capture, lossless photo EXIF, device-place separation
# ---------------------------------------------------------------------------


def test_mobile_capture_preserves_device_place_and_photo_exif_separately(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "Life-Index"
    upload = _make_exif_jpeg(tmp_path / "upload" / "IMG_0001.jpg")

    compact = _commit_fragment_with_photo(
        data_dir, tmp_path, upload, message_id="msg-20260906-0001"
    )

    assert compact["success"] is True
    assert compact["deduplicated"] is False
    assert compact["write_outcome"] == "success"
    assert compact["stored_text"] == TEXT
    assert compact["date"] == DAY
    assert compact["expressed_at"] == "2026-09-06T13:28:45+08:00"
    assert compact["rel_path"].startswith(f"Journals/2026/09/life-index_{DAY}_")
    assert len(compact["attachments"]) == 1
    archived_rel = compact["attachments"][0]
    # Stored form: relative to the journal file, per the capture-and-archive
    # contract.
    assert archived_rel.startswith("../../../attachments/2026/09/")
    media_ref = _archive_media_ref(archived_rel)
    assert media_ref.startswith("attachments/2026/09/")
    assert compact["attachment_exif"] == [{"rel_path": archived_rel, "exif": EXIF_COMPACT}]

    archived = data_dir / media_ref
    # Lossless staging: the archived bytes are the uploaded bytes, verbatim.
    assert _sha256(archived) == _sha256(upload)
    # GUI rule under test: the temp upload file is removed only after
    # success:true was received (the archived copy is proven intact above).
    upload.unlink()

    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", compact["rel_path"]))
    assert got["success"] is True
    assert got["schema_version"] == "m16.journal.v1"
    item = got["data"]
    assert item["entry_kind"] == "fragment"
    assert item["content"] == TEXT
    # The device place and the photo's own EXIF GPS are two independent facts:
    # both survive, and neither overwrote the other.
    assert item["metadata"]["place"] == DEVICE_PLACE
    stored_attachment = item["metadata"]["attachments"][0]
    assert stored_attachment["rel_path"] == archived_rel
    assert stored_attachment["exif"] == EXIF_COMPACT
    assert item["metadata"]["place"]["lat"] != stored_attachment["exif"]["gps"]["lat"]

    probe = _json_ok(_run_cli(data_dir, "attachment", "inspect", media_ref, "--json"))
    assert probe["success"] is True
    assert probe["schema_version"] == "m18.attachment-inspect.v1"
    assert probe["data"]["file"]["scope"] == "archive"
    assert probe["data"]["exif"]["capture_time_iso"] == "2026-09-06T13:28:45"
    assert probe["data"]["exif"]["offset"] == "+08:00"
    assert probe["data"]["exif"]["gps"]["latitude"] == pytest.approx(29.5625, abs=1e-6)


def test_mobile_capture_heic_photo_keeps_exif_and_streams_jpeg_derivative(
    tmp_path: Path,
) -> None:
    pytest.importorskip("pillow_heif")
    data_dir = tmp_path / "Life-Index"
    upload = _make_exif_heic(tmp_path / "upload" / "IMG_0002.heic")

    compact = _commit_fragment_with_photo(
        data_dir, tmp_path, upload, message_id="msg-20260906-0002"
    )
    assert compact["success"] is True
    archived_rel = compact["attachments"][0]
    assert archived_rel.endswith(".heic")
    assert compact["attachment_exif"][0]["exif"]["gps"]["lat"] == pytest.approx(29.5625, abs=1e-6)

    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", compact["rel_path"]))
    assert got["data"]["metadata"]["place"] == DEVICE_PLACE
    assert got["data"]["metadata"]["attachments"][0]["exif"]["gps"]["lat"] == pytest.approx(
        29.5625, abs=1e-6
    )

    # Native HEIC derivative support: a thumbnail streams as a JPEG.
    thumb = tmp_path / "thumb.jpg"
    media = _json_ok(
        _run_cli(
            data_dir,
            "attachment",
            "media",
            _archive_media_ref(archived_rel),
            "--variant",
            "thumbnail",
            "--output",
            str(thumb),
        )
    )
    assert media["success"] is True
    assert media["schema_version"] == "m17.attachment-media.v1"
    assert media["data"]["content_type"] == "image/jpeg"
    assert thumb.read_bytes()
    from PIL import Image

    with Image.open(thumb) as image:
        assert max(image.size) <= 160


# ---------------------------------------------------------------------------
# 4. Idempotent retry and zero-dropped-photo contract
# ---------------------------------------------------------------------------


def test_retry_replays_dedupe_and_reports_unapplied_photos_without_dropping_them(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "Life-Index"
    photo1 = _make_exif_jpeg(tmp_path / "upload" / "photo1.jpg")
    photo2 = _make_exif_jpeg(tmp_path / "upload" / "photo2.jpg", size=(180, 240))

    first = _commit_fragment_with_photo(data_dir, tmp_path, photo1, message_id="msg-retry-1")
    assert first["success"] is True and first["deduplicated"] is False

    # Exact retry: same source.channel + source.message_id + date, but a
    # different second photo travelled with the retried message.
    retry = _commit_fragment_with_photo(data_dir, tmp_path, photo2, message_id="msg-retry-1")
    assert retry["success"] is True
    assert retry["deduplicated"] is True
    assert retry["dedupe_check"] == "complete"
    assert retry["id"] == first["id"]
    assert retry["rel_path"] == first["rel_path"]
    # Zero dropped photos: the CLI says exactly which incoming photos were not
    # applied, and --compact auto-expanded to the full diagnostic envelope.
    assert retry["unapplied_attachments_count"] == 1
    assert retry["unapplied_attachments"] == [str(photo2)]
    assert retry["dedupe_warning"]
    assert "side_effects" in retry, "compact must expand on unapplied attachments"
    assert "stored_text" not in retry, "the lean envelope must not hide the warning"
    assert retry["write_outcome"] == "success"
    assert retry["index_status"] == "not_started"

    # The stored fragment was not mutated by the dedupe: photo2 was never
    # archived, so the GUI must offer a follow-up instead of discarding it.
    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", first["rel_path"]))
    stored_rel_paths = [entry["rel_path"] for entry in got["data"]["metadata"]["attachments"]]
    assert stored_rel_paths == first["attachments"]

    # Same key with different words is a conflict, not a retry.
    conflict_payload = _capture_payload(photo2, message_id="msg-retry-1")
    conflict_payload["text"] = "这不是原来那句话。"
    conflict = _run_cli(
        data_dir,
        "fragment",
        "add",
        "--data-file",
        str(_write_payload(tmp_path / "payloads" / "conflict.json", conflict_payload)),
        "--compact",
        "--json",
    )
    assert conflict.returncode != 0
    conflict_envelope = json.loads(conflict.stdout)
    assert conflict_envelope["success"] is False
    assert conflict_envelope["error"]["code"] == "E0206"
    assert conflict_envelope["error"]["details"]["existing"][0]["id"] == first["id"]


# ---------------------------------------------------------------------------
# 5. Lossless media derivatives and fail-closed errors
# ---------------------------------------------------------------------------


def test_attachment_media_variants_range_and_fail_closed_errors(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    photo = _make_plain_jpeg(tmp_path / "photos" / "IMG_0003.jpg", color=(200, 40, 40))
    added = _commit_fragment_with_photo(
        data_dir, tmp_path, photo, message_id="msg-media-1", compact=False
    )
    rel_path = _archive_media_ref(added["attachments"][0])
    archived = data_dir / rel_path
    source_bytes = archived.read_bytes()

    # original --output <file>: JSON envelope on stdout, bytes on file.
    original = tmp_path / "original.jpg"
    payload = _json_ok(
        _run_cli(
            data_dir,
            "attachment",
            "media",
            rel_path,
            "--variant",
            "original",
            "--output",
            str(original),
        )
    )
    assert payload["success"] is True
    assert payload["schema_version"] == "m17.attachment-media.v1"
    data = payload["data"]
    assert data["variant"] == "original"
    assert data["content_type"] == "image/jpeg"
    assert data["sha256"] == _sha256(archived)
    assert data["stream"]["status_code"] == 200
    assert original.read_bytes() == source_bytes

    # Default mode: raw bytes on stdout (no JSON there), JSON header sidecar
    # via --metadata-output.
    raw = _run_cli_bytes(data_dir, "attachment", "media", rel_path, "--variant", "original")
    assert raw.returncode == 0
    assert raw.stdout == source_bytes
    meta_file = tmp_path / "media-meta.json"
    raw_with_meta = _run_cli_bytes(
        data_dir,
        "attachment",
        "media",
        rel_path,
        "--variant",
        "original",
        "--metadata-output",
        str(meta_file),
    )
    assert raw_with_meta.returncode == 0
    assert raw_with_meta.stdout == source_bytes
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    assert meta["success"] is True
    assert meta["data"]["headers"]["Content-Type"] == "image/jpeg"

    # thumbnail / preview: deterministic derivatives with their size caps.
    from PIL import Image

    thumb = tmp_path / "thumb.jpg"
    payload = _json_ok(
        _run_cli(
            data_dir,
            "attachment",
            "media",
            rel_path,
            "--variant",
            "thumbnail",
            "--output",
            str(thumb),
        )
    )
    assert payload["data"]["variant"] == "thumbnail"
    assert payload["data"]["max_px"] == 160
    assert payload["data"]["cache"]["eligible"] is True
    with Image.open(thumb) as image:
        assert max(image.size) <= 160

    preview = tmp_path / "preview.jpg"
    payload = _json_ok(
        _run_cli(
            data_dir,
            "attachment",
            "media",
            rel_path,
            "--variant",
            "preview",
            "--max-px",
            "800",
            "--output",
            str(preview),
        )
    )
    assert payload["data"]["max_px"] == 800
    with Image.open(preview) as image:
        assert max(image.size) <= 800

    # --range works on original only: a 206 partial body, exact bytes.
    part = tmp_path / "part.bin"
    payload = _json_ok(
        _run_cli(
            data_dir,
            "attachment",
            "media",
            rel_path,
            "--variant",
            "original",
            "--range",
            "bytes=0-99",
            "--output",
            str(part),
        )
    )
    data = payload["data"]
    assert data["stream"]["status_code"] == 206
    assert data["stream"]["range"] == {
        "start": 0,
        "end": 99,
        "total_size": len(source_bytes),
    }
    assert data["size"] == 100
    assert data["sha256"] is None
    assert data["headers"]["Content-Range"] == f"bytes 0-99/{len(source_bytes)}"
    assert part.read_bytes() == source_bytes[:100]

    # Fail closed: range on a derivative refuses on stderr with exit 1.
    bad_range = _run_cli(
        data_dir,
        "attachment",
        "media",
        rel_path,
        "--variant",
        "thumbnail",
        "--range",
        "bytes=0-99",
        "--output",
        str(tmp_path / "nope.bin"),
    )
    error = _stderr_error(bad_range)
    assert error["schema_version"] == "m17.attachment-media.v1"
    assert error["error"]["code"] == "ATTACHMENT_RANGE_INVALID"

    # Fail closed: derivatives need an image attachment.
    notes = data_dir / "attachments" / "2026" / "09" / "notes.txt"
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text("not an image", encoding="utf-8")
    unsupported = _run_cli(
        data_dir,
        "attachment",
        "media",
        "attachments/2026/09/notes.txt",
        "--variant",
        "thumbnail",
        "--output",
        str(tmp_path / "nope2.bin"),
    )
    assert _stderr_error(unsupported)["error"]["code"] == "ATTACHMENT_UNSUPPORTED_MEDIA"

    # Fail closed: unknown attachment references never leak paths.
    missing = _run_cli(
        data_dir,
        "attachment",
        "media",
        "attachments/2026/09/absent.jpg",
        "--variant",
        "original",
        "--output",
        str(tmp_path / "nope3.bin"),
    )
    assert _stderr_error(missing)["error"]["code"] == "ATTACHMENT_NOT_FOUND"


# ---------------------------------------------------------------------------
# 6. Reading, backlinked_by three states, digest three-state relations, brief
# ---------------------------------------------------------------------------


def test_backlinked_by_three_states_from_missing_to_indexed(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    rel_path = _write_direct_fragment(data_dir)

    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", rel_path, "--json"))
    item = got["data"]
    assert item["entry_kind"] == "fragment"
    # No index yet: null (not []) with an explicit status, and the read-only
    # lookup must not have created the relation index.
    assert item["backlinked_by"] is None
    assert item["relation_index_status"] == "missing"
    assert not (data_dir / ".cache" / "metadata_cache.db").exists()

    built = _json_ok(_run_cli(data_dir, "index", "--json"))
    assert built["success"] is True
    assert (data_dir / ".cache" / "metadata_cache.db").exists()

    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", rel_path, "--json"))
    item = got["data"]
    assert item["backlinked_by"] == []
    assert item["relation_index_status"] == "ok"


def test_digest_related_entries_three_states_and_backlinked_by(tmp_path: Path) -> None:
    state = _digest_reading_sandbox(tmp_path)
    data_dir = state["data_dir"]
    link_rel = state["link_rel"]
    digest_rel = state["digest_rel"]
    body = state["body"]

    # The digest link reached the target fragment: a clickable backlink
    # carrying the digest rel_path, ready for entry_kind routing
    # (digest_YYYY-MM-DD.md).
    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", link_rel, "--json"))
    assert got["data"]["backlinked_by"] == [digest_rel]
    assert digest_rel.endswith(f"digest_{DAY}.md")

    shown = _json_ok(_run_cli(data_dir, "digest", "show", "--date", DAY))
    assert shown["success"] is True
    assert shown["schema_version"] == "m16.digest.v1"
    assert shown["digest"]["rel_path"] == digest_rel
    assert shown["digest"]["body"] == body
    assert shown["digest"]["related_entries"] == [link_rel]
    assert shown["relation_index_status"] == "ok"

    # State 1: related_entries omitted on an identical retry preserves the
    # stored link (the exact original request replays idempotently and writes
    # nothing).
    rewrite = _write_digest(
        data_dir,
        state["tmp_path"],
        DAY,
        state["first_snapshot"],
        body,
        None,
        tag="2",
    )
    assert rewrite["deduplicated"] is True
    assert rewrite["related_entries"] == [link_rel]
    shown = _json_ok(_run_cli(data_dir, "digest", "show", "--date", DAY))
    assert shown["digest"]["related_entries"] == [link_rel]
    assert shown["digest"]["revision"] == 1

    # State 2: an explicit empty list clears the links.
    _write_digest(
        data_dir,
        state["tmp_path"],
        DAY,
        _prepare_digest_snapshot(data_dir, DAY),
        body,
        [],
        tag="3",
    )
    shown = _json_ok(_run_cli(data_dir, "digest", "show", "--date", DAY))
    assert shown["digest"]["related_entries"] == []
    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", link_rel, "--json"))
    assert got["data"]["backlinked_by"] == []


def test_digest_link_optimistic_concurrency(tmp_path: Path) -> None:
    state = _digest_reading_sandbox(tmp_path)
    data_dir = state["data_dir"]
    other_rel = state["link_rel"]
    digest_rel = state["digest_rel"]

    # The sandbox's link target is a next-day fragment: a same-day raw
    # fragment the digest already covers is refused with E0001.
    assert "life-index_2026-09-07_" in other_rel

    # Start from a cleared relation list, so the final re-add is a real
    # update; --remove never validates against disk.
    removed = _json_ok(_run_cli(data_dir, "digest", "link", "--date", DAY, "--remove", other_rel))
    assert removed["success"] is True
    assert removed["revision_change_kind"] == "relation_only"
    assert removed["related_entries"] == []

    shown = _json_ok(_run_cli(data_dir, "digest", "show", "--date", DAY))
    revision = shown["digest"]["revision"]
    file_sha256 = shown["digest"]["file_sha256"]

    # A stale expectation refuses cleanly and writes nothing.
    stale = _run_cli(
        data_dir,
        "digest",
        "link",
        "--date",
        DAY,
        "--add",
        other_rel,
        "--expected-revision",
        str(revision + 5),
    )
    assert stale.returncode != 0
    stale_payload = json.loads(stale.stdout)
    assert stale_payload["success"] is False
    assert stale_payload["error"]["code"] == "E0903"

    # The current revision and file fingerprint link the fragment.
    linked = _json_ok(
        _run_cli(
            data_dir,
            "digest",
            "link",
            "--date",
            DAY,
            "--add",
            other_rel,
            "--expected-revision",
            str(revision),
            "--expected-file-sha256",
            file_sha256,
        )
    )
    assert linked["success"] is True
    assert linked["revision_change_kind"] == "relation_only"
    assert linked["related_entries"] == [other_rel]
    assert linked["added"] == [other_rel]

    got = _json_ok(_run_cli(data_dir, "journal", "get", "--path", other_rel, "--json"))
    assert got["data"]["backlinked_by"] == [digest_rel]


def test_brief_day_view_returns_pure_read_only_facts(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"

    # brief is physically read-only: on an empty sandbox it serves facts and
    # creates no derived state at all.
    empty = _json_ok(_run_cli(data_dir, "brief", "--view", "day", "--date", DAY, "--json"))
    assert empty["success"] is True
    assert empty["schema_version"] == "brief.v1"
    assert empty["date"] == DAY
    assert empty["recent_7_days"]["scan_complete"] is True
    assert empty["archive_activity"]["scan_complete"] is True
    assert empty["digest_status"]["scan_complete"] is True
    assert not (data_dir / ".cache").exists()

    photo = _make_plain_jpeg(tmp_path / "photos" / "IMG_0004.jpg", color=(120, 200, 60))
    added = _commit_fragment_with_photo(
        data_dir, tmp_path, photo, message_id="msg-brief-1", compact=False
    )
    assert added["success"] is True

    brief = _json_ok(_run_cli(data_dir, "brief", "--view", "day", "--date", DAY, "--json"))
    assert brief["success"] is True
    assert brief["schema_version"] == "brief.v1"
    assert brief["view"] == "day"
    assert brief["date"] == DAY
    for section in (
        "calendar",
        "standing_ages",
        "digest_status",
        "recent_7_days",
        "archive_activity",
        "on_this_day",
    ):
        assert section in brief
    assert brief["recent_7_days"]["scan_complete"] is True
