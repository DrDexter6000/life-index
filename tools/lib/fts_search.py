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

# Guards against pathological input only; ``MAX_QUERY_TERMS`` terms fit easily.
MAX_FTS_MATCH_QUERY_CHARS = 32_768
MAX_FTS_MATCH_QUERY_TOKENS = 1024

_FTS_BOOLEAN_OPERATORS = {"AND", "OR", "NOT"}
_ENTRY_ID_RE = re.compile(r"life-index_\d{4}-\d{2}-\d{2}", re.IGNORECASE)

# Last FTS error for the current process/thread.  ``search_fts`` keeps its
# historical list return type, so callers that need to distinguish "no hits"
# from "the query failed" can inspect this out-of-band status instead of
# silently treating a syntax/SQL error as an empty result set.
_last_fts_error: str | None = None

from .fts_query import Vocabulary, render_literal
from .snippet import make_snippet
from .search_constants import (
    FTS_LIMIT,
    FTS_MIN_RELEVANCE,
    FTS_SECOND_FORM,
    FTS_WORD_BOUNDARY,
    BM25_RELEVANCE_MIDPOINT,
    FTS_LABEL_WEIGHT,
    FTS_MIDWORD_SCORE_FACTOR,
)


def get_last_fts_error() -> str | None:
    """Return the error from the most recent ``search_fts`` call, if any."""
    return _last_fts_error


def clear_last_fts_error() -> None:
    """Reset the last-error status before a new FTS call."""
    global _last_fts_error
    _last_fts_error = None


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


def _literal(token: _FtsToken) -> str:
    """The text a TERM or PHRASE token asks for."""
    if token.kind == "PHRASE":
        return token.text[1:-1].replace('""', '"')
    return token.text.rstrip("*")


def _render_expression(tokens: list[_FtsToken], vocabulary: Vocabulary | None) -> str:
    """Write every literal of an expression the way the index stores it.

    Words after ``NOT`` match as whole words only: excluding "art" must exclude
    neither "start" nor "artist".
    """
    parts: list[str] = []
    excluded_at: int | None = None
    depth = 0
    previous = ""
    for token in tokens:
        if token.kind == "RPAREN":
            depth -= 1
        if token.kind in ("LPAREN", "TERM", "PHRASE"):
            if previous in ("RPAREN", "TERM", "PHRASE"):
                parts.append("AND")
                excluded_at = None
        if token.kind == "OP":
            if excluded_at is not None and depth <= excluded_at:
                excluded_at = None
            if token.text == "NOT":
                excluded_at = depth
        if token.kind in ("TERM", "PHRASE"):
            literal = _literal(token)
            match = (
                render_literal(literal, vocabulary)
                if excluded_at is None
                else render_literal(literal, whole_words=True)
            )
            # Every path holds "Journals", "life" and "index": only an entry's
            # id is looked for in it.
            parts.append(match if _ENTRY_ID_RE.search(literal) else f"(- path : ({match}))")
        else:
            parts.append(token.text)
        if token.kind == "LPAREN":
            depth += 1
        previous = token.kind
    return " ".join(parts)


def search_fts(
    fts_db_path: Path,
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = FTS_LIMIT,
    min_relevance: int = FTS_MIN_RELEVANCE,
) -> list[dict[str, Any]]:
    """
    使用 FTS5 搜索日志（BM25 排序）

    Args:
        fts_db_path: FTS 数据库路径
        query: FTS5 表达式（AND / OR / NOT、括号、引号短语）；其中的词按原文写，
            由本函数翻译成索引里的写法（汉字逐字、其他文字整词 + 前缀 + 词中片段）
        date_from: 起始日期 YYYY-MM-DD
        date_to: 结束日期 YYYY-MM-DD
        limit: 最大返回结果数；<= 0 表示全部
        min_relevance: 最低相关性阈值（0-100）

    Returns:
        搜索结果列表（按 BM25 排序，``relevance`` 越高越相关）
    """
    global _last_fts_error
    _last_fts_error = None
    results: list[dict[str, Any]] = []
    expression = _bounded_match_query(query)

    if not fts_db_path.exists():
        # 索引不存在，返回空结果（调用方应回退到文件系统扫描）
        return results
    if not expression.strip():
        logger.warning("FTS query is empty after bounding; skipping MATCH")
        return results

    # Weights are positional over every column of the table, unindexed ones too:
    # path, title, title_segmented, content, date, location, weather, topic,
    # project, tags, mood, people, abstract, file_hash, modified_time.
    label = FTS_LABEL_WEIGHT
    weights = (1, 0, label, 1, 1, label, 1, 1, label, label, 1, label, 1, 0, 0)
    sql = f"""
        SELECT path, title, date, location, weather, topic, project, tags, mood, people,
               bm25(journals, {", ".join(map(str, weights))}) AS score,
               content
        FROM journals
        WHERE journals MATCH ?
    """
    date_params: list[Any] = []
    if date_from:
        sql += " AND date >= ?"
        date_params.append(date_from)
    if date_to:
        sql += " AND date <= ?"
        date_params.append(date_to)
    # limit <= 0 materializes the full admitted set (CHARTER §1.11); a
    # fail-closed bound in the keyword pipeline guards memory.
    sql += " ORDER BY score ASC, path ASC"

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(fts_db_path))
        tokens = _lex_fts_query(expression)
        literals = [_literal(token) for token in tokens if token.kind in ("TERM", "PHRASE")]
        words = _render_expression(tokens, None)
        inside_words = _render_expression(tokens, Vocabulary(conn))

        passes = [(words, 1.0)]
        if inside_words != words:
            passes.append((f"({inside_words}) NOT ({words})", FTS_MIDWORD_SCORE_FACTOR))
        for match, factor in passes:
            params = [match, *date_params]
            for row in conn.execute(sql, params):
                bm25_score = (row[10] or 0.0) * factor
                strength = max(0.0, -bm25_score)
                relevance = 100 * strength / (strength + BM25_RELEVANCE_MIDPOINT)
                if relevance < min_relevance:
                    continue
                plain = [(value or "").replace(FTS_WORD_BOUNDARY, "") for value in row[3:10]]
                location, weather, topic, project, tags, mood, people = plain
                content = row[11] or ""
                shown = content.partition(FTS_SECOND_FORM)[0].replace(FTS_WORD_BOUNDARY, "")
                results.append(
                    {
                        "path": row[0],
                        "title": row[1],
                        "date": row[2],
                        "location": location,
                        "weather": weather,
                        "topic": _parse_json_field(topic) if topic else [],
                        "project": project,
                        "tags": _parse_json_field(tags) if tags else [],
                        "mood": _parse_json_field(mood) if mood else [],
                        "people": _parse_json_field(people) if people else [],
                        "snippet": make_snippet(shown, literals),
                        "bm25_score": bm25_score,
                        "relevance": relevance,
                        "source": "fts",
                        # Internal: full indexed body for match accounting.
                        # Callers must never put it into user-facing output.
                        **({"_indexed_content": content} if content else {}),
                    }
                )
    except (sqlite3.Error, OSError) as e:
        _last_fts_error = str(e)
        logger.error("FTS search error: %s", e)
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    results.sort(key=lambda row: row["bm25_score"])
    return results[:limit] if limit and limit > 0 else results
