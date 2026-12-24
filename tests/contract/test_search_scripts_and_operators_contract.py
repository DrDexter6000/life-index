"""Contract: scripts, operators and other wordings never cost an entry (CHARTER §1.11).

Every case states a rule over whole classes of input: any piece of any script is
found, a further wording only ever adds, searching with and without the index
agrees, and what cannot be searched is said.
"""

import json
from pathlib import Path

import pytest

from tools.build_index import build_all
from tools.search_journals.__main__ import run_search
from tools.search_journals.orchestrator import SmartSearchOrchestrator

TEXTS = {
    "latin": "Walked along the canal with B2 and seat 7 empty",
    "wide latin": "Ｔｈｅ ＡＢＣ exam costs １２８",
    "accents": "Déjeuner au café près de la forêt",
    "half-width kana": "ｶﾀｶﾅ の ﾊﾟｰﾃｨｰ",
    "kana": "おばあちゃんと映画を見た",
    "korean": "대한민국 서울에서 영화관 옆 집",
    "thai": "ไปเที่ยวทะเลกับครอบครัว",
    "arabic": "ذهبت إلى المدرسة اليوم",
    "cyrillic": "Гуляли по набережной вечером",
    "rare han": "他叫𠮷野家老板",
    "compatibility han": "住在\uf9d8城",
    "emoji": "生日🙂蛋糕 smile🙂B2",
    "stop words": "May will not do it",
    "han": "下班后去看电影，影院很空",
}
NAMES = {
    kind: f"life-index_2024-03-{day:02d}_001.md" for day, kind in enumerate(sorted(TEXTS), start=1)
}


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    root = tmp_path_factory.mktemp("scripts") / "Life-Index"
    folder = root / "Journals" / "2024" / "03"
    folder.mkdir(parents=True)
    for kind, text in TEXTS.items():
        (folder / NAMES[kind]).write_text(
            f"---\ntitle: note\ndate: {NAMES[kind][11:21]}\ntopic: [life]\n---\n\n{text}\n",
            encoding="utf-8",
        )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LIFE_INDEX_DATA_DIR", str(root))
        build_all(incremental=False)
        yield root


def _search(query, **options):
    result = run_search(query=query, limit=0, **options)
    return {Path(row["path"]).name for row in result["merged_results"]}, result


PIECES = [
    ("latin", ["canal", "B2", "seat 7", "B2-foo", "B2,forest", "7-foo", "anal"]),
    ("wide latin", ["ＡＢＣ", "ABC", "abc", "１２８", "128", '"ABC exam"']),
    ("accents", ["cafe", "café", "CAFÉ", "foret"]),
    ("half-width kana", ["ｶﾀｶﾅ", "カタカナ", "タカ", "パーティー", "ﾊﾟｰﾃｨｰ"]),
    ("kana", ["おばあちゃん", "ばあ", "映画", "見た"]),
    ("korean", ["대한민국", "민국", "화관", "에서", "집", "영화관 옆"]),
    ("thai", ["ทะเล", "ไปเที่ยวทะเลกับครอบครัว"]),
    ("arabic", ["المدرسة", "مدرسة"]),
    ("cyrillic", ["НАБЕРЕЖНОЙ", "береж"]),
    ("rare han", ["𠮷野家", "𠮷", "野家"]),
    ("compatibility han", ["\uf9d8城", "律城"]),
    ("emoji", ["蛋糕", "生日🙂蛋糕", "smile", "smile🙂B2", "🙂"]),
    ("stop words", ["May", "will", "the May"]),
    ("han", ["影院", "看电影", "下班 后"]),
]


@pytest.mark.parametrize("kind, query", [(kind, q) for kind, queries in PIECES for q in queries])
def test_a_piece_of_any_script_is_found(archive, kind, query) -> None:
    found, result = _search(query)
    assert NAMES[kind] in found, result["overview"]


@pytest.mark.parametrize("kind", sorted(TEXTS))
def test_an_entry_is_shown_as_it_was_written(archive, kind) -> None:
    _, result = _search(TEXTS[kind])
    shown = next(row for row in result["merged_results"] if NAMES[kind] in row["path"])
    plain = shown["snippet"].replace("<mark>", "").replace("</mark>", "")
    assert TEXTS[kind] in plain


QUESTIONS = [
    "May",
    "the",
    "看电影",
    "canal OR 影院",
    "canal AND seat",
    "canal NOT index",
    "canal NOT exam",
    '"看电影"',
    "(canal OR café) NOT 影院",
    "7",
]
WORDINGS = [
    ["movie"],
    ["the"],
    ['"life-index_2030-01-01_001"'],
    ["life-index_2024-03-01_001"],
    ['"' + "x " * 1500 + '"'],
    ["y" * 40000],
    ["AND", "NOT canal", "((("],
    [f"word{number}" for number in range(400)],
]


@pytest.mark.parametrize("query", QUESTIONS)
@pytest.mark.parametrize("also", WORDINGS, ids=lambda also: also[0][:12])
def test_another_wording_only_ever_adds(archive, query, also) -> None:
    alone, _ = _search(query)
    together, _ = _search(query, also=also)
    assert alone <= together


OVERLONG = {
    "a wording": ("canal", ["y" * 40000]),
    "a quoted wording": ("canal AND seat", ['"' + "x " * 1500 + '"']),
    "a word": ("z" * 40000 + " canal", []),
    "many words": ("canal " + " ".join(f"w{number}" for number in range(1500)), []),
}


@pytest.mark.parametrize("case", OVERLONG)
def test_what_does_not_fit_is_said_and_the_rest_still_searched(archive, case) -> None:
    query, also = OVERLONG[case]
    found, result = _search(query, also=also)
    assert NAMES["latin"] in found
    assert "query_too_long" in result["retrieval_coverage"]["partial_reasons"]


@pytest.mark.parametrize("query", [*QUESTIONS, "canal AND note", "ＡＢＣ", "canal NOT note"])
def test_searching_without_the_index_agrees(archive, query) -> None:
    indexed, _ = _search(query)
    scanned, result = _search(query, use_index=False)
    assert indexed <= scanned
    if " " in query or '"' in query:
        assert indexed == scanned, result["overview"]


def test_neighbouring_words_in_parentheses_mean_and(archive) -> None:
    found, _ = _search("(影院 OR canal seat)")
    assert found == {NAMES["han"], NAMES["latin"]}


def test_a_quoted_phrase_ignores_punctuation_but_not_words(archive) -> None:
    assert _search('"看电影影院"')[0] == {NAMES["han"]}
    assert _search('"电影很空"')[0] == set()


def test_not_excludes_whole_words_only(archive) -> None:
    found, _ = _search("canal NOT sea")
    assert found == {NAMES["latin"]}


def test_and_not_is_not(archive) -> None:
    for query in ("canal NOT 影院", "canal AND NOT 影院", "(canal AND NOT 影院)"):
        found, _ = _search(query)
        assert found == {NAMES["latin"]}


@pytest.mark.parametrize("query", ["NOT canal", "(NOT canal)", "seat AND (NOT canal)"])
def test_not_with_nothing_before_it_is_refused_never_turned_around(archive, query) -> None:
    result = run_search(query=query)
    assert result["success"] is False
    assert "A NOT B" in result["error"]["message"]


@pytest.mark.parametrize("query", ["2024-3-1", "2024/3/1", "2024-03-01", "2024.03.01"])
@pytest.mark.parametrize("use_index", [True, False])
def test_a_date_is_found_however_it_is_typed(archive, query, use_index) -> None:
    found, _ = _search(query, use_index=use_index)
    assert min(NAMES.values()) in found


@pytest.mark.parametrize("use_index", [True, False])
def test_counts_per_wording_are_true_or_absent(archive, use_index) -> None:
    for query in ("canal", "canal AND seat", '"canal with"'):
        _, result = _search(query, also=["影院"], use_index=use_index)
        overview = result["overview"]
        assert overview["total_matches"] == 2
        assert overview.get("by_wording") in (None, {query: 1, "影院": 1})
        if query == "canal":
            assert "by_wording" in overview
            assert overview["by_match_level"]["literal"] == 1


def test_matches_outside_a_filter_are_counted_or_said_to_be_uncounted(archive) -> None:
    _, indexed = _search("canal", date_from="2025-01-01")
    _, scanned = _search("canal", date_from="2025-01-01", use_index=False)
    assert indexed["overview"]["outside_filters"] == 1
    assert "outside the given filters" in scanned["overview"]["hint"]


def test_a_repeated_word_or_an_absurd_time_is_no_obstacle(archive) -> None:
    for query in ("canal " * 1500, "过去999999999天 canal"):
        found, _ = _search(query)
        assert NAMES["latin"] in found


def test_an_expression_too_deep_is_refused_in_words(archive) -> None:
    deep = "(" * 1100 + "canal AND seat" + ")" * 1100
    result = run_search(query=deep)
    assert result["success"] is False
    assert "nested" in json.dumps(result["error"])


def test_a_negative_offset_is_refused(archive) -> None:
    assert run_search(query="canal", offset=-1)["success"] is False


@pytest.mark.parametrize(
    "question", ["今年写了多少篇日志", "how many journal entries this year", "canal"]
)
def test_a_counting_question_still_gets_the_overview(archive, question) -> None:
    result = SmartSearchOrchestrator().search(question, also=["影院"])
    assert list(result)[:2] == ["success", "overview"]
    assert NAMES["han"] in {Path(row["path"]).name for row in result["filtered_results"]}


def test_a_count_beyond_the_calendar_does_not_crash(archive) -> None:
    result = SmartSearchOrchestrator().search("past 999999999999 days late sleep count")
    assert "overview" in result


def test_no_word_is_translated_or_corrected_behind_the_users_back(archive) -> None:
    from tools.search_journals.query_preprocessor import build_search_plan

    for query in ("birthday", "生日", "life indx"):
        assert build_search_plan(query).normalized_query == query


def test_a_known_name_is_searched_next_to_the_users_spelling(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    folder = tmp_path / "Journals" / "2024" / "03"
    folder.mkdir(parents=True)
    (tmp_path / "entity_graph.yaml").write_text(
        "entities:\n  - id: zoe\n    type: actor\n    primary_name: Zoe\n"
        "    aliases: [Z, Zero]\n    relationships: []\n",
        encoding="utf-8",
    )
    for number, body in enumerate(["Z cake", "Zoe cake", "Zero cake", "cake"], start=1):
        (folder / f"life-index_2024-03-01_{number:03d}.md").write_text(
            f"---\ntitle: note\ndate: 2024-03-01\ntopic: [life]\n---\n\n{body}\n", encoding="utf-8"
        )
    build_all(incremental=False)
    found, _ = _search("Z AND cake")
    assert found == {f"life-index_2024-03-01_{number:03d}.md" for number in (1, 2, 3)}
    for query, numbers in {
        '"Zoe" AND cake': (2,),  # a quoted name is searched as written
        "(Zoe OR nobody) AND cake": (2, 3),  # with its names of two letters or more
        "cake AND NOT Zoe": (1, 4),
    }.items():
        found, _ = _search(query)
        assert found == {f"life-index_2024-03-01_{number:03d}.md" for number in numbers}, query


@pytest.mark.parametrize("use_index", [True, False])
def test_a_date_filter_goes_by_the_date_in_the_entry(tmp_path, monkeypatch, use_index) -> None:
    """An entry whose date was corrected keeps its first file name."""
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    folder = tmp_path / "Journals" / "2024" / "03"
    folder.mkdir(parents=True)
    name = "life-index_2024-03-01_001.md"
    (folder / name).write_text(
        "---\ntitle: note\ndate: 2024-05-15\ntopic: [life]\n---\n\ncanal\n", encoding="utf-8"
    )
    build_all(incremental=False)
    for query in (None, "canal"):
        for inside in (
            {"date_from": "2024-05-10", "date_to": "2024-05-20"},
            {"year": 2024, "month": 5},
            {"year": 2024},
        ):
            assert _search(query, use_index=use_index, **inside)[0] == {name}, inside
        for outside in (
            {"date_from": "2024-03-01", "date_to": "2024-03-31"},
            {"year": 2024, "month": 3},
            {"year": 2024, "date_from": "2024-06-01"},
        ):
            assert _search(query, use_index=use_index, **outside)[0] == set(), outside
