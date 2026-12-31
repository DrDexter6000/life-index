#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - CLI Entry Point
分层检索日志（keyword/entity only；--semantic* 为废弃兼容 no-op）
"""

# ruff: noqa: E402

# ── Encoding protection (R10 fix) ──────────────────────────────────────
# MUST run before imports that might emit subprocess-visible output.
# On Windows, non-UTF-8 bytes on stderr can corrupt JSON callers that read
# with encoding='utf-8'.
from ._bootstrap import ensure_utf8_io

ensure_utf8_io()

import argparse
import json
import sys
import time
from importlib import import_module
from typing import Any, Literal

from .core import (
    hierarchical_search,
    normalize_entry_kind_filter,
    normalize_has_attachments_filter,
)
from ..lib.cli_args import parse_args
from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode, LifeIndexError
from ..lib.json_output import add_json_compat_flag
from ..lib.observability import build_provenance_envelope
from ..lib.paths import get_journals_dir, get_user_data_dir
from ..lib.trace import Trace
from ..lib.tool_call_log import emit_tool_call_log

SCHEMA_VERSION = "m16.search.v0"


def _result_items_for_level(result: dict) -> list[dict]:
    """The response window this level carries (same rule as the slicer)."""
    level = int((result.get("query_params") or {}).get("level") or 3)
    results_key = {1: "l1_results", 2: "l2_results"}.get(level, "merged_results")
    items = result.get(results_key)
    return items if isinstance(items, list) else []


def _fts_fold(text: str) -> str:
    """Fold text the way the FTS table's unicode61 tokenizer does.

    The ``journals`` FTS5 table keeps the default tokenizer (case-folding,
    Latin diacritics removed), so both sides of the ``matched_in`` comparison
    are compared after the same fold.
    """
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _query_terms(query: str) -> list[str]:
    """The query's evidence terms, normalized and folded like the index.

    Terms are the query's tokens after the existing stop-word filter; when the
    filter removes everything, all tokens are kept. CJK queries are segmented
    the way search segments them, so a phrase that arrives as one whitespace
    token can be compared as the tokens the index would store.
    """
    from ..lib.chinese_tokenizer import is_cjk, normalize_query, segment_for_fts
    from .stopwords import filter_stopwords

    normalized = normalize_query(query)
    tokens = normalized.split()
    if any(is_cjk(char) for char in normalized):
        tokens.extend(segment_for_fts(normalized, mode="query").split())
    tokens = [token for token in tokens if token.strip()]
    if not tokens:
        return []
    non_stop = filter_stopwords(filter_stopwords(tokens, "zh"), "en")
    selected = non_stop or tokens
    terms = [_fts_fold(token) for token in selected]
    return list(dict.fromkeys(term for term in terms if term))


def _indexed_terms(text: str) -> tuple[set[str], str]:
    """The side's index tokens and its folded raw text.

    The tokens come from the same document segmentation the index uses, then
    split the way the FTS tokenizer splits them (runs of alphanumerics only),
    so a punctuation-glued word (``"Monday，"``) still compares as its token.
    """
    from ..lib.chinese_tokenizer import segment_for_fts

    folded = _fts_fold(segment_for_fts(text, mode="index"))
    tokens: set[str] = set()
    current: list[str] = []
    for char in folded:
        if char.isalnum():
            current.append(char)
        elif current:
            tokens.add("".join(current))
            current = []
    if current:
        tokens.add("".join(current))
    return tokens, _fts_fold(text)


def _term_is_in_side(term: str, tokens: set[str], folded_text: str) -> bool:
    """Whether a term is one of the side's tokens (CJK: raw text allowance)."""
    from ..lib.chinese_tokenizer import is_cjk

    if term in tokens:
        return True
    # A short CJK query and a long CJK sentence can segment differently; the
    # index still matches the characters, so the raw text is the final word.
    return any(is_cjk(char) for char in term) and term in folded_text


def _attach_matched_in(result: dict, query: str | None) -> None:
    """Add ``matched_in`` to returned results whose file carries notes.

    The value is ``"original"`` when the query's terms occur only in the user's
    own words, ``"note"`` when they occur only in an annotation, and ``"both"``
    when they occur in both. Only results in this response window are read,
    and results whose file has no notes region get no field. A result whose
    terms are found in neither place matched through the title or metadata —
    still the user's own words — so it is labelled ``"original"``.
    """
    if not query or result.get("success") is False:
        return
    terms = _query_terms(query)
    if not terms:
        return

    from pathlib import Path

    from ..lib.fragment_notes import split_fragment_notes
    from ..lib.frontmatter import parse_frontmatter

    for item in _result_items_for_level(result):
        path = item.get("path")
        if not path:
            continue
        try:
            content = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        metadata, body = parse_frontmatter(content)
        notes_split = split_fragment_notes(metadata, body)
        if not notes_split.notes:
            continue
        notes_text = "\n".join(note.text for note in notes_split.notes)
        original_tokens, original_folded = _indexed_terms(notes_split.original_text)
        notes_tokens, notes_folded = _indexed_terms(notes_text)
        in_original = any(
            _term_is_in_side(term, original_tokens, original_folded) for term in terms
        )
        in_note = any(_term_is_in_side(term, notes_tokens, notes_folded) for term in terms)
        if in_original and in_note:
            item["matched_in"] = "both"
        elif in_note:
            item["matched_in"] = "note"
        else:
            item["matched_in"] = "original"


def _attach_entry_kind(result: dict, *, source_safe: bool = False) -> None:
    """Attach content-aware ``entry_kind`` and ``attachment_count`` to window items.

    When ``source_safe`` is True (closed Host Agent / MCP channel), never reads
    the unverified SQLite metadata cache — instead parses each unique live file
    in the current response window once so filter results and projected fields
    can never disagree with external edits on disk. When ``source_safe`` is
    False, prefers read-only metadata cache lookups and falls back to disk only
    for items missing a non-NULL cached value. Unreadable files receive
    ``attachment_count: None`` rather than a misleading ``0``.
    """
    from pathlib import Path

    from ..lib.attachment import count_entry_attachments
    from ..lib.frontmatter import parse_frontmatter
    from ..lib.journal_files import classify_entry_kind
    from ..lib.metadata_cache import get_attachment_counts_for_keys, get_entry_kinds_for_keys
    from ..lib.path_contract import build_journal_path_fields
    from ..lib.paths import get_journals_dir, get_user_data_dir

    pending_items: list[tuple[dict, str, str]] = []
    cache_keys: list[str] = []
    journals_dir = get_journals_dir()
    user_data_dir = get_user_data_dir()

    for key in ("l2_results", "l3_results", "merged_results"):
        items = result.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            has_kind = bool(item.get("entry_kind"))
            has_count = "attachment_count" in item and item["attachment_count"] is not None
            if source_safe:
                # Fresh filesystem_scan items were just parsed from disk in this
                # same call; every other item (FTS/merged/L1) must be read from
                # disk rather than trusting an unvalidated cache.
                if item.get("source") == "filesystem_scan" and has_kind and has_count:
                    continue
            elif has_kind and has_count:
                continue
            raw_path = item.get("path")
            if not isinstance(raw_path, str) or not raw_path:
                continue
            norm_key = build_journal_path_fields(
                Path(raw_path),
                journals_dir=journals_dir,
                user_data_dir=user_data_dir,
            )["path"]
            pending_items.append((item, raw_path, norm_key))
            cache_keys.append(norm_key)

    if not pending_items:
        return

    cached_kinds: dict[str, str] = {} if source_safe else get_entry_kinds_for_keys(cache_keys)
    cached_counts: dict[str, int] = (
        {} if source_safe else get_attachment_counts_for_keys(cache_keys)
    )
    disk_cache: dict[str, tuple[str | None, int | None]] = {}

    def _read_disk_fields(raw_path: str) -> tuple[str | None, int | None]:
        if raw_path not in disk_cache:
            file_path = Path(raw_path)
            try:
                content = file_path.read_text(encoding="utf-8")
                metadata, body = parse_frontmatter(content)
                disk_cache[raw_path] = (
                    classify_entry_kind(file_path, metadata),
                    count_entry_attachments(metadata, body, entry_path=file_path),
                )
            except (OSError, UnicodeDecodeError):
                disk_cache[raw_path] = (None, None)
        return disk_cache[raw_path]

    for item, raw_path, norm_key in pending_items:
        if source_safe:
            entry_kind, att_count = _read_disk_fields(raw_path)
            if entry_kind is not None:
                item["entry_kind"] = entry_kind
            item["attachment_count"] = att_count
            continue

        entry_kind = item.get("entry_kind") or cached_kinds.get(norm_key)
        att_count = (
            item.get("attachment_count")
            if item.get("attachment_count") is not None
            else cached_counts.get(norm_key)
        )
        if entry_kind is None or att_count is None:
            disk_kind, disk_count = _read_disk_fields(raw_path)
            if entry_kind is None:
                entry_kind = disk_kind
            if att_count is None:
                att_count = disk_count
        if entry_kind is not None:
            item["entry_kind"] = entry_kind
        item["attachment_count"] = att_count


def _apply_presentation_layer(result: dict, *, limit: int | None, offset: int = 0) -> None:
    """Slice the level's result list for display only. Mutates result in place.

    Retrieval layer returns complete ranked candidate set with total_matches
    (full count).  This function slices for CLI display only, preserving
    total_matches.  Per CHARTER §1.11 rule #2: truncation lives in the
    display layer only.

    Level 1/2 responses carry their results in ``l1_results``/``l2_results``
    (``merged_results`` stays empty), so the response window is sliced from the
    level's own array — slicing the empty ``merged_results`` instead would page
    nothing and report a bogus window.

    * limit = 0  →  no truncation (return full set)
    * limit >= 1 →  return at most ``limit`` results
    * offset >= 1 →  skip first ``offset`` results before applying limit
    """
    level = int((result.get("query_params") or {}).get("level") or 3)
    results_key = {1: "l1_results", 2: "l2_results"}.get(level, "merged_results")
    if results_key not in result:
        return

    # Fail-closed result: respect the closed error envelope. Do not slice, do not
    # synthesize a false-complete coverage object, and do not override the closed
    # legacy totals already set by the retrieval layer.
    if result.get("success") is False:
        return

    total_matches = result.get("total_matches", len(result[results_key]))
    matches = result[results_key]
    all_results = matches

    if offset and offset > 0:
        all_results = all_results[offset:]

    if limit is not None and limit > 0:
        all_results = all_results[:limit]

    displayed = len(all_results)
    result[results_key] = all_results
    if results_key == "merged_results":
        # The level arrays show where the entries of this page were found.
        page = {row.get("path") for row in all_results}
        for level_key in ("l2_results", "l3_results"):
            result[level_key] = [r for r in result.get(level_key) or [] if r.get("path") in page]

    # Phase 1 (#3/#4): re-scope retrieval_coverage.v1 to THIS response window and
    # PROJECT the legacy total_*/has_more fields from it (single authority). The
    # retrieval layer built the object against the full admitted set
    # (returned=total_matches, offset=0); pagination narrows it to the slice
    # actually carried by this response. ``observed_total`` stays the full
    # admitted-set size, so a page (final or not) with returned < observed_total
    # is honestly ``partial`` and lists ``unread_page``. A presentation limit is
    # recorded as ``result_limit:<n>`` only when it truly bound the window (the
    # offset alone bounding a final page records nothing). ``has_more`` /
    # ``next_offset`` signal only whether the same deterministic query can
    # mechanically continue, and never repeat a non-advancing cursor.
    from .coverage import build_coverage_for_result, project_legacy_from_coverage
    from .overview import build_overview, searched_wordings

    result["retrieval_coverage"] = build_coverage_for_result(
        result, returned=displayed, offset=offset, presentation_limit=limit
    )
    result.update(project_legacy_from_coverage(result["retrieval_coverage"]))
    result["overview"] = build_overview(
        matches,
        result["retrieval_coverage"],
        offset=offset,
        performance=result.get("performance"),
        wordings=searched_wordings(result),
    )

    if total_matches > 0:
        result["display_summary"] = f"Showing {displayed} of {total_matches} results"
    else:
        result["display_summary"] = "No results found"


_COMPACT_ITEM_FIELDS = ("rel_path", "title", "display_label", "date", "kind", "attachment_count")
_COMPACT_ITEM_OPTIONAL_FIELDS = (
    "entry_kind",
    "snippet",
    "matched_in",
    "match_level",
    "matched_wordings",
    "search_rank",
    "final_score",
    "confidence",
)


def _compact_search_item(item: dict) -> dict[str, Any]:
    """Keep one result item's identity/ranking fields for the compact projection."""
    compact_item: dict[str, Any] = {}
    for field_name in _COMPACT_ITEM_FIELDS:
        if field_name in item:
            compact_item[field_name] = item[field_name]
    for field_name in _COMPACT_ITEM_OPTIONAL_FIELDS:
        value = item.get(field_name)
        if value is not None:
            compact_item[field_name] = value
    return compact_item


def _project_compact_search_result(result: dict) -> dict:
    """Return the slim single-array presentation projection of one search result.

    Pure final presentation: retrieval, ranking, pagination (``limit`` /
    ``offset``), ``matched_in``, and ``entry_kind`` attachment have already run,
    so this only rebuilds a smaller envelope for callers that want one — the
    input is never mutated. Exactly one primary result array survives under its
    level-specific key (``merged_results`` / ``l2_results`` / ``l1_results``);
    the other level arrays, raw ``metadata`` blobs, absolute paths, score
    breakdowns, and observability blobs are dropped. Explicitly requested
    diagnostics are never stripped here: the caller keeps the full envelope
    whenever ``success`` is False or ``explain`` was requested, and CLI-only
    ``--read-top`` / ``--diagnose`` runs never reach this projection.
    """
    level = int((result.get("query_params") or {}).get("level") or 3)
    primary_key = {1: "l1_results", 2: "l2_results"}.get(level, "merged_results")

    compact: dict[str, Any] = {}
    for field_name in (
        "success",
        "overview",
        "schema_version",
        "query_params",
        "total_found",
        "total_matches",
        "total_available",
        "has_more",
        "retrieval_coverage",
        "warnings",
        "index_status",
        "no_confident_match",
    ):
        if field_name in result:
            compact[field_name] = result[field_name]
    compact["compact"] = True

    entity_expansion = result.get("entity_expansion")
    if isinstance(entity_expansion, dict) and entity_expansion.get("applied"):
        compact["entity_expansion"] = entity_expansion

    events = result.get("events")
    if events:
        compact["events"] = events

    primary_items = result.get(primary_key)
    items: list[Any] = primary_items if isinstance(primary_items, list) else []
    compact[primary_key] = [_compact_search_item(item) for item in items if isinstance(item, dict)]
    return compact


def _overview_first(result: dict) -> dict:
    """Put the overview ahead of the results: a host may cut a long output."""
    first = {key: result[key] for key in ("success", "overview") if key in result}
    return {**first, **result}


def _attach_events(payload: dict) -> None:
    """Attach the existing piggyback-event envelope to a domain result."""
    from ..lib.events import detect_events
    from ..lib.event_detectors import register_all_detectors

    register_all_detectors()
    context = {"journals_dir": get_journals_dir(), "data_dir": get_user_data_dir()}
    events = detect_events(context=context)
    payload["events"] = [e.to_dict() for e in events]


def _emit_json(payload: dict, *, include_events: bool = True) -> None:
    """Print JSON safely across Windows console encodings."""
    if include_events:
        _attach_events(payload)

    text = json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        print(text)
    except UnicodeEncodeError:
        fallback_text = json.dumps(payload, ensure_ascii=True, indent=2)
        print(fallback_text)


def run_search(
    *,
    query: str | None = None,
    topic: str | None = None,
    year: int | None = None,
    month: int | None = None,
    project: str | None = None,
    tags: tuple[str, ...] | list[str] | None = None,
    mood: tuple[str, ...] | list[str] | None = None,
    people: tuple[str, ...] | list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    location: str | None = None,
    weather: str | None = None,
    level: int = 3,
    use_index: bool = True,
    semantic: bool = False,
    semantic_weight: float = 1.0,
    fts_weight: float = 1.0,
    explain: bool = False,
    semantic_policy: Literal["fallback", "hybrid"] = "fallback",
    enable_source_tier: bool = False,
    limit: int = 20,
    offset: int = 0,
    compact: bool = False,
    include_events: bool = True,
    source_safe: bool = False,
    entry_kind: tuple[str, ...] | list[str] | None = None,
    has_attachments: bool | None = None,
    also: tuple[str, ...] | list[str] | None = None,
) -> dict:
    """Run the canonical search application function without CLI parsing.

    Direct CLI and transport-neutral callers share this function so the search
    domain envelope, retrieval, presentation, trace, provenance, and tool-call
    logging stay owned by the existing Core implementation.  The closed Host
    Agent channel uses ``source_safe`` to preserve its explicit ``.index``-only
    derived-state authority without changing direct CLI defaults.

    ``compact`` is an opt-in final presentation projection: retrieval, ranking,
    pagination, ``matched_in``, and ``entry_kind`` are unchanged, and the full
    envelope is preserved whenever ``explain`` was requested or ``success`` is
    False (explicit diagnostics are never stripped).
    """
    started = time.perf_counter()
    try:
        normalized_entry_kind = normalize_entry_kind_filter(entry_kind)
        normalized_has_attachments = normalize_has_attachments_filter(has_attachments)
        if offset < 0:
            raise LifeIndexError(
                ErrorCode.INVALID_INPUT,
                f"offset must be >= 0, got {offset}",
                details={"field": "offset", "input": offset},
            )
    except LifeIndexError as exc:
        return exc.to_json()
    if not source_safe:
        ensure_dirs()
    normalized_tags = list(tags) if tags else None
    normalized_mood = list(mood) if mood else None
    normalized_people = list(people) if people else None

    with Trace("search") as trace:
        with trace.step("hierarchical_search"):
            result = hierarchical_search(
                query=query,
                topic=topic,
                project=project,
                tags=normalized_tags,
                mood=normalized_mood,
                people=normalized_people,
                date_from=date_from,
                date_to=date_to,
                location=location,
                weather=weather,
                year=year,
                month=month,
                level=level,
                use_index=use_index,
                semantic=semantic,
                semantic_weight=semantic_weight,
                fts_weight=fts_weight,
                explain=explain,
                semantic_policy=semantic_policy,
                enable_source_tier=enable_source_tier,
                emit_metrics=not source_safe,
                use_metadata_cache=not source_safe,
                derived_index_only=source_safe,
                entry_kind=normalized_entry_kind,
                has_attachments=normalized_has_attachments,
                also=list(also or ()),
            )

    _apply_presentation_layer(result, limit=limit, offset=offset)
    _attach_matched_in(result, query)
    _attach_entry_kind(result, source_safe=source_safe)
    result["_trace"] = trace.to_dict()
    provenance_envelope = build_provenance_envelope(
        source_data=result,
        generator="search",
        params={"query": query, "topic": topic, "level": level},
    )
    result["schema_version"] = provenance_envelope["schema_version"]
    result["provenance"] = provenance_envelope["provenance"]
    # The source-safe typed channel is traced once at its registry/dispatcher
    # boundary, where parameters and result content are deliberately omitted.
    # Direct CLI execution keeps its existing opt-in diagnostic record.
    if not source_safe:
        emit_tool_call_log(
            "search",
            params={
                "query": query,
                "also": list(also) if also else None,
                "topic": topic,
                "project": project,
                "tags": normalized_tags,
                "mood": normalized_mood,
                "people": normalized_people,
                "entry_kind": normalized_entry_kind,
                "has_attachments": normalized_has_attachments,
                "date_from": date_from,
                "date_to": date_to,
                "location": location,
                "weather": weather,
                "year": year,
                "month": month,
                "level": level,
                "semantic": semantic,
                "limit": limit,
                "offset": offset,
            },
            result={
                "total_matches": result.get("total_matches"),
                "total_found": result.get("total_found"),
                "total_available": result.get("total_available"),
                "has_more": result.get("has_more"),
            },
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            success=bool(result.get("success")),
        )
    if include_events:
        _attach_events(result)
    # The compact projection is the last presentation step: it sees the final
    # envelope (after retrieval, ranking, pagination, matched_in, entry_kind,
    # and events) and never runs for a failed result or an explain request.
    if compact and not explain and result.get("success") is not False:
        result = _project_compact_search_result(result)
    return _overview_first(result)


def main() -> None:
    """CLI entry point"""
    parser = argparse.ArgumentParser(
        description="Life Index - Search Journals Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    life-index search --query "重构"
    life-index search --query "回国的航班" --also "回家的飞机" --also "flight home"
    life-index search --query "重构" --level 3
    life-index search --topic work --project Life-Index
    life-index search --date-from 2026-01-01 --date-to 2026-03-04
    life-index search --entry-kind fragment
    life-index search --has-attachments
    life-index search --query "学习笔记" --semantic  # deprecated no-op
        """,
    )

    parser.add_argument(
        "--query",
        help='搜索关键词（支持大写 FTS5 布尔操作符，如 "词A OR 词B OR 词C" 做单次多词联合召回）',
    )
    parser.add_argument(
        "--also",
        action="append",
        default=None,
        help=(
            "同一问题的另一种说法（同义词、口语、别名、另一种语言；可重复传入）；"
            "与 --query 一起搜索，只增加结果，不替换原话"
        ),
    )
    parser.add_argument("--topic", help="按主题过滤 (如 work, learn, life)")
    parser.add_argument("--year", type=int, help="L0 prefilter: restrict to year")
    parser.add_argument(
        "--month", type=int, help="L0 prefilter: restrict to month (requires --year)"
    )
    parser.add_argument("--project", help="按项目过滤")
    parser.add_argument("--tags", help="按标签过滤（逗号分隔多个）")
    parser.add_argument("--mood", help="按心情过滤（逗号分隔多个）")
    parser.add_argument(
        "--people", action="append", default=None, help="按人物过滤（逗号分隔多个，可重复传入）"
    )
    parser.add_argument(
        "--entry-kind",
        dest="entry_kind",
        action="append",
        default=None,
        help="按条目类型过滤：journal 或 fragment（可重复传入或逗号分隔；digest 拒绝）",
    )
    parser.add_argument(
        "--has-attachments",
        dest="has_attachments",
        action="store_true",
        default=False,
        help="仅返回带有至少 1 个本地归档附件（frontmatter 或正文）的条目；不带 --query 可枚举全部有附件条目",
    )
    parser.add_argument("--date-from", dest="date_from", help="开始日期 (YYYY-MM-DD)")
    parser.add_argument("--date-to", dest="date_to", help="结束日期 (YYYY-MM-DD)")
    parser.add_argument("--location", help="按地点过滤")
    parser.add_argument("--weather", help="按天气过滤")
    parser.add_argument(
        "--level",
        type=int,
        choices=[1, 2, 3],
        default=3,
        help="搜索层级：1=索引, 2=元数据, 3=全文检索 (默认: 3)",
    )
    parser.add_argument(
        "--no-index",
        action="store_true",
        help="禁用 FTS 索引（回退到文件扫描，默认启用 FTS）",
    )
    parser.add_argument(
        "--semantic",
        action="store_true",
        help="废弃兼容参数：接受但忽略，行为等同关键词/实体检索",
    )
    parser.add_argument(
        "--no-semantic",
        action="store_true",
        help="废弃兼容参数：接受但忽略，行为等同关键词/实体检索",
    )
    parser.add_argument(
        "--semantic-policy",
        choices=["fallback", "hybrid"],
        default="fallback",
        help="废弃兼容参数：接受 fallback/hybrid 但忽略",
    )
    parser.add_argument(
        "--semantic-weight",
        type=float,
        default=1.0,
        help="废弃兼容参数：接受但忽略",
    )
    parser.add_argument(
        "--fts-weight",
        type=float,
        default=1.0,
        help="废弃兼容参数：接受但忽略",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="返回结果数量限制 (默认: 20; 0 = 全部)",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="结果偏移量（分页起始位置，默认: 0）",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        default=False,
        help=(
            "输出精简投影：只保留本层级的主结果单数组，省略重复层级数组与"
            "完整 metadata 块（默认: 关闭，输出完整信封）"
        ),
    )
    parser.add_argument(
        "--read-top",
        type=int,
        default=0,
        help="读取前 N 条结果的完整正文（默认: 0 不读取）",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="输出搜索评分详情",
    )
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="输出最近搜索行为诊断摘要并退出",
    )
    parser.add_argument(
        "--diagnose-days",
        type=int,
        default=7,
        help="诊断回看天数（默认: 7）",
    )
    parser.add_argument(
        "--enable-source-tier",
        action="store_true",
        help="启用 source-tier 排名加权（默认关闭）",
    )
    add_json_compat_flag(parser)

    args = parse_args(parser)

    if args.diagnose:
        ensure_dirs()
        diagnose_search = import_module("tools.lib.search_diagnose").diagnose_search
        _emit_json(diagnose_search(days=args.diagnose_days), include_events=False)
        sys.exit(0)

    # 解析列表参数（支持全角逗号）
    tags = (
        [t.strip() for t in args.tags.replace("，", ",").split(",") if t.strip()]
        if args.tags
        else None
    )
    mood = (
        [m.strip() for m in args.mood.replace("，", ",").split(",") if m.strip()]
        if args.mood
        else None
    )
    people = (
        [p.strip() for item in args.people for p in item.replace("，", ",").split(",") if p.strip()]
        if args.people
        else None
    )

    result = run_search(
        query=args.query,
        also=args.also,
        topic=args.topic,
        project=args.project,
        tags=tags,
        mood=mood,
        people=people,
        entry_kind=args.entry_kind,
        has_attachments=True if args.has_attachments else None,
        date_from=args.date_from,
        date_to=args.date_to,
        location=args.location,
        weather=args.weather,
        year=args.year,
        month=args.month,
        level=args.level,
        use_index=not args.no_index,
        semantic=args.semantic and not args.no_semantic,
        semantic_weight=args.semantic_weight,
        fts_weight=args.fts_weight,
        explain=args.explain,
        semantic_policy=args.semantic_policy,
        enable_source_tier=args.enable_source_tier,
        limit=args.limit,
        offset=args.offset or 0,
        # An explicitly active --read-top re-reads full bodies (and attaches
        # full_content/notes) from the full envelope, so it always gets the
        # full output instead of the compact projection. --diagnose exits
        # before run_search and never reaches this call.
        compact=args.compact and args.read_top < 1,
    )

    # Task 1.2.3: Read full content for top N results
    if args.read_top > 0 and result.get("success") and result.get("merged_results"):
        from pathlib import Path
        from ..lib.fragment_notes import split_fragment_notes
        from ..lib.frontmatter import parse_frontmatter
        from ..lib.paths import get_journals_dir

        _journals_dir = get_journals_dir()

        top_n = min(args.read_top, len(result["merged_results"]))
        for i in range(top_n):
            item = result["merged_results"][i]
            path = item.get("path", "")

            if path:
                # Construct full path
                if path.startswith("Journals/"):
                    full_path = _journals_dir.parent / path
                else:
                    full_path = Path(path)

                # Read full content
                try:
                    if full_path.exists():
                        content = full_path.read_text(encoding="utf-8")
                        # Extract body (after frontmatter) through the public
                        # reader; `full_content` is the original text and notes
                        # are returned separately, as in `journal get`.
                        metadata, body = parse_frontmatter(content)
                        notes_split = split_fragment_notes(metadata, body)
                        item["full_content"] = notes_split.original_text
                        item["notes"] = [note.to_dict() for note in notes_split.notes]
                        if notes_split.malformed:
                            item["notes_malformed"] = True
                    else:
                        item["full_content"] = None
                except Exception as e:
                    item["full_content"] = None
                    item["read_error"] = str(e)

    _emit_json(result, include_events=False)

    sys.exit(0 if result.get("success") else 1)


if __name__ == "__main__":
    main()
