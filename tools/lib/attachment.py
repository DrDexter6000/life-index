#!/usr/bin/env python3
"""
Life Index - Attachment Utilities
附件归一化处理模块

从 frontmatter.py 提取的附件处理逻辑。
支持写入输入 (write_input) 和已存储元数据 (stored_metadata) 两种模式。
"""

import re
from pathlib import Path
from typing import Any, Literal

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
    attachments: list[Any] | None,
    *,
    mode: Literal["write_input", "stored_metadata"],
) -> list[dict[str, Any]]:
    """Normalize attachment entries for shared write/read handling."""
    normalized: list[dict[str, Any]] = []

    for attachment in attachments or []:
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

    raw_path = str(attachment).strip()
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
