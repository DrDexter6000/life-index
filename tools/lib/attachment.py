#!/usr/bin/env python3
"""
Life Index - Attachment Utilities
附件归一化处理模块

从 frontmatter.py 提取的附件处理逻辑。
支持写入输入 (write_input) 和已存储元数据 (stored_metadata) 两种模式。
"""

import posixpath
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote

from tools.lib.attachment_links import (
    ATTACHMENT_REF_PATTERN,
    clean_markdown_link_target,
    is_external_link_target,
)
from tools.lib.fragment_notes import split_fragment_notes
from tools.lib.photo_exif import guess_media_content_type

# A reference carrying a URL scheme (http:, https:, data:, ...) addresses
# something outside the archive by definition; it is not a file reference.
_URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def _journals_entry_period(entry_dir: Path, data_dir: Path) -> tuple[str, str] | None:
    """Return ``(YYYY, MM)`` when ``entry_dir`` is ``Journals/YYYY/MM`` under data_dir."""
    try:
        relative = Path(entry_dir).resolve().relative_to(Path(data_dir).resolve())
    except ValueError:
        return None
    parts = relative.parts
    if len(parts) != 3 or parts[0] != "Journals":
        return None
    year, month = parts[1], parts[2]
    if len(year) != 4 or not year.isdigit() or len(month) != 2 or not month.isdigit():
        return None
    return year, month


def attachment_reference_paths(raw_path: str, *, entry_dir: Path, data_dir: Path) -> list[Path]:
    """Candidate on-disk paths for one attachment reference, in order.

    A body image link and a stored frontmatter ``rel_path`` are both written
    relative to the entry file (``write`` stores
    ``../../../attachments/YYYY/MM/name``), so the entry file's directory is
    the first interpretation. The older interpretations stay as fallbacks:
    for an entry in ``Journals/YYYY/MM/`` a bare legacy filename also resolves
    to the dated ``attachments/YYYY/MM/<name>`` archive slot, then the
    data-root-relative ``attachments/...`` form, and the
    attachments-root-relative form. The reference counts as present when any
    candidate exists.

    A reference carrying a URL scheme (``http:``, ``https:``, ``data:``, ...)
    is not an attachment reference and has no candidate paths.
    """
    normalized = raw_path.strip().replace("\\", "/")
    if not normalized or _URL_SCHEME_RE.match(normalized):
        return []
    candidates = [Path(entry_dir) / normalized]
    if normalized.startswith("attachments/"):
        candidates.append(Path(data_dir) / normalized)
    else:
        if not normalized.startswith("../"):
            period = _journals_entry_period(entry_dir, data_dir)
            if period is not None:
                year, month = period
                candidates.append(Path(data_dir) / "attachments" / year / month / normalized)
        candidates.append(Path(data_dir) / "attachments" / normalized)
    return candidates


def normalize_attachment_entries(
    attachments: Any,
    *,
    mode: Literal["write_input", "stored_metadata"],
) -> list[dict[str, Any]]:
    """Normalize attachment entries for shared write/read handling.

    Defensive against malformed frontmatter values: a bare string or single
    mapping is treated as a one-item list, while unrelated scalars (such as
    ``attachments: 5`` or ``attachments: true``) yield an empty list rather
    than crashing readers or search.
    """
    if attachments is None:
        return []
    if isinstance(attachments, (str, dict)):
        raw_items: list[Any] = [attachments]
    elif isinstance(attachments, (list, tuple)):
        raw_items = list(attachments)
    else:
        return []

    normalized: list[dict[str, Any]] = []

    for attachment in raw_items:
        if mode == "write_input":
            entry = _normalize_attachment_write_input(attachment)
        else:
            entry = _normalize_attachment_stored_metadata(attachment)

        if entry is not None:
            normalized.append(entry)

    return normalized


def _normalize_attachment_write_input(attachment: Any) -> dict[str, Any] | None:
    if isinstance(attachment, str):
        source_path = attachment.strip()
        if not source_path:
            return None
        return {"source_path": source_path, "description": ""}

    if not isinstance(attachment, dict):
        return None

    source_path = str(attachment.get("source_path", "")).strip()
    source_url = str(attachment.get("source_url", "")).strip()
    if not source_path and not source_url:
        return None

    normalized: dict[str, Any] = {"description": str(attachment.get("description", ""))}
    if source_path:
        normalized["source_path"] = source_path
    if source_url:
        normalized["source_url"] = source_url
    if attachment.get("content_type") is not None:
        normalized["content_type"] = str(attachment.get("content_type"))
    size_value = attachment.get("size")
    if size_value is not None:
        normalized["size"] = int(size_value)
    return normalized


def _guess_attachment_content_type(path: str) -> str | None:
    return guess_media_content_type(path)


def _normalize_attachment_stored_metadata(attachment: Any) -> dict[str, Any] | None:
    if isinstance(attachment, dict):
        raw_path = str(
            attachment.get("rel_path")
            or attachment.get("path")
            or attachment.get("source_path")
            or ""
        ).strip()
        if not raw_path:
            return None

        return {
            "raw_path": raw_path,
            "path": raw_path,
            "name": str(attachment.get("filename") or Path(raw_path).name),
            "description": str(attachment.get("description", "")),
            "source_url": attachment.get("source_url"),
            "content_type": attachment.get("content_type")
            or _guess_attachment_content_type(raw_path),
            "size": attachment.get("size"),
        }

    if not isinstance(attachment, str):
        return None

    raw_path = attachment.strip()
    if not raw_path:
        return None

    return {
        "raw_path": raw_path,
        "path": raw_path,
        "name": Path(raw_path).name,
        "description": "",
        "source_url": None,
        "content_type": _guess_attachment_content_type(raw_path),
        "size": None,
    }


def _looks_like_filename_segment(segment: str) -> bool:
    """Whether the last segment of a bare ``attachments/...`` ref names a file.

    Keeps prose mentions of archive folders (``attachments/2026/01``) from
    counting as attachments without altering the shared body regex used by
    ``verify`` and ``maintenance audit``.
    """
    if not segment or segment.startswith(".") or "." not in segment:
        return False
    stem, ext = segment.rsplit(".", 1)
    return bool(stem) and bool(ext) and any(ch.isalnum() for ch in ext)


def _entry_period_from_path(entry_path: Path | None) -> tuple[str, str] | None:
    if entry_path is None:
        return None
    parts = entry_path.parts
    for idx in range(len(parts) - 3):
        if parts[idx] == "Journals":
            year, month = parts[idx + 1], parts[idx + 2]
            if len(year) == 4 and year.isdigit() and len(month) == 2 and month.isdigit():
                return year, month
    return None


def _canonical_attachment_dedupe_key(
    raw_path: str, *, entry_path: Path | None = None
) -> str | None:
    """Pure-string canonical key for deduplicating local archive attachment refs.

    Never touches the filesystem: external URLs/anchors return ``None``;
    ``../../../attachments/YYYY/MM/x`` and ``attachments/YYYY/MM/x`` collapse
    to the same ``attachments/YYYY/MM/x`` key, and bare legacy filenames inside
    ``Journals/YYYY/MM/...`` align to ``attachments/YYYY/MM/<name>``.
    """
    cleaned = clean_markdown_link_target(raw_path)
    if not cleaned or is_external_link_target(cleaned):
        return None
    text = unquote(cleaned).strip().replace("\\", "/")
    if not text or is_external_link_target(text):
        return None
    text = text.rstrip("/")
    if not text:
        return None
    normalized = posixpath.normpath(text)
    if normalized in {".", ".."}:
        return None
    lower = normalized.lower()
    marker = "/attachments/"
    if lower.startswith("attachments/"):
        return "attachments/" + normalized[len("attachments/") :]
    idx = lower.find(marker)
    if idx >= 0:
        return "attachments/" + normalized[idx + len(marker) :]
    if "/" not in normalized:
        period = _entry_period_from_path(entry_path)
        if period is not None:
            year, month = period
            return f"attachments/{year}/{month}/{normalized}"
    return normalized


def count_entry_attachments(
    metadata: Mapping[str, Any] | None,
    body: str,
    *,
    entry_path: Path | None = None,
) -> int:
    """Count unique local archive attachments declared in frontmatter or original body.

    Pure, deterministic, zero-disk-IO contract shared across ``search``,
    ``metadata_cache``, ``journal get/batch-get``, and ``journal list``:
    - Unions normalized frontmatter ``attachments`` entries with body attachment
      references (notes region stripped via :func:`split_fragment_notes`).
    - Excludes external URI schemes (``http:``, ``https:``, ``data:``, ``mailto:``)
      and page anchors.
    - Requires bare prose ``attachments/...`` paths to end in a filename segment
      (excluding folder mentions such as ``attachments/2026/01``).
    - Counts declared references without checking on-disk presence (missing
      files remain reported by ``verify`` and ``maintenance audit``).
    """
    meta = metadata if isinstance(metadata, Mapping) else {}
    unique_keys: set[str] = set()

    for entry in normalize_attachment_entries(meta.get("attachments"), mode="stored_metadata"):
        key = _canonical_attachment_dedupe_key(str(entry.get("path") or ""), entry_path=entry_path)
        if key:
            unique_keys.add(key)

    original_body = split_fragment_notes(dict(meta), body or "").original_text
    if original_body:
        for match in ATTACHMENT_REF_PATTERN.finditer(original_body):
            plain = match.group("plain")
            raw_ref = match.group("path") or match.group("link") or plain or ""
            cleaned = clean_markdown_link_target(raw_ref)
            if not cleaned or is_external_link_target(cleaned):
                continue
            if plain:
                last_seg = cleaned.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                if not _looks_like_filename_segment(last_seg):
                    continue
            key = _canonical_attachment_dedupe_key(cleaned, entry_path=entry_path)
            if key:
                unique_keys.add(key)

    return len(unique_keys)
