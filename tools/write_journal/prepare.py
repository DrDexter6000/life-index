#!/usr/bin/env python3
"""
Life Index - Journal Data Preparation Module
============================================
Prepare journal metadata from user input.

This module contains the core business logic for preparing journal data
before writing. It handles:
- Rule-based fallbacks (title/abstract from content)
- Project preservation from explicit input
- Weather query integration
- Location normalization

SSOT: This is the single source of truth for journal data preparation.
Web layer should call this module, not duplicate the logic.

Usage:
    from tools.write_journal.prepare import prepare_journal_metadata

    result = prepare_journal_metadata({
        "content": "今天看到晴岚以前的照片...",
        "date": "2026-03-29",
    })
"""

import logging
from typing import Any

from tools.lib.config import get_default_location
from tools.lib.text_normalize import normalize_text_list
from tools.lib.topics import VALID_TOPICS
from tools.write_journal.utils import current_local_date_iso
from tools.write_journal.weather import normalize_location

from .weather import query_weather_for_location

logger = logging.getLogger(__name__)

# Retained for import compatibility with older callers. Default metadata
# preparation intentionally does not infer project from these aliases; host
# agents own semantic facet completion.
KNOWN_PROJECT_ALIASES: list[tuple[str, str]] = [
    ("life index", "Life Index"),
    ("life-index", "Life Index"),
    ("lifeindex", "Life Index"),
    ("web gui", "Life Index"),
    ("digital-self", "Digital-self"),
    ("digital self", "Digital-self"),
    ("skyvision africa", "SkyVision Africa"),
    ("lobsterai", "LobsterAI"),
    ("carloha", "Carloha"),
]


def _fallback_title(content: str) -> str:
    """Generate fallback title from content (rule-based).

    Uses first non-empty line, truncated to 50 chars.

    Args:
        content: Journal content

    Returns:
        Fallback title string
    """
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if not lines:
        return "无标题日志"
    return lines[0][:50]


def _fallback_abstract(content: str) -> str:
    """Generate fallback abstract from content (rule-based).

    Uses first 100 chars of meaningful content (excluding headers).

    Args:
        content: Journal content

    Returns:
        Fallback abstract string (≤100 chars)
    """
    meaningful_lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if meaningful_lines:
        return " ".join(meaningful_lines)[:100]
    return content[:100].strip()


def _extract_weather_text(weather_result: dict[str, Any] | None) -> str:
    """Extract simple weather text from query result.

    Args:
        weather_result: Result from query_weather()

    Returns:
        Simple weather string or empty string
    """
    if not isinstance(weather_result, dict):
        return ""
    if not weather_result.get("success"):
        return ""
    weather = weather_result.get("weather")
    if not isinstance(weather, dict):
        return ""
    simple = weather.get("simple")
    return str(simple).strip() if simple else ""


def _weather_query_date(date_value: Any) -> str:
    """Extract date string for weather query (YYYY-MM-DD format).

    Args:
        date_value: Date value (string or datetime)

    Returns:
        Date string (first 10 chars)
    """
    return str(date_value or "").strip()[:10]


def prepare_journal_metadata(
    form_data: dict[str, Any],
    *,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Prepare journal metadata from user input (CLI-friendly sync version).

    This is the core business logic for metadata preparation. It:
    1. Validates required fields (content)
    2. Applies rule-based fallbacks for missing fields
    3. Infers project from explicit metadata
    4. Auto-fills location and weather if not provided
    5. Normalizes all text list fields

    Args:
        form_data: User-provided data dict with keys:
            - content (required): str
            - date: str (YYYY-MM-DD format)
            - title: str (optional, will use rule fallback)
            - abstract: str (optional, will use rule fallback)
            - topic: str or list (optional)
            - mood: str or list (optional)
            - tags: str or list (optional)
            - people: str or list (optional)
            - location: str (optional, will use default)
            - weather: str (optional, will query if location available)
            - project: str (optional, will be inferred)
            - attachments: list (optional)
            - attachment_urls: list (optional)

        use_llm: Deprecated compatibility parameter; ignored. Tool metadata
            preparation is deterministic.

    Returns:
        Prepared data dict with additional keys:
            - field_sources: dict[str, str] tracking field origin
                ("user", "rule", "auto")
            - llm_status: dict with state and message
                state: "disabled"
            - All metadata fields normalized to proper types

    Raises:
        ValueError: If content is empty, or if topic is missing

    Example:
        >>> result = prepare_journal_metadata({
        ...     "content": "今天看到晴岚以前的照片...",
        ...     "date": "2026-03-29",
        ...     "topic": "life",
        ... })
        >>> result["title"]
        '今天看到晴岚以前的照片...'
    """
    raw_content = str(form_data.get("content", ""))
    content = raw_content.strip()
    if not content:
        raise ValueError("content 为必填字段")

    prepared = dict(form_data)
    prepared["content"] = raw_content

    # Track field sources
    field_sources: dict[str, str] = {}

    # LLM extraction was retired from the tool path. Host agents may still
    # enrich metadata before calling this deterministic helper.
    llm_status: dict[str, str | None] = {
        "state": "disabled",
        "message": "工具内嵌 AI 提炼已退役；将使用规则补全或手动字段。",
    }

    # Mark user-provided fields
    for field in (
        "title",
        "abstract",
        "topic",
        "mood",
        "tags",
        "people",
        "links",
        "related_entries",
        "location",
        "weather",
        "project",
    ):
        if field == "topic":
            if normalize_text_list(prepared.get(field)):
                field_sources[field] = "user"
            continue
        # ``None`` / whitespace-only is exactly "not provided": stringifying
        # it would record a bogus "None" value — and a bogus "user" origin —
        # for `location: null`.
        raw_value = prepared.get(field)
        value_text = "" if raw_value is None else str(raw_value).strip()
        if value_text:
            field_sources[field] = "user"

    if str(prepared.get("date", "")).strip():
        field_sources["date"] = "user"
    else:
        prepared["date"] = current_local_date_iso()
        field_sources["date"] = "auto"

    # Rule-based fallbacks
    if not prepared.get("title"):
        prepared["title"] = _fallback_title(content)
        field_sources["title"] = "rule"
    if not prepared.get("abstract"):
        prepared["abstract"] = _fallback_abstract(content)
        field_sources["abstract"] = "rule"

    # Attachments (pass through)
    prepared["attachments"] = list(form_data.get("attachments", []))
    prepared["attachment_urls"] = list(form_data.get("attachment_urls", []))

    # Structured fields are authoritative. Body marker-like lines remain
    # ordinary journal content and are never interpreted by Core.
    location = str(prepared.get("location") or "").strip()
    weather = str(prepared.get("weather") or "").strip()

    if not location:
        location = str(get_default_location() or "").strip()
        # Only an actually-applied non-empty default counts as auto-filled:
        # an unconfigured default leaves location empty and claims no source.
        if location:
            field_sources["location"] = "auto"

    prepared["location"] = location

    # Weather auto-fill
    if not weather and location:
        location_for_weather = normalize_location(location)
        weather_result = query_weather_for_location(
            location_for_weather,
            _weather_query_date(prepared.get("date", "")),
        )
        weather = str(weather_result or "").strip()

    if weather:
        prepared["weather"] = weather
        field_sources.setdefault("weather", "auto")
    else:
        prepared.pop("weather", None)

    # Normalize list fields
    prepared["topic"] = normalize_text_list(prepared.get("topic"))
    prepared["mood"] = normalize_text_list(prepared.get("mood"))
    prepared["tags"] = normalize_text_list(prepared.get("tags"))
    prepared["people"] = normalize_text_list(prepared.get("people"))
    prepared["links"] = normalize_text_list(prepared.get("links"))
    prepared["related_entries"] = normalize_text_list(prepared.get("related_entries"))

    # Default field sources
    field_sources.setdefault("title", "user")
    field_sources.setdefault("abstract", "rule")
    field_sources.setdefault("topic", "rule")
    field_sources.setdefault("mood", "rule")
    field_sources.setdefault("tags", "rule")
    field_sources.setdefault("people", "rule")
    field_sources.setdefault("links", "rule")
    field_sources.setdefault("related_entries", "rule")
    # An empty location has no origin to claim: neither user nor auto wrote
    # it, so no location source is recorded at all — and any source an earlier
    # step may have claimed for it is dropped, never left stale.
    if location:
        field_sources.setdefault("location", "user")
    else:
        field_sources.pop("location", None)
    field_sources.setdefault("date", "auto")
    if "weather" in prepared:
        field_sources.setdefault("weather", "user")

    # Validation: topic is deterministic caller input.
    if not prepared["topic"]:
        raise ValueError("topic 为必填字段")

    prepared["field_sources"] = field_sources
    prepared["llm_status"] = llm_status

    return prepared


__all__ = [
    "prepare_journal_metadata",
    "KNOWN_PROJECT_ALIASES",
    "VALID_TOPICS",
]
