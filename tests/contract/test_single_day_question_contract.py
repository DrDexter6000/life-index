"""Contract: a question that is only a day puts that day's entries first.

The day is random and every spelling of it must behave alike. Entries that
merely mention the day still follow; none is hidden (CHARTER §1.11).
"""

from __future__ import annotations

import os
import random
from datetime import date, timedelta
from pathlib import Path

import pytest

from tools.search_journals.core import hierarchical_search

DIGITS = "〇一二三四五六七八九"


def _han(number: int) -> str:
    tens, ones = divmod(number, 10)
    return (
        ("" if tens < 2 else DIGITS[tens]) + ("十" if tens else "") + (DIGITS[ones] if ones else "")
    )


def _spellings(day: date) -> list[str]:
    y, m, d = day.year, day.month, day.day
    return [
        f"{m}月{d}日",
        f"{m}月{d}号",
        f"{y}年{m}月{d}日",
        f"{_han(m)}月{_han(d)}日",
        f"{y}-{m:02d}-{d:02d}",
        f"{y}/{m:02d}/{d:02d}",
        f"{y}.{m}.{d}",
        f"{m}月{d}日的日志",
    ]


def _write(root: Path, day: date, number: int, body: str) -> str:
    rel = f"Journals/{day:%Y}/{day:%m}/life-index_{day}_{number:03d}.md"
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ntitle: 记录\ndate: {day}\n---\n\n{body}\n", encoding="utf-8")
    return rel


@pytest.fixture
def seed() -> int:
    chosen = os.environ.get("LIFE_INDEX_TEST_SEED")
    return int(chosen) if chosen else random.SystemRandom().getrandbits(32)


def test_the_day_itself_comes_before_entries_that_mention_it(
    isolated_data_dir: Path, seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LIFE_INDEX_TIME_ANCHOR", raising=False)
    today = date.today()
    # Any day of this year that has passed: "12月21日" without a year means it.
    passed = (today - date(today.year, 1, 1)).days
    day = date(today.year, 1, 1) + timedelta(days=random.Random(seed).randrange(passed + 1))
    own = {_write(isolated_data_dir, day, n, "早上下雨，下午出门买菜。") for n in (1, 2)}
    spellings = _spellings(day)
    mentions = {
        _write(isolated_data_dir, day - timedelta(days=n + 1), 1, f"约好了{text}见面，{text}！")
        for n, text in enumerate(spellings)
    }

    for query in spellings:
        rows = hierarchical_search(query=query)["merged_results"]
        found = [row["rel_path"] for row in rows]
        assert set(found[:2]) == own, (seed, query, found)
        same_spelling = [rel for rel in mentions if rel in found]
        assert same_spelling, (seed, query, found)


def test_a_day_with_other_words_is_an_ordinary_question(isolated_data_dir: Path) -> None:
    day = date(2026, 3, 9)
    own = _write(isolated_data_dir, day, 1, "早上下雨，下午出门买菜。")
    trip = _write(isolated_data_dir, date(2026, 2, 1), 1, "计划3月9日去爬山，爬山要带水。")

    rows = hierarchical_search(query="3月9日 爬山")["merged_results"]

    assert rows[0]["rel_path"] == trip
    assert own not in [row["rel_path"] for row in rows[:1]]
