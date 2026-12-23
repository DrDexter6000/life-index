#!/usr/bin/env python3
"""
Life Index - FTS Search Module
FTS5 全文搜索功能

从 search_index.py 提取的搜索逻辑。
"""

import json
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MAX_FTS_MATCH_QUERY_CHARS = 1024
MAX_FTS_MATCH_QUERY_TOKENS = 32

_FTS_BOOLEAN_OPERATORS = {"AND", "OR", "NOT"}

# Last FTS error for the current process/thread.  ``search_fts`` keeps its
# historical list return type, so callers that need to distinguish "no hits"
# from "the query failed" can inspect this out-of-band status instead of
# silently treating a syntax/SQL error as an empty result set.
_last_fts_error: str | None = None

from .search_constants import (
    FTS_LIMIT,
    FTS_LOSSLESS_TOKENIZER_VERSION,
    FTS_MIN_RELEVANCE,
    FTS_SNIPPET_TOKENS,
    FTS_WORD_BOUNDARY,
    HIGH_FREQUENCY_MIN_RELEVANCE,
    HIGH_FREQUENCY_TERMS,
    BM25_RELEVANCE_BASE,
    BM25_RELEVANCE_MULTIPLIER,
)


def get_last_fts_error() -> str | None:
    """Return the error from the most recent ``search_fts`` call, if any."""
    return _last_fts_error


def clear_last_fts_error() -> None:
    """Reset the last-error status before a new FTS call."""
    global _last_fts_error
    _last_fts_error = None


_CJK_OR_PUNCT_RE = re.compile(
    r"[\u3400-\u9fff\uf900-\ufaff，。！？；：、（）《》【】“”‘’—…·「」『』]"
)
_DIGIT_RE = re.compile(r"[0-9]")
_SNIPPET_TOKEN_RE = re.compile(r"</?mark>|[ \t]+|.", re.DOTALL)
_HSPACE_ONLY_RE = re.compile(r"^[ \t]+$")


def _clean_fts_snippet(snippet: str | None) -> str:
    """Restore the user's text from a snippet of the indexed body column.

    A snippet carrying ``FTS_WORD_BOUNDARY`` comes from the lossless column:
    removing the boundaries restores it exactly. Otherwise it is treated as the
    old space-joined form and jieba-inserted horizontal spaces between CJK
    tokens are stripped. Tags (``<mark>``/``</mark>``) are transparent when
    checking the characters flanking a whitespace run. Spaces between CJK
    characters (and between CJK and adjacent ASCII digits such as ``2026年`` or
    ``协议2026启动``) are collapsed, while Latin/Latin, CJK/Latin, and
    Latin/digit spacing and newlines are preserved.
    """
    if not snippet:
        return ""
    if FTS_WORD_BOUNDARY in snippet:
        return snippet.replace(FTS_WORD_BOUNDARY, "")
    tokens = _SNIPPET_TOKEN_RE.findall(snippet)
    n = len(tokens)
    out: list[str] = []
    for i, tok in enumerate(tokens):
        if not _HSPACE_ONLY_RE.match(tok):
            out.append(tok)
            continue
        left_idx = i - 1
        while left_idx >= 0 and tokens[left_idx] in ("<mark>", "</mark>"):
            left_idx -= 1
        right_idx = i + 1
        while right_idx < n and tokens[right_idx] in ("<mark>", "</mark>"):
            right_idx += 1
        left_cjk = left_idx >= 0 and bool(_CJK_OR_PUNCT_RE.match(tokens[left_idx]))
        right_cjk = right_idx < n and bool(_CJK_OR_PUNCT_RE.match(tokens[right_idx]))
        left_digit = left_idx >= 0 and bool(_DIGIT_RE.match(tokens[left_idx]))
        right_digit = right_idx < n and bool(_DIGIT_RE.match(tokens[right_idx]))
        if not (
            (left_cjk and right_cjk) or (left_cjk and right_digit) or (left_digit and right_cjk)
        ):
            out.append(tok)
    return "".join(out)


def _present_snippet(
    snippet: str | None, indexed_content: str | None, *, lossless_index: bool = False
) -> str:
    """Render one row's snippet, deciding by the whole row, not just the window.

    A window of a lossless row may hold no boundary at all, yet every space in
    it is the user's; the space-stripping compatibility path must not touch it.
    """
    if lossless_index or FTS_WORD_BOUNDARY in (indexed_content or ""):
        return (snippet or "").replace(FTS_WORD_BOUNDARY, "")
    return _clean_fts_snippet(snippet)


def _index_is_lossless(conn: sqlite3.Connection) -> bool:
    """Whether the whole index was built with the lossless body column.

    Covers rows that needed no boundary mark at all. An unknown version reads
    as False; such rows are then judged one by one.
    """
    try:
        sql = "SELECT value FROM index_meta WHERE key = 'tokenizer_version'"
        row = conn.execute(sql).fetchone()
        return row is not None and int(row[0]) >= FTS_LOSSLESS_TOKENIZER_VERSION
    except (sqlite3.Error, TypeError, ValueError):
        return False


@dataclass
class _FtsToken:
    kind: str  # LPAREN, RPAREN, OP, PHRASE, TERM
    text: str


@dataclass
class _FtsGroup:
    items: list[Any] = field(default_factory=list)


def _lex_fts_query(query: str) -> list[_FtsToken]:
    """Tokenize an FTS5 expression without splitting quoted phrases/parens."""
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


def _parse_fts_tree(tokens: list[_FtsToken]) -> list[Any]:
    """Build a nested token tree; parentheses stay balanced in the output."""
    root: list[Any] = []
    stack: list[list[Any]] = [root]
    for token in tokens:
        if token.kind == "LPAREN":
            group = _FtsGroup()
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
        if isinstance(item, _FtsGroup):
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


def _is_op_item(item: Any, *operators: str) -> bool:
    return (
        isinstance(item, _FtsToken)
        and item.kind == "OP"
        and (not operators or item.text in operators)
    )


def _is_operand_item(item: Any) -> bool:
    if isinstance(item, _FtsGroup):
        return True
    return isinstance(item, _FtsToken) and item.kind in ("TERM", "PHRASE")


def _has_dangling_operator(tokens: list[_FtsToken]) -> bool:
    if not tokens:
        return False
    return tokens[0].kind == "OP" or tokens[-1].kind == "OP"


def _prune_operators(items: list[Any]) -> list[Any]:
    """Remove empty groups and dangling/doubled boolean operators."""
    cleaned: list[Any] = []
    for item in items:
        if isinstance(item, _FtsGroup):
            item.items = _prune_operators(item.items)
            if not item.items:
                continue
            cleaned.append(item)
            continue
        if item.kind == "OP":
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


def _is_or_alias_group(group: _FtsGroup) -> bool:
    """Whether group is a flat alias OR-group: operand (OR operand)+."""
    items = group.items
    if not items:
        return False
    if any(_is_op_item(item, "AND", "NOT") for item in items):
        return False
    if not any(_is_op_item(item, "OR") for item in items):
        return False
    expect_operand = True
    operand_count = 0
    for item in items:
        if expect_operand:
            if not _is_operand_item(item):
                return False
            operand_count += 1
            expect_operand = False
        else:
            if not _is_op_item(item, "OR"):
                return False
            expect_operand = True
    return not expect_operand and operand_count >= 2


def _collect_or_groups(items: list[Any]) -> list[_FtsGroup]:
    groups: list[_FtsGroup] = []
    for item in items:
        if isinstance(item, _FtsGroup):
            groups.extend(_collect_or_groups(item.items))
            if _is_or_alias_group(item):
                groups.append(item)
    return groups


def _trim_trailing_group_operand(group: _FtsGroup) -> bool:
    items = group.items
    if len(items) < 3:
        return False
    if not _is_operand_item(items[-1]) or not _is_op_item(items[-2], "OR"):
        return False
    del items[-2:]
    return True


def _trim_last_operand(items: list[Any]) -> bool:
    """Drop the last complete operand (and its connector) from a tree level."""
    while items and _is_op_item(items[-1]):
        items.pop()
        return True
    if not items:
        return False
    last = items[-1]
    if isinstance(last, _FtsGroup):
        if last.items and _trim_last_operand(last.items):
            if not last.items:
                items.pop()
                while items and _is_op_item(items[-1]):
                    items.pop()
            return True
        return False
    if _is_operand_item(last):
        items.pop()
        while items and _is_op_item(items[-1]):
            items.pop()
        return True
    items.pop()
    return True


def _tree_to_text(items: list[Any]) -> str:
    return _serialize_fts_tokens(_flatten_fts_tree(items))


def bound_fts_query(
    query: str,
    *,
    max_tokens: int | None = None,
    max_chars: int | None = None,
) -> str:
    """Bound an FTS5 MATCH expression without breaking its structure.

    Trimming happens at the alias/OR-group operand level first (keeping the
    first term of each group, which is the entity primary name), then at the
    trailing-clause level.  Quoted phrases, parenthesized groups and boolean
    operators are never sliced.
    """
    if max_tokens is None:
        max_tokens = MAX_FTS_MATCH_QUERY_TOKENS
    if max_chars is None:
        max_chars = MAX_FTS_MATCH_QUERY_CHARS

    text = str(query)

    def within(candidate: str) -> bool:
        return len(candidate) <= max_chars and len(candidate.split()) <= max_tokens

    if within(text):
        tokens = _lex_fts_query(text)
        if not _has_dangling_operator(tokens):
            return text
        tree = _parse_fts_tree(tokens)
        tree = _prune_operators(tree)
        return _tree_to_text(tree) if tree else ""

    tokens = _lex_fts_query(text)
    if not tokens:
        return ""
    tree = _parse_fts_tree(tokens)
    tree = _prune_operators(tree)
    if not tree:
        return ""

    alias_groups = _collect_or_groups(tree)
    while not within(_tree_to_text(tree)):
        progressed = False
        for group in reversed(alias_groups):
            if _is_or_alias_group(group) and _trim_trailing_group_operand(group):
                progressed = True
                if within(_tree_to_text(tree)):
                    break
        if not progressed:
            break

    while tree and not within(_tree_to_text(tree)):
        if not _trim_last_operand(tree):
            break
        tree = _prune_operators(tree)

    if not tree:
        return ""
    result = _tree_to_text(tree)
    if not within(result):
        # A single indivisible token/phrase exceeded the budget.  Never slice
        # inside it; dropping it yields an empty (safe) query.
        return ""
    return result


def _bounded_match_query(query: str) -> str:
    """Bound pathological FTS MATCH input before it reaches SQLite."""
    return bound_fts_query(query)


def _effective_min_relevance(query: str, min_relevance: int) -> int:
    """Return the effective FTS threshold for a query.

    High-frequency project terms use a stricter default threshold, but explicit
    caller overrides still take precedence.

    B-5: Uses substring containment instead of exact match, so queries like
    "Life Index 2026" or "OpenClaw cron" also trigger the stricter threshold.
    """
    normalized_query = " ".join(str(query).lower().split())
    if min_relevance != FTS_MIN_RELEVANCE:
        return min_relevance
    if any(term in normalized_query for term in HIGH_FREQUENCY_TERMS):
        return HIGH_FREQUENCY_MIN_RELEVANCE
    return min_relevance


def _parse_json_field(value: Any) -> list[str]:
    """解析 JSON 字段（可能是 JSON 字符串或已经是列表）"""
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.startswith("["):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except (json.JSONDecodeError, TypeError):
            return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return []


def _is_legacy_schema_error(error: sqlite3.OperationalError) -> bool:
    """Whether an OperationalError indicates missing old-schema columns."""
    return "no such column" in str(error).lower()


def search_fts(
    fts_db_path: Path,
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = FTS_LIMIT,
    min_relevance: int = FTS_MIN_RELEVANCE,
) -> list[dict[str, Any]]:
    """
    使用 FTS5 搜索日志（带 BM25 相关性排序）

    Args:
        fts_db_path: FTS 数据库路径
        query: 搜索关键词（支持 FTS5 语法：AND, OR, NOT, * 通配符）
        date_from: 起始日期 YYYY-MM-DD
        date_to: 结束日期 YYYY-MM-DD
        limit: 最大返回结果数
        min_relevance: 最低相关性阈值（0-100）

    Returns:
        搜索结果列表（按 BM25 相关性排序，分数越高越相关）
    """
    global _last_fts_error
    _last_fts_error = None
    results: list[dict[str, Any]] = []
    effective_min_relevance = _effective_min_relevance(query, min_relevance)
    match_query = _bounded_match_query(query)

    if not fts_db_path.exists():
        # 索引不存在，返回空结果（调用方应回退到文件系统扫描）
        return results
    if not match_query.strip():
        logger.warning("FTS query is empty after bounding; skipping MATCH")
        return results

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(fts_db_path))
        cursor = conn.cursor()

        # 尝试使用新版本的完整查询（包含 mood/people 列）
        # 如果旧索引缺少这些列，会抛出 sqlite3.OperationalError
        try:
            # Column layout (v2 schema): path(0), title(1/UNINDEXED),
            # title_segmented(2), content(3), date(4), location(5),
            # weather(6), topic(7), project(8), tags(9), mood(10), people(11)
            # BM25 weights: path=1.0, title_segmented=1.0, content=1.0,
            #   date=0.5, location=0.5, weather=0.5, topic=0.5,
            #   project=0.5, tags=0.5, mood=0.5, people=0.5
            # Note: UNINDEXED columns (title, file_hash, modified_time)
            #   are excluded from BM25 weight list.
            sql = """
                SELECT path, title, date, location, weather, topic, project, tags, mood, people,
                       snippet(journals, 3, '<mark>', '</mark>', '...', ?) as snippet,
                       bm25(journals, 1.0, 1.0, 1.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5) as rank
                       , content
                FROM journals
                WHERE journals MATCH ?
            """
            params = [FTS_SNIPPET_TOKENS, match_query]

            # 添加日期过滤
            if date_from:
                sql += " AND date >= ?"
                params.append(date_from)
            if date_to:
                sql += " AND date <= ?"
                params.append(date_to)

            # 按 BM25 分数排序（分数越低表示越相关）
            sql += " ORDER BY rank ASC"
            # limit <= 0 means "materialize the full admitted set" (Phase 1
            # CHARTER §1.11): no SQL LIMIT cap, so retrieval is not silently
            # truncated before pagination. A Python-level fail-closed bound
            # (FTS_MAX_RETRIEVAL_BOUND) in the keyword pipeline guards memory.
            if limit and limit > 0:
                sql += f" LIMIT {limit}"

            cursor.execute(sql, params)
            rows = cursor.fetchall()
            lossless_index = bool(rows) and _index_is_lossless(conn)

            for row in rows:
                # BM25 分数转换为匹配度百分比（分数越低越相关）
                # 典型 BM25 分数范围：-10 到 10，负数表示高度相关
                indexed_content = (row[12] or "") if len(row) > 12 else ""
                bm25_score = row[11] if row[11] is not None else 0
                # 转换公式：将 BM25 分数映射到 0-100 的匹配度
                # 见 search_constants.py ADR-009
                relevance = max(
                    0,
                    min(
                        100,
                        int(BM25_RELEVANCE_BASE - bm25_score * BM25_RELEVANCE_MULTIPLIER),
                    ),
                )
                if relevance < effective_min_relevance:
                    continue

                results.append(
                    {
                        "path": row[0],
                        "title": row[1],
                        "date": row[2],
                        "location": row[3] or "",
                        "weather": row[4] or "",
                        "topic": _parse_json_field(row[5]) if row[5] else [],
                        "project": row[6] or "",
                        "tags": _parse_json_field(row[7]) if row[7] else [],
                        "mood": _parse_json_field(row[8]) if row[8] else [],
                        "people": _parse_json_field(row[9]) if row[9] else [],
                        "snippet": _present_snippet(
                            row[10], indexed_content, lossless_index=lossless_index
                        ),
                        "bm25_score": bm25_score,
                        "relevance": relevance,
                        "source": "fts",
                        # Internal: full indexed body for match accounting.
                        # Callers must never put it into user-facing output.
                        **({"_indexed_content": indexed_content} if indexed_content else {}),
                    }
                )

        except sqlite3.OperationalError as e:
            if not _is_legacy_schema_error(e):
                _last_fts_error = str(e)
                logger.error(
                    "FTS query failed with SQLite error (not retrying legacy schema): %s",
                    e,
                )
                return results

            # 旧索引缺少 mood/people 列，使用简化查询
            logger.warning("FTS primary query failed (old schema?), falling back: %s", e)
            results = []
            sql = """
                SELECT path, title, date, location, weather, topic, project, tags,
                       snippet(journals, 3, '<mark>', '</mark>', '...', ?) as snippet,
                       bm25(journals, 1.0, 1.0, 1.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5) as rank,
                       content
                FROM journals
                WHERE journals MATCH ?
            """
            params = [FTS_SNIPPET_TOKENS, match_query]

            if date_from:
                sql += " AND date >= ?"
                params.append(date_from)
            if date_to:
                sql += " AND date <= ?"
                params.append(date_to)

            sql += " ORDER BY rank ASC"
            if limit and limit > 0:
                sql += f" LIMIT {limit}"

            try:
                cursor.execute(sql, params)
                rows = cursor.fetchall()
            except sqlite3.Error as fallback_error:
                _last_fts_error = str(fallback_error)
                logger.error("FTS legacy fallback query failed: %s", fallback_error)
                return results

            for row in rows:
                bm25_score = row[9] if row[9] is not None else 0
                relevance = max(
                    0,
                    min(
                        100,
                        int(BM25_RELEVANCE_BASE - bm25_score * BM25_RELEVANCE_MULTIPLIER),
                    ),
                )
                if relevance < effective_min_relevance:
                    continue

                indexed_content = (row[10] or "") if len(row) > 10 else ""
                item = {
                    "path": row[0],
                    "title": row[1],
                    "date": row[2],
                    "location": row[3] or "",
                    "weather": row[4] or "",
                    "topic": _parse_json_field(row[5]) if row[5] else [],
                    "project": row[6] or "",
                    "tags": _parse_json_field(row[7]) if row[7] else [],
                    "mood": [],
                    "people": [],
                    "snippet": _present_snippet(row[8], indexed_content),
                    "bm25_score": bm25_score,
                    "relevance": relevance,
                    "source": "fts",
                }
                if indexed_content:
                    item["_indexed_content"] = indexed_content
                results.append(item)
        except sqlite3.Error as e:
            _last_fts_error = str(e)
            logger.error("FTS primary query failed: %s", e)
            return results

    except (sqlite3.Error, OSError) as e:
        _last_fts_error = str(e)
        logger.error("FTS search error: %s", e)
        results = []
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    return results
