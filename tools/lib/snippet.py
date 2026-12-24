"""The passage of an entry that shows best why it was found.

SQLite's own ``snippet()`` compares every hit with every other one, so a long
question against one long entry takes minutes. This is linear in the text.
"""

from typing import Iterable

from .search_constants import SNIPPET_CHARS, SNIPPET_MAX_HITS_PER_TERM


def _hits(text: str, terms: Iterable[str]) -> list[tuple[int, int, str]]:
    lowered = text.lower()
    if len(lowered) != len(text):  # A few letters change length in lower case.
        lowered = text
    found = []
    for term in {term.lower() for term in terms if term}:
        at = lowered.find(term)
        for _ in range(SNIPPET_MAX_HITS_PER_TERM):
            if at < 0:
                break
            found.append((at, at + len(term), term))
            at = lowered.find(term, at + len(term))
    return sorted(found)


def _best_window(hits: list[tuple[int, int, str]]) -> tuple[int, int]:
    """First and last hit of the window showing the most different terms."""
    best, best_count, first = (0, 0), 0, 0
    inside: dict[str, int] = {}
    for last, (_, end, term) in enumerate(hits):
        inside[term] = inside.get(term, 0) + 1
        while first < last and end - hits[first][0] > SNIPPET_CHARS:
            gone = hits[first][2]
            inside[gone] -= 1
            if not inside[gone]:
                del inside[gone]
            first += 1
        if len(inside) > best_count:
            best, best_count = (first, last), len(inside)
    return best


def make_snippet(text: str, terms: Iterable[str]) -> str:
    """At most about ``SNIPPET_CHARS`` characters of ``text``, hits in ``<mark>``."""
    hits = _hits(text, terms)
    start, stop = 0, len(text)
    if stop > SNIPPET_CHARS:
        if hits:
            first, last = _best_window(hits)
            spare = max(0, SNIPPET_CHARS - (hits[last][1] - hits[first][0]))
            start = max(0, hits[first][0] - spare // 2)
        stop = min(len(text), start + SNIPPET_CHARS)
        start = max(0, stop - SNIPPET_CHARS)

    parts, at = ["..."] if start else [], start
    for begin, end, _ in hits:
        begin, end = max(begin, start), min(end, stop)
        if end <= at or begin >= stop:
            continue
        if begin > at:
            parts += [text[at:begin], "<mark>", text[begin:end], "</mark>"]
        elif parts and parts[-1] == "</mark>":  # Touching hits read as one.
            parts[-1:] = [text[at:end], "</mark>"]
        else:
            parts += ["<mark>", text[at:end], "</mark>"]
        at = end
    parts.append(text[at:stop])
    return "".join(parts) + ("..." if stop < len(text) else "")
