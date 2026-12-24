"""Plain question -> the terms search looks for.

Every term is alternative evidence: more words rank entries, they never exclude
one. jieba only *suggests* terms here; how it cuts a sentence can no longer hide
an entry, because the index matches characters (``tools/lib/fts_query.py``).
"""

import re
from typing import Iterable

from ..lib.chinese_tokenizer import CHINESE_STOP_WORDS, is_cjk, suggest_words
from ..lib.fts_query import fold, index_tokens, quote
from ..lib.search_constants import MAX_QUERY_TERMS
from .stopwords import load_stopwords

_QUOTED = re.compile(r'"([^"]*)"')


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
            parts = index_tokens(run)
            if len(parts) > 1:
                found += [part for part in parts if len(part) > 1 and part.isalpha()]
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


def build_plain_query(query: str, also: Iterable[str] = ()) -> tuple[str, int]:
    """FTS expression for a query without operators, and how many terms it dropped.

    Every term is alternative evidence (``OR``): more words rank entries, they
    never exclude one. Quoted parts and ``also`` (names of a recognised person
    or place, other wordings from the host agent) are searched as written.
    """
    quoted = [part.strip() for part in _QUOTED.findall(query)]
    free = _QUOTED.sub(" ", query)
    terms = [*quoted, *query_words(free), *_character_pairs(free), *(str(term) for term in also)]
    distinct: dict[str, str] = {}
    for term in terms:
        if key := " ".join(index_tokens(fold(term))):
            distinct.setdefault(key, term)
    kept = list(distinct.values())[:MAX_QUERY_TERMS]
    return " OR ".join(quote(term) for term in kept), len(distinct) - len(kept)
