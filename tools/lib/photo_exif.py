"""Shared photo/EXIF metadata helpers for Life Index.

Single source of truth for photo extension/content-type classification, optional
HEIF/HEIC decoding registration (``pillow-heif``), EXIF normalization, and the
read-only single-image probe used by ``life-index attachment inspect``.

This module lives under ``tools/lib`` and depends downward only (stdlib,
third-party Pillow/pillow-heif, and nothing from feature packages).
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Adapter identity constants
# ---------------------------------------------------------------------------

ADAPTER_ID = "media.photo_timeline"
ADAPTER_VERSION = "v1"

# ---------------------------------------------------------------------------
# Photo format classification
# ---------------------------------------------------------------------------

JPEG_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg"})
HEIF_EXTENSIONS: frozenset[str] = frozenset({".heic", ".heif"})
SUPPORTED_PHOTO_EXTENSIONS: frozenset[str] = JPEG_EXTENSIONS | HEIF_EXTENSIONS
UNSUPPORTED_RAW_PHOTO_EXTENSIONS: frozenset[str] = frozenset(
    {".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2"}
)

# Explicit media types so HEIC/HEIF are recognized even when the host OS has no
# MIME database entry for them.
_MEDIA_CONTENT_TYPES: dict[str, str] = {
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".svg": "image/svg+xml",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}

# Photographic image formats whose missing EXIF is suspicious (i.e. stripped).
_PHOTOGRAPHIC_FORMATS: frozenset[str] = frozenset({"JPEG", "HEIF", "TIFF", "WEBP"})

# ---------------------------------------------------------------------------
# EXIF orientation mapping (TIFF/EXIF tag 274)
# ---------------------------------------------------------------------------

ORIENTATION_MAP: dict[int, str] = {
    1: "normal",
    2: "mirror_horizontal",
    3: "rotate_180",
    4: "mirror_vertical",
    5: "mirror_horizontal_rotate_90_cw",
    6: "rotate_90_cw",
    7: "mirror_horizontal_rotate_90_ccw",
    8: "rotate_90_ccw",
}


def guess_media_content_type(path: str | Path) -> str | None:
    """Return the media content type for *path*, with explicit HEIC/HEIF mapping."""
    suffix = Path(path).suffix.lower()
    explicit = _MEDIA_CONTENT_TYPES.get(suffix)
    if explicit is not None:
        return explicit
    content_type, _encoding = mimetypes.guess_type(str(path))
    return content_type


def canonical_photo_extension(media_type: str = "", source_rel_path: str = "") -> str:
    """Return the canonical target extension for a photo.

    HEIC/HEIF keep their native extension (``.heic`` / ``.heif``); every other
    photo falls back to the historical ``.jpg`` default.
    """
    normalized_type = (media_type or "").strip().lower()
    suffix = Path(source_rel_path or "").suffix.lower()
    if normalized_type in {"image/heic", ".heic"} or suffix == ".heic":
        return ".heic"
    if normalized_type in {"image/heif", ".heif"} or suffix == ".heif":
        return ".heif"
    return ".jpg"


# ---------------------------------------------------------------------------
# Optional HEIF/HEIC decoding support (pillow-heif)
# ---------------------------------------------------------------------------

_heif_registration_attempted = False
_heif_registered = False


def register_heif_support() -> bool:
    """Lazily and idempotently register ``pillow-heif`` with Pillow.

    Returns ``True`` when HEIC/HEIF decoding is available, ``False`` when
    ``pillow-heif`` is missing or fails to register. Never raises.
    """
    global _heif_registration_attempted, _heif_registered
    if _heif_registration_attempted:
        return _heif_registered
    _heif_registration_attempted = True
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:
        _heif_registered = False
        return False
    _heif_registered = True
    return True


def is_heif_available() -> bool:
    """Return True when native HEIC/HEIF decoding can be registered."""
    return register_heif_support()


# ---------------------------------------------------------------------------
# EXIF text / rational helpers
# ---------------------------------------------------------------------------


def text_ref(value: Any) -> str:
    """Normalize EXIF reference values returned as bytes or strings."""
    if isinstance(value, bytes):
        return value.decode("ascii", errors="replace")
    return str(value)


def rational_to_float(value: Any) -> float | None:
    """Convert Pillow/EXIF rational values to float."""
    try:
        if isinstance(value, tuple):
            numerator, denominator = value
            return float(numerator) / float(denominator)
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def decode_exif_text(value: Any) -> str:
    """Decode common EXIF text values without leaking Python bytes reprs."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return str(value).strip()


# ---------------------------------------------------------------------------
# GPS helpers
# ---------------------------------------------------------------------------


def gps_to_decimal(gps_value: tuple[Any, ...]) -> float | None:
    """Convert EXIF GPS rational (degrees, minutes, seconds) to decimal degrees.

    Each element in *gps_value* may be a ``(numerator, denominator)`` pair or a
    plain float (Pillow 13 decodes EXIF rationals to floats). Returns None when
    a denominator is 0 or the value is malformed.
    """
    if not isinstance(gps_value, tuple) or len(gps_value) != 3:
        return None
    try:
        degrees = rational_to_float(gps_value[0])
        minutes = rational_to_float(gps_value[1])
        seconds = rational_to_float(gps_value[2])
        if degrees is None or minutes is None or seconds is None:
            return None
        return degrees + minutes / 60.0 + seconds / 3600.0
    except (IndexError, TypeError):
        return None


def canonicalize_gps(gps_info: dict[Any, Any]) -> dict[str, Any] | None:
    """Extract and normalize GPS from EXIF GPSInfo tag.

    Returns::

        {
            "latitude": float,
            "longitude": float,
            "altitude": float | None,
            "source": "exif.GPSInfo",
        }

    or ``None`` when no valid GPS data is present.
    """
    try:
        lat_ref = gps_info.get(1)  # GPSLatitudeRef
        lat_val = gps_info.get(2)  # GPSLatitude
        lon_ref = gps_info.get(3)  # GPSLongitudeRef
        lon_val = gps_info.get(4)  # GPSLongitude
    except (TypeError, AttributeError):
        return None

    if lat_val is None or lon_val is None:
        return None

    try:
        lat_decimal = gps_to_decimal(lat_val)
        lon_decimal = gps_to_decimal(lon_val)
    except (TypeError, ValueError):
        return None

    if lat_decimal is None or lon_decimal is None:
        return None

    if text_ref(lat_ref).upper() == "S":
        lat_decimal = -lat_decimal
    if text_ref(lon_ref).upper() == "W":
        lon_decimal = -lon_decimal

    # Altitude (tag 6)
    alt: float | None = None
    try:
        alt_val = gps_info.get(6)
        alt_ref = gps_info.get(5, 0)
        if alt_val is not None:
            alt = rational_to_float(alt_val)
            if alt_ref == 1:  # below sea level
                alt = -alt if alt is not None else None
    except (TypeError, ValueError):
        alt = None

    return {
        "latitude": lat_decimal,
        "longitude": lon_decimal,
        "altitude": alt,
        "source": "exif.GPSInfo",
    }


def gps_to_fingerprint_string(gps: dict[str, Any] | None) -> str:
    """Convert normalized GPS to a stable fingerprint string.

    Latitude and longitude as 6 fractional digits, altitude as 1 fractional digit.
    Returns the empty string when *gps* is None.
    """
    if gps is None:
        return ""
    lat = gps.get("latitude", 0.0)
    lon = gps.get("longitude", 0.0)
    alt = gps.get("altitude")
    parts = [f"{lat:.6f}", f"{lon:.6f}"]
    if alt is not None:
        parts.append(f"{alt:.1f}")
    return ",".join(parts)


# ---------------------------------------------------------------------------
# Metadata hash
# ---------------------------------------------------------------------------


def compute_metadata_hash(
    capture_time: str | None,
    gps: dict[str, Any] | None,
    camera_make: str,
    camera_model: str,
    orientation: int | None,
) -> str:
    """Compute deterministic metadata SHA-256.

    UTF-8 JSON, sort_keys=True, fixed separators, no absolute paths.
    GPS values are decimal strings: latitude/longitude at 6 fractional digits,
    altitude at 1 fractional digit when present.
    """
    gps_str = gps_to_fingerprint_string(gps)
    payload: dict[str, Any] = {
        "capture_time": capture_time or "",
        "gps": gps_str,
        "camera_make": camera_make,
        "camera_model": camera_model,
        "orientation": orientation,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


# ---------------------------------------------------------------------------
# Capture time parsing
# ---------------------------------------------------------------------------


def parse_capture_time(
    exif_data: dict[str, Any],
) -> tuple[str | None, str | None, list[dict[str, Any]], str | None]:
    """Extract capture time from EXIF with precedence.

    Precedence: DateTimeOriginal (36867) > CreateDate (36868) > DateTime (306).

    Returns ``(iso_time, source_tag, conflicts, timezone_authority)`` where
    *iso_time* is the selected time in ISO-8601 format, *source_tag* is the
    EXIF tag name, *conflicts* is a list of conflict dicts (empty when
    unambiguous), and *timezone_authority* is one of:

    - ``"exif_offset"`` — a trustworthy EXIF UTC offset (OffsetTimeOriginal /
      OffsetTimeDigitized / OffsetTime) accompanied the chosen date; the local
      calendar date is authoritative and is used verbatim (never converted).
    - ``"exif_naive"`` — a capture date exists but carries no offset; it is
      treated as the camera's local date and the timezone is never guessed.
    - ``None`` — no capture date was recovered.
    """
    # EXIF tag IDs (piexif uses human-readable keys)
    date_original = exif_data.get("DateTimeOriginal")
    date_digitized = exif_data.get("DateTimeDigitized")  # CreateDate
    date_time = exif_data.get("DateTime")

    # Collect non-None candidate dates
    candidates: list[tuple[str, str, str | None]] = []  # (tag, iso, raw)
    tag_map = {
        "DateTimeOriginal": "DateTimeOriginal",
        "DateTimeDigitized": "CreateDate",
        "DateTime": "DateTime",
    }

    raw_tags = {
        "DateTimeOriginal": date_original,
        "DateTimeDigitized": date_digitized,
        "DateTime": date_time,
    }

    for piexif_key, exif_name in tag_map.items():
        raw_val = raw_tags[piexif_key]
        if raw_val is not None:
            # EXIF stores dates as "YYYY:MM:DD HH:MM:SS" (bytes or str)
            if isinstance(raw_val, bytes):
                raw_val = raw_val.decode("ascii", errors="replace")
            iso = exif_date_to_iso(raw_val)
            if iso is not None:
                candidates.append((exif_name, iso, raw_val))

    if not candidates:
        return (
            None,
            None,
            [{"code": "PHOTO_CAPTURE_TIME_MISSING", "message": "No EXIF capture time found"}],
            None,
        )

    # Precedence: DateTimeOriginal > CreateDate > DateTime
    primary = candidates[0]
    chosen_tag = primary[0]
    chosen_iso = primary[1]
    conflicts: list[dict[str, Any]] = []
    if len(candidates) > 1:
        primary_date = primary[1][:10]  # YYYY-MM-DD
        for other in candidates[1:]:
            if other[1][:10] != primary_date:
                conflicts = [
                    {
                        "code": "PHOTO_CAPTURE_TIME_AMBIGUOUS",
                        "message": (
                            f"Conflicting capture dates: "
                            f"{primary[0]}={primary[2]}, "
                            f"{other[0]}={other[2]}"
                        ),
                    }
                ]
                break

    # Resolve timezone authority. An offset accompanying the chosen tag makes
    # the date authoritative as-is; a date without offset is camera-local naive.
    offset = read_exif_offset(exif_data, chosen_tag)
    authority = "exif_offset" if offset is not None else "exif_naive"
    return chosen_iso, chosen_tag, conflicts, authority


def read_exif_offset(exif_data: dict[str, Any], chosen_tag: str) -> str | None:
    """Return a normalised EXIF UTC offset string for the chosen date tag.

    Uses **only** the offset tag paired with *chosen_tag* — it never borrows a
    sibling offset (e.g. it will not use ``OffsetTimeDigitized`` for
    ``DateTimeOriginal``). Returns the offset string (e.g. ``"+05:00"``) or
    ``None`` when the paired tag is absent or malformed. The offset is never
    applied to convert the calendar date.
    """
    preferred = {
        "DateTimeOriginal": "OffsetTimeOriginal",
        "CreateDate": "OffsetTimeDigitized",
        "DateTime": "OffsetTime",
    }
    key = preferred.get(chosen_tag)
    if not key:
        return None
    raw = exif_data.get(key)
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", errors="replace")
    return normalize_exif_offset(str(raw).strip())


def normalize_exif_offset(raw: str) -> str | None:
    """Normalise an EXIF offset string (``+05:00`` / ``+0500`` / ``+05``).

    Trust rules (a failure returns ``None``, leaving the date camera-local):

    - An explicit sign (``+`` / ``-``) is required; a bare ``0500`` is rejected.
    - Minutes must be a valid ``00``–``59`` value.
    - The offset must stay within real-world UTC bounds: at most ±14:00, and
      ``14`` is only valid with ``:00`` minutes.
    """
    if not raw:
        return None
    raw = raw.strip()
    if not raw or raw[0] not in "+-":
        return None
    sign = raw[0]
    digits = raw[1:].replace(":", "")
    if not digits.isdigit():
        return None
    if len(digits) in (1, 2):
        hours = digits.zfill(2)
        minutes = "00"
    elif len(digits) == 4:
        hours = digits[:2]
        minutes = digits[2:4]
    else:
        return None
    h = int(hours)
    m = int(minutes)
    if m > 59:
        return None
    if h > 14 or (h == 14 and m != 0):
        return None
    return f"{sign}{hours}:{minutes}"


def exif_date_to_iso(raw: str) -> str | None:
    """Convert EXIF date string 'YYYY:MM:DD HH:MM:SS' to ISO 'YYYY-MM-DDTHH:MM:SS'.

    Returns None when the format is unrecognised.
    """
    if len(raw) < 19:
        return None
    try:
        date_part = raw[:10].replace(":", "-")
        time_part = raw[11:19]
        return f"{date_part}T{time_part}"
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Orientation normalisation
# ---------------------------------------------------------------------------


def normalize_orientation(
    exif_data: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Normalize EXIF orientation tag.

    Returns ``(orientation_dict_or_none, warnings)``.

    - Missing: ``(None, [{"code": "PHOTO_ORIENTATION_MISSING", ...}])``
    - Present: ``({"exif_value": int, "display_hint": str}, [])``
    """
    raw = exif_data.get("Orientation")
    if raw is None:
        return (
            None,
            [{"code": "PHOTO_ORIENTATION_MISSING", "message": "No EXIF orientation tag found"}],
        )
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return (
            None,
            [
                {
                    "code": "PHOTO_ORIENTATION_MISSING",
                    "message": f"Unparseable EXIF orientation: {raw}",
                }
            ],
        )
    display_hint = ORIENTATION_MAP.get(value, f"unknown_{value}")
    return {"exif_value": value, "display_hint": display_hint}, []


# ---------------------------------------------------------------------------
# Shared EXIF extraction + single-image inspection
# ---------------------------------------------------------------------------


def _exif_warning(code: str, message: str) -> dict[str, Any]:
    return {
        "code": code,
        "severity": "warning",
        "runnable": True,
        "message": message,
    }


def _exif_conflict(code: str, message: str) -> dict[str, Any]:
    return {
        "code": code,
        "severity": "conflict",
        "runnable": False,
        "message": message,
    }


def extract_exif_facts(
    file_path: Path, rel_path: str
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Read a photo's EXIF-derived immutable facts (read-only, shared).

    Single source of truth for EXIF parsing across the photo scan path, the
    run-time source-immutability re-derivation, and ``attachment inspect``.
    Returns ``(facts, conflicts, warnings)`` where:

    - ``facts`` holds the camera / orientation / gps / capture-time fields plus
      ``exif_readable`` and additive inspection fields (``offset``, ``has_exif``,
      ``exif_tag_count``, ``image_format``, ``width``, ``height``,
      ``decodable``, ``orientation_hint``);
    - ``conflicts`` is the capture-time conflict list (e.g. missing/ambiguous);
    - ``warnings`` is the file-level EXIF warning list (e.g. unreadable EXIF).

    Calls :func:`register_heif_support` for HEIC/HEIF sources. Never raises on
    EXIF/PIL errors: a corrupt read yields ``exif_readable=False`` plus a
    warning, matching scan-time graceful degradation.
    """
    facts: dict[str, Any] = {
        "exif_readable": False,
        "camera_make": "",
        "camera_model": "",
        "orientation": None,
        "gps": None,
        "capture_time_iso": None,
        "capture_source_tag": None,
        "timezone_authority": None,
        "offset": None,
        "has_exif": False,
        "exif_tag_count": 0,
        "image_format": None,
        "width": None,
        "height": None,
        "decodable": False,
        "orientation_hint": None,
    }
    conflicts: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    try:
        if file_path.suffix.lower() in HEIF_EXTENSIONS:
            register_heif_support()
        from PIL import Image

        with Image.open(file_path) as img:
            facts["decodable"] = True
            facts["image_format"] = img.format
            width, height = img.size
            facts["width"] = int(width)
            facts["height"] = int(height)

            exif_data = img.getexif()
            main_items = list(exif_data.items()) if exif_data else []
            exif_ifd: dict[Any, Any] = {}
            gps_ifd: dict[Any, Any] = {}
            if main_items:
                try:
                    exif_ifd = dict(exif_data.get_ifd(0x8769))
                except Exception:
                    exif_ifd = {}
                try:
                    gps_ifd = dict(exif_data.get_ifd(0x8825))
                except Exception:
                    gps_ifd = {}

            exif_tag_count = len(main_items) + len(exif_ifd) + len(gps_ifd)
            facts["exif_tag_count"] = exif_tag_count
            facts["has_exif"] = exif_tag_count > 0

            if main_items:
                facts["exif_readable"] = True
                facts["camera_make"] = decode_exif_text(exif_data.get(271, ""))  # Make
                facts["camera_model"] = decode_exif_text(exif_data.get(272, ""))  # Model
                orientation_raw = exif_data.get(274)  # Orientation
                if orientation_raw is not None:
                    try:
                        orientation_value = int(orientation_raw)
                    except (TypeError, ValueError):
                        orientation_value = None
                    if orientation_value is not None:
                        facts["orientation"] = orientation_value
                        facts["orientation_hint"] = ORIENTATION_MAP.get(
                            orientation_value, f"unknown_{orientation_value}"
                        )

                # Build a piexif-compatible dict for our helpers
                piexif_data: dict[str, Any] = {
                    "Make": facts["camera_make"],
                    "Model": facts["camera_model"],
                }
                if facts["orientation"] is not None:
                    piexif_data["Orientation"] = facts["orientation"]

                # ExifIFD sub-IFD tags, with main-IFD fallback for date tags.
                dt_original = exif_ifd.get(36867) if exif_ifd else None
                if not dt_original:
                    dt_original = exif_data.get(36867)
                if dt_original:
                    piexif_data["DateTimeOriginal"] = dt_original

                dt_digitized = exif_ifd.get(36868) if exif_ifd else None
                if not dt_digitized:
                    dt_digitized = exif_data.get(36868)
                if dt_digitized:
                    piexif_data["DateTimeDigitized"] = dt_digitized

                off_original = exif_ifd.get(0x9011) if exif_ifd else None
                if off_original:
                    piexif_data["OffsetTimeOriginal"] = off_original
                off_digitized = exif_ifd.get(0x9012) if exif_ifd else None
                if off_digitized:
                    piexif_data["OffsetTimeDigitized"] = off_digitized
                off_generic = exif_ifd.get(0x9010) if exif_ifd else None
                if off_generic is None:
                    off_generic = exif_data.get(0x9010)
                if off_generic:
                    piexif_data["OffsetTime"] = off_generic

                dt_generic = exif_data.get(306)
                if dt_generic:
                    piexif_data["DateTime"] = dt_generic

                # GPS data
                if gps_ifd and gps_ifd.get(2):
                    gps = canonicalize_gps(gps_ifd)
                    if gps is not None:
                        facts["gps"] = gps

                # Parse capture time (with timezone authority)
                (
                    facts["capture_time_iso"],
                    facts["capture_source_tag"],
                    time_conflicts,
                    facts["timezone_authority"],
                ) = parse_capture_time(piexif_data)
                conflicts.extend(time_conflicts)
                if facts["capture_time_iso"] is not None and facts["capture_source_tag"]:
                    facts["offset"] = read_exif_offset(piexif_data, facts["capture_source_tag"])

    except Exception as exc:
        # Corrupted EXIF or other PIL error — graceful degradation
        warnings.append(
            _exif_warning(
                "PHOTO_EXIF_UNREADABLE",
                f"Cannot read EXIF from {rel_path}: {exc}",
            )
        )

    if facts["capture_time_iso"] is None and not any(
        conflict.get("code") == "PHOTO_CAPTURE_TIME_MISSING" for conflict in conflicts
    ):
        conflicts.append(_exif_conflict("PHOTO_CAPTURE_TIME_MISSING", "No EXIF capture time found"))

    return facts, conflicts, warnings


def inspect_image_file(file_path: Path, *, rel_label: str | None = None) -> dict[str, Any]:
    """Read-only single-image probe used by ``life-index attachment inspect``.

    Returns ``{"image": {...}, "exif": {...}, "conflicts": [...], "warnings": [...]}``.
    Flags ``exif_stripped_suspected`` when a decodable photographic image
    (JPEG/HEIF/TIFF/WEBP) carries no EXIF at all, and adds a
    ``PHOTO_EXIF_STRIPPED_SUSPECTED`` warning when that is the case.
    """
    label = rel_label or file_path.name
    facts, conflicts, warnings = extract_exif_facts(file_path, label)
    fmt = str(facts.get("image_format") or "").upper()
    decodable = bool(facts.get("decodable"))
    has_exif = bool(facts.get("has_exif"))
    exif_tag_count = int(facts.get("exif_tag_count") or 0)
    capture_time_iso = facts.get("capture_time_iso")

    stripped = (
        decodable
        and fmt in _PHOTOGRAPHIC_FORMATS
        and (not has_exif or (capture_time_iso is None and exif_tag_count == 0))
    )
    if stripped:
        warnings = list(warnings) + [
            _exif_warning(
                "PHOTO_EXIF_STRIPPED_SUSPECTED",
                f"EXIF metadata appears stripped or missing: {label}",
            )
        ]

    content_type = guess_media_content_type(file_path) or ""
    is_image = decodable or fmt in _PHOTOGRAPHIC_FORMATS or content_type.startswith("image/")
    image = {
        "is_image": is_image,
        "decodable": decodable,
        "format": facts.get("image_format"),
        "width": facts.get("width"),
        "height": facts.get("height"),
        "heif_decoder_available": is_heif_available(),
    }
    exif = {
        "has_exif": has_exif,
        "exif_readable": bool(facts.get("exif_readable")),
        "exif_stripped_suspected": stripped,
        "capture_time_iso": capture_time_iso,
        "capture_date": capture_time_iso[:10] if isinstance(capture_time_iso, str) else None,
        "capture_source_tag": facts.get("capture_source_tag"),
        "timezone_authority": facts.get("timezone_authority"),
        "offset": facts.get("offset"),
        "gps": facts.get("gps"),
        "camera_make": facts.get("camera_make"),
        "camera_model": facts.get("camera_model"),
        "orientation": facts.get("orientation"),
        "orientation_hint": facts.get("orientation_hint"),
    }
    return {
        "image": image,
        "exif": exif,
        "conflicts": conflicts,
        "warnings": warnings,
    }


def compact_attachment_exif(probe: dict[str, Any]) -> dict[str, Any] | None:
    """Build the compact factual ``exif`` dict for one attachment, or ``None``.

    Shared by ``fragment add`` and ``edit --add-attachment``. Only readable EXIF
    with at least one of capture time / GPS produces an entry. The offset is
    appended only when EXIF itself is its authority; a naive capture time stays
    naive. Photo GPS stays an attachment fact and is never promoted into the
    entry's ``place`` / ``location``.
    """
    exif = probe.get("exif")
    if not isinstance(exif, dict) or not exif.get("exif_readable"):
        return None
    capture_time = exif.get("capture_time_iso")
    gps = exif.get("gps")
    has_gps = (
        isinstance(gps, dict)
        and gps.get("latitude") is not None
        and gps.get("longitude") is not None
    )
    if not capture_time and not has_gps:
        return None
    compact: dict[str, Any] = {}
    if capture_time:
        offset = exif.get("offset")
        if exif.get("timezone_authority") == "exif_offset" and offset:
            compact["capture_time"] = f"{capture_time}{offset}"
        else:
            compact["capture_time"] = capture_time
    if has_gps and isinstance(gps, dict):
        gps_entry: dict[str, Any] = {
            "lat": round(float(gps["latitude"]), 6),
            "lon": round(float(gps["longitude"]), 6),
        }
        altitude = gps.get("altitude")
        if isinstance(altitude, (int, float)) and not isinstance(altitude, bool):
            gps_entry["altitude"] = round(float(altitude), 1)
        compact["gps"] = gps_entry
    camera_model = str(exif.get("camera_model") or "").strip()
    camera_make = str(exif.get("camera_make") or "").strip()
    camera = camera_model or camera_make
    if camera:
        compact["camera"] = camera
    return compact
