#!/usr/bin/env python3
"""
Life Index - Fragment Tool - Core
fragment add 的写入事务。

`fragment add` 存的是用户本人的原话：没有标题、没有摘要、没有解释、没有
确认步骤、没有网络。事务复用 `write` 的共享助手（journals 锁、附件
staging/publish/compensate、序列号分配、FTS 行与 metadata-cache 行写穿），
按 import 复用，不移动、不修改那些函数。两者都以 create-only hard link 发布，
路径被并发占用时顺延序号重试，绝不覆盖既有文件。与 `write` 的两点不同：

1. 去重（`source.channel` + `source.message_id`）以文件为权威，窗口是候选日
   所在月与相邻两个月的 fragment 文件，不依赖 metadata cache；
2. 提交后只写穿 FTS 行与 metadata-cache 行；月/年生成的索引不重建
   （side effect 记 `skipped`），不做地点默认值、天气、entity 富化、关联
   候选、确认快照与 entity 候选捕获。
"""

import json
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..lib.config import FILE_LOCK_TIMEOUT_DEFAULT, resolve_user_data_dir
from ..lib.deleted_entries import deleted_counterpart
from ..lib.errors import ErrorCode, create_error_response
from ..lib.entry_id import new_entry_id
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from ..lib.fragment_notes import split_fragment_notes
from ..lib.frontmatter import format_frontmatter, frontmatter_is_unreadable, parse_frontmatter
from ..lib.help_fields import FieldHelp
from ..lib.journal_files import iter_month_journal_files
from ..lib.logger import get_logger
from ..lib.metadata_cache import upsert_journal_cache_row
from ..lib.path_contract import build_journal_path_fields
from ..lib.paths import get_journals_dir
from ..lib.pending_writes import mark_pending
from ..lib.photo_exif import inspect_image_file
from ..lib.search_index import upsert_fts_row
from ..lib.staging import stage_bytes
from ..lib.timing import Timer
from ..lib.workflow_signals import (
    SideEffectExecutionStatus,
    derive_write_statuses,
    record_side_effect,
    update_side_effect_record,
)
from ..write_journal.attachments import (
    AttachmentStaging,
    compensate_published_attachments,
    discard_attachment_staging,
    publish_staged_attachments,
    stage_attachments,
)
from ..write_journal.core import generate_journal_path
from ..write_journal.index_updater import refresh_index_b
from ..write_journal.utils import generate_filename, get_next_sequence

logger = get_logger(__name__)

# 顶层输入键与 `fragment add --help` 的字段表共用一张表
# （tools/lib/help_fields.py）：校验接受的键集合从表推导，帮助渲染同一张表；
# 改一处，另一处自动跟着变。未知键一律拒绝并点名；_FRAGMENT_ONLY_KEYS 单独
# 解释“碎片只存用户的原话与事实”。
_OCCURRED_FIELDS: Tuple[FieldHelp, ...] = (
    FieldHelp("from", "string", "required", "year, YYYY-MM, YYYY-MM-DD, or full date-time"),
    FieldHelp("to", "string", "required", "same shapes as from"),
    FieldHelp("precision", "string", "required", "one of year|month|day|time"),
)
_OCCURRED_KEYS = frozenset(field.name for field in _OCCURRED_FIELDS)
_SOURCE_FIELDS: Tuple[FieldHelp, ...] = (
    FieldHelp("channel", "string", "optional", "non-empty line, e.g. wechat"),
    FieldHelp("input", "string", "optional", "non-empty line"),
    FieldHelp("persona", "string", "optional", "non-empty line"),
    FieldHelp("message_id", "string", "optional", "non-empty line; dedupe key with channel"),
)
_SOURCE_KEYS = frozenset(field.name for field in _SOURCE_FIELDS)
_PLACE_FIELDS: Tuple[FieldHelp, ...] = (
    FieldHelp("lat", "number", "required", "-90..90"),
    FieldHelp("lon", "number", "required", "-180..180"),
    FieldHelp("from", "string", "required", "one of device|stated|carried"),
    FieldHelp("observed_at", "string", "optional", "date-time with a UTC offset"),
    FieldHelp(
        "carried_from",
        "string",
        "optional",
        "non-empty source fragment id; shape only, never looked up",
    ),
)
_PLACE_KEYS = frozenset(field.name for field in _PLACE_FIELDS)
_PLACE_PROVENANCE = frozenset({"device", "stated", "carried"})
_REPLY_TO_FIELDS: Tuple[FieldHelp, ...] = (
    FieldHelp("id", "string", "id form", "non-empty id of the entry being answered"),
    FieldHelp("version", "integer or string", "with id", "which version of it"),
    FieldHelp("quote", "string", "with id", "the words being answered"),
    FieldHelp("prompt", "string", "prompt form", "the question as asked in conversation"),
    FieldHelp("by", "string", "with prompt", "one non-blank line: who asked"),
)
_REPLY_TO_KEYS = frozenset(field.name for field in _REPLY_TO_FIELDS)
_ATTACHMENT_FIELDS: Tuple[FieldHelp, ...] = (
    FieldHelp("source_path", "string", "required", "path of an existing local file"),
    FieldHelp("description", "string", "optional", "free text"),
)
_ATTACHMENT_KEYS = frozenset(field.name for field in _ATTACHMENT_FIELDS)

FRAGMENT_ADD_FIELDS: Tuple[FieldHelp, ...] = (
    FieldHelp(
        "text",
        "string",
        "required",
        "the user's own words; LF endings, boundary whitespace trimmed, "
        "nothing else changed; empty after trimming is refused",
    ),
    FieldHelp(
        "expressed_at",
        "string",
        "optional",
        "ISO 8601 date-time with a UTC offset (real calendar); " "default: now in the machine zone",
    ),
    FieldHelp(
        "date",
        "string",
        "optional",
        "explicit archive calendar date (YYYY-MM-DD) or wall-clock date-time "
        "(YYYY-MM-DDTHH:MM[:SS], optional offset ignored for wall clock); "
        "defaults to expressed_at's wall clock; controls Journals/YYYY/MM/ and "
        "attachments/YYYY/MM/ filing",
    ),
    FieldHelp(
        "occurred",
        "object",
        "optional",
        "the real-world time the words refer to",
        _OCCURRED_FIELDS,
    ),
    FieldHelp(
        "source",
        "object",
        "optional",
        "where the words came from; channel + message_id turn on dedupe",
        _SOURCE_FIELDS,
    ),
    FieldHelp("location", "string", "optional", "one line; never defaulted"),
    FieldHelp("place", "object", "optional", "coordinates of the moment", _PLACE_FIELDS),
    FieldHelp("weather", "string", "optional", "one line; never looked up"),
    FieldHelp(
        "reply_to",
        "array",
        "optional",
        "what these words answer; each entry exactly one of the id form or the prompt form",
        _REPLY_TO_FIELDS,
    ),
    FieldHelp(
        "attachments",
        "array",
        "optional",
        "local files to copy in; a source_url entry is refused (never any network)",
        _ATTACHMENT_FIELDS,
    ),
)
_ALLOWED_TOP_LEVEL = frozenset(field.name for field in FRAGMENT_ADD_FIELDS)
_FRAGMENT_ONLY_KEYS = frozenset(
    {"title", "topic", "people", "mood", "tags", "abstract", "project", "content"}
)
_FRAGMENT_ONLY_MESSAGE = (
    "a fragment holds only the user's own words and recorded facts; "
    "write remains the command for title-and-topic journals"
)

_OCCURRED_PRECISIONS = frozenset({"year", "month", "day", "time"})

# occurred.from / occurred.to 接受的形状：年、年-月、日、完整 date-time。
_OCCURRED_SHAPES = (
    re.compile(r"^[0-9]{4}$"),
    re.compile(r"^[0-9]{4}-[0-9]{2}$"),
    re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
    re.compile(
        r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"
        r"[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
        r"(?:[Zz]|[+-][0-9]{2}:[0-9]{2})?$"
    ),
)

# 发布冲突时的有界重试次数（每次顺延一个序号；绝不 replace 既有文件）。
_MAX_PUBLISH_ATTEMPTS = 8

_DEDUPE_CHECK_COMPLETE = "complete"
_DEDUPE_CHECK_INCOMPLETE = "incomplete"
_DEDUPE_CHECK_NOT_REQUESTED = "not_requested"

_GENERATED_INDEXES_REASON = "legacy_markdown_on_demand"
_HARD_LINK_PUBLISH_MESSAGE = (
    "the fragment could not be published because the data directory's filesystem "
    "refused a hard link; fragment add needs a hard link to publish without "
    "overwriting, and no fragment was committed"
)


class _InvalidFragment(ValueError):
    """One invalid input field; message names the field."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.details = details or {}


class _StagingFailed(RuntimeError):
    """An attachment could not be staged; the message names it."""

    def __init__(self, message: str, source_paths: List[str]):
        super().__init__(message)
        self.source_paths = source_paths


class _PublishCollision(RuntimeError):
    """Create-only publish collided on every allocated sequence number."""

    def __init__(self, last_path: Path):
        super().__init__(str(last_path))
        self.last_path = last_path


class _JournalPublishFailed(RuntimeError):
    """The data directory's filesystem refused the journal hard link."""

    def __init__(self, os_error: str):
        super().__init__(_HARD_LINK_PUBLISH_MESSAGE)
        self.os_error = os_error


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _require_object(value: Any, field: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise _InvalidFragment(f"{field} must be a JSON object", {"field": field})
    return value


def _reject_unknown_keys(obj: Dict[str, Any], allowed: frozenset[str], field: str) -> None:
    unknown = sorted(str(key) for key in obj if str(key) not in allowed)
    if unknown:
        raise _InvalidFragment(
            f"unknown {field} key(s): {', '.join(unknown)}",
            {"field": field, "unknown_keys": unknown},
        )


def _one_line_string(value: Any, field: str) -> str:
    """One line of text; blank is rejected, never defaulted."""
    if not isinstance(value, str):
        raise _InvalidFragment(f"{field} must be a string", {"field": field})
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise _InvalidFragment(
            f"{field} must be one non-blank line of text; "
            "blank strings are rejected, not treated as absent",
            {"field": field},
        )
    if "\n" in normalized:
        raise _InvalidFragment(f"{field} must be one line of text", {"field": field})
    return normalized


def _one_line_text(data: Dict[str, Any], field: str) -> str:
    """location / weather: one line of text; blank is rejected, never defaulted."""
    value = data.get(field)
    if value is None:
        return ""
    return _one_line_string(value, field)


def _parse_offset_datetime(value: Any, field: str) -> datetime:
    """Really parse an ISO 8601 date-time that carries an offset."""
    if not isinstance(value, str):
        raise _InvalidFragment(f"{field} must be an ISO 8601 date-time string", {"field": field})
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError as exc:
        raise _InvalidFragment(
            f"{field} is not a valid ISO 8601 date-time: {value!r}",
            {"field": field, "value": value},
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _InvalidFragment(
            f"{field} must carry a UTC offset (e.g. +01:00 or Z)",
            {"field": field, "value": value},
        )
    return parsed


# 显式归档日期接受的形状：纯日历日期，或墙钟 date-time（可选合法 ISO offset——
# 校验合法性后剥掉，绝不换算到本机时区）。
_ARCHIVE_DATE_SHAPES = re.compile(
    r"^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})"
    r"(?:[T ](?P<time>[0-9]{2}:[0-9]{2}(?::[0-9]{2})?)"
    r"(?P<offset>[Zz]|[+-][0-9]{2}:[0-9]{2})?)?$"
)


def _validate_archive_date(value: Any) -> str:
    """Validate the explicit archive ``date``; return the stored string.

    A plain ``YYYY-MM-DD`` is stored verbatim. A date-time validates both its
    wall clock and any supplied ISO offset, then drops the offset to store the
    naive wall clock ``YYYY-MM-DDTHH:MM:SS`` without converting to the machine
    zone. Impossible calendar dates (``2026-02-30``) or invalid offsets
    (``+99:99``) are refused by name.
    """
    if not isinstance(value, str):
        raise _InvalidFragment(
            "date must be a string: YYYY-MM-DD or a wall-clock date-time",
            {"field": "date"},
        )
    text = value.strip()
    match = _ARCHIVE_DATE_SHAPES.match(text)
    if match is None:
        raise _InvalidFragment(
            "date must be a calendar date YYYY-MM-DD or a wall-clock date-time "
            f"YYYY-MM-DDTHH:MM[:SS] with an optional offset: {value!r}",
            {"field": "date", "value": value},
        )
    day_text = match.group("date")
    try:
        day = date.fromisoformat(day_text)
    except ValueError as exc:
        raise _InvalidFragment(
            f"date is not a real calendar date: {value!r}",
            {"field": "date", "value": value},
        ) from exc
    time_text = match.group("time")
    if time_text is None:
        return day.isoformat()
    offset_text = match.group("offset")
    try:
        if offset_text is not None:
            norm_offset = "+00:00" if offset_text in ("Z", "z") else offset_text
            parsed = datetime.fromisoformat(f"{day.isoformat()}T{time_text}{norm_offset}")
            if parsed.tzinfo is None:
                raise ValueError("missing tzinfo")
            wall_clock = parsed.replace(tzinfo=None)
        else:
            wall_clock = datetime.fromisoformat(f"{day.isoformat()}T{time_text}")
    except ValueError as exc:
        raise _InvalidFragment(
            f"date is not a real calendar date-time or valid ISO offset: {value!r}",
            {"field": "date", "value": value},
        ) from exc
    return f"{day.isoformat()}T{wall_clock.strftime('%H:%M:%S')}"


def _validate_nonempty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _InvalidFragment(
            f"{field} must be a non-empty string; blank strings are rejected, "
            "not treated as absent",
            {"field": field},
        )
    return value.strip()


def _validate_source(value: Any) -> Dict[str, str]:
    obj = _require_object(value, "source")
    _reject_unknown_keys(obj, _SOURCE_KEYS, "source")
    normalized: Dict[str, str] = {}
    for key in sorted(obj):
        normalized[key] = _validate_nonempty_string(obj[key], f"source.{key}")
    return normalized


def _validate_occurred_bound(value: Any, field: str) -> str:
    if not isinstance(value, str) or not any(shape.match(value) for shape in _OCCURRED_SHAPES):
        raise _InvalidFragment(
            f"{field} must be a year, YYYY-MM, YYYY-MM-DD, or a full date-time: {value!r}",
            {"field": field, "value": value},
        )
    # 形状已匹配；再证明日历真实（拒绝 2026-13-32 这类不可能日期）。
    day_text = value.split("T")[0].split(" ")[0]
    try:
        if len(day_text) == 10:
            date.fromisoformat(day_text)
        elif len(day_text) == 7:
            month = int(day_text[5:7])
            if not 1 <= month <= 12:
                raise ValueError("month out of range")
            int(day_text[:4])
        else:
            int(day_text)
        if "T" in value or " " in value.strip():
            datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError as exc:
        raise _InvalidFragment(
            f"{field} is not a real calendar value: {value!r}",
            {"field": field, "value": value},
        ) from exc
    return value


def _validate_occurred(value: Any) -> Dict[str, str]:
    obj = _require_object(value, "occurred")
    _reject_unknown_keys(obj, _OCCURRED_KEYS, "occurred")
    for bound in ("from", "to"):
        if bound not in obj:
            raise _InvalidFragment(f"occurred.{bound} is required", {"field": f"occurred.{bound}"})
        _validate_occurred_bound(obj[bound], f"occurred.{bound}")
    precision = obj.get("precision")
    if not isinstance(precision, str) or precision not in _OCCURRED_PRECISIONS:
        raise _InvalidFragment(
            "occurred.precision must be one of year|month|day|time",
            {"field": "occurred.precision", "value": precision},
        )
    return {"from": obj["from"], "to": obj["to"], "precision": precision}


def _validate_place(value: Any) -> Dict[str, Any]:
    obj = _require_object(value, "place")
    _reject_unknown_keys(obj, _PLACE_KEYS, "place")
    for key in ("lat", "lon", "from"):
        if key not in obj:
            raise _InvalidFragment(f"place.{key} is required", {"field": f"place.{key}"})
    for key, low, high in (("lat", -90.0, 90.0), ("lon", -180.0, 180.0)):
        raw = obj[key]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise _InvalidFragment(
                f"place.{key} must be a number", {"field": f"place.{key}", "value": raw}
            )
        if not low <= float(raw) <= high:
            raise _InvalidFragment(
                f"place.{key} must be within [{low}, {high}]: {raw!r}",
                {"field": f"place.{key}", "value": raw},
            )
    provenance = obj["from"]
    if not isinstance(provenance, str) or provenance not in _PLACE_PROVENANCE:
        raise _InvalidFragment(
            "place.from must be one of device|stated|carried",
            {"field": "place.from", "value": provenance},
        )
    normalized: Dict[str, Any] = {
        "lat": float(obj["lat"]),
        "lon": float(obj["lon"]),
        "from": provenance,
    }
    if "observed_at" in obj:
        normalized["observed_at"] = _parse_offset_datetime(
            obj["observed_at"], "place.observed_at"
        ).isoformat(timespec="seconds")
    if "carried_from" in obj:
        normalized["carried_from"] = _validate_nonempty_string(
            obj["carried_from"], "place.carried_from"
        )
    return normalized


def _validate_reply_to(value: Any) -> List[Dict[str, Any]]:
    """Reply entries: ``{id, version?, quote?}`` or ``{prompt, by?}``, never both.

    Shape only: an ``id`` is never looked up, and a ``prompt`` is the question
    as asked in conversation (line breaks kept, normalized to LF).
    """
    if not isinstance(value, list):
        raise _InvalidFragment("reply_to must be a list of objects", {"field": "reply_to"})
    entries: List[Dict[str, Any]] = []
    for index, item in enumerate(value):
        field = f"reply_to[{index}]"
        obj = _require_object(item, field)
        _reject_unknown_keys(obj, _REPLY_TO_KEYS, field)
        if ("id" in obj) == ("prompt" in obj):
            raise _InvalidFragment(
                f"{field} must have exactly one of id or prompt",
                {"field": field},
            )
        if "prompt" in obj:
            for key in ("version", "quote"):
                if key in obj:
                    raise _InvalidFragment(
                        f"{field}.{key} is only valid with id",
                        {"field": f"{field}.{key}"},
                    )
            prompt = obj["prompt"]
            if not isinstance(prompt, str):
                raise _InvalidFragment(
                    f"{field}.prompt must be a string", {"field": f"{field}.prompt"}
                )
            normalized_prompt = _normalize_text_form(prompt)
            if not normalized_prompt:
                raise _InvalidFragment(
                    f"{field}.prompt must be a non-empty string; "
                    "blank strings are rejected, not treated as absent",
                    {"field": f"{field}.prompt"},
                )
            entry: Dict[str, Any] = {"prompt": normalized_prompt}
            if "by" in obj:
                entry["by"] = _one_line_string(obj["by"], f"{field}.by")
            entries.append(entry)
            continue
        if "by" in obj:
            raise _InvalidFragment(
                f"{field}.by is only valid with prompt", {"field": f"{field}.by"}
            )
        entry = {"id": _validate_nonempty_string(obj["id"], f"{field}.id")}
        if "version" in obj:
            version = obj["version"]
            if isinstance(version, bool) or not isinstance(version, (int, str)):
                raise _InvalidFragment(
                    f"{field}.version must be an integer or a non-empty string",
                    {"field": f"{field}.version"},
                )
            if isinstance(version, str) and not version.strip():
                raise _InvalidFragment(
                    f"{field}.version must be a non-empty string",
                    {"field": f"{field}.version"},
                )
            entry["version"] = version
        if "quote" in obj:
            if not isinstance(obj["quote"], str):
                raise _InvalidFragment(
                    f"{field}.quote must be a string", {"field": f"{field}.quote"}
                )
            entry["quote"] = obj["quote"]
        entries.append(entry)
    return entries


def _validate_attachments(value: Any) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        raise _InvalidFragment("attachments must be a list of objects", {"field": "attachments"})
    entries: List[Dict[str, Any]] = []
    for index, item in enumerate(value):
        field = f"attachments[{index}]"
        obj = _require_object(item, field)
        if "source_url" in obj:
            raise _InvalidFragment(
                f"{field} uses source_url; fragment add never touches the network",
                {"field": field, "key": "source_url"},
            )
        _reject_unknown_keys(obj, _ATTACHMENT_KEYS, field)
        if "source_path" not in obj:
            raise _InvalidFragment(
                f"{field}.source_path is required", {"field": f"{field}.source_path"}
            )
        source_path = _validate_nonempty_string(obj["source_path"], f"{field}.source_path")
        if os.path.isdir(source_path):
            raise _InvalidFragment(
                f"{field}.source_path is a directory, not a file",
                {"field": f"{field}.source_path", "value": source_path},
            )
        entry: Dict[str, Any] = {"source_path": source_path}
        if "description" in obj:
            if not isinstance(obj["description"], str):
                raise _InvalidFragment(
                    f"{field}.description must be a string", {"field": f"{field}.description"}
                )
            entry["description"] = obj["description"]
        entries.append(entry)
    return entries


def _normalize_text_form(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _normalize_text(value: Any) -> str:
    """LF endings, boundary whitespace removed; nothing else is touched."""
    if not isinstance(value, str):
        raise _InvalidFragment("text must be a string", {"field": "text"})
    normalized = _normalize_text_form(value)
    if not normalized:
        raise _InvalidFragment(
            "text is empty after trimming; a fragment stores the user's words",
            {"field": "text"},
        )
    return normalized


def _validate_input(data: Dict[str, Any]) -> Dict[str, Any]:
    """Validate the fragment input object and normalize what will be stored."""
    unknown = sorted(str(key) for key in data if str(key) not in _ALLOWED_TOP_LEVEL)
    fragment_only = sorted(key for key in unknown if key in _FRAGMENT_ONLY_KEYS)
    if fragment_only:
        raise _InvalidFragment(
            f"fragment add rejects {', '.join(fragment_only)}: {_FRAGMENT_ONLY_MESSAGE}",
            {"field": fragment_only[0], "rejected_keys": fragment_only},
        )
    if unknown:
        raise _InvalidFragment(
            f"unknown input key(s): {', '.join(unknown)}",
            {"unknown_keys": unknown},
        )

    normalized: Dict[str, Any] = {"text": _normalize_text(data.get("text"))}
    if data.get("expressed_at") is not None:
        expressed = _parse_offset_datetime(data["expressed_at"], "expressed_at")
    else:
        # Default: now, machine local zone, with offset, seconds precision.
        expressed = datetime.now().astimezone()
    normalized["expressed_at"] = expressed
    if data.get("date") is not None:
        normalized["date"] = _validate_archive_date(data["date"])
    if data.get("occurred") is not None:
        normalized["occurred"] = _validate_occurred(data["occurred"])
    if data.get("source") is not None:
        normalized["source"] = _validate_source(data["source"])
    location = _one_line_text(data, "location")
    if location:
        normalized["location"] = location
    if data.get("place") is not None:
        normalized["place"] = _validate_place(data["place"])
    weather = _one_line_text(data, "weather")
    if weather:
        normalized["weather"] = weather
    if data.get("reply_to") is not None:
        normalized["reply_to"] = _validate_reply_to(data["reply_to"])
    if data.get("attachments") is not None:
        normalized["attachments"] = _validate_attachments(data["attachments"])
    return normalized


# ---------------------------------------------------------------------------
# Stored form
# ---------------------------------------------------------------------------


def _frontmatter_payload(
    fragment_id: str,
    expressed: datetime,
    ingested: datetime,
    normalized: Dict[str, Any],
    stored_attachments: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """The six fixed fields, then only the optional fields the caller supplied."""
    payload: Dict[str, Any] = {
        "kind": "fragment",
        "id": fragment_id,
        # The explicit archive ``date`` wins when the caller supplied one;
        # otherwise date is expressed_at's own wall clock: the offset is
        # removed, the machine zone is never applied.
        "date": normalized.get("date")
        or expressed.replace(tzinfo=None).isoformat(timespec="seconds"),
        "expressed_at": expressed.isoformat(timespec="seconds"),
        "ingested_at": ingested.isoformat(timespec="seconds"),
    }
    for key in ("occurred", "source", "location", "place", "weather", "reply_to"):
        if key in normalized:
            payload[key] = normalized[key]
    if stored_attachments:
        payload["attachments"] = stored_attachments
    return payload


def _render_fragment_file(payload: Dict[str, Any], text: str) -> bytes:
    """UTF-8, LF, no BOM, exactly one trailing newline; no title line."""
    return (format_frontmatter(payload) + "\n\n" + text + "\n").encode("utf-8")


# ---------------------------------------------------------------------------
# Create-only publication
# ---------------------------------------------------------------------------


def _write_temp_bytes(month_dir: Path, content: bytes) -> Path:
    """Stage the fragment bytes beside the final path, fsynced, binary mode.

    Delegates to the one shared same-directory staging primitive; the
    ``.fragment-`` prefix keeps the fragment temp name rule unchanged.
    """
    return stage_bytes(month_dir, content, prefix=".fragment-")


def _publish_create_only(temp_path: Path, final_path: Path) -> None:
    """Publish staged bytes via a hard link; fail if the name already exists.

    ``os.link`` never replaces an existing target, so a path allocated a moment
    ago cannot be overwritten by this transaction. Any other ``OSError`` is
    raised (no silent fallback to a clobbering replace).
    """
    os.link(temp_path, final_path)


# ---------------------------------------------------------------------------
# Dedupe (file authority)
# ---------------------------------------------------------------------------


def _shift_month(year: int, month: int, delta: int) -> Tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _dedupe_window_dirs(year: int, month: int) -> List[Path]:
    """The candidate months as live folders."""
    journals_dir = get_journals_dir()
    return [
        journals_dir / str(shift_year) / f"{shift_month:02d}"
        for shift_year, shift_month in (
            _shift_month(year, month, -1),
            (year, month),
            _shift_month(year, month, 1),
        )
    ]


_DEDUPE_LITERAL_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _candidate_matches(
    channel: str, message_id: str, year: int, month: int
) -> Tuple[List[Dict[str, Any]], int]:
    """Scan the candidate month and its two neighbours for the same key.

    Only ASCII ids whose serialized form is always literal use the cheap text
    prefilter. Other ids parse every readable file. Unreadable directories,
    invalid UTF-8, and unreadable frontmatter are counted without refusing the
    user's words.

    Deleted fragments are looked at too (``deleted`` in the match): a retry
    that arrives after the user deleted its fragment must not bring it back.
    A live match always wins over a deleted one.
    """
    data_dir = get_journals_dir().parent
    live_dirs = _dedupe_window_dirs(year, month)
    windows = [(month_dir, month_dir) for month_dir in live_dirs]
    windows += [(month_dir, deleted_counterpart(month_dir, data_dir)) for month_dir in live_dirs]
    matches: List[Dict[str, Any]] = []
    unreadable = 0
    prefilter_safe = _DEDUPE_LITERAL_ID_RE.fullmatch(message_id) is not None
    quoted_id = json.dumps(message_id, ensure_ascii=False)
    for live_dir, month_dir in windows:
        try:
            with os.scandir(month_dir) as entries:
                for _entry in entries:
                    pass
        except FileNotFoundError:
            continue
        except OSError:
            unreadable += 1
            continue
        for path in iter_month_journal_files(month_dir):
            try:
                raw = path.read_bytes().decode("utf-8")
            except (OSError, UnicodeError):
                unreadable += 1
                continue
            if prefilter_safe and message_id not in raw and quoted_id not in raw:
                continue
            if frontmatter_is_unreadable(raw):
                unreadable += 1
                continue
            metadata, body = parse_frontmatter(raw)
            source = metadata.get("source")
            if not isinstance(source, dict):
                continue
            if source.get("channel") != channel or source.get("message_id") != message_id:
                continue
            # Dedupe compares the stored fragment's own words only; notes
            # recorded next to them never take part in the comparison.
            body = split_fragment_notes(metadata, body).original_text
            stored_attachments = metadata.get("attachments")
            attachment_paths: List[str] = []
            if isinstance(stored_attachments, list):
                for entry in stored_attachments:
                    if isinstance(entry, dict) and entry.get("rel_path"):
                        attachment_paths.append(str(entry["rel_path"]))
                    elif isinstance(entry, str) and entry.strip():
                        attachment_paths.append(entry.strip())
            matches.append(
                {
                    "id": str(metadata.get("id") or ""),
                    "deleted": month_dir != live_dir,
                    "rel_path": _rel_path(live_dir / path.name),
                    "journal_path": str(live_dir / path.name),
                    "expressed_at": str(metadata.get("expressed_at") or ""),
                    "ingested_at": str(metadata.get("ingested_at") or ""),
                    "date": str(metadata.get("date") or ""),
                    "body": _normalize_text_form(body),
                    "reply_to": metadata.get("reply_to"),
                    "attachments": attachment_paths,
                    "attachment_exif": _stored_attachment_exif(stored_attachments),
                }
            )
    return [match for match in matches if not match["deleted"]] or matches, unreadable


def _conflict_error(matches: List[Dict[str, Any]], *, different: str = "text") -> Dict[str, Any]:
    existing = [{"id": match["id"], "rel_path": match["rel_path"]} for match in matches]
    missing_identity = next((match for match in matches if not match["id"]), None)
    if missing_identity is not None:
        detail = (
            "stored file with this source channel/message_id has no fragment id: "
            f"{missing_identity['rel_path']}"
        )
        recovery = "restore a non-empty fragment id in the named file, or use a distinct message_id"
        details: Dict[str, Any] = {"existing": existing}
    else:
        if len(matches) > 1:
            detail = (
                f"{len(matches)} fragments already carry this source "
                f"channel/message_id with different {different}"
            )
        else:
            detail = (
                "this source channel/message_id is already stored with " f"different {different}"
            )
        recovery = "reuse the stored fragment, or give this message a distinct message_id"
        details = {"existing": existing, "reason": different}
    return create_error_response(
        ErrorCode.FRAGMENT_KEY_CONFLICT,
        detail,
        details,
        recovery,
    )


# ---------------------------------------------------------------------------
# Transaction helpers
# ---------------------------------------------------------------------------


def _attachment_exif_compact(probe: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The compact factual ``exif`` dict for one staged attachment, or ``None``.

    Only readable EXIF with at least one of capture time / GPS produces an
    entry. The offset is appended only when EXIF itself is its authority; a
    naive capture time is stored naive — the timezone is never guessed. Photo
    GPS stays an attachment fact: it is never promoted into the fragment's
    ``place`` / ``location``.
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
    compact: Dict[str, Any] = {}
    if capture_time:
        offset = exif.get("offset")
        if exif.get("timezone_authority") == "exif_offset" and offset:
            compact["capture_time"] = f"{capture_time}{offset}"
        else:
            compact["capture_time"] = capture_time
    if has_gps and isinstance(gps, dict):
        gps_entry: Dict[str, Any] = {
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


def _collect_attachment_exif(
    staging: Optional[AttachmentStaging],
) -> List[Dict[str, Any]]:
    """Best-effort per-photo EXIF facts on the staged/reused attachment bytes.

    Reads the actual staged bytes (or final archived file when reused in place)
    through the one read-only EXIF probe (``tools.lib.photo_exif.inspect_image_file``),
    ensuring path-normalized/space-tolerant attachments keep their EXIF and the
    probed bytes match the committed bytes. A non-image file, a missing Pillow,
    or any probe/compaction failure leaves that attachment untouched and never
    blocks or fails the fragment write.
    """
    if staging is None:
        return []
    collected: List[Dict[str, Any]] = []
    for entry in staging.processed:
        if entry.get("error"):
            continue
        rel_path = entry.get("rel_path")
        filename = entry.get("filename")
        if not isinstance(filename, str) or not filename:
            continue
        if filename in staging.reused_in_place:
            target_path = staging.final_dir / filename
        elif staging.staged_dir is not None:
            target_path = staging.staged_dir / filename
        else:
            continue
        try:
            probe = inspect_image_file(target_path, rel_label=str(rel_path or target_path))
            compact = _attachment_exif_compact(probe)
        except Exception:  # noqa: BLE001 - an EXIF probe failure never fails the write
            logger.debug("attachment EXIF probe failed: %s", target_path, exc_info=True)
            continue
        if compact is None:
            continue
        entry["exif"] = compact
        collected.append({"rel_path": str(rel_path), "exif": compact})
    return collected


def _stored_attachment_exif(
    stored_attachments: Any,
) -> List[Dict[str, Any]]:
    """The ``{rel_path, exif}`` summary of one stored fragment's attachments."""
    if not isinstance(stored_attachments, list):
        return []
    return [
        {"rel_path": str(entry.get("rel_path")), "exif": dict(entry["exif"])}
        for entry in stored_attachments
        if isinstance(entry, dict) and isinstance(entry.get("exif"), dict) and entry.get("rel_path")
    ]


def _init_result() -> Dict[str, Any]:
    return {
        "success": False,
        "id": None,
        "journal_path": None,
        "rel_path": None,
        "expressed_at": None,
        "ingested_at": None,
        "date": None,
        "deduplicated": False,
        "dedupe_check": _DEDUPE_CHECK_NOT_REQUESTED,
        "attachments": [],
        "attachment_exif": [],
        "side_effects": [],
        "error": None,
        "metrics": {},
    }


def _rel_path(journal_path: Path) -> str:
    return build_journal_path_fields(
        journal_path,
        journals_dir=get_journals_dir(),
        user_data_dir=resolve_user_data_dir(),
    )["rel_path"]


def _stage_fragment_attachments(
    result: Dict[str, Any],
    attachments: List[Dict[str, Any]],
    date_str: str,
    timer: Timer,
) -> Optional[AttachmentStaging]:
    """Stage every listed attachment, all-or-nothing, inside the lock."""
    if not attachments:
        record_side_effect(
            result,
            name="attachments",
            phase="pre_commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
        )
        return None
    try:
        with timer.measure("attachments"):
            staging = stage_attachments(attachments, date_str, None)
    except (OSError, IOError, RuntimeError) as exc:
        leftover_paths = list(getattr(exc, "leftover_paths", []))
        record_side_effect(
            result,
            name="attachments",
            phase="pre_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=True,
            error=str(exc),
            recovery_strategy=(
                f"remove the transaction staging path(s) {', '.join(leftover_paths)}, "
                "then fix the attachment source and retry"
                if leftover_paths
                else "fix the attachment source and retry"
            ),
        )
        raise
    failed: List[str] = []
    processed = staging.processed
    if len(processed) == len(attachments):
        for attachment, entry in zip(attachments, processed):
            if entry.get("error") or not entry.get("rel_path"):
                failed.append(str(attachment.get("source_path")))
    else:
        # 一个输入被共享 helper 静默跳过（如目录）；按无法全部入账处理。
        failed = [str(attachment.get("source_path")) for attachment in attachments]
    if failed:
        discard_attachment_staging(staging)
        record_side_effect(
            result,
            name="attachments",
            phase="pre_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=True,
            error=f"attachment(s) could not be staged: {', '.join(failed)}",
            recovery_strategy="fix the attachment source(s) and retry; nothing was committed",
        )
        raise _StagingFailed(f"attachment(s) could not be staged: {', '.join(failed)}", failed)
    record_side_effect(
        result,
        name="attachments",
        phase="pre_commit",
        status=SideEffectExecutionStatus.COMPLETE,
        blocking=True,
    )
    return staging


def _allocate_and_publish(
    result: Dict[str, Any],
    temp_path: Path,
    date_str: str,
    timer: Timer,
    on_committed: Callable[[Path], None],
) -> Path:
    """Create-only publish; on collision take the next sequence, bounded."""
    month_dir: Optional[Path] = None
    journal_path: Optional[Path] = None
    with timer.measure("publish"):
        for attempt in range(_MAX_PUBLISH_ATTEMPTS):
            if attempt == 0:
                journal_path, month_dir, _year, _month = generate_journal_path(date_str, timer)
            else:
                assert month_dir is not None
                sequence = get_next_sequence(date_str)
                journal_path = month_dir / generate_filename(date_str, sequence)
            assert journal_path is not None
            try:
                _publish_create_only(temp_path, journal_path)
            except FileExistsError:
                logger.debug(f"publish collision, allocating next sequence: {journal_path}")
                continue
            on_committed(journal_path)
            break
        else:
            last_path = journal_path if journal_path is not None else temp_path
            record_side_effect(
                result,
                name="journal_commit",
                phase="commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=True,
                error=(
                    f"fragment publish collided {_MAX_PUBLISH_ATTEMPTS} times "
                    f"under {last_path.parent}"
                ),
                recovery_strategy="retry fragment add; existing files were not modified",
            )
            raise _PublishCollision(last_path)
    assert journal_path is not None
    record_side_effect(
        result,
        name="journal_commit",
        phase="commit",
        status=SideEffectExecutionStatus.COMPLETE,
        blocking=True,
    )
    return journal_path


def _after_publish(result: Dict[str, Any], journal_path: Path, timer: Timer) -> None:
    """Best-effort FTS + cache write-through + Index B refresh; never fail a committed fragment."""
    source_rel_path: Optional[str]
    try:
        source_rel_path = _rel_path(journal_path)
    except Exception as exc:  # noqa: BLE001 - a derived row failure never fails the fragment
        source_rel_path = None
        record_side_effect(
            result,
            name="metadata_cache_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy="life-index index --rebuild",
        )
    else:
        result["rel_path"] = source_rel_path
    if source_rel_path is not None:
        try:
            with timer.measure("metadata_cache_row"):
                cached_row = upsert_journal_cache_row(journal_path, get_journals_dir())
            if cached_row is None:
                raise RuntimeError("metadata cache row upsert produced no row")
        except Exception as exc:  # noqa: BLE001
            record_side_effect(
                result,
                name="metadata_cache_row",
                phase="post_commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=False,
                error=str(exc),
                recovery_strategy="life-index index --rebuild",
            )
        else:
            record_side_effect(
                result,
                name="metadata_cache_row",
                phase="post_commit",
                status=SideEffectExecutionStatus.COMPLETE,
                blocking=False,
            )

    fts_row_failed = False
    try:
        with timer.measure("fts_row"):
            fts_row_doc = upsert_fts_row(journal_path, get_journals_dir())
        if fts_row_doc is None:
            raise RuntimeError("FTS row write-through produced no row")
    except Exception as exc:  # noqa: BLE001
        fts_row_failed = True
        record_side_effect(
            result,
            name="fts_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy="life-index index",
        )
    else:
        record_side_effect(
            result,
            name="fts_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.COMPLETE,
            blocking=False,
        )

    if not fts_row_failed:
        record_side_effect(
            result,
            name="mark_pending",
            phase="post_commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
        )
    else:
        try:
            if source_rel_path is None:
                raise RuntimeError("canonical fragment rel_path is unavailable")
            mark_pending(source_rel_path)
        except Exception as exc:  # noqa: BLE001
            record_side_effect(
                result,
                name="mark_pending",
                phase="post_commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=False,
                error=str(exc),
                recovery_strategy="life-index index --rebuild",
            )
        else:
            record_side_effect(
                result,
                name="mark_pending",
                phase="post_commit",
                status=SideEffectExecutionStatus.QUEUED,
                blocking=False,
            )

    # Phase 2B-2：legacy 人类可读 Markdown 索引按需生成（generate-index），
    # 碎片提交只如实记录跳过原因；Index B 则像 write/edit/digest 一样即时刷新。
    result["side_effects"].append(
        {
            "name": "generated_indexes",
            "phase": "post_commit",
            "status": SideEffectExecutionStatus.SKIPPED,
            "blocking": False,
            "reason": _GENERATED_INDEXES_REASON,
        }
    )

    # A committed fragment refreshes Index B like every other write hot path:
    # non-blocking, recoverable via `life-index index-tree ensure --json`.
    try:
        with timer.measure("index_b_update"):
            index_b_result = refresh_index_b(False)
        index_b_success = bool(index_b_result.get("success"))
        index_b_error = (
            str(index_b_result.get("error") or "Index B refresh failed")
            if not index_b_success
            else None
        )
    except Exception as exc:  # noqa: BLE001 - a derived refresh never fails the fragment
        index_b_result = {"success": False, "error": str(exc)}
        index_b_success = False
        index_b_error = str(exc)
    record_side_effect(
        result,
        name="index_b",
        phase="post_commit",
        status=(
            SideEffectExecutionStatus.COMPLETE
            if index_b_success
            else SideEffectExecutionStatus.FAILED
        ),
        blocking=False,
        error=index_b_error,
        recovery_strategy=("life-index index-tree ensure --json" if not index_b_success else None),
    )
    result["index_b_updated"] = index_b_result


def _file_sha256(path: Path) -> Optional[str]:
    """Return the SHA-256 hex digest of a readable file, or None if unreadable."""
    import hashlib

    try:
        if not path.is_file():
            return None
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _stored_attachment_rel_path(entry: Any) -> str:
    if isinstance(entry, dict):
        return str(entry.get("rel_path") or entry.get("filename") or "").strip()
    if isinstance(entry, str):
        return entry.strip()
    return ""


def _unapplied_dedupe_attachments(
    attachments: List[Dict[str, Any]], match: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """Incoming attachments a clean dedupe did not apply to the stored fragment.

    A dedupe retry never mutates the stored fragment. Only an incoming file
    whose exact bytes (SHA-256) already sit in one of the stored fragment's
    archived attachments is provably already applied; a different file that
    happens to share a filename (or an unreadable/missing file) is reported
    honestly so the caller never loses a new photo silently.
    """
    if not attachments:
        return []
    data_dir = resolve_user_data_dir()
    journal_dir = Path(match["journal_path"]).parent if match.get("journal_path") else data_dir
    stored_digests: set[str] = set()
    for raw_entry in match.get("attachments") or []:
        rel = _stored_attachment_rel_path(raw_entry)
        if not rel:
            continue
        candidate = (journal_dir / rel).resolve()
        digest = _file_sha256(candidate)
        if digest is None:
            digest = _file_sha256((data_dir / rel).resolve())
        if digest is not None:
            stored_digests.add(digest)

    unapplied: List[Dict[str, Any]] = []
    for item in attachments:
        source_path = item.get("source_path")
        if not isinstance(source_path, str) or not source_path.strip():
            unapplied.append(item)
            continue
        incoming_digest = _file_sha256(Path(source_path))
        if incoming_digest is None or incoming_digest not in stored_digests:
            unapplied.append(item)
    return unapplied


def _deduplicated_envelope(
    result: Dict[str, Any], match: Dict[str, Any], dedupe_check: str, timer: Timer
) -> Dict[str, Any]:
    """Success envelope for a retry that was already stored; writes nothing."""
    result["side_effects"].append(
        {
            "name": "journal_commit",
            "phase": "commit",
            "status": SideEffectExecutionStatus.SKIPPED,
            "blocking": False,
            "reason": "already stored",
        }
    )
    result["side_effects"].append(
        {
            "name": "generated_indexes",
            "phase": "post_commit",
            "status": SideEffectExecutionStatus.SKIPPED,
            "blocking": False,
            "reason": _GENERATED_INDEXES_REASON,
        }
    )
    result.update(
        {
            "success": True,
            "id": match["id"],
            "journal_path": match["journal_path"],
            "rel_path": match["rel_path"],
            "expressed_at": match["expressed_at"],
            "ingested_at": match["ingested_at"],
            # The stored fragment's own archive date is the honest value.
            "date": match["date"] or result.get("date"),
            "deduplicated": True,
            "dedupe_check": dedupe_check,
            "attachments": match["attachments"],
            "attachment_exif": match["attachment_exif"],
            # journal_commit is "skipped" by design, so derive_write_statuses
            # cannot express this outcome; these statuses describe this
            # invocation: nothing was written and nothing needs repair.
            "write_outcome": "success",
            "index_status": "not_started",
            "side_effects_status": "complete",
        }
    )
    timer.stop()
    result["metrics"] = timer.to_dict()
    return result


def _degrade_committed_envelope(result: Dict[str, Any], exc: Exception) -> None:
    """A committed fragment never turns into a failure."""
    result["error"] = None
    record_side_effect(
        result,
        name="postcommit_envelope",
        phase="post_commit",
        status=SideEffectExecutionStatus.FAILED,
        blocking=False,
        error=str(exc),
        recovery_strategy="inspect this committed fragment by journal_path",
    )
    result.update(
        {
            "success": True,
            "write_outcome": "success_degraded",
            "index_status": "degraded",
            "side_effects_status": "degraded",
        }
    )


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------


def add_fragment(data: Dict[str, Any]) -> Dict[str, Any]:
    """Store the user's own words as a fragment and return the result envelope."""
    timer = Timer().start()
    result = _init_result()
    committed = False
    journal_path: Optional[Path] = None
    temp_path: Optional[Path] = None
    staging: Optional[AttachmentStaging] = None
    leftover_attachments: List[str] = []

    try:
        if not isinstance(data, dict):
            raise _InvalidFragment("fragment input must be a JSON object")
        normalized = _validate_input(data)
        text = normalized["text"]
        expressed = normalized["expressed_at"]
        ingested = datetime.now().astimezone()
        result["expressed_at"] = expressed.isoformat(timespec="seconds")
        result["ingested_at"] = ingested.isoformat(timespec="seconds")
        # The archive date drives filing (Journals/YYYY/MM/, the filename date,
        # attachments/YYYY/MM/ and the dedupe window). An explicit ``date``
        # keeps ``expressed_at`` the honest speaking timestamp while historical
        # fragments file under their own calendar day; without one this is the
        # wall clock of expressed_at, exactly as before.
        stored_date = normalized.get("date")
        if stored_date is not None:
            date_str = stored_date
            archive_year, archive_month = int(stored_date[:4]), int(stored_date[5:7])
        else:
            date_str = expressed.replace(tzinfo=None).isoformat(timespec="seconds")
            archive_year, archive_month = expressed.year, expressed.month
        result["date"] = stored_date if stored_date is not None else date_str
        source: Dict[str, str] = dict(normalized.get("source") or {})
        channel = source.get("channel")
        message_id = source.get("message_id")
        attachments = normalized.get("attachments") or []

        with FileLock(get_journals_lock_path(), timeout=FILE_LOCK_TIMEOUT_DEFAULT):
            if channel and message_id:
                with timer.measure("dedupe_check"):
                    matches, unreadable = _candidate_matches(
                        channel, message_id, archive_year, archive_month
                    )
                if unreadable:
                    result["dedupe_check"] = _DEDUPE_CHECK_INCOMPLETE
                    result["dedupe_unreadable_count"] = unreadable
                else:
                    result["dedupe_check"] = _DEDUPE_CHECK_COMPLETE
                if any(not match["id"] for match in matches) or len(matches) > 1:
                    return _conflict_error(matches)
                if matches:
                    if matches[0]["body"] != text:
                        return _conflict_error(matches)
                    if matches[0]["reply_to"] != normalized.get("reply_to"):
                        return _conflict_error(matches, different="reply_to")
                    if matches[0].get("deleted"):
                        result["deleted"] = True
                        return _deduplicated_envelope(
                            result, matches[0], result["dedupe_check"], timer
                        )
                    unapplied = _unapplied_dedupe_attachments(attachments, matches[0])
                    if unapplied:
                        # Honesty first: a dedupe never mutates the stored
                        # fragment, so say which incoming attachments were not
                        # applied instead of hiding them behind success.
                        result["unapplied_attachments_count"] = len(unapplied)
                        result["unapplied_attachments"] = [
                            item.get("source_path") for item in unapplied
                        ]
                        result["dedupe_warning"] = (
                            "deduplicated existing fragment; incoming attachment(s) "
                            "were not added to the existing fragment"
                        )
                    return _deduplicated_envelope(result, matches[0], result["dedupe_check"], timer)

            staging = _stage_fragment_attachments(result, attachments, date_str, timer)
            try:
                stored_attachments = list(staging.processed) if staging is not None else []
                # Best-effort per-photo EXIF facts on the actual staged/reused
                # bytes, before the frontmatter payload is built; never blocks.
                result["attachment_exif"] = _collect_attachment_exif(staging)
                # The one id rule for every newly created entry.
                fragment_id = new_entry_id()
                payload = _frontmatter_payload(
                    fragment_id, expressed, ingested, normalized, stored_attachments
                )
                content_bytes = _render_fragment_file(payload, text)
                month_dir = get_journals_dir() / str(archive_year) / f"{archive_month:02d}"
                try:
                    with timer.measure("file_write"):
                        temp_path = _write_temp_bytes(month_dir, content_bytes)
                except (OSError, IOError) as exc:
                    record_side_effect(
                        result,
                        name="journal_stage",
                        phase="pre_commit",
                        status=SideEffectExecutionStatus.FAILED,
                        blocking=True,
                        error=str(exc),
                        recovery_strategy="resolve the filesystem error, then retry fragment add",
                    )
                    raise
                record_side_effect(
                    result,
                    name="journal_stage",
                    phase="pre_commit",
                    status=SideEffectExecutionStatus.COMPLETE,
                    blocking=True,
                )

                if staging is not None:
                    try:
                        publish_staged_attachments(staging)
                    except (OSError, IOError, RuntimeError) as exc:
                        record_side_effect(
                            result,
                            name="attachments",
                            phase="commit",
                            status=SideEffectExecutionStatus.FAILED,
                            blocking=True,
                            error=str(exc),
                            recovery_strategy=(
                                "retry fragment add; existing files were not modified"
                            ),
                        )
                        raise
                assert temp_path is not None

                def mark_committed(published_path: Path) -> None:
                    nonlocal committed, journal_path
                    committed = True
                    journal_path = published_path
                    result["id"] = fragment_id
                    result["journal_path"] = str(published_path)

                try:
                    journal_path = _allocate_and_publish(
                        result, temp_path, date_str, timer, mark_committed
                    )
                except _PublishCollision:
                    raise
                except (OSError, IOError) as exc:
                    if committed:
                        raise
                    record_side_effect(
                        result,
                        name="journal_commit",
                        phase="commit",
                        status=SideEffectExecutionStatus.FAILED,
                        blocking=True,
                        error=_HARD_LINK_PUBLISH_MESSAGE,
                        recovery_strategy=(
                            "use a data directory on a filesystem that supports hard links, "
                            "then retry fragment add; no fragment was committed"
                        ),
                    )
                    raise _JournalPublishFailed(str(exc)) from exc
            finally:
                # Before publish, clean temp/staging and report compensation leftovers.
                if not committed:
                    if temp_path is not None and temp_path.exists():
                        try:
                            temp_path.unlink()
                        except OSError as cleanup_exc:
                            logger.error("fragment temp cleanup failed: %s", cleanup_exc)
                    if staging is not None:
                        cleanup_errors: List[str] = []
                        if staging.published_paths:
                            cleanup_errors = compensate_published_attachments(staging)
                        else:
                            cleanup_errors = discard_attachment_staging(staging)
                        if cleanup_errors:
                            leftover_attachments.extend(cleanup_errors)
                            logger.error(
                                "fragment transaction cleanup failed: %s",
                                "; ".join(cleanup_errors),
                            )
                            update_side_effect_record(
                                result,
                                name="attachments",
                                status=SideEffectExecutionStatus.FAILED,
                                error=(
                                    "attachment compensation failed: "
                                    f"{'; '.join(cleanup_errors)}"
                                ),
                                recovery_strategy=(
                                    "inspect and remove only the transaction-owned orphan "
                                    f"attachment path(s): {'; '.join(cleanup_errors)}; "
                                    "then retry fragment add"
                                ),
                            )

            assert temp_path is not None
            assert journal_path is not None
            result["id"] = fragment_id
            result["journal_path"] = str(journal_path)
            result["attachments"] = [
                str(entry.get("rel_path")) for entry in stored_attachments if entry.get("rel_path")
            ]
            try:
                temp_path.unlink()
            except OSError as exc:
                record_side_effect(
                    result,
                    name="journal_cleanup",
                    phase="post_commit",
                    status=SideEffectExecutionStatus.FAILED,
                    blocking=False,
                    error=f"{temp_path}: {exc}",
                    recovery_strategy=f"remove the leftover temporary file {temp_path}",
                )
            cleanup_errors = discard_attachment_staging(staging)
            if cleanup_errors:
                record_side_effect(
                    result,
                    name="attachment_cleanup",
                    phase="post_commit",
                    status=SideEffectExecutionStatus.FAILED,
                    blocking=False,
                    error="; ".join(cleanup_errors),
                    recovery_strategy="remove the named leftover attachment staging path(s)",
                )
            _after_publish(result, journal_path, timer)

    except _InvalidFragment as exc:
        error = create_error_response(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "fix the named field and retry; nothing was committed",
        )
        error["dedupe_check"] = result.get("dedupe_check")
        return error
    except _StagingFailed as exc:
        error = create_error_response(
            ErrorCode.ATTACHMENT_COPY_FAILED,
            str(exc),
            {"source_paths": exc.source_paths},
            "fix the attachment source(s) and retry; nothing was committed",
        )
        error["side_effects"] = result["side_effects"]
        error["dedupe_check"] = result.get("dedupe_check")
        return error
    except _PublishCollision as exc:
        message = (
            f"fragment publish collided {_MAX_PUBLISH_ATTEMPTS} times near {exc.last_path}; "
            "existing files were not modified"
        )
        collision_details: Dict[str, Any] = {"last_allocated_path": str(exc.last_path)}
        suggestion = "retry fragment add; existing files were not modified"
        if leftover_attachments:
            message += "; attachment compensation failed"
            collision_details["leftover_attachments"] = list(leftover_attachments)
            suggestion += "; inspect details.leftover_attachments before retrying"
        error = create_error_response(
            ErrorCode.PUBLISH_COLLISION,
            message,
            collision_details,
            suggestion,
        )
        error["side_effects"] = result["side_effects"]
        error["dedupe_check"] = result.get("dedupe_check")
        return error
    except _JournalPublishFailed as exc:
        message = str(exc)
        publish_details: Dict[str, Any] = {"os_error": exc.os_error}
        suggestion = (
            "use a data directory on a filesystem that supports hard links, "
            "then retry fragment add; no fragment was committed"
        )
        if leftover_attachments:
            message += "; attachment compensation failed"
            publish_details["leftover_attachments"] = list(leftover_attachments)
            suggestion += "; inspect details.leftover_attachments before retrying"
        error = create_error_response(
            ErrorCode.WRITE_FAILED,
            message,
            publish_details,
            suggestion,
        )
        error["side_effects"] = result["side_effects"]
        error["dedupe_check"] = result.get("dedupe_check")
        return error
    except LockTimeoutError as exc:
        logger.error(f"fragment add lock timeout: {exc}")
        return create_error_response(
            ErrorCode.LOCK_TIMEOUT,
            f"无法获取写入锁，请稍后重试：{exc}",
            {
                "lock_path": str(get_journals_lock_path()),
                "timeout": FILE_LOCK_TIMEOUT_DEFAULT,
            },
            "等待几秒后重试，或检查是否有其他进程正在写入",
        )
    except (OSError, IOError, RuntimeError) as exc:
        if committed:
            _degrade_committed_envelope(result, exc)
            timer.stop()
            result["metrics"] = timer.to_dict()
            return result
        logger.error(f"fragment add failed: {exc}", exc_info=True)
        error = create_error_response(
            ErrorCode.WRITE_FAILED,
            str(exc),
            None,
            "resolve the filesystem error, then retry fragment add; "
            "existing files were not modified",
        )
        error["side_effects"] = result["side_effects"]
        error["dedupe_check"] = result.get("dedupe_check")
        return error

    try:
        timer.stop()
        result["metrics"] = timer.to_dict()
        result.update(derive_write_statuses(result["side_effects"], needs_confirmation=False))
    except Exception as exc:  # noqa: BLE001 - a committed fragment never fails
        if not committed:
            raise
        _degrade_committed_envelope(result, exc)

    return result
