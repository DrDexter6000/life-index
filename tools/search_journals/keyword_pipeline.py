#!/usr/bin/env python3
"""
Life Index - Keyword Search Pipeline
关键词搜索管道: L2 → L3（level 3 的合并结果不再读取 by-topic 索引页）

从 core.py 提取的 pipeline_keyword() 函数。
"""

import inspect
import logging
import math
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..lib import chinese_tokenizer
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
    KEYWORD_TOKEN_HIT_RATIO,
)

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()

from .l2_metadata import search_l2_metadata
from .l3_content import search_l3_content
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


def _quote_fts_boolean_group_literals(group: str) -> str:
    """Quote unsafe literal tokens inside a parenthesized FTS group."""
    if not (group.startswith("(") and group.endswith(")")):
        return group
    tokens = _lex_fts_query(group)
    tree = _parse_fts_token_tree(tokens)
    for item in tree:
        if isinstance(item, _FtsGroupNode):
            _process_group_items(item)
    cleaned = _clean_tree_items(tree)
    return _serialize_fts_tokens(_flatten_fts_tree(cleaned))


def _split_entity_expanded_query(query: str) -> list[str]:
    """Split an entity-expanded query into structural fragments.

    Preserves FTS operators (AND, OR, NOT), quoted phrases and parenthesized
    groups as single fragments.

    Example:
        "在 AND (重庆 OR Chongqing OR 山城) AND 发生过的事"
        → ["在", "AND", "(重庆 OR Chongqing OR 山城)", "AND", "发生过的事"]
    """
    tokens = _lex_fts_query(query)
    fragments: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.kind == "LPAREN":
            depth = 1
            group_tokens = [token]
            i += 1
            while i < len(tokens) and depth > 0:
                current = tokens[i]
                group_tokens.append(current)
                if current.kind == "LPAREN":
                    depth += 1
                elif current.kind == "RPAREN":
                    depth -= 1
                i += 1
            fragments.append(_serialize_fts_tokens(group_tokens))
            continue
        fragments.append(token.text)
        i += 1
    return [fragment for fragment in fragments if fragment]


def _segment_entity_expanded_query(query: str) -> tuple[str, bool]:
    """Segment an entity-expanded query: segment non-operator Chinese fragments.

    Splits the query structurally (operators, parenthesized OR groups, quoted
    phrases) and non-operator Chinese text, segments only the Chinese text
    with jieba, then reassembles with explicit AND boundaries and original
    operator structure preserved.

    Returns:
        (reassembled_query, was_segmented) — was_segmented is always False
        because the query contains explicit AND/OR operators and must pass
        through _build_fts_queries() via the operator-passthrough path,
        not the OR-join path that would destroy boolean structure.
    """
    tokens = _lex_fts_query(query)
    tree = _parse_fts_token_tree(tokens)
    segment_for_fts = getattr(chinese_tokenizer, "segment_for_fts")

    processed: list[Any] = []
    for item in tree:
        if isinstance(item, _FtsGroupNode):
            _process_group_items(item)
            processed.append(item)
            continue
        if item.kind in ("OP", "PHRASE"):
            processed.append(item)
            continue

        frag = item.text
        has_cjk = any(0x4E00 <= ord(c) <= 0x9FFF or 0x3400 <= ord(c) <= 0x4DBF for c in frag)
        if has_cjk:
            segmented = segment_for_fts(frag, mode="query").strip()
            if segmented:
                for sub_token in segmented.split():
                    quoted = _quote_fts_token(sub_token)
                    kind = "PHRASE" if _is_quoted_phrase(quoted) else "TERM"
                    processed.append(_FtsToken(kind, quoted))
        else:
            quoted = _quote_fts_token(frag)
            kind = "PHRASE" if _is_quoted_phrase(quoted) else "TERM"
            processed.append(_FtsToken(kind, quoted))

    cleaned = _clean_tree_items(processed)
    flat_tokens = _flatten_fts_tree(cleaned)
    flat_tokens = _insert_explicit_and(flat_tokens)
    result = _serialize_fts_tokens(flat_tokens)
    return _enforce_fts_budget(result), False


def _segment_query_for_fts(query: str, *, entity_expanded: bool = False) -> tuple[str, bool]:
    """Segment Chinese text in a query for FTS5 matching.

    Handles: pure Chinese, pure English, mixed, FTS operators, and quoted phrases.
    - Quoted phrases are preserved (not segmented)
    - FTS operators (AND/OR/NOT) are preserved
    - Unquoted Chinese text is segmented in query mode (with stopword filtering)

    R2-A3: When entity_expanded=True, the query comes from entity graph expansion
    and contains system-injected AND/OR operators. Instead of bypassing segmentation
    entirely, segment only the non-operator Chinese fragments while preserving the
    boolean structure.

    Returns:
        Tuple of (segmented_query, was_segmented).  When was_segmented is True,
        _build_fts_queries should use OR-based matching for better recall on
        Chinese natural-language tokens.
    """
    if not query or not query.strip():
        return query, False

    # R2-A3: Entity-expanded queries need targeted segmentation, not bypass.
    # A single-term expansion is ``(Primary)`` with no AND/OR operator but is
    # still a structured FTS group, so parentheses also route here.
    if entity_expanded and (_has_explicit_fts_operator(query) or "(" in query or ")" in query):
        return _segment_entity_expanded_query(query)

    # If query already has FTS operators or quotes, sanitize literals while
    # preserving the explicit boolean structure (never OR-rewrite it).
    if _has_explicit_fts_operator(query):
        return _enforce_fts_budget(_sanitize_fts_expression(query)), False

    # Check if there's any CJK content to segment
    has_cjk = any(0x4E00 <= ord(c) <= 0x9FFF or 0x3400 <= ord(c) <= 0x4DBF for c in query)
    if not has_cjk:
        return query, False

    # Extract and preserve quoted phrases
    quoted_parts: list[str] = []
    cleaned_query = query
    quote_pattern = re.compile(r'"([^"]*)"')
    for i, match in enumerate(quote_pattern.finditer(query)):
        placeholder = f"__QUOTED_{i}__"
        quoted_parts.append(match.group(0))
        cleaned_query = cleaned_query.replace(match.group(0), placeholder, 1)

    # Segment the non-quoted part
    segment_for_fts = getattr(chinese_tokenizer, "segment_for_fts")
    segmented = segment_for_fts(cleaned_query, mode="query")

    # Restore quoted phrases
    for i, quoted in enumerate(quoted_parts):
        segmented = segmented.replace(f"__QUOTED_{i}__", quoted)

    result = segmented if segmented.strip() else query

    # B-3: Use structured return instead of in-band sentinel
    was_segmented = result != query and " " in result
    return result, was_segmented


def _build_fts_queries(query: str, *, was_segmented: bool = False) -> tuple[str, str | None]:
    """Build primary/fallback FTS queries for keyword pipeline.

    Multi-word queries default to AND-first with OR fallback, unless the user
    already supplied explicit boolean operators or quotes.

    B-3: Uses was_segmented flag instead of in-band __SEGMENTED__ sentinel.
    For segmented Chinese queries, we use OR matching for better recall —
    Chinese natural language queries are conceptually cohesive, and strict AND
    matching between jieba tokens produces zero results.

    T3.3: English stopwords are filtered from non-segmented queries to prevent
    noise tokens like 'my', 'the', 'is' from polluting FTS matches.
    """
    # Explicit boolean structure must never be rewritten into word-by-word OR.
    if _has_explicit_fts_operator(query):
        return _enforce_fts_budget(_sanitize_fts_expression(query)), None

    # Handle segmented Chinese queries — use OR for better recall
    if was_segmented:
        keywords = [kw.strip() for kw in query.split() if kw.strip()]
        if len(keywords) <= 1:
            if keywords:
                return _enforce_fts_budget(_quote_fts_token(keywords[0])), None
            return query, None
        keywords = [_quote_fts_token(kw) for kw in keywords]
        return _enforce_fts_budget(" OR ".join(keywords)), None

    if '"' in query or "(" in query or ")" in query:
        return _enforce_fts_budget(_sanitize_fts_expression(query)), None

    if " " not in query:
        return _enforce_fts_budget(_quote_fts_token(query)), None

    keywords = [keyword.strip() for keyword in query.split() if keyword.strip()]
    if len(keywords) <= 1:
        if keywords:
            return _enforce_fts_budget(_quote_fts_token(keywords[0])), None
        return query, None

    # T3.3: Filter English stopwords from keyword list
    from .stopwords import load_stopwords as _load_sw

    en_sw = _load_sw("en")
    if en_sw:
        keywords = [kw for kw in keywords if kw.lower() not in en_sw]
    if len(keywords) <= 1:
        if keywords:
            return _enforce_fts_budget(_quote_fts_token(keywords[0])), None
        return query, None

    keywords = [_quote_fts_token(kw) for kw in keywords]
    return (
        _enforce_fts_budget(" AND ".join(keywords)),
        _enforce_fts_budget(" OR ".join(keywords)),
    )


def _merge_fts_results(
    primary_results: list[dict[str, Any]], fallback_results: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge fallback FTS results while preserving primary-query priority."""
    merged = list(primary_results)
    seen_paths = {str(item.get("path", "")) for item in primary_results}

    for item in fallback_results:
        path = str(item.get("path", ""))
        if path and path not in seen_paths:
            merged.append(item)
            seen_paths.add(path)

    return merged


def _count_distinct_token_hits(text: str, tokens: list[str]) -> int:
    """Count how many distinct tokens appear in the text (case-insensitive)."""
    text_lower = text.replace(FTS_WORD_BOUNDARY, " ").lower()
    count = 0
    for token in set(tokens):
        if token.lower() in text_lower:
            count += 1
    return count


def _l3_item_identity(item: dict[str, Any]) -> str:
    """Stable identity of an L3 candidate for cross-stage dedup accounting."""
    return str(item.get("journal_route_path") or item.get("path") or "")


def _compute_min_required_hits(query_tokens: list[str]) -> tuple[int, list[str]]:
    """Compute required distinct token hits based on D8 rule.

    Rule: max(2, ceil(non_stopword_tokens × KEYWORD_TOKEN_HIT_RATIO))
    Single non-stopword token queries: return (0, []) meaning skip filter.

    Returns:
        (required_hits, non_stopword_tokens)
        required_hits=0 means skip the filter (too few content tokens)
    """
    from .stopwords import filter_stopwords

    non_stop = filter_stopwords(query_tokens)
    if len(non_stop) < 2:
        return 0, non_stop
    required = max(2, math.ceil(len(non_stop) * KEYWORD_TOKEN_HIT_RATIO))
    return required, non_stop


_FTS_MARK_TAGS = ("<mark>", "</mark>")


def _literal_query_forms(raw_query: str, segmented_query: str) -> list[str]:
    """The whole query string in the forms a result can literally contain.

    Both the raw query and the segmented query (the form the FTS query was
    built from) are compared, so a match is kept whether or not the tokenizer
    changed the query on its way into FTS.
    """
    forms = [raw_query.strip().lower(), segmented_query.strip().lower()]
    return [form for form in forms if form]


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


def _item_match_text(item: dict[str, Any]) -> str:
    """Title plus the full indexed body; the snippet when the body is unknown.

    The snippet is a display window: judging hits by it would drop an entry
    whose matching words sit far apart.
    """
    body = item.get("_indexed_content")
    if body is None:
        body = item.get("snippet", "")
    return f"{item.get('title', '')}\n{body}"


def _contains_literal_query(item: dict[str, Any], forms: list[str]) -> bool:
    """Whether the result's title or indexed text literally contains the query."""
    haystack = _item_match_text(item)
    text = haystack.lower()
    if any(form in text for form in forms):
        return True
    # A punctuation-only form compacts to "", which every text contains.
    # Compacting only removes characters, so a character missing from the text
    # rules a form out without the per-character pass over the whole body.
    compact_forms = [
        form for form in map(_compact_literal_text, forms) if form and all(c in text for c in form)
    ]
    if not compact_forms:
        return False
    compact_text = _compact_literal_text(haystack)
    return any(form in compact_text for form in compact_forms)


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
    *,
    entity_expanded: bool,
) -> None:
    """Attach ``match_level`` to every candidate of a multi-word Chinese query.

    ``literal`` contains the whole query, ``all_terms`` contains every
    non-stopword term, ``partial`` contains only some. This is an ordering
    signal: it never removes a candidate (CHARTER §1.11). Queries with explicit
    operators or quotes, including entity-expanded ones, state their own
    matching rule and are left alone.
    """
    if entity_expanded or '"' in query or _has_explicit_fts_operator(query):
        return
    if not any(map(chinese_tokenizer.is_cjk, query)):
        return
    segmented_query, _ = _segment_query_for_fts(query)
    _, terms = _compute_min_required_hits(segmented_query.split())
    distinct_terms = {term.lower() for term in terms}
    if len(distinct_terms) < 2:
        return
    forms = _literal_query_forms(query, segmented_query)

    # An entry can surface through both layers, and only L2 carries the
    # abstract: judge it once, by everything known about it.
    texts: dict[str, str] = {}
    for item in [*l2_results, *l3_results]:
        key = _l3_item_identity(item)
        text = _match_level_text(item, bodies.get(key))
        texts[key] = f"{texts[key]}\0{text}" if key in texts else text

    levels: dict[str, str] = {}
    for key, text in texts.items():
        if _contains_literal_query({"_indexed_content": text}, forms):
            levels[key] = "literal"
        elif _count_distinct_token_hits(text, list(distinct_terms)) == len(distinct_terms):
            levels[key] = "all_terms"
        else:
            levels[key] = "partial"
    for item in [*l2_results, *l3_results]:
        item["match_level"] = levels[_l3_item_identity(item)]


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
    entity_expanded: bool = False,
    fallback_query: str | None = None,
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
        entity_expanded: query 是否来自实体图展开
        fallback_query: 展开前的原始用户查询（用于 L3 文件扫描回退）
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
    l3_fallback_scan_query = normalized_fallback_query or normalized_query
    l3_alternate_scan_query = (
        normalized_query
        if normalized_fallback_query
        and normalized_query
        and normalized_query != normalized_fallback_query
        else None
    )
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
    # Phase 1 corrective: candidates dropped by the FTS min-hits post-filter,
    # tracked so the coverage layer can report the ones no fallback recovered.
    min_hits_excluded: list[dict[str, Any]] = []
    min_hits_required = 0
    indexed_bodies: dict[str, str] = {}

    if has_effective_query and normalized_query:
        # Segment Chinese text in query before FTS matching (T1.3)
        segmented_query, was_segmented = _segment_query_for_fts(
            normalized_query, entity_expanded=entity_expanded
        )
        fts_query, fallback_fts_query = _build_fts_queries(
            segmented_query, was_segmented=was_segmented
        )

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
                fts_results = search_fts(
                    fts_query,
                    date_from,
                    date_to,
                    limit=0,
                    min_relevance=0,
                )
                fts_error = get_last_fts_error()
                if fts_error:
                    perf["fts_error"] = 1.0
                    logger.error(
                        "FTS query failed (SQLite/schema error); falling back to content scan: %s",
                        fts_error,
                    )

                if not fts_error and fallback_fts_query and len(fts_results) < 3:
                    clear_last_fts_error()
                    fallback_results = search_fts(
                        fallback_fts_query,
                        date_from,
                        date_to,
                        limit=0,
                        min_relevance=0,
                    )
                    fallback_error = get_last_fts_error()
                    if fallback_error:
                        perf["fts_error"] = 1.0
                        logger.error(
                            "FTS fallback query failed (SQLite/schema error); "
                            "falling back to content scan: %s",
                            fallback_error,
                        )
                    else:
                        fts_results = _merge_fts_results(fts_results, fallback_results)

                if fts_results:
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
                                get_user_data_dir() / r["path"],
                                journals_dir=get_journals_dir(),
                                user_data_dir=get_user_data_dir(),
                            ),
                        }
                        for r in fts_results
                    ]
                    indexed_bodies = {
                        _l3_item_identity(item): row["_indexed_content"]
                        for item, row in zip(l3_results, fts_results)
                        if "_indexed_content" in row
                    }

                    # T3.1 (D8): FTS min-hits post-filter for segmented queries.
                    # Require results to hit ≥ max(2, ceil(non_stopword_tokens ×
                    # KEYWORD_TOKEN_HIT_RATIO)) distinct non-stopword tokens.
                    # Single-token queries skip this filter.
                    # Also skip when date range filters are active — L2 metadata
                    # already constrains results to the target period.
                    if was_segmented and l3_results and not date_from and not date_to:
                        query_tokens = segmented_query.split()
                        required_hits, non_stop_tokens = _compute_min_required_hits(query_tokens)
                        literal_forms = _literal_query_forms(normalized_query, segmented_query)
                        if required_hits > 0 and non_stop_tokens:
                            before_count = len(l3_results)
                            filtered = []
                            for item, fts_row in zip(l3_results, fts_results):
                                # The full body is attached to this throwaway
                                # copy only, so it can never reach the output.
                                matchable = {
                                    **item,
                                    "_indexed_content": fts_row.get("_indexed_content"),
                                }
                                hits = _count_distinct_token_hits(
                                    _item_match_text(matchable), non_stop_tokens
                                )
                                # A candidate whose title or indexed text contains the
                                # whole query is a literal match: the token-hit floor
                                # must never drop it (CHARTER §1.11).
                                if hits >= required_hits or _contains_literal_query(
                                    matchable, literal_forms
                                ):
                                    filtered.append(item)
                                else:
                                    min_hits_excluded.append(item)
                                    logger.debug(
                                        "FTS min-hits filter: removed '%s' " "(hit %d/%d tokens)",
                                        item.get("title", ""),
                                        hits,
                                        required_hits,
                                    )
                            l3_results = filtered
                            if before_count != len(l3_results):
                                min_hits_required = required_hits
                                logger.info(
                                    "FTS min-hits filter: %d → %d results " "(required ≥%d of %s)",
                                    before_count,
                                    len(l3_results),
                                    required_hits,
                                    non_stop_tokens,
                                )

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

        l3_results = _filter_candidate_items(l3_results)

        # FTS rows carry no body: kind comes from the file name and the label
        # from the metadata cache by path (file-name fallback). Items whose
        # producer already attached both fields are skipped.
        annotate_kind_and_display_label(l3_results)
        # 如果没有 FTS 结果，使用传统文件系统扫描
        if not l3_results:
            # IMPORTANT: when FTS is unavailable, fallback must search full corpus.
            # Restricting to L2-filtered candidates causes body-only keyword matches
            # (e.g. names appearing only in content) to be lost before L3 sees them.
            l3_results = _scan_l3_content()
            logger.debug(f"File scan found {len(l3_results)} results")

        # Phase 1 corrective: account for min-hits exclusions AFTER every recovery
        # path (stale-index supplement, full-corpus fallback) has run. Only the
        # candidates still absent from the final set are a coverage gap; a
        # fallback-recovered exclusion must not be double-reported. Filtering the
        # accounting set through the same L0 prefilter keeps items the caller's
        # candidate scope never admitted from being miscounted as min-hits gaps.
        if min_hits_excluded:
            recoverable = _filter_candidate_items(min_hits_excluded)
            final_identities = {_l3_item_identity(item) for item in l3_results}
            still_excluded = [
                item for item in recoverable if _l3_item_identity(item) not in final_identities
            ]
            if still_excluded:
                perf["fts_min_hits_excluded"] = float(len(still_excluded))
                perf["fts_min_hits_required"] = float(min_hits_required)

        _annotate_match_levels(
            normalized_query,
            l2_results,
            l3_results,
            indexed_bodies,
            entity_expanded=entity_expanded,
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
