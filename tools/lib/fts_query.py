"""Literals -> FTS5 expressions that match the index's own tokens.

The body and metadata columns are indexed one Chinese character per token (see
``segment_for_fts_lossless``), and FTS5 stores positions, so a run of Chinese
characters is found by a phrase of its characters wherever word segmentation
would have cut the text (CHARTER §1.11).

Other scripts are indexed by whole word. A piece from inside a word is found by
looking the piece up in the index's own vocabulary.
"""

import sqlite3
import unicodedata

from .chinese_tokenizer import is_cjk


def fold(text: str) -> str:
    """Fold case and diacritics the way the index's ``unicode61`` tokenizer does."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    bare = "".join(char for char in decomposed if not unicodedata.combining(char))
    return unicodedata.normalize("NFC", bare)  # Korean letters back into syllables


def index_tokens(text: str) -> list[str]:
    """The tokens the index stores for ``text``, in order."""
    tokens: list[str] = []
    word = ""
    for char in text:
        if char.isalnum() and not is_cjk(char):
            word += char
            continue
        if word:
            tokens.append(word)
            word = ""
        if is_cjk(char):
            tokens.append(char)
    if word:
        tokens.append(word)
    return tokens


def quote(literal: str) -> str:
    """One FTS5 string literal."""
    return '"' + literal.replace('"', '""') + '"'


def _is_word(token: str) -> bool:
    return not is_cjk(token[0])


class Vocabulary:
    """Words the index holds and their folded form, to find a piece inside a word."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._words: list[tuple[str, str]] | None = None

    def words(self) -> list[tuple[str, str]]:
        if self._words is None:
            self._conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS temp.journal_words "
                "USING fts5vocab(main, journals, row)"
            )
            # Two ranges skip the Chinese characters, by far the longest entries.
            self._words = [
                (row[0], row[0] if row[0].isascii() else fold(row[0]))
                for low, high in (("", "\u3400"), ("\ua000", "\uf900"))
                for row in self._conn.execute(
                    "SELECT term FROM temp.journal_words WHERE term >= ? AND term < ?", (low, high)
                )
            ]
        return self._words


def _phrase(tokens: list[str], *, prefix: bool = False) -> str:
    return quote(" ".join(tokens)) + ("*" if prefix else "")


def _is_single_letter(text: str) -> bool:
    """A lone letter of an alphabet; one Korean or Japanese syllable is a word."""
    return len(text) == 1 and unicodedata.category(text) != "Lo"


def render_literal(
    literal: str, vocabulary: Vocabulary | None = None, *, whole_words: bool = False
) -> str:
    """The FTS expression for one literal.

    A word also matches the longer words it starts ("run" -> "running"), unless
    ``whole_words`` is asked for. With a ``vocabulary`` it matches inside words too.
    """
    tokens = index_tokens(literal)
    if not tokens:
        return quote(literal)
    if len(tokens) == 1 and tokens[0].isdecimal() and len(tokens[0]) < 4:
        # "3" in a question is a count, not the third of every month: every
        # stored date holds such numbers.
        prefix = f" OR {_phrase(tokens, prefix=True)}" if len(tokens[0]) > 1 else ""
        return f"(- {{date}} : ({_phrase(tokens)}{prefix}))"
    options = [_phrase(tokens)]
    ends_in_word = _is_word(tokens[-1])
    # A lone letter would match every word starting with it.
    if ends_in_word and not whole_words and not _is_single_letter("".join(tokens)):
        options.append(_phrase(tokens, prefix=True))
    if vocabulary is not None and _is_word(tokens[0]) and not _is_single_letter(tokens[0]):
        piece = fold(tokens[0])
        if len(tokens) == 1:
            options += [_phrase([word]) for word, form in vocabulary.words() if piece in form[1:]]
        else:
            options += [
                _phrase([word, *tokens[1:]], prefix=ends_in_word)
                for word, form in vocabulary.words()
                if form != piece and form.endswith(piece)
            ]
    return options[0] if len(options) == 1 else "(" + " OR ".join(options) + ")"
