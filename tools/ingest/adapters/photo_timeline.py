"""media.photo_timeline source adapter.

Scans a directory tree for supported photos (JPEG and, when ``pillow-heif`` is
available, HEIC/HEIF) read-only and recursively, extracts EXIF metadata via
Pillow + the shared ``tools.lib.photo_exif`` SSOT, and returns normalized import
records compatible with the import plan pipeline.

Source facts are immutable: content SHA-256, size, source relative path, capture
time value/source/timezone authority, GPS, camera make/model, orientation and
provenance. User edits may change journal title/date/topic/tags/content and
proposal/attachment selection, never the source facts.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from tools.ingest.adapters._scan import iter_source_files
from tools.ingest.fingerprint import (
    compute_source_record_fingerprint,
)
from tools.lib import photo_exif
from tools.lib.photo_exif import (
    ADAPTER_ID,
    ADAPTER_VERSION,
    HEIF_EXTENSIONS,
    JPEG_EXTENSIONS,
    UNSUPPORTED_RAW_PHOTO_EXTENSIONS,
    canonical_photo_extension,
    canonicalize_gps,
    compute_metadata_hash,
    decode_exif_text,
    extract_exif_facts,
    guess_media_content_type,
    is_heif_available,
    normalize_orientation,
    parse_capture_time,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Conflict codes that mark a photo's capture time as unresolved. Such records
# carry an empty date/target and an explicit ``date_resolution`` so the review
# queue keeps them pending until the user supplies a date.
_CAPTURE_CONFLICT_CODES = frozenset({"PHOTO_CAPTURE_TIME_MISSING", "PHOTO_CAPTURE_TIME_AMBIGUOUS"})

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def scan_photo_directory(
    input_dir: Path,
    *,
    known_shas: set[str] | None = None,
) -> dict[str, Any]:
    """Scan a photo directory tree and return normalised import records.

    Read-only recursive scan. Skips symlink/junction/reparse entries, root
    escape and directory cycles. Deduplicates by exact content SHA-256 (same
    name with different content is preserved; identical content is kept once).
    Files whose content SHA already appears in *known_shas* (confirmed/imported
    attachment SHAs from the import ledger authority) are skipped as duplicates.

    JPEG is always supported. HEIC/HEIF are processed as first-class photos when
    the optional ``pillow-heif`` decoder can be registered; otherwise they emit
    a ``PHOTO_UNSUPPORTED_FORMAT`` warning (preview unavailable) instead of being
    silently skipped. Unsupported camera RAW formats (e.g. ``.dng``, ``.cr2``)
    always emit ``PHOTO_UNSUPPORTED_FORMAT``.

    Returns a dict with::

        {
            "adapter_id": "media.photo_timeline",
            "adapter_version": "v1",
            "input_label": "photo_timeline:<basename>",
            "records": [ ... ],   # see _build_record
            "warnings": [ ... ],  # scan-level warnings
        }
    """
    warnings: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    known = known_shas or set()
    seen_shas: set[str] = set()

    for file_path, rel_path in iter_source_files(input_dir):
        ext = file_path.suffix.lower()
        if ext in HEIF_EXTENSIONS:
            if _heif_decoder_ready():
                record_result = _process_photo(file_path, rel_path, seen_shas, known, warnings)
                record = record_result["record"]
                if record is not None:
                    records.append(record)
                warnings.extend(record_result.get("warnings", []))
            else:
                warnings.append(
                    _warning(
                        "PHOTO_UNSUPPORTED_FORMAT",
                        f"Unsupported photo format (preview unavailable): {rel_path}",
                        runnable=False,
                        extra={"format": ext, "preview_available": False},
                    )
                )
            continue
        if ext in UNSUPPORTED_RAW_PHOTO_EXTENSIONS:
            # Explicitly-unsupported camera RAW: warn explicitly, mark preview
            # unavailable, never silently skip.
            warnings.append(
                _warning(
                    "PHOTO_UNSUPPORTED_FORMAT",
                    f"Unsupported photo format (preview unavailable): {rel_path}",
                    runnable=False,
                    extra={"format": ext, "preview_available": False},
                )
            )
            continue
        if ext not in JPEG_EXTENSIONS:
            warnings.append(
                _warning(
                    "PHOTO_UNSUPPORTED_FILE_SKIPPED",
                    f"Unsupported file type skipped: {rel_path}",
                )
            )
            continue

        record_result = _process_photo(file_path, rel_path, seen_shas, known, warnings)
        record = record_result["record"]
        if record is not None:
            records.append(record)
        warnings.extend(record_result.get("warnings", []))

    return {
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "input_label": f"photo_timeline:{input_dir.name}",
        "records": records,
        "warnings": warnings,
    }


def rederive_source_facts(file_path: Path) -> dict[str, Any] | None:
    """Re-derive a photo's immutable source facts from its bytes (read-only).

    Execution-time source-immutability entry point: re-reads the file and
    recomputes the same content / metadata fields the scan produced, so a plan
    whose stored ``source_facts`` disagree with the real source fails closed
    before any journal/attachment is published. Works identically for JPEG and
    HEIC/HEIF sources. Returns ``None`` when the source cannot be re-parsed
    (unreadable). Reuses :func:`extract_exif_facts` so the re-derivation can
    never diverge from the scan path.
    """
    try:
        file_bytes = file_path.read_bytes()
    except OSError:
        return None
    content_sha256 = "sha256:" + hashlib.sha256(file_bytes).hexdigest()
    facts, _conflicts, _warnings = extract_exif_facts(file_path, file_path.name)
    metadata_hash = compute_metadata_hash(
        capture_time=facts["capture_time_iso"],
        gps=facts["gps"],
        camera_make=facts["camera_make"],
        camera_model=facts["camera_model"],
        orientation=facts["orientation"],
    )
    return {
        "content_sha256": content_sha256,
        "size_bytes": len(file_bytes),
        "capture_time": {
            "value": facts["capture_time_iso"],
            "source_tag": facts["capture_source_tag"],
            "timezone_authority": facts["timezone_authority"],
        },
        "gps": facts["gps"],
        "camera_make": facts["camera_make"],
        "camera_model": facts["camera_model"],
        "orientation": facts["orientation"],
        "metadata_hash": metadata_hash,
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _heif_decoder_ready() -> bool:
    """True when HEIC/HEIF decoding is available and registered.

    Honors both the module-reference seam (``tools.lib.photo_exif``) and this
    adapter's imported seam so availability can be monkeypatched to False in
    either place.
    """
    if not is_heif_available():
        return False
    if not photo_exif.is_heif_available():
        return False
    return bool(photo_exif.register_heif_support())


def _process_photo(
    file_path: Path,
    rel_path: str,
    seen_shas: set[str],
    known_shas: set[str],
    out_warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Process a single photo file and return a record dict (or None if skipped)."""
    warnings: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    all_warnings: list[dict[str, Any]] = []

    # --- Read file bytes and compute content hash ---
    try:
        file_bytes = file_path.read_bytes()
    except OSError as exc:
        out_warnings.append(
            _warning(
                "PHOTO_EXIF_UNREADABLE",
                f"Cannot read source file {rel_path}: {exc}",
            )
        )
        return {"record": None, "warnings": []}

    content_sha256 = hashlib.sha256(file_bytes).hexdigest()
    content_hash = f"sha256:{content_sha256}"
    content_hash_prefix = content_sha256[:12]

    # --- Exact content dedup (within scan and vs known imported SHAs) ---
    if content_hash in seen_shas or content_hash in known_shas:
        out_warnings.append(
            _warning(
                "PHOTO_DUPLICATE_SKIPPED",
                f"Duplicate photo content skipped: {rel_path}",
                extra={"content_sha256": content_hash},
            )
        )
        return {"record": None, "warnings": []}
    seen_shas.add(content_hash)

    # --- Open with Pillow and extract EXIF (shared with re-derivation) ---
    exif_facts, exif_conflicts, exif_warnings = extract_exif_facts(file_path, rel_path)
    camera_make = exif_facts["camera_make"]
    camera_model = exif_facts["camera_model"]
    orientation = exif_facts["orientation"]
    gps = exif_facts["gps"]
    capture_time_iso = exif_facts["capture_time_iso"]
    capture_source_tag = exif_facts["capture_source_tag"]
    timezone_authority = exif_facts["timezone_authority"]
    exif_readable = exif_facts["exif_readable"]
    conflicts.extend(exif_conflicts)
    warnings.extend(exif_warnings)

    # --- Normalize orientation (only when EXIF was readable) ---
    if exif_readable:
        _orientation_dict, orientation_warnings = normalize_orientation(
            {"Orientation": orientation} if orientation is not None else {}
        )
        all_warnings.extend(orientation_warnings)

    # --- GPS warning ---
    if exif_readable and gps is None:
        all_warnings.append(_warning("PHOTO_GPS_MISSING", f"No GPS data found in {rel_path}"))

    if exif_readable and (not camera_make or not camera_model):
        all_warnings.append(
            _warning(
                "PHOTO_CAMERA_MISSING",
                f"Camera make/model metadata incomplete in {rel_path}",
            )
        )

    # --- Compute metadata hash ---
    metadata_hash = compute_metadata_hash(
        capture_time=capture_time_iso,
        gps=gps,
        camera_make=camera_make,
        camera_model=camera_model,
        orientation=orientation,
    )

    # --- Compute source record fingerprint ---
    source_record_fp = compute_source_record_fingerprint(
        adapter_id=ADAPTER_ID,
        adapter_version=ADAPTER_VERSION,
        normalized_identity=content_hash,
        content_hash=content_hash,
        metadata_hash=metadata_hash,
    )

    # --- Build journal ---
    # Capture-time authority is the EXIF date (offset = recorded local calendar
    # date, no UTC conversion; naive = camera-local) — never the filesystem
    # mtime. A record with a capture-time conflict (missing/ambiguous) is
    # UNRESOLVED: its date and target path stay empty and it carries an explicit
    # ``date_resolution`` so the review queue keeps it in the pending area until
    # the user supplies an explicit resolution. There is no 1970-01-01 sentinel.
    has_capture_conflict = any(
        conflict.get("code") in _CAPTURE_CONFLICT_CODES for conflict in conflicts
    )
    if has_capture_conflict:
        date = ""
        title = "Photo import: missing capture time"
        content = (
            "Imported photo with unknown capture time. "
            "Review and edit this entry before confirming."
        )
        date_resolution: dict[str, Any] = {"status": "unresolved", "date": ""}
    else:
        # No capture conflict => a trustworthy EXIF date was recovered; the
        # ``or ""`` keeps mypy happy (it cannot see the conflict/date invariant).
        date = (capture_time_iso or "")[:10]
        title = f"Photo import: {date}"
        content = (
            f"Imported photo captured on {date}. " f"Review and edit this entry before confirming."
        )
        date_resolution = {
            "status": "exif_authoritative",
            "date": date,
            "authority": timezone_authority or "exif_naive",
        }

    # --- Build source references ---
    src_record_id = f"photo_{content_hash_prefix}"
    src_ref = f"source://media.photo_timeline/{content_hash_prefix}"

    # --- Media type + canonical extension (HEIC/HEIF keep their native form) ---
    guessed_media_type = guess_media_content_type(file_path)
    if guessed_media_type and guessed_media_type.startswith("image/"):
        media_type = guessed_media_type
    else:
        media_type = "image/jpeg"
    target_ext = canonical_photo_extension(media_type, rel_path)

    # --- Build attachment ---
    if date:
        year, month, _day = date.split("-")
        att_target = f"attachments/{year}/{month}/import_{content_hash_prefix}{target_ext}"
    else:
        # Unresolved: target deferred until the user resolves the date.
        att_target = ""

    attachment = {
        "attachment_id": f"att_{content_hash_prefix}",
        "source_ref": src_ref,
        "source_sha256": content_hash,
        "source_rel_path": rel_path,
        "target_rel_path": att_target,
        "media_type": media_type,
        "size_bytes": len(file_bytes),
        "copy_mode": "copy",
    }

    # --- Immutable source facts (provenance) ---
    source_facts: dict[str, Any] = {
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "content_sha256": content_hash,
        "size_bytes": len(file_bytes),
        "source_rel_path": rel_path,
        "source_ref": src_ref,
        "media_type": media_type,
        "capture_time": {
            "value": capture_time_iso,
            "source_tag": capture_source_tag,
            "timezone_authority": timezone_authority,
        },
        "gps": gps,
        "camera_make": camera_make,
        "camera_model": camera_model,
        "orientation": orientation,
        "metadata_hash": metadata_hash,
    }

    # --- Build record ---
    record: dict[str, Any] = {
        "source_record_id": src_record_id,
        "source_record_fingerprint": source_record_fp,
        "source_ref": src_ref,
        "source_facts": source_facts,
        "journal": {
            "title": title,
            "date": date,
            "topic": "life",
            "tags": ["imported", "photo"],
            "content": content,
        },
        "date_resolution": date_resolution,
        "attachments": [attachment],
        "warnings": [_normalize_warning(warning) for warning in all_warnings],
        "conflicts": [_normalize_conflict(conflict) for conflict in conflicts],
    }

    return {
        "record": record,
        "warnings": [
            _normalize_warning(warning) for warning in warnings
        ],  # file-level warnings (EXIF unreadable, etc.)
    }


def _warning(
    code: str,
    message: str,
    *,
    runnable: bool = True,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a structured photo warning."""
    entry: dict[str, Any] = {
        "code": code,
        "severity": "warning",
        "runnable": runnable,
        "message": message,
    }
    if extra:
        entry.update(extra)
    return entry


def _conflict(code: str, message: str) -> dict[str, Any]:
    """Build a structured photo conflict."""
    return {
        "code": code,
        "severity": "conflict",
        "runnable": False,
        "message": message,
    }


def _normalize_warning(warning: dict[str, Any]) -> dict[str, Any]:
    """Ensure helper-origin warnings contain the public warning fields."""
    normalized = dict(warning)
    normalized.setdefault("severity", "warning")
    normalized.setdefault("runnable", True)
    return normalized


def _normalize_conflict(conflict: dict[str, Any]) -> dict[str, Any]:
    """Ensure helper-origin conflicts contain the public conflict fields."""
    normalized = dict(conflict)
    normalized.setdefault("severity", "conflict")
    normalized.setdefault("runnable", False)
    return normalized


def _decode_exif_text(value: Any) -> str:
    """Decode common EXIF text values without leaking Python bytes reprs."""
    return decode_exif_text(value)


# Re-export the shared helpers for backward compatibility within the ingest
# package (some callers/tests imported them from this adapter module).
__all__ = [
    "ADAPTER_ID",
    "ADAPTER_VERSION",
    "canonicalize_gps",
    "compute_metadata_hash",
    "decode_exif_text",
    "parse_capture_time",
    "rederive_source_facts",
    "scan_photo_directory",
]
