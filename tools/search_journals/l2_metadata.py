#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - L2 Metadata
二级元数据搜索模块（frontmatter扫描）

性能优化：使用SQLite元数据缓存避免重复解析
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# 导入配置 (relative imports from tools/lib)
from ..lib.search_constants import MAX_QUERY_TERMS
from ..lib.paths import get_user_data_dir, get_journals_dir
from ..lib.frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
    parse_journal_file,
)
from ..lib.journal_files import (
    classify_entry_kind,
    classify_journal_path,
    display_label,
    iter_journal_files,
)
from ..lib.attachment import count_entry_attachments
from ..lib.chinese_tokenizer import count_cjk_words
from ..lib.facet_canonicalization import FacetCanonicalizer, load_facet_canonicalizer
from ..lib.metadata_cache import (
    get_or_update_metadata,
    get_all_cached_metadata,
    update_cache_for_all_journals,
    get_cache_stats,
)
from ..lib.path_contract import build_journal_path_fields

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()

# 是否启用缓存（可通过环境变量控制）
ENABLE_CACHE = os.environ.get("LIFE_INDEX_L2_CACHE", "1") == "1"

_ASCII_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")


def _query_matches_text(text: str, query: str) -> bool:
    normalized_query = query.strip().lower()
    normalized_text = text.strip().lower()
    if not normalized_query or not normalized_text:
        return False

    if _CJK_RE.search(normalized_query):
        return normalized_query in normalized_text

    if _ASCII_TOKEN_RE.fullmatch(normalized_query):
        pattern = re.compile(
            rf"(?<![a-z0-9]){re.escape(normalized_query)}(?![a-z0-9])",
            re.IGNORECASE,
        )
        return bool(pattern.search(normalized_text))

    return normalized_query in normalized_text


def _query_matches_tags(tags: Any, query: str) -> bool:
    if isinstance(tags, list):
        return any(_query_matches_text(str(tag), query) for tag in tags)
    return _query_matches_text(str(tags), query)


def _normalize_kind_list(values: str | List[str] | None) -> List[str]:
    if not values:
        return []
    if isinstance(values, str):
        values = [values]
    return [str(v).strip().lower() for v in values if str(v).strip()]


def _entry_kind_for_metadata(metadata: Dict[str, Any]) -> str:
    cached_kind = metadata.get("entry_kind")
    if cached_kind:
        return str(cached_kind)

    raw_path = metadata.get("file_path") or metadata.get("path")
    if not raw_path:
        return ""
    path_obj = Path(str(raw_path))
    candidates: List[Path] = []
    if path_obj.is_absolute():
        candidates.append(path_obj)
    else:
        candidates.extend(
            [get_user_data_dir() / path_obj, get_journals_dir().parent / path_obj, path_obj]
        )
    for candidate in candidates:
        if candidate.is_file():
            frontmatter: Optional[Dict[str, Any]] = None
            try:
                frontmatter = parse_journal_file(candidate)
            except (IOError, OSError, ValueError):
                frontmatter = None
            return classify_entry_kind(candidate, frontmatter)
    return classify_entry_kind(path_obj, None)


def _matches_people_filter(
    metadata: Dict[str, Any],
    people: Optional[List[str]],
    canonicalizer: Optional[FacetCanonicalizer],
) -> bool:
    if not people:
        return True
    file_people = metadata.get("people", [])
    if isinstance(file_people, str):
        file_people = [file_people]
    if not isinstance(file_people, list):
        file_people = []

    has_people_canon = bool(
        canonicalizer
        and (canonicalizer._aliases.get("people") or canonicalizer._ambiguous.get("people"))
    )
    if not has_people_canon or canonicalizer is None:
        return any(p in file_people for p in people)

    ambiguous = canonicalizer._ambiguous.get("people", set())
    query_literal: set[str] = set()
    query_canonical: set[str] = set()
    for p in people:
        norm = " ".join(str(p).strip().split())
        if not norm:
            continue
        key = norm.casefold()
        query_literal.add(key)
        if key not in ambiguous:
            query_canonical.add(canonicalizer.canonicalize("people", norm).value)

    for fp in file_people:
        norm = " ".join(str(fp).strip().split())
        if not norm:
            continue
        key = norm.casefold()
        if key in query_literal:
            return True
        if key not in ambiguous:
            if canonicalizer.canonicalize("people", norm).value in query_canonical:
                return True
    return False


def _attachment_count_for_metadata(metadata: Dict[str, Any]) -> Optional[int]:
    """Resolve ``attachment_count`` for one L2 metadata entry.

    Uses the cached/precomputed count when present; falls back to reading the
    file on disk only when the row carries ``None`` (e.g. a legacy cache row
    predating ``attachment_count``).
    """
    raw_count = metadata.get("attachment_count")
    if isinstance(raw_count, int) and not isinstance(raw_count, bool):
        return raw_count
    raw_path = metadata.get("file_path") or metadata.get("path")
    if not raw_path:
        return None
    file_path = Path(str(raw_path))
    parsed = parse_journal_file(file_path)
    if not parsed or parsed.get("_error"):
        return None
    return count_entry_attachments(parsed, str(parsed.get("_body", "")), entry_path=file_path)


def _matches_filters(
    metadata: Dict[str, Any],
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    location: Optional[str] = None,
    weather: Optional[str] = None,
    topic: Optional[str] = None,
    project: Optional[str] = None,
    tags: Optional[List[str]] = None,
    mood: Optional[List[str]] = None,
    people: Optional[List[str]] = None,
    query: Optional[str] = None,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
    canonicalizer: Optional[FacetCanonicalizer] = None,
) -> bool:
    """检查元数据是否匹配过滤条件"""
    # 日期过滤 - 只比较日期部分（前10个字符：YYYY-MM-DD）
    file_date = metadata.get("date", "")
    # 提取日期部分（处理 ISO 8601 格式如 2026-03-04T19:43:02+01:00）
    file_date_part = file_date[:10] if len(file_date) >= 10 else file_date
    if date_from and file_date_part < date_from[:10]:
        return False
    if date_to and file_date_part > date_to[:10]:
        return False

    # 地点过滤
    if location and location.lower() not in metadata.get("location", "").lower():
        return False

    # 天气过滤
    if weather and weather.lower() not in metadata.get("weather", "").lower():
        return False

    # Topic过滤（支持数组或字符串）
    if topic:
        file_topics = metadata.get("topic", [])
        if isinstance(file_topics, str):
            file_topics = [file_topics]
        if topic not in file_topics:
            return False

    # Project过滤（支持数组或字符串）
    if project:
        file_projects = metadata.get("project", [])
        if isinstance(file_projects, str):
            file_projects = [file_projects]
        if project not in file_projects:
            return False

    # Tags过滤
    if tags:
        file_tags = metadata.get("tags", [])
        if not isinstance(file_tags, list):
            file_tags = [file_tags]
        if not any(tag in file_tags for tag in tags):
            return False

    # Mood过滤
    if mood:
        file_moods = metadata.get("mood", [])
        if isinstance(file_moods, str):
            file_moods = [file_moods]
        if not isinstance(file_moods, list):
            file_moods = []
        if not any(m in file_moods for m in mood):
            return False

    # People过滤（实体图谱存在时按 canonical 名称归一匹配，歧义别名保持自身不跨实体合并）
    if people:
        if canonicalizer is None:
            canonicalizer = load_facet_canonicalizer(get_user_data_dir())
        if not _matches_people_filter(metadata, people, canonicalizer):
            return False

    # entry_kind 过滤：同参数多值 OR
    normalized_kinds = _normalize_kind_list(entry_kind)
    if normalized_kinds:
        kind_value = _entry_kind_for_metadata(metadata).lower()
        if kind_value not in normalized_kinds:
            return False

    # has_attachments 过滤：仅 True 时要求至少 1 个归档附件引用
    if has_attachments is True:
        att_count = _attachment_count_for_metadata(metadata)
        if att_count is None or att_count <= 0:
            return False

    # Query 过滤：当指定 query 时，要求元数据包含该关键词
    if query:
        title = metadata.get("title", "")
        abstract = metadata.get("abstract", "") if isinstance(metadata.get("abstract"), str) else ""
        file_tags = metadata.get("tags", [])
        file_location = (
            metadata.get("location", "") if isinstance(metadata.get("location"), str) else ""
        )

        # Multi-token query: OR semantics for metadata matching (C1-b alias support)
        query_tokens = list(dict.fromkeys(query.split()))
        if len(query_tokens) > 1:
            matched = any(
                _query_matches_text(title, token)
                or _query_matches_text(abstract, token)
                or _query_matches_tags(file_tags, token)
                or _query_matches_text(file_location, token)
                for token in query_tokens
            )
        else:
            matched = (
                _query_matches_text(title, query)
                or _query_matches_text(abstract, query)
                or _query_matches_tags(file_tags, query)
                or _query_matches_text(file_location, query)
            )
        if not matched:
            return False

    return True


def _json_text(value: Any) -> str:
    """The JSON text the cache column stores for one list item."""
    return json.dumps(str(value), ensure_ascii=False)


def _json_escaped_text(value: str) -> str:
    """The body of that JSON text, i.e. the characters a JSON column holds.

    A stored list item is JSON-encoded, so a quote, backslash or control
    character in the item appears as an escape sequence and the item's plain
    text is not a contiguous substring of the column. This form is.
    """
    return _json_text(value)[1:-1]


def _sql_prefilter(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    location: Optional[str] = None,
    weather: Optional[str] = None,
    topic: Optional[str] = None,
    project: Optional[str] = None,
    tags: Optional[List[str]] = None,
    mood: Optional[List[str]] = None,
    people: Optional[List[str]] = None,
    query: Optional[str] = None,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
    canonicalizer: Optional[FacetCanonicalizer] = None,
) -> Tuple[Optional[str], List[Any]]:
    """Build a SQL pre-filter for the cached path (``None`` when nothing applies).

    Every clause is *necessary* for ``_matches_filters`` to accept a row, never
    sufficient: the predicate can only admit extra rows, so the Python rule
    stays the decider and the result is exactly the unfiltered result. Text
    containment uses the cache's ``l2_lower`` (Python's ``str.lower``), so it
    is neither ASCII-only nor a different case rule; list equality is tested
    against the stored JSON text, a superset of "this value is a list item".
    """
    clauses: List[str] = []
    params: List[Any] = []

    # Same date rule: the first 10 characters are compared.
    if date_from:
        clauses.append("substr(date, 1, 10) >= ?")
        params.append(date_from[:10])
    if date_to:
        clauses.append("substr(date, 1, 10) <= ?")
        params.append(date_to[:10])

    if location:
        clauses.append("instr(l2_lower(location), ?) > 0")
        params.append(location.lower())
    if weather:
        clauses.append("instr(l2_lower(weather), ?) > 0")
        params.append(weather.lower())

    # topic/project/tags/mood/people are exact matches in Python; the stored
    # JSON text narrows the candidates first.
    if topic:
        clauses.append("instr(topic, ?) > 0")
        params.append(_json_text(topic))
    if project:
        clauses.append("project = ?")
        params.append(project)
    for column, values in (("tags", tags), ("mood", mood)):
        if not values:
            continue
        value_clauses = []
        for value in values:
            value_clauses.append(f"instr({column}, ?) > 0")
            params.append(_json_text(value))
        clauses.append("(" + " OR ".join(value_clauses) + ")")

    if people:
        if canonicalizer is None:
            canonicalizer = load_facet_canonicalizer(get_user_data_dir())
        expanded = set(str(value) for value in people)
        expanded.update(canonicalizer.expand_aliases("people", [str(v) for v in people]))
        value_clauses = []
        seen_lower: set[str] = set()
        for label in sorted(expanded):
            lowered_json = _json_text(label).lower()
            if lowered_json in seen_lower:
                continue
            seen_lower.add(lowered_json)
            value_clauses.append("instr(l2_lower(people), ?) > 0")
            params.append(lowered_json)
        if value_clauses:
            clauses.append("(" + " OR ".join(value_clauses) + ")")

    normalized_kinds = _normalize_kind_list(entry_kind)
    if normalized_kinds:
        kind_clauses = ["lower(entry_kind) = ?" for _ in normalized_kinds]
        params.extend(normalized_kinds)
        kind_clauses.append("entry_kind IS NULL")
        clauses.append("(" + " OR ".join(kind_clauses) + ")")

    if has_attachments is True:
        # Necessary, never sufficient: NULL rows from legacy schemas are
        # admitted so Python ``_matches_filters`` re-reads them from disk.
        clauses.append("(attachment_count > 0 OR attachment_count IS NULL)")

    query_tokens = list(dict.fromkeys(query.split())) if query else []
    # SQLite limits how deep a condition may be; a longer question is left to the
    # Python rule, which decides anyway.
    if query and len(query_tokens) <= MAX_QUERY_TERMS:
        token_clauses: List[str] = []
        for token in query_tokens:
            lowered = token.lower()
            column_clauses = [
                f"instr(l2_lower({column}), ?) > 0" for column in ("title", "abstract", "location")
            ]
            params.extend([lowered] * len(column_clauses))
            # A tag match may need the JSON escaped form of the same text.
            for pattern in dict.fromkeys((lowered, _json_escaped_text(lowered))):
                column_clauses.append("instr(l2_lower(tags), ?) > 0")
                params.append(pattern)
            token_clauses.append("(" + " OR ".join(column_clauses) + ")")
        if token_clauses:
            clauses.append("(" + " OR ".join(token_clauses) + ")")
        else:
            # A query with no token ("   ") matches nothing in
            # ``_matches_filters``; this pre-filter must agree.
            clauses.append("0")

    if not clauses:
        return None, []
    return " AND ".join(clauses), params


def _search_with_cache(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    location: Optional[str] = None,
    weather: Optional[str] = None,
    topic: Optional[str] = None,
    project: Optional[str] = None,
    tags: Optional[List[str]] = None,
    mood: Optional[List[str]] = None,
    people: Optional[List[str]] = None,
    query: Optional[str] = None,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
    canonicalizer: Optional[FacetCanonicalizer] = None,
) -> List[Dict[str, Any]]:
    """使用缓存的元数据进行搜索（高性能路径）"""
    results: List[Dict[str, Any]] = []
    if canonicalizer is None and (people or entry_kind):
        canonicalizer = load_facet_canonicalizer(get_user_data_dir())

    # Narrow in SQL first: only rows that can still match are materialised
    # (path fields + JSON decoding). ``_matches_filters`` remains the decider.
    where_sql, params = _sql_prefilter(
        date_from=date_from,
        date_to=date_to,
        location=location,
        weather=weather,
        topic=topic,
        project=project,
        tags=tags,
        mood=mood,
        people=people,
        query=query,
        entry_kind=entry_kind,
        has_attachments=has_attachments,
        canonicalizer=canonicalizer,
    )
    cached_entries = get_all_cached_metadata(where_sql=where_sql, params=params)

    for entry in cached_entries:
        # 使用通用过滤函数
        if not _matches_filters(
            entry,
            date_from=date_from,
            date_to=date_to,
            location=location,
            weather=weather,
            topic=topic,
            project=project,
            tags=tags,
            mood=mood,
            people=people,
            query=query,
            entry_kind=entry_kind,
            has_attachments=has_attachments,
            canonicalizer=canonicalizer,
        ):
            continue

        # 匹配成功
        file_path = Path(entry["file_path"])
        path_fields = build_journal_path_fields(
            file_path, journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
        )

        item: Dict[str, Any] = {
            "date": entry["date"],
            "title": entry.get("title", ""),
            "kind": classify_journal_path(file_path).value,
            "display_label": entry.get("display_label") or file_path.stem,
            **path_fields,
            "metadata": entry["metadata"],
            "word_count": entry.get("word_count", 0),
            "source": "metadata_cache",
        }
        row_entry_kind = entry.get("entry_kind")
        if row_entry_kind is not None:
            item["entry_kind"] = row_entry_kind
        row_attachment_count = entry.get("attachment_count")
        if row_attachment_count is not None:
            item["attachment_count"] = row_attachment_count
        results.append(item)

    return results


def _search_filesystem(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    location: Optional[str] = None,
    weather: Optional[str] = None,
    topic: Optional[str] = None,
    project: Optional[str] = None,
    tags: Optional[List[str]] = None,
    mood: Optional[List[str]] = None,
    people: Optional[List[str]] = None,
    query: Optional[str] = None,
    populate_cache: bool = True,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
    canonicalizer: Optional[FacetCanonicalizer] = None,
) -> List[Dict[str, Any]]:
    """使用文件系统扫描搜索（Fallback路径）。

    ``populate_cache`` preserves the legacy cache-warming fallback by default.
    Read-only callers can turn it off to parse journal frontmatter directly.
    """
    results: List[Dict[str, Any]] = []
    if canonicalizer is None and (people or entry_kind):
        canonicalizer = load_facet_canonicalizer(get_user_data_dir())

    _journals_dir = get_journals_dir()
    if not _journals_dir.exists():
        return results

    # The one journals-tree walker: the filesystem pass must see exactly the
    # live fragments every other reader sees (any depth, no dot-directories),
    # or a cold / no-cache search would silently narrow the candidate set.
    for journal_file in iter_journal_files(_journals_dir):
        try:
            entry = (
                get_or_update_metadata(journal_file)
                if populate_cache
                else _read_metadata_without_cache(journal_file)
            )
            if not entry:
                continue

            # 使用通用过滤函数
            if not _matches_filters(
                entry,
                date_from=date_from,
                date_to=date_to,
                location=location,
                weather=weather,
                topic=topic,
                project=project,
                tags=tags,
                mood=mood,
                people=people,
                query=query,
                entry_kind=entry_kind,
                has_attachments=has_attachments,
                canonicalizer=canonicalizer,
            ):
                continue

            # 匹配成功
            path_fields = build_journal_path_fields(
                journal_file,
                journals_dir=get_journals_dir(),
                user_data_dir=get_user_data_dir(),
            )

            result_item: Dict[str, Any] = {
                "date": entry["date"],
                "title": entry.get("title", ""),
                "kind": classify_journal_path(journal_file).value,
                "display_label": entry.get("display_label") or journal_file.stem,
                **path_fields,
                "metadata": entry["metadata"],
                "word_count": entry.get("word_count", 0),
                "source": "filesystem_scan",
            }
            row_entry_kind = entry.get("entry_kind")
            if row_entry_kind is not None:
                result_item["entry_kind"] = row_entry_kind
            row_attachment_count = entry.get("attachment_count")
            if row_attachment_count is not None:
                result_item["attachment_count"] = row_attachment_count
            results.append(result_item)

        except (IOError, OSError, ValueError):
            continue

    return results


def _read_metadata_without_cache(journal_file: Path) -> Optional[Dict[str, Any]]:
    """Parse a journal into the L2 entry shape without creating cache state."""
    metadata = parse_journal_file(journal_file)
    if not metadata:
        return None

    path_fields = build_journal_path_fields(
        journal_file,
        journals_dir=get_journals_dir(),
        user_data_dir=get_user_data_dir(),
    )
    body_text = str(metadata.get("_body", ""))
    word_count = count_cjk_words(body_text)
    attachment_count: Optional[int] = (
        None
        if metadata.get("_error")
        else count_entry_attachments(metadata, body_text, entry_path=journal_file)
    )
    # The same values the metadata cache stores for this file: the shared
    # indexable-metadata rule, the one date rule and the one label rule.
    indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
    date = indexable_date(indexable, journal_file)
    title = indexable["title"]
    label = display_label(title, body_text, journal_file)
    location = indexable["location"]
    weather = indexable["weather"]
    topic = indexable["topic"]
    project = indexable["project"]
    tags = indexable["tags"]
    mood = indexable["mood"]
    people = indexable["people"]
    abstract = indexable["abstract"]
    links = indexable["links"]
    related_entries = indexable["related_entries"]
    cache_shape_metadata = {
        "date": date,
        "title": title,
        "location": location,
        "weather": weather,
        "topic": topic,
        "project": project,
        "tags": tags,
        "mood": mood,
        "people": people,
        "abstract": abstract,
        "links": links,
        "related_entries": related_entries,
        "word_count": word_count,
    }
    return {
        "file_path": path_fields["path"],
        **path_fields,
        "date": date,
        "title": title,
        "kind": classify_journal_path(journal_file).value,
        "entry_kind": classify_entry_kind(journal_file, metadata),
        "attachment_count": attachment_count,
        "display_label": label,
        "location": location,
        "weather": weather,
        "topic": topic,
        "project": project,
        "tags": tags,
        "mood": mood,
        "people": people,
        "abstract": abstract,
        "links": links,
        "related_entries": related_entries,
        "word_count": word_count,
        "metadata": cache_shape_metadata,
    }


def search_l2_metadata(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    location: Optional[str] = None,
    weather: Optional[str] = None,
    topic: Optional[str] = None,
    project: Optional[str] = None,
    tags: Optional[List[str]] = None,
    mood: Optional[List[str]] = None,
    people: Optional[List[str]] = None,
    query: Optional[str] = None,
    use_cache: bool = True,
    max_results: Optional[int] = 100,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    L2: 元数据层搜索

    性能优化：使用SQLite元数据缓存避免重复解析
    缓存策略：
    1. 优先使用缓存表中的数据
    2. 缓存未命中时解析文件并更新缓存
    3. 文件变更检测：通过mtime+size判断缓存是否有效

    Args:
        query: 当指定 query 时，额外过滤 title/abstract/tags 包含该关键词的日志
        use_cache: 是否使用缓存（默认True）
        max_results: 无过滤条件时的最大返回数量（默认100，None表示无限制）
                     有过滤条件时不受此限制

    Returns:
        {
            "results": [...],      # 匹配结果列表
            "truncated": bool,     # 是否被截断
            "total_available": int # 总可用数量
        }
    """
    # 如果不使用缓存，直接扫描文件系统
    if not use_cache or not ENABLE_CACHE:
        results = _search_filesystem(
            date_from=date_from,
            date_to=date_to,
            location=location,
            weather=weather,
            topic=topic,
            project=project,
            tags=tags,
            mood=mood,
            people=people,
            query=query,
            populate_cache=False,
            entry_kind=entry_kind,
            has_attachments=has_attachments,
        )
    else:
        # 尝试使用缓存搜索
        try:
            # 检查缓存是否存在且有数据
            stats = get_cache_stats()
            if stats["total_entries"] > 0:
                # 使用缓存搜索
                results = _search_with_cache(
                    date_from=date_from,
                    date_to=date_to,
                    location=location,
                    weather=weather,
                    topic=topic,
                    project=project,
                    tags=tags,
                    mood=mood,
                    people=people,
                    query=query,
                    entry_kind=entry_kind,
                    has_attachments=has_attachments,
                )
            else:
                # 缓存为空，回退到文件系统扫描
                results = _search_filesystem(
                    date_from=date_from,
                    date_to=date_to,
                    location=location,
                    weather=weather,
                    topic=topic,
                    project=project,
                    tags=tags,
                    mood=mood,
                    people=people,
                    query=query,
                    entry_kind=entry_kind,
                    has_attachments=has_attachments,
                )
        except (IOError, OSError):
            # 缓存不可用，回退到文件系统扫描
            results = _search_filesystem(
                date_from=date_from,
                date_to=date_to,
                location=location,
                weather=weather,
                topic=topic,
                project=project,
                tags=tags,
                mood=mood,
                people=people,
                query=query,
                entry_kind=entry_kind,
                has_attachments=has_attachments,
            )

    # 检查是否有过滤条件
    has_filters = any(
        [
            date_from,
            date_to,
            location,
            weather,
            topic,
            project,
            tags,
            mood,
            people,
            query,
            entry_kind,
            has_attachments is not None,
        ]
    )

    total_available = len(results)
    truncated = False

    # 只有在无过滤条件时才应用 max_results 限制
    if not has_filters and max_results is not None and total_available > max_results:
        results = results[:max_results]
        truncated = True

    return {
        "results": results,
        "truncated": truncated,
        "total_available": total_available,
    }


def warm_cache(progress_callback: Optional[Callable] = None) -> Dict[str, int]:
    """
    预热缓存：扫描所有日志文件并更新缓存

    建议在以下场景调用：
    - 首次启用缓存
    - 定期维护（如每周）
    - 批量导入日志后

    Returns:
        {"updated": 更新数, "skipped": 跳过数, "errors": 错误数}
    """
    return update_cache_for_all_journals(progress_callback)


def get_l2_cache_stats() -> Dict[str, Any]:
    """获取L2缓存统计信息"""
    return get_cache_stats()
