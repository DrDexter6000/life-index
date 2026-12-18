"""Shared EXIF normalization helpers for photo source adapters.

Backward-compatible re-export surface. The implementation lives in
:mod:`tools.lib.photo_exif` (the shared SSOT consumed by the photo adapter,
attachment media, journal attachments, and ``attachment inspect``).
"""

from __future__ import annotations

from tools.lib.photo_exif import (
    ADAPTER_ID,
    ADAPTER_VERSION,
    ORIENTATION_MAP,
    canonicalize_gps,
    compute_metadata_hash,
    exif_date_to_iso,
    gps_to_decimal,
    gps_to_fingerprint_string,
    normalize_exif_offset,
    normalize_orientation,
    parse_capture_time,
    rational_to_float,
    read_exif_offset,
    text_ref,
)

# Legacy private names kept for existing callers/tests. These aliases are local
# to this module (no cross-package private import).
_read_exif_offset = read_exif_offset
_normalise_exif_offset = normalize_exif_offset
_exif_date_to_iso = exif_date_to_iso
_text_ref = text_ref
_rational_to_float = rational_to_float

__all__ = [
    "ADAPTER_ID",
    "ADAPTER_VERSION",
    "ORIENTATION_MAP",
    "canonicalize_gps",
    "compute_metadata_hash",
    "gps_to_decimal",
    "gps_to_fingerprint_string",
    "normalize_orientation",
    "parse_capture_time",
    "_read_exif_offset",
    "_normalise_exif_offset",
    "_exif_date_to_iso",
    "_text_ref",
    "_rational_to_float",
]
