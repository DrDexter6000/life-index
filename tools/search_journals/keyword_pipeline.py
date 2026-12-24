#!/usr/bin/env python3
"""
Life Index - Keyword Search Pipeline
关键词搜索管道: L2 → L3（level 3 的合并结果不再读取 by-topic 索引页）

从 core.py 提取的 pipeline_keyword() 函数。
"""

import inspect
import logging
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..lib import chinese_tokenizer
from ..lib.chinese_tokenizer import is_cjk
from ..lib.fts_search import (
    MAX_FTS_MATCH_QUERY_CHARS,
    MAX_FTS_MATCH_QUERY_TOKENS,
    bound_fts_query,
    clear_last_fts_error,
    get_last_fts_error,
)
from ..lib.paths import get_user_data_dir, get_journals_dir
from ..lib.path_contract import merge_journal_path_fields
from ..lib.search_constants import (
    FTS_FALLBACK_THRESHOLD,
    FTS_MAX_RETRIEVAL_BOUND,
    FTS_MIN_RELEVANCE,
    FTS_WORD_BOUNDARY,
)

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()

from .confidence import classify_confidence
from .l2_metadata import search_l2_metadata
from .l3_content import search_l3_content
from .query_terms import build_plain_query, query_words, smallest_words
from .utils import annotate_kind_and_display_label

# 导入 logger
try:
    from ..lib.logger import get_logger

    logger = get_logger("search_journals")
except ImportError:
    logger = logging.getLogger("search_journals")


KeywordPipelineResult = tuple[
    list[dict[str, Any]],  # l1_results
    list[dict[str, Any]],  # l2_results
    list[dict[str, Any]],  # l3_results
    bool,  # l2_truncated
    int,  # l2_total_available
    dict[str, float],  # perf
]

_FTS_LITERAL_QUOTE_TOKENS = {
    "content",
    "date",
    "file_hash",
    "index",
    "location",
    "modified_time",
    "mood",
    "path",
    "people",
    "project",
    "tags",
    "title",
    "title_segmented",
    "topic",
    "weather",
}
_FTS_BOOLEAN_OPERATORS = {"AND", "OR", "NOT"}


@dataclass
class _FtsToken:
    kind: str  # LPAREN, RPAREN, OP, PHRASE, TERM
    text: str


@dataclass
class _FtsGroupNode:
    items: list[Any] = field(default_factory=list)


def _has_explicit_fts_operator(query: str) -> bool:
    """Return whether query already contains explicit FTS boolean operators.

    Only UPPER-CASE AND/OR/NOT are treated as FTS operators.  Natural-language
    usage like "how and why" should NOT be intercepted (B-2).
    """
    return bool(re.search(r"\b(AND|OR|NOT)\b", query))


def _needs_fts_quoting(text: str) -> bool:
    """Whether a literal term needs FTS5 double-quote protection."""
    if not text:
        return False
    if text.upper() in _FTS_BOOLEAN_OPERATORS or text.upper() == "NEAR":
        return True
    if text.lower() in _FTS_LITERAL_QUOTE_TOKENS:
        return True
    # Any whitespace, ASCII/CJK punctuation, underscore, etc. is not a safe
    # FTS5 bareword.  Quoting it turns it into a literal token/phrase.
    return any(not ch.isalnum() for ch in text)


def _quote_fts_literal(term: str) -> str:
    """Safely render one literal term for FTS5.

    Multi-word terms and terms containing FTS5 punctuation are wrapped in
    double quotes with embedded quotes doubled (``"`` -> ``""``).
    """
    text = str(term)
    if not text:
        return text
    if not _needs_fts_quoting(text):
        return text
    escaped = text.replace('"', '""')
    return f'"{escaped}"'


def _is_quoted_phrase(token: str) -> bool:
    """Whether token is already one complete FTS5 quoted phrase."""
    if len(token) < 2 or token[0] != '"' or token[-1] != '"':
        return False
    i = 1
    while i < len(token) - 1:
        if token[i] == '"':
            if i + 1 < len(token) - 1 and token[i + 1] == '"':
                i += 2
                continue
            return False
        i += 1
    return True


def _unquote_fts_phrase(token: str) -> str:
    if _is_quoted_phrase(token):
        return token[1:-1].replace('""', '"')
    return token


def _quote_fts_token(token: str) -> str:
    """Quote a literal token if it contains characters FTS5 treats as syntax.

    FTS5 interprets punctuation and some bare words as query syntax. A query
    like ``2026-01-28`` becomes ``2026 NOT 01 NOT 28``, producing
    ``no such column: 01``; ``2.0`` similarly errors near ``.``. Wrapping the
    token in double quotes forces FTS5 to treat it as a literal phrase.
    Existing quoted phrases are preserved as already-escaped literals.
    """
    if not token:
        return token
    stripped = token.strip()
    if not stripped:
        return token
    if _is_quoted_phrase(stripped):
        return stripped
    return _quote_fts_literal(stripped)


def _lex_fts_query(query: str) -> list[_FtsToken]:
    """Tokenize an FTS5 expression while respecting quoted phrases."""
    text = str(query)
    tokens: list[_FtsToken] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(_FtsToken("LPAREN", "("))
            i += 1
            continue
        if ch == ")":
            tokens.append(_FtsToken("RPAREN", ")"))
            i += 1
            continue
        if ch == '"':
            j = i + 1
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            tokens.append(_FtsToken("PHRASE", text[i:j]))
            i = j
            continue
        j = i
        while j < n and not text[j].isspace() and text[j] not in '()"':
            j += 1
        word = text[i:j]
        kind = "OP" if word in _FTS_BOOLEAN_OPERATORS else "TERM"
        tokens.append(_FtsToken(kind, word))
        i = j
    return tokens


def _parse_fts_token_tree(tokens: list[_FtsToken]) -> list[Any]:
    root: list[Any] = []
    stack: list[list[Any]] = [root]
    for token in tokens:
        if token.kind == "LPAREN":
            group = _FtsGroupNode()
            stack[-1].append(group)
            stack.append(group.items)
        elif token.kind == "RPAREN":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].append(token)
    return root


def _flatten_fts_tree(items: list[Any]) -> list[_FtsToken]:
    tokens: list[_FtsToken] = []
    for item in items:
        if isinstance(item, _FtsGroupNode):
            tokens.append(_FtsToken("LPAREN", "("))
            tokens.extend(_flatten_fts_tree(item.items))
            tokens.append(_FtsToken("RPAREN", ")"))
        else:
            tokens.append(item)
    return tokens


def _serialize_fts_tokens(tokens: list[_FtsToken]) -> str:
    parts: list[str] = []
    prev_kind: str | None = None
    for token in tokens:
        if token.kind == "RPAREN":
            parts.append(token.text)
        elif token.kind == "LPAREN":
            if prev_kind is not None and prev_kind != "LPAREN":
                parts.append(" ")
            parts.append(token.text)
        else:
            if prev_kind is not None and prev_kind != "LPAREN":
                parts.append(" ")
            parts.append(token.text)
        prev_kind = token.kind
    return "".join(parts).strip()


def _is_op_item(item: Any) -> bool:
    return isinstance(item, _FtsToken) and item.kind == "OP"


def _collapse_or_operand(segment: list[Any]) -> list[Any]:
    """Collapse whitespace-separated words in an OR operand into one phrase."""
    if not segment:
        return []
    if not all(isinstance(item, _FtsToken) and item.kind in ("TERM", "PHRASE") for item in segment):
        return segment
    if len(segment) == 1:
        return segment
    raw_parts = [
        _unquote_fts_phrase(item.text) if item.kind == "PHRASE" else item.text for item in segment
    ]
    combined = " ".join(raw_parts)
    quoted = _quote_fts_literal(combined)
    kind = "PHRASE" if _is_quoted_phrase(quoted) else "TERM"
    return [_FtsToken(kind, quoted)]


def _process_group_items(group: _FtsGroupNode) -> None:
    """Quote literals and preserve multi-word alias phrases inside a group."""
    processed: list[Any] = []
    for item in group.items:
        if isinstance(item, _FtsGroupNode):
            _process_group_items(item)
            processed.append(item)
        elif item.kind in ("OP", "PHRASE"):
            processed.append(item)
        else:
            quoted = _quote_fts_token(item.text)
            kind = "PHRASE" if _is_quoted_phrase(quoted) else "TERM"
            processed.append(_FtsToken(kind, quoted))

    has_or = any(
        isinstance(item, _FtsToken) and item.kind == "OP" and item.text == "OR"
        for item in processed
    )
    has_and_or_not = any(
        isinstance(item, _FtsToken) and item.kind == "OP" and item.text in ("AND", "NOT")
        for item in processed
    )
    if not has_or or has_and_or_not:
        group.items = processed
        return

    segments: list[list[Any]] = [[]]
    for item in processed:
        if isinstance(item, _FtsToken) and item.kind == "OP" and item.text == "OR":
            segments.append([])
        else:
            segments[-1].append(item)
    reassembled: list[Any] = []
    for index, segment in enumerate(segments):
        if index > 0:
            reassembled.append(_FtsToken("OP", "OR"))
        reassembled.extend(_collapse_or_operand(segment))
    group.items = reassembled


def _clean_tree_items(items: list[Any]) -> list[Any]:
    """Drop emptied fragments and dangling/doubled operators in a tree level."""
    cleaned: list[Any] = []
    for item in items:
        if isinstance(item, _FtsGroupNode):
            item.items = _clean_tree_items(item.items)
            if not item.items:
                continue
            cleaned.append(item)
            continue
        if _is_op_item(item):
            if not cleaned or _is_op_item(cleaned[-1]):
                continue
            cleaned.append(item)
        else:
            cleaned.append(item)
    while cleaned and _is_op_item(cleaned[-1]):
        cleaned.pop()
    while cleaned and _is_op_item(cleaned[0]):
        cleaned.pop(0)
    return cleaned


def _insert_explicit_and(tokens: list[_FtsToken]) -> list[_FtsToken]:
    """Insert explicit AND between adjacent whitespace-separated operands."""
    result: list[_FtsToken] = []
    for token in tokens:
        if result:
            prev = result[-1]
            prev_is_operand_end = prev.kind not in ("LPAREN", "OP")
            current_is_operand_start = token.kind not in ("RPAREN", "OP")
            if prev_is_operand_end and current_is_operand_start:
                result.append(_FtsToken("OP", "AND"))
        result.append(token)
    return result


def _enforce_fts_budget(query: str) -> str:
    """Apply the shared FTS token/char budget at clause/alias-group level."""
    if not query:
        return query
    return bound_fts_query(
        query,
        max_tokens=MAX_FTS_MATCH_QUERY_TOKENS,
        max_chars=MAX_FTS_MATCH_QUERY_CHARS,
    )


def _sanitize_fts_expression(query: str) -> str:
    """Quote unsafe literal terms while preserving explicit boolean structure."""
    tokens = _lex_fts_query(query)
    processed: list[_FtsToken] = []
    for token in tokens:
        if token.kind in ("LPAREN", "RPAREN", "OP", "PHRASE"):
            processed.append(token)
        else:
            quoted = _quote_fts_token(token.text)
            kind = "PHRASE" if _is_quoted_phrase(quoted) else "TERM"
            processed.append(_FtsToken(kind, quoted))
    return _serialize_fts_tokens(processed)


def _structured_query(query: str) -> str:
    """An expression with explicit operators, its literals quoted.

    Adjacent operands mean AND. Entity names stay whole inside their OR group.
    """
    tree: list[Any] = []
    for item in _parse_fts_token_tree(_lex_fts_query(query)):
        if isinstance(item, _FtsGroupNode):
            _process_group_items(item)
        elif item.kind == "TERM":
            quoted = _quote_fts_token(item.text)
            item = _FtsToken("PHRASE" if _is_quoted_phrase(quoted) else "TERM", quoted)
        tree.append(item)
    tokens = _insert_explicit_and(_flatten_fts_tree(_clean_tree_items(tree)))
    return _serialize_fts_tokens(tokens)


def _count_distinct_token_hits(text: str, tokens: Iterable[str]) -> int:
    """Count how many distinct tokens appear in the text (case-insensitive).

    A word of an alphabet counts from its beginning: "port" is not in "support".
    """
    text_lower = text.replace(FTS_WORD_BOUNDARY, "").lower()
    return sum(
        (
            token in text_lower
            if is_cjk(token[0])
            else re.search(rf"(?<![^\W_\u3400-\u9fff]){re.escape(token)}", text_lower) is not None
        )
        for token in {token.lower() for token in tokens}
    )


def _l3_item_identity(item: dict[str, Any]) -> str:
    """Stable identity of an L3 candidate for cross-stage dedup accounting."""
    return str(item.get("journal_route_path") or item.get("path") or "")


_FTS_MARK_TAGS = ("<mark>", "</mark>")


def _compact_literal_text(text: str) -> str:
    """Lower-case text without snippet marks, whitespace or punctuation.

    Whitespace includes the index's U+001F word boundary (and the spaces of an
    older index), so the raw query can be compared with the raw text however
    each side was tokenized; punctuation is dropped so that words written as
    ``甲：《乙》`` literally contain the query ``甲乙``.
    """
    for tag in _FTS_MARK_TAGS:
        text = text.replace(tag, "")
    text = text.lower()
    # Per distinct character: a body repeats few of them, and this runs for
    # every candidate of a query.
    for char in set(text):
        if char.isspace() or unicodedata.category(char).startswith("P"):
            text = text.replace(char, "")
    return text


def _contains_literal_query(haystack: str, query: str) -> bool:
    """Whether the text contains the whole query, punctuation and spaces aside."""
    form = _compact_literal_text(query)
    text = haystack.lower()
    # A punctuation-only query compacts to "", which every text contains.
    # Compacting only removes characters, so a character missing from the text
    # answers without the per-character pass over the whole body.
    if not form or not all(char in text for char in form):
        return False
    return form in _compact_literal_text(haystack)


def _match_level_text(item: dict[str, Any], body: str | None) -> str:
    """Everything the caller can see the query words in: text plus metadata."""
    metadata = item.get("metadata")
    fields = {**(metadata if isinstance(metadata, dict) else {}), **item}
    parts = [item.get("snippet", "") if body is None else body]
    for name in ("title", "abstract", "tags", "topic", "project", "people", "location"):
        value = fields.get(name)
        parts.extend(value if isinstance(value, list) else [value])
    # NUL survives compaction, so neighbouring fields never form a "literal" hit.
    return "\0".join(str(part) for part in parts if part)


def _annotate_match_levels(
    query: str,
    l2_results: list[dict[str, Any]],
    l3_results: list[dict[str, Any]],
    bodies: dict[str, str],
    wordings: Sequence[str] = (),
) -> None:
    """Attach ``match_level`` to every candidate of a multi-word plain query.

    ``literal`` contains the whole query, ``all_terms`` contains every
    non-stopword term, ``partial`` contains only some. It explains a result; it
    never removes one (CHARTER §1.11). Queries with explicit operators or quotes
    state their own matching rule and are left alone.

    The level is always judged by the user's own words. The caller's other
    ``wordings`` are guesses about them: they bring in entries, and
    ``matched_wordings`` names the ones an entry answers in full, but they never
    lift an entry above one that contains what the user said.
    """
    if '"' in query:
        return
    terms = {text: smallest_words(query_words(text)) for text in (query, *wordings)}
    if len(terms[query]) < 2 and not wordings:
        return

    # An entry can surface through both layers: judge it once, by everything
    # known about it.
    texts: dict[str, str] = {}
    for item in [*l2_results, *l3_results]:
        key = _l3_item_identity(item)
        text = _match_level_text(item, bodies.get(key))
        texts[key] = f"{texts[key]}\0{text}" if key in texts else text

    judged: dict[str, tuple[str, float, list[str]]] = {}
    for key, text in texts.items():
        shares = {
            wording: (
                1.0
                if _contains_literal_query(text, wording)
                else _count_distinct_token_hits(text, words) / (len(words) or 1)
            )
            for wording, words in terms.items()
        }
        level = "all_terms" if shares[query] == 1 else "partial"
        if level == "all_terms" and _contains_literal_query(text, query):
            level = "literal"
        answered = [wording for wording, share in shares.items() if share == 1]
        judged[key] = (level, max(shares.values()), answered)
    for item in [*l2_results, *l3_results]:
        level, share, matched = judged[_l3_item_identity(item)]
        item["match_level"] = level
        item["confidence"] = classify_confidence(level, share)
        if wordings:
            item["matched_wordings"] = matched


def run_keyword_pipeline(
    *,
    query: str | None = None,
    topic: str | None = None,
    project: str | None = None,
    tags: list[str] | None = None,
    mood: list[str] | None = None,
    people: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    location: str | None = None,
    weather: str | None = None,
    use_index: bool = True,
    fts_min_relevance: int = FTS_MIN_RELEVANCE,
    candidate_paths: set[str] | None = None,
    fallback_query: str | None = None,
    also_terms: Sequence[str] = (),
    wordings: Sequence[str] = (),
    use_metadata_cache: bool = True,
    index_signature_current: bool | None = None,
    entry_kind: list[str] | None = None,
) -> KeywordPipelineResult:
    """
    关键词搜索管道: L1 索引 → L2 元数据 → L3 FTS5 内容

    Args:
        query: 搜索关键词
        topic: 按主题过滤
        project: 按项目过滤
        tags: 按标签过滤
        mood: 按心情过滤
        people: 按人物过滤
        date_from: 起始日期
        date_to: 结束日期
        location: 按地点过滤
        weather: 按天气过滤
        use_index: 是否使用 FTS 索引加速
        fts_min_relevance: FTS 最低相关性阈值
        fallback_query: 用户的原始问句（纠错、展开之前）；它的词总会被搜索
        also_terms: 按原文一并搜索的其他名称（已识别实体的别名）
        wordings: 宿主给出的同一问题的其他说法；与原话一起搜索，不替换原话
        index_signature_current: 搜索 preflight 的签名检查结论；``None`` 时
            本函数自行做一次只读签名检查

    Returns:
        (l1_results, l2_results, l3_results, l2_truncated, l2_total_available, perf)
    """
    perf: dict[str, float] = {}
    normalize_query = getattr(chinese_tokenizer, "normalize_query")
    normalized_query = normalize_query(query) if query is not None else None
    normalized_fallback_query = (
        normalize_query(fallback_query) if fallback_query is not None else None
    )
    wordings = list(dict.fromkeys(filter(None, map(normalize_query, wordings))))
    l3_fallback_scan_query = normalized_fallback_query or normalized_query
    # The file scan looks for the same terms as the index query, so a search
    # without a usable index finds the same entries.
    l3_alternate_scan_query: str | None = None
    has_effective_query = bool(normalized_query)
    has_other_filters = any(
        value
        for value in (
            topic,
            project,
            tags,
            mood,
            people,
            date_from,
            date_to,
            location,
            weather,
            entry_kind,
        )
    )

    if not has_effective_query and not has_other_filters:
        perf["l1_time_ms"] = 0.0
        perf["l2_time_ms"] = 0.0
        perf["l3_time_ms"] = 0.0
        logger.info("[SearchPerf] L1 index: 0 results, 0.0ms")
        logger.info("[SearchPerf] L2 metadata: 0 results, 0.0ms")
        logger.info("[SearchPerf] L3 content: 0 results, 0.0ms")
        return ([], [], [], False, 0, perf)

    def _normalize_path(path_value: str) -> str:
        return str(Path(path_value).resolve()).replace("\\", "/")

    def _filter_candidate_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if candidate_paths is None:
            return items
        filtered: list[dict[str, Any]] = []
        for item in items:
            path_value = item.get("path") or item.get("journal_route_path") or item.get("rel_path")
            if path_value and _normalize_path(str(path_value)) in candidate_paths:
                filtered.append(item)
        return filtered

    def _scan_l3_content() -> list[dict[str, Any]]:
        scan_paths = sorted(candidate_paths) if candidate_paths is not None else None
        if l3_alternate_scan_query:
            supports_alternate = False
            try:
                parameters = inspect.signature(search_l3_content).parameters.values()
                supports_alternate = any(
                    parameter.name == "alternate_query"
                    or parameter.kind == inspect.Parameter.VAR_KEYWORD
                    for parameter in parameters
                )
            except (TypeError, ValueError):
                supports_alternate = False
            if supports_alternate:
                return search_l3_content(
                    l3_fallback_scan_query or "",
                    scan_paths,
                    alternate_query=l3_alternate_scan_query,
                )
        return search_l3_content(l3_fallback_scan_query or "", scan_paths)

    # Level-3 results are merged results: every entry is admitted through the
    # L0 candidate set and the query/metadata filters. The legacy by-topic
    # index page is not consulted here — a page line could only add an entry
    # that never passed those filters (it has no remaining purpose in a
    # level-3 search; standalone --level 1 still reports the index pages).
    perf["l1_time_ms"] = 0.0
    l1_results: list[dict] = []
    logger.info("[SearchPerf] L1 index: 0 results, 0.0ms")

    # L2: 元数据过滤
    l2_start = time.time()
    l2_kwargs: dict[str, Any] = {
        "date_from": date_from,
        "date_to": date_to,
        "location": location,
        "weather": weather,
        "topic": topic,
        "project": project,
        "tags": tags,
        "mood": mood,
        "people": people,
        "query": normalized_query if has_effective_query else None,
    }
    if entry_kind:
        l2_kwargs["entry_kind"] = entry_kind
    if not use_metadata_cache:
        l2_kwargs["use_cache"] = False
    l2_response = search_l2_metadata(
        **l2_kwargs,
    )
    l2_results = l2_response["results"]
    l2_results = _filter_candidate_items(l2_results)
    # The source-cap facts describe the UPSTREAM L2 source, not the post-filter
    # window: overwriting total_available with the candidate-filtered count
    # would erase a real retrieval cap from the coverage signal.
    l2_truncated = l2_response.get("truncated", False)
    l2_total_available = l2_response.get("total_available", 0)
    perf["l2_time_ms"] = round((time.time() - l2_start) * 1000, 2)
    logger.info(f"[SearchPerf] L2 metadata: {len(l2_results)} results, {perf['l2_time_ms']}ms")

    # L3: FTS5 内容搜索
    l3_start = time.time()
    l3_results: list[dict] = []
    indexed_bodies: dict[str, str] = {}

    if has_effective_query and normalized_query:
        structured = _has_explicit_fts_operator(normalized_query)
        if structured:
            wanted = _structured_query(normalized_query)
            fts_query = _enforce_fts_budget(wanted)
            dropped_terms = len(_lex_fts_query(wanted)) - len(_lex_fts_query(fts_query))
            if wordings:
                other, dropped_too = build_plain_query(" ".join(wordings))
                fts_query, dropped_terms = f"({fts_query}) OR {other}", dropped_terms + dropped_too
        else:
            asked = " ".join(
                q for q in (normalized_fallback_query, normalized_query, *wordings) if q
            )
            fts_query, dropped_terms = build_plain_query(asked, also_terms)
        l3_alternate_scan_query = fts_query or None
        if dropped_terms:
            perf["query_terms_dropped"] = float(dropped_terms)

        # 尝试使用 FTS 索引（如果可用且启用）
        if use_index:
            try:
                from ..lib.search_index import search_fts

                clear_last_fts_error()
                # Phase 1 (CHARTER §1.11): retrieve the FULL admitted candidate
                # set (limit=0 → no SQL cap) with min_relevance=0 so the FTS
                # layer does not drop low-relevance token-matches via a dynamic
                # threshold. The explicit ``fts_min_relevance`` threshold is
                # applied (and counted) AFTER retrieval, below, making this
                # pipeline the single threshold authority.
                # Filters are applied below, so that what they leave out can be
                # counted and reported.
                fts_results = search_fts(fts_query, limit=0, min_relevance=0)
                fts_error = get_last_fts_error()
                if fts_error:
                    perf["fts_error"] = 1.0
                    logger.error(
                        "FTS query failed (SQLite/schema error); falling back to content scan: %s",
                        fts_error,
                    )

                if fts_results:
                    user_data_dir, journals_dir = get_user_data_dir(), get_journals_dir()
                    l3_results = [
                        {
                            "date": r["date"],
                            "title": r["title"],
                            "snippet": r.get("snippet", ""),
                            "match_count": 1,
                            "source": "fts_index",
                            "relevance": r.get("relevance", 50),
                            # 元数据字段
                            "location": r.get("location", ""),
                            "weather": r.get("weather", ""),
                            "topic": r.get("topic", []),
                            "project": r.get("project", ""),
                            "tags": r.get("tags", []),
                            "mood": r.get("mood", []),
                            "people": r.get("people", []),
                            **merge_journal_path_fields(
                                {},
                                user_data_dir / r["path"],
                                journals_dir=journals_dir,
                                user_data_dir=user_data_dir,
                            ),
                        }
                        for r in fts_results
                    ]
                    indexed_bodies = {
                        _l3_item_identity(item): row["_indexed_content"]
                        for item, row in zip(l3_results, fts_results)
                        if "_indexed_content" in row
                    }

                    # When FTS recall is suspiciously low, supplement with full-corpus
                    # content scan so body-only matches are not missed due to stale or
                    # incomplete index coverage. The stale test is the per-fragment
                    # signature check — the same rule the search preflight uses, never a
                    # timestamp comparison.
                    if normalized_query and len(l3_results) < FTS_FALLBACK_THRESHOLD:
                        if index_signature_current is None:
                            from ..lib.fs_consistency import index_is_current

                            should_fallback = not index_is_current()
                            _index_state_source = "signature_check"
                        else:
                            should_fallback = not index_signature_current
                            _index_state_source = "preflight"

                        if should_fallback:
                            fallback_l3_results = _scan_l3_content()
                            seen_paths = {
                                str(item.get("journal_route_path") or item.get("path") or "")
                                for item in l3_results
                            }
                            for item in fallback_l3_results:
                                key = str(item.get("journal_route_path") or item.get("path") or "")
                                if key and key not in seen_paths:
                                    l3_results.append(item)
                                    seen_paths.add(key)
                            logger.debug(
                                "L3 fallback triggered (index not signature-current, source=%s)",
                                _index_state_source,
                            )
                        else:
                            logger.debug(
                                "L3 fallback skipped (index signature-current, %d FTS results "
                                "authoritative)",
                                len(l3_results),
                            )
                    logger.debug(f"FTS found {len(l3_results)} results")
            except (ImportError, OSError, sqlite3.Error) as e:
                perf["fts_error"] = 1.0
                logger.error("FTS search exception; falling back to content scan: %s", e)

        matched_anywhere = len(l3_results)
        l3_results = _filter_candidate_items(l3_results)
        if candidate_paths is not None and use_index and not perf.get("fts_error"):
            perf["matches_outside_filters"] = matched_anywhere - len(l3_results)

        # The index covers every metadata field too, so once it is known to be
        # current a metadata row it did not return is no match (the L2 filter
        # knows neither operators nor stop words).
        if use_index and (structured or index_signature_current) and not perf.get("fts_error"):
            matched = {_l3_item_identity(item) for item in l3_results}
            l2_results = [r for r in l2_results if _l3_item_identity(r) in matched]

        # FTS rows carry no body: kind comes from the file name and the label
        # from the metadata cache by path (file-name fallback). Items whose
        # producer already attached both fields are skipped.
        annotate_kind_and_display_label(l3_results)
        # Without a usable, current index the files themselves are searched. A
        # current index covers every character, so its "nothing" is an answer.
        if not l3_results and not (
            use_index and index_signature_current and not perf.get("fts_error")
        ):
            # IMPORTANT: when FTS is unavailable, fallback must search full corpus.
            # Restricting to L2-filtered candidates causes body-only keyword matches
            # (e.g. names appearing only in content) to be lost before L3 sees them.
            l3_results = _scan_l3_content()
            logger.debug(f"File scan found {len(l3_results)} results")

        if not structured:
            _annotate_match_levels(
                normalized_fallback_query or normalized_query,
                l2_results,
                l3_results,
                indexed_bodies,
                wordings,
            )

    # Phase 1: high-cardinality fail-closed backstop. With full materialization
    # FTS_LIMIT no longer caps retrieval; a pathologically large observed set
    # must fail CLOSED rather than return a truncated subset that could be
    # mistaken for the complete set. Rather than a bare RuntimeError, this raises
    # a structured LifeIndexError (E0301 + details.reason=retrieval_resource_bound)
    # which the search entry point converts into the standard machine-readable
    # error envelope. See ADR-014 / FTS_MAX_RETRIEVAL_BOUND.
    if len(l3_results) > FTS_MAX_RETRIEVAL_BOUND:
        from ..lib.errors import ErrorCode, LifeIndexError

        raise LifeIndexError(
            ErrorCode.SEARCH_FAILED,
            "Retrieval refused: observed candidate set exceeded the safety bound.",
            details={
                "reason": "retrieval_resource_bound",
                "observed": len(l3_results),
                "bound": int(FTS_MAX_RETRIEVAL_BOUND),
            },
        )

    # Phase 1: explicit threshold authority. Apply ``fts_min_relevance`` AFTER
    # retrieval and COUNT the otherwise-matching candidates it drops, so the
    # coverage layer can mark the retrieval partial only when an exclusion
    # actually happened. A threshold of 0 (default token-match threshold) admits
    # everything and records no exclusion.
    if fts_min_relevance and fts_min_relevance > 0:
        kept: list[dict[str, Any]] = []
        excluded = 0
        for item in l3_results:
            if int(item.get("relevance", 0) or 0) >= fts_min_relevance:
                kept.append(item)
            else:
                excluded += 1
        if excluded:
            l3_results = kept
            perf["fts_threshold_excluded"] = float(excluded)
            perf["fts_threshold"] = float(fts_min_relevance)
            logger.debug(
                "FTS explicit threshold %d excluded %d of %d L3 candidates",
                fts_min_relevance,
                excluded,
                excluded + len(kept),
            )

    perf["l3_time_ms"] = round((time.time() - l3_start) * 1000, 2)
    logger.info(f"[SearchPerf] L3 content: {len(l3_results)} results, {perf['l3_time_ms']}ms")

    return (
        l1_results,
        l2_results,
        l3_results,
        l2_truncated,
        l2_total_available,
        perf,
    )
