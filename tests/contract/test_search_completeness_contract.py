"""Contract: whatever the user remembers literally, search finds (CHARTER §1.11).

No expected answers are written down here. The archive is cut from this
repository's own prose, the queries are random fragments of it, and the truth is
a plain scan of the text that was written. The seed changes on every run and is
printed on failure, so nothing can be tuned to pass a known list; rerun one with
``LIFE_INDEX_TEST_SEED=<seed>``.
"""

import json
import os
import random
import re
import unicodedata
from pathlib import Path

import pytest

from tools.build_index import build_all
from tools.lib.chinese_tokenizer import is_cjk
from tools.search_journals.core import hierarchical_search

REPO = Path(__file__).resolve().parents[2]
ENTRIES = 240
QUERIES_PER_KIND = 40
WORD = re.compile(r"[A-Za-z]{4,}")


def _paragraphs() -> list[str]:
    texts = [REPO / "README.md", REPO / "CHARTER.md", REPO / "SKILL.md", *REPO.glob("docs/*.md")]
    found = []
    for path in sorted(texts):
        for line in path.read_text(encoding="utf-8").splitlines():
            line = re.sub(r"[`*#>|\[\]_~<]", " ", line).strip(" -")
            if sum(map(is_cjk, line)) >= 30:
                found.append(line)
    return found


def _fold(text: str) -> str:
    """Case and punctuation do not matter; boundaries of spaced words do."""
    text = unicodedata.normalize("NFKC", text).lower()
    text = " ".join("".join(c if c.isalnum() else " " for c in text).split())
    return re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])", "", text)


def _han_run(rng: random.Random, text: str, size: int) -> str | None:
    runs = [run for run in re.findall(r"[\u4e00-\u9fff]+", text) if len(run) >= size]
    if not runs:
        return None
    run = rng.choice(runs)
    start = rng.randrange(len(run) - size + 1)
    return run[start : start + size]


class Archive:
    def __init__(self, root: Path) -> None:
        chosen = os.environ.get("LIFE_INDEX_TEST_SEED")
        self.seed = int(chosen) if chosen else random.SystemRandom().getrandbits(32)
        self.rng = random.Random(self.seed)
        lines = _paragraphs()
        self.fields: dict[str, dict[str, str]] = {}
        for index in range(ENTRIES):
            year, month, day = 2020 + index % 7, index % 12 + 1, index % 28 + 1
            body, title, abstract, tag, place, person = (self.rng.choice(lines) for _ in range(6))
            fields = {
                "title": title[:18],
                "abstract": abstract[:60],
                "tags": _han_run(self.rng, tag, 4) or "标签",
                "location": _han_run(self.rng, place, 5) or "地点",
                "people": _han_run(self.rng, person, 3) or "人物",
                "body": body,
            }
            name = f"life-index_{year}-{month:02d}-{day:02d}_{index + 1:03d}.md"
            folder = root / "Journals" / str(year) / f"{month:02d}"
            folder.mkdir(parents=True, exist_ok=True)
            quoted = {key: json.dumps(value, ensure_ascii=False) for key, value in fields.items()}
            (folder / name).write_text(
                f"---\ntitle: {quoted['title']}\ndate: {year}-{month:02d}-{day:02d}\n"
                f"abstract: {quoted['abstract']}\ntags: [{quoted['tags']}]\n"
                f"location: {quoted['location']}\npeople: [{quoted['people']}]\n"
                f"topic: [life]\n---\n\n{fields['body']}\n",
                encoding="utf-8",
            )
            self.fields[name] = {key: _fold(value) for key, value in fields.items()}

    def containing(self, fragment: str) -> set[str]:
        wanted = _fold(fragment)
        return {
            name
            for name, fields in self.fields.items()
            if any(wanted in text for text in fields.values())
        }

    def fragment(self, kind: str) -> str | None:
        name = self.rng.choice(sorted(self.fields))
        text = self.fields[name][self.rng.choice(["body", "body", *self.fields[name]])]
        if kind.startswith("han"):
            return _han_run(self.rng, text, int(kind[3:]))
        words = WORD.findall(text)
        if not words:
            return None
        word = self.rng.choice(words)
        if kind == "latin_word":
            return word
        start = self.rng.randrange(len(word) - 2)
        return word[start : start + 3]


@pytest.fixture(scope="module")
def archive(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("completeness") / "Life-Index"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LIFE_INDEX_DATA_DIR", str(root))
        built = Archive(root)
        build_all(incremental=False)
        yield built


def _found(query: str) -> tuple[set[str], dict]:
    result = hierarchical_search(query=query)
    return {Path(row["path"]).name for row in result["merged_results"]}, result


def _draw(archive: Archive, kind: str) -> list[str]:
    drawn = (archive.fragment(kind) for _ in range(QUERIES_PER_KIND * 6))
    return [fragment for fragment in drawn if fragment][:QUERIES_PER_KIND]


@pytest.mark.parametrize(
    "kind", ["han1", "han2", "han3", "han4", "han8", "latin_word", "latin_piece"]
)
def test_a_literal_fragment_finds_every_entry_containing_it(archive, kind: str) -> None:
    lost = {}
    for query in _draw(archive, kind):
        found, _ = _found(query)
        if missing := archive.containing(query) - found:
            lost[query] = sorted(missing)
    assert not lost, f"seed={archive.seed}: {lost}"


def test_more_words_never_hide_what_fewer_words_found(archive) -> None:
    queries = _draw(archive, "han2")
    lost = {}
    for first, second in zip(queries, queries[1:]):
        found, _ = _found(f"{first} {second}")
        if missing := (archive.containing(first) | archive.containing(second)) - found:
            lost[first, second] = sorted(missing)
    assert not lost, f"seed={archive.seed}: {lost}"


@pytest.mark.parametrize("when", ["去年", "夏天", "第一天", "上个月", "三月", "2023年", "最近"])
def test_a_time_word_in_the_question_hides_nothing(archive, when: str) -> None:
    lost = {}
    for query in _draw(archive, "han3")[:8]:
        found, _ = _found(f"{when} {query}")
        if missing := archive.containing(query) - found:
            lost[query] = sorted(missing)
    assert not lost, f"seed={archive.seed}: {lost}"


def test_an_explicit_date_range_still_filters(archive) -> None:
    query = _draw(archive, "han1")[0]
    result = hierarchical_search(query=query, date_from="2023-01-01", date_to="2023-12-31")
    names = {Path(row["path"]).name for row in result["merged_results"]}
    assert names == {n for n in archive.containing(query) if "_2023-" in n}, archive.seed


def test_quoting_a_fragment_finds_exactly_the_entries_containing_it(archive) -> None:
    for query in _draw(archive, "han4")[:15]:
        found, _ = _found(f'"{query}"')
        assert found == archive.containing(query), (archive.seed, query)


def test_either_or_queries_find_both_sides(archive) -> None:
    queries = _draw(archive, "han3")[:12]
    for first, second in zip(queries, queries[1:]):
        found, _ = _found(f"{first} OR {second}")
        assert found >= archive.containing(first) | archive.containing(second), archive.seed


def test_a_question_too_long_to_search_whole_says_so(archive) -> None:
    text = "".join(fields["body"] for fields in archive.fields.values())[:6000]
    _, result = _found(text)
    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert "query_too_long" in coverage["partial_reasons"]


def test_a_long_question_within_the_limit_keeps_its_last_words(archive) -> None:
    name, fields = max(archive.fields.items(), key=lambda item: len(item[1]["body"]))
    tail = _han_run(archive.rng, fields["body"], 6)
    filler = " ".join(f"无关词{index}号" for index in range(40))
    found, result = _found(f"{filler} {tail}")
    assert name in found, (archive.seed, tail)
    assert result["retrieval_coverage"]["status"] == "complete"
