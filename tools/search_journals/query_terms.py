"""Plain question -> the terms search looks for.

Every term is alternative evidence: more words rank entries, they never exclude
one. jieba only *suggests* terms here; how it cuts a sentence can no longer hide
an entry, because the index matches characters (``tools/lib/fts_query.py``).
"""

import re
from typing import Iterable

from ..lib.chinese_tokenizer import CHINESE_STOP_WORDS, is_cjk, suggest_words
from ..lib.fts_query import fold, index_tokens, quote
from ..lib.fts_search import MAX_FTS_MATCH_QUERY_CHARS, MAX_FTS_MATCH_QUERY_TOKENS
from ..lib.search_constants import MAX_QUERY_TERMS
from .stopwords import load_stopwords

_QUOTED = re.compile(r'"([^"]*)"')
_ONE_NUMBER = re.compile(r"\d+([-/.:]\d+)+")
_DATE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")


def _split_scripts(text: str) -> list[tuple[bool, str]]:
    """Runs of ``(is_cjk, run)``; spaces always end a run."""
    runs: list[tuple[bool, str]] = []
    for piece in text.split():
        for char in piece:
            han = is_cjk(char)
            if runs and runs[-1][0] == han and runs[-1][1]:
                runs[-1] = (han, runs[-1][1] + char)
            else:
                runs.append((han, char))
        runs.append((False, ""))
    return [(han, run) for han, run in runs if run]


def query_words(text: str) -> list[str]:
    """The words of a plain query, without stop words.

    When nothing but stop words was asked for, they are the query.
    """
    english_stop_words = load_stopwords("en")
    words: list[str] = []
    content: list[str] = []
    for han, run in _split_scripts(text):
        if han:
            found = suggest_words(run)
            content += [word for word in found if word not in CHINESE_STOP_WORDS]
        else:
            run = run.strip("".join({c for c in run if not c.isalnum()}))
            found = [run] if run else []
            # "wao-orchestrator" is asked for as a whole, and also by its words.
            # "2026-12-24" or "3.14" is one thing; its pieces mean something else.
            parts = index_tokens(run)
            if len(parts) > 1 and not _ONE_NUMBER.fullmatch(run):
                found += parts
            content += [word for word in found if word.lower() not in english_stop_words]
        words += found
    return list(dict.fromkeys(content or words))


def smallest_words(words: Iterable[str]) -> set[str]:
    """Drop words made up of other words: 重庆火锅 next to 重庆 and 火锅."""
    distinct = {word.lower() for word in words}

    def is_made_up(word: str) -> bool:
        rest = word
        for part in sorted(distinct - {word}, key=len, reverse=True):
            if part in word:
                rest = rest.replace(part, "")
        return not rest

    return {word for word in distinct if not is_made_up(word)}


def _character_pairs(text: str) -> list[str]:
    """Neighbouring Chinese characters: how close an entry comes to the wording."""
    return [
        run[start : start + 2]
        for han, run in _split_scripts(text)
        if han
        for start in range(len(run) - 1)
    ]


def _terms(text: str) -> list[str]:
    quoted = [part.strip() for part in _QUOTED.findall(text)]
    free = _QUOTED.sub(" ", text)
    # Entries are dated 2026-03-01, however the date is typed.
    dates = ["-".join((y, m.zfill(2), d.zfill(2))) for y, m, d in _DATE.findall(free)]
    return [*quoted, *dates, *query_words(free), *_character_pairs(free)]


def build_plain_query(
    texts: Iterable[str], also: Iterable[str] = (), *, after: str = ""
) -> tuple[str, int]:
    """FTS expression for wordings without operators, and how many terms it dropped.

    Every term is alternative evidence (``OR``): more words rank entries, they
    never exclude one. Each wording is read on its own, so none can change what
    another one finds. Quoted parts and ``also`` (names of a recognised person or
    place) are searched as written. ``after`` is an expression the result is
    added to; it takes its share of the size limit first, then the earlier terms.
    """
    distinct: dict[str, str] = {}
    for term in [*(term for text in texts for term in _terms(text)), *map(str, also)]:
        if key := " ".join(index_tokens(fold(term))):
            distinct.setdefault(key, quote(term))
    kept: list[str] = []
    chars, tokens = len(after), len(after.split())
    for term in distinct.values():
        size, count = len(term) + 4, len(term.split()) + 1
        if (
            len(kept) < MAX_QUERY_TERMS
            and chars + size <= MAX_FTS_MATCH_QUERY_CHARS
            and tokens + count <= MAX_FTS_MATCH_QUERY_TOKENS
        ):
            kept.append(term)
            chars, tokens = chars + size, tokens + count
    return " OR ".join(kept), len(distinct) - len(kept)
