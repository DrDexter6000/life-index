#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - L3 Content
三级内容搜索模块（全文搜索）
"""

import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional

# 导入配置 (relative imports from tools/lib)
from ..lib.paths import get_user_data_dir, get_journals_dir
from ..lib.fragment_notes import original_and_note_texts, split_fragment_notes
from ..lib.frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
)
from ..lib.journal_files import (
    classify_entry_kind,
    classify_journal_path,
    display_label,
    is_live_fragment_path,
    iter_journal_files,
)
from ..lib.path_contract import build_journal_path_fields
from ..lib.search_constants import (
    L3_TITLE_MATCH_BONUS,
    L3_BODY_MATCH_PER_HIT,
    L3_MAX_FALLBACK_SCORE,
    L3_MIN_FALLBACK_RELEVANCE,
)

from .utils import parse_frontmatter

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()


_L3_BOOLEAN_OPERATORS = {"AND", "OR", "NOT"}


class _L3QueryToken(NamedTuple):
    kind: str  # LPAREN, RPAREN, OP, PHRASE, TERM
    text: str


def _lex_l3_query(query: str) -> list[_L3QueryToken]:
    text = str(query)
    tokens: list[_L3QueryToken] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(_L3QueryToken("LPAREN", "("))
            i += 1
            continue
        if ch == ")":
            tokens.append(_L3QueryToken("RPAREN", ")"))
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
            tokens.append(_L3QueryToken("PHRASE", text[i:j]))
            i = j
            continue
        j = i
        while j < n and not text[j].isspace() and text[j] not in '()"':
            j += 1
        word = text[i:j]
        kind = "OP" if word in _L3_BOOLEAN_OPERATORS else "TERM"
        tokens.append(_L3QueryToken(kind, word))
        i = j
    return tokens


class _L3BooleanParser:
    def __init__(self, tokens: list[_L3QueryToken]) -> None:
        self.tokens = tokens
        self.pos = 0

    def _peek(self) -> _L3QueryToken | None:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def _match_op(self, op: str) -> bool:
        token = self._peek()
        if token is not None and token.kind == "OP" and token.text == op:
            self.pos += 1
            return True
        return False

    def parse(self) -> tuple:
        node = self._parse_or()
        if self.pos != len(self.tokens):
            raise ValueError("unconsumed tokens")
        return node

    def _parse_or(self) -> tuple:
        node = self._parse_and()
        while self._match_op("OR"):
            node = ("or", node, self._parse_and())
        return node

    def _parse_and(self) -> tuple:
        node = self._parse_not()
        while True:
            token = self._peek()
            if token is None:
                break
            if token.kind == "OP" and token.text == "AND":
                self.pos += 1
                node = ("and", node, self._parse_not())
                continue
            if token.kind == "OP" and token.text == "OR":
                break
            if token.kind in ("TERM", "PHRASE", "LPAREN") or (
                token.kind == "OP" and token.text == "NOT"
            ):
                node = ("and", node, self._parse_not())
                continue
            break
        return node

    def _parse_not(self) -> tuple:
        if self._match_op("NOT"):
            return ("not", self._parse_not())
        return self._parse_primary()

    def _parse_primary(self) -> tuple:
        token = self._peek()
        if token is None:
            raise ValueError("expected term")
        if token.kind == "LPAREN":
            self.pos += 1
            node = self._parse_or()
            closing = self._peek()
            if closing is None or closing.kind != "RPAREN":
                raise ValueError("unbalanced parenthesis")
            self.pos += 1
            return node
        if token.kind in ("TERM", "PHRASE"):
            self.pos += 1
            if token.kind == "PHRASE":
                literal = token.text[1:-1].replace('""', '"') if len(token.text) >= 2 else ""
            else:
                literal = token.text
            return ("term", literal)
        raise ValueError("unexpected operator")


def _evaluate_l3_boolean(node: tuple, text_lower: str) -> bool:
    kind = node[0]
    if kind == "term":
        literal = _comparable(str(node[1]))
        return bool(literal) and literal in text_lower
    if kind == "or":
        return _evaluate_l3_boolean(node[1], text_lower) or _evaluate_l3_boolean(
            node[2], text_lower
        )
    if kind == "and":
        return _evaluate_l3_boolean(node[1], text_lower) and _evaluate_l3_boolean(
            node[2], text_lower
        )
    if kind == "not":
        return not _evaluate_l3_boolean(node[1], text_lower)
    return False


def _comparable(text: str) -> str:
    """Letter case and full/half width never decide a match."""
    return unicodedata.normalize("NFKC", text).lower()


def _wanted_literals(query: str) -> list[str]:
    """The words an expression asks for, without the ones it excludes."""
    wanted: list[str] = []
    previous = ""
    for token in _lex_l3_query(query):
        if token.kind in ("TERM", "PHRASE") and previous != "NOT":
            literal = token.text.strip('"') if token.kind == "PHRASE" else token.text
            wanted.append(_comparable(literal))
        previous = token.text
    return [literal for literal in wanted if literal]


def _build_l3_matcher(query: str) -> Callable[[str], bool]:
    """Return a case-insensitive matcher for literal or FTS-boolean queries.

    Plain queries keep the historical single-substring match.  Queries
    containing explicit boolean/parenthesized structure (e.g. entity-expanded
    ``(A OR B) AND kw`` queries) are parsed and evaluated structurally so the
    fallback scan does not search for the operator string as one substring.
    """
    query_lower = _comparable(query)
    tokens = _lex_l3_query(query)
    has_boolean_structure = any(token.kind != "TERM" for token in tokens)
    parsed: tuple | None = None
    if has_boolean_structure:
        try:
            parsed = _L3BooleanParser(tokens).parse()
        except ValueError:
            parsed = None

    if parsed is None:

        def _literal_match(text: str) -> bool:
            return query_lower in _comparable(text)

        return _literal_match

    def _boolean_match(text: str) -> bool:
        return _evaluate_l3_boolean(parsed, _comparable(text))

    return _boolean_match


def _compute_fallback_relevance(title_match: bool, body_match_count: int) -> int:
    """Estimate fallback search relevance conservatively for file-scan results.

    Every result the scan produces is a literal match (the query occurs in the
    title or a body line), and a literal match is never dropped on a relevance
    floor: a match that clears only the floor is scored at the floor and
    admitted. Results that already scored above the floor keep their score.
    """
    if not title_match and not body_match_count:
        return 0
    score = 0
    if title_match:
        score += L3_TITLE_MATCH_BONUS
    score += min(body_match_count, 3) * L3_BODY_MATCH_PER_HIT
    return max(L3_MIN_FALLBACK_RELEVANCE, min(score, L3_MAX_FALLBACK_SCORE))


def search_l3_content(
    query: str,
    paths: Optional[List[str]] = None,
    *,
    alternate_query: str | None = None,
) -> List[Dict[str, Any]]:
    """
    L3: 内容层搜索 - 全文检索

    Args:
        query: 搜索关键词
        paths: 限定搜索范围（如果为None则搜索全部）
        alternate_query: 可选备用查询（例如实体展开后的布尔结构），与 query 任一匹配即命中
    """
    results = []
    query_matches = _build_l3_matcher(query)
    alternate_matches = (
        _build_l3_matcher(alternate_query)
        if alternate_query and alternate_query.strip() and alternate_query != query
        else None
    )

    def matches_text(text: str) -> bool:
        if query_matches(text):
            return True
        return alternate_matches(text) if alternate_matches is not None else False

    wanted = _wanted_literals(f"{query} {alternate_query or ''}")
    # This scan compares characters, and every date holds a 0, a 1 and a 2: the
    # date of an entry is looked at only when a year or a date is asked for.
    unread = set() if any(re.match(r"\d{4}", literal) for literal in wanted) else {"date"}

    def shows_match(text: str) -> bool:
        comparable = _comparable(text)
        return any(literal in comparable for literal in wanted)

    journals_dir = Path(os.path.normpath(get_journals_dir()))
    if paths:
        # A caller-supplied path list is still admitted by the one shared rule:
        # a digest, a derived index or a dot-directory copy is never scanned.
        # The admission check resolves both sides (the candidate set other
        # callers pass is already resolved) while the scanned path keeps the
        # caller's form, so result path fields are unchanged.
        admission_root = journals_dir.resolve()
        files_to_search = []
        for raw_path in paths:
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = get_user_data_dir() / candidate
            candidate = Path(os.path.normpath(candidate))
            if not candidate.exists():
                continue
            if is_live_fragment_path(candidate.resolve(), admission_root):
                files_to_search.append(candidate)
    else:
        # The one journals-tree walker: an entry file at any depth is a live
        # fragment, so the fallback scan sees the same set every other reader
        # sees (the month layout is not a rule of its own).
        files_to_search = list(iter_journal_files(journals_dir))

    for journal_file in files_to_search:
        try:
            # D6: decode strictly first. Bytes that are not UTF-8 cost the whole
            # fragment's metadata (same as its FTS raw-text row): the replaced
            # text is the searchable body, nothing is parsed from it.
            metadata: Dict[str, Any]
            body: str
            original: str
            try:
                content = journal_file.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                metadata = {}
                body = journal_file.read_text(encoding="utf-8", errors="replace")
                original = body
                indexable = empty_indexable_metadata()
            else:
                metadata, body = parse_frontmatter(content)
                parsed_indexable = normalize_indexable_metadata(metadata)
                if parsed_indexable is None:
                    # Same treatment as the fragment's FTS row: the whole file is
                    # searchable text, no metadata, date from the one date rule.
                    metadata, body = {}, content
                    parsed_indexable = empty_indexable_metadata()
                indexable = parsed_indexable
                # L3 content search matches the original text plus the note
                # texts (a search for the corrected word finds the fragment);
                # headers, markers, ``by``, ids and quotes are never searched
                # and never shown as context. The display label keeps coming
                # from the original text alone.
                original = split_fragment_notes(metadata, body).original_text
                body = original_and_note_texts(metadata, body)

            date = indexable_date(indexable, journal_file)

            # The entry matches as a whole, metadata included, exactly like its
            # index row; its lines only show where.
            title = indexable["title"]
            labels = [
                ", ".join(value) if isinstance(value, list) else str(value or "")
                for name, value in indexable.items()
                if name not in unread
            ]
            if not matches_text("\n".join([body, *labels])):
                continue
            title_match = shows_match(title)

            body_matches = []
            lines = body.split("\n")
            for i, line in enumerate(lines, 1):
                if shows_match(line):
                    # 提取上下文
                    start = max(0, i - 2)
                    end = min(len(lines), i + 1)
                    context = "\n".join(lines[start:end])
                    body_matches.append({"line": i, "context": context.strip()})

            # A match in the metadata alone is still a match.
            relevance = _compute_fallback_relevance(title_match, len(body_matches) or 1)

            if relevance >= L3_MIN_FALLBACK_RELEVANCE:
                path_fields = build_journal_path_fields(
                    journal_file,
                    journals_dir=get_journals_dir(),
                    user_data_dir=get_user_data_dir(),
                )

                results.append(
                    {
                        "date": date,
                        "title": title,
                        "kind": classify_journal_path(journal_file).value,
                        "entry_kind": classify_entry_kind(journal_file, metadata),
                        "display_label": display_label(title, original, journal_file),
                        **path_fields,
                        "title_match": title_match,
                        "body_matches": body_matches,
                        "match_count": len(body_matches) + (1 if title_match else 0),
                        "relevance": relevance,
                        "source": "content_search",
                        # 补充元数据字段
                        "location": indexable["location"],
                        "weather": indexable["weather"],
                        "mood": indexable["mood"],
                        "people": indexable["people"],
                        "tags": indexable["tags"],
                        "topic": indexable["topic"],
                        "abstract": indexable["abstract"],
                        "project": indexable["project"],
                        # 保留完整的 metadata 供后续使用
                        "metadata": metadata,
                    }
                )

        except (OSError, IOError):
            continue

    # 按匹配度排序
    results.sort(key=lambda x: x["match_count"], reverse=True)

    return results
