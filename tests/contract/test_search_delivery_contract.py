"""Contract: a page of results never passes for the whole answer (CHARTER §1.11).

Every public search entry says at the very beginning how many entries match and
how to get the next page, because a host may cut a long output. Reading all pages
yields every matching entry exactly once, and a page does not grow with the
number of matches.
"""

import json
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tools.build_index import build_all
from tools.host_agent_channel.dispatcher import dispatch
from tools.search_journals.__main__ import run_search
from tools.search_journals.coverage import build_retrieval_coverage
from tools.search_journals.orchestrator import SmartSearchOrchestrator
from tools.search_journals.overview import build_overview

REPO = Path(__file__).resolve().parents[2]
READ_FIRST = 2048
QUERY = "晚饭后散步"


def _write(root: Path, number: int, body: str) -> str:
    year, month, day = 2019 + number % 8, number % 12 + 1, number % 28 + 1
    name = f"life-index_{year}-{month:02d}-{day:02d}_{number + 1:03d}.md"
    folder = root / "Journals" / str(year) / f"{month:02d}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(
        f"---\ntitle: 记录{number}\ndate: {year}-{month:02d}-{day:02d}\n"
        f"topic: [{'life' if number % 3 else 'work'}]\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return name


def _fill(root: Path, count: int) -> set[str]:
    """``count`` entries that match in different degrees, and some that do not."""
    bodies = ["今天晚饭后散步，天气很好。", "散步回来才吃晚饭。", "一个人去河边散步。"]
    matching = {_write(root, n, f"{bodies[n % 3]}编号{n}") for n in range(count)}
    for n in range(count, count + 10):
        _write(root, n, "Nothing of interest happened.")
    build_all(incremental=False)
    return matching


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    return tmp_path


def _cli(*arguments: str) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "tools", *arguments],
        cwd=REPO,
        capture_output=True,
        timeout=120,
        check=True,
    )
    return done.stdout.decode("utf-8")


def _mcp(**parameters) -> str:
    return json.dumps(dispatch("search", parameters), ensure_ascii=False, separators=(",", ":"))


ENTRIES = {
    "search": lambda: _cli("search", "--query", QUERY),
    "search --compact": lambda: _cli("search", "--query", QUERY, "--compact"),
    "smart-search": lambda: _cli("smart-search", "--query", QUERY),
    "MCP search": lambda: _mcp(query=QUERY),
    "MCP search compact": lambda: _mcp(query=QUERY, compact=True),
}


@pytest.mark.parametrize("entry", ENTRIES)
def test_the_beginning_of_the_output_says_how_much_there_is(archive, entry):
    matching = _fill(archive, 60)
    text = ENTRIES[entry]()
    beginning = text.encode("utf-8")[:READ_FIRST].decode("utf-8", errors="ignore")
    found = re.search(r'"total_matches":\s*(\d+)', beginning)
    following = re.search(r'"next_offset":\s*(\d+)', beginning)
    assert found and int(found[1]) == len(matching), beginning
    assert following and 0 < int(following[1]) < len(matching), beginning
    assert "More exist" in beginning


def _pages(fetch) -> tuple[list[str], list[dict]]:
    names: list[str] = []
    overviews: list[dict] = []
    offset: int | None = 0
    while offset is not None:
        items, overview = fetch(offset)
        names += [Path(item["rel_path"]).name for item in items]
        overviews.append(overview)
        offset = overview["next_offset"]
    return names, overviews


def _search_page(size: int, **filters):
    def fetch(offset: int):
        result = run_search(query=QUERY, limit=size, offset=offset, **filters)
        return result["merged_results"], result["overview"]

    return fetch


def _smart_page(offset: int):
    result = SmartSearchOrchestrator().search(QUERY, offset=offset)
    return result["filtered_results"], result["overview"]


@pytest.mark.parametrize("entry", ["search", "smart-search"])
def test_all_pages_together_are_the_whole_answer(archive, entry):
    matching = _fill(archive, 70)
    size = random.SystemRandom().randint(3, 25)
    names, overviews = _pages(_search_page(size) if entry == "search" else _smart_page)
    assert len(names) == len(set(names)), f"repeated entries at page size {size}"
    assert set(names) == matching, f"lost entries at page size {size}"
    assert len({overview["result_set"] for overview in overviews}) == 1


def test_counts_by_year_and_by_match_level_add_up(archive):
    matching = _fill(archive, 60)
    overview = run_search(query=QUERY)["overview"]
    assert sum(overview["by_year"].values()) == len(matching)
    assert sum(overview["by_match_level"].values()) == len(matching)
    for year, count in overview["by_year"].items():
        assert run_search(query=QUERY, year=int(year))["overview"]["total_matches"] == count


@pytest.mark.parametrize(
    "filters",
    [
        {"year": 2022},
        {"date_from": "2021-01-01", "date_to": "2022-06-30"},
        {"topic": "work"},
        {"topic": "work", "date_from": "2099-01-01"},
    ],
)
def test_a_filter_says_how_much_it_leaves_out(archive, filters):
    matching = _fill(archive, 60)
    overview = run_search(query=QUERY, **filters)["overview"]
    assert overview["total_matches"] < len(matching)
    assert overview["total_matches"] + overview["outside_filters"] == len(matching)
    assert "outside the given filters" in overview["hint"]


def test_an_entry_written_between_two_pages_is_noticed(archive):
    _fill(archive, 40)
    fetch = _search_page(10)
    _, first = fetch(0)
    _write(archive, 500, "晚饭后散步，又一次。")
    _, second = fetch(10)
    assert second["result_set"] != first["result_set"]
    assert second["total_matches"] == first["total_matches"] + 1


@pytest.mark.parametrize("entry", ENTRIES)
def test_a_page_does_not_grow_with_the_number_of_matches(archive, entry):
    _fill(archive, 40)
    few = len(ENTRIES[entry]())
    _fill(archive, 400)
    many = len(ENTRIES[entry]())
    assert many < few * 1.2


def test_the_overview_stays_short_for_a_lifetime_of_entries():
    matches = [
        {
            "path": f"Journals/{1950 + n % 90}/01/life-index_{n}.md",
            "date": f"{1950 + n % 90}-01-01",
            "match_level": ("literal", "all_terms", "partial")[n % 3],
        }
        for n in range(30_000)
    ]
    coverage = build_retrieval_coverage(observed_total=len(matches), returned=20)
    text = json.dumps(build_overview(matches, coverage), ensure_ascii=False, indent=2)
    beginning = text.encode("utf-8")[:READ_FIRST].decode("utf-8", errors="ignore")
    for wanted in ('"total_matches": 30000', '"next_offset": 20', '"by_match_level"'):
        assert wanted in beginning
    assert len(text) < 2 * READ_FIRST


def test_other_wordings_only_add_and_never_outrank_the_users_words(archive):
    for number, body in enumerate(
        ["下班后去看电影。", "周末在影院坐了一下午。", "The movie was long.", "只有一只猫。"]
    ):
        _write(archive, number, body)
    build_all(incremental=False)
    asked = [item["rel_path"] for item in run_search(query="看电影")["merged_results"]]
    result = run_search(query="看电影", also=["影院", "movie", "剧场"])
    found = [item["rel_path"] for item in result["merged_results"]]
    assert len(asked) == 1 and found[0] == asked[0]
    assert len(found) == 3
    assert result["overview"]["by_wording"] == {"看电影": 1, "影院": 1, "movie": 1, "剧场": 0}
    assert [item["matched_wordings"] for item in result["merged_results"]][0] == ["看电影"]


@pytest.mark.parametrize("query", ["下班 AND 电影", '"看电影"', "看电影", "晚"])
def test_other_wordings_never_lose_what_the_question_finds(archive, query):
    for number, body in enumerate(["下班后去看电影。", "影院停业。", "晚上散步。"]):
        _write(archive, number, body)
    build_all(incremental=False)
    asked = {item["rel_path"] for item in run_search(query=query)["merged_results"]}
    wider = {item["rel_path"] for item in run_search(query=query, also=["影院"])["merged_results"]}
    assert wider == asked | {"Journals/2020/02/life-index_2020-02-02_002.md"}


def test_the_level_arrays_hold_the_entries_of_the_page(archive):
    _fill(archive, 45)
    for offset in (0, 20, 40):
        result = run_search(query=QUERY, limit=20, offset=offset)
        page = {row["path"] for row in result["merged_results"]}
        assert {row["path"] for row in result["l2_results"] + result["l3_results"]} == page
    everything = run_search(query=QUERY, limit=0)
    assert len(everything["l3_results"]) == everything["total_matches"] == 45


def test_equal_matches_come_newest_first(archive):
    for number in range(12):
        _write(archive, number, "晚饭后散步。")
    build_all(incremental=False)
    rows = run_search(query="散步", limit=0)["merged_results"]
    by_score: dict[float, list[str]] = {}
    for row in rows:
        by_score.setdefault(row["final_score"], []).append(row["date"][:10])
    assert max(map(len, by_score.values())) > 1
    assert all(dates == sorted(dates, reverse=True) for dates in by_score.values())
