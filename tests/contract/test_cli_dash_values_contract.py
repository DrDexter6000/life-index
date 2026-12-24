"""Contract: the user's text may start with a dash.

argparse reads ``--query -5度`` as an unknown option. A list item, a minus sign
or a ``---`` line is ordinary text, so ``search``, ``smart-search`` and ``edit``
take the user's words as they are.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.build_index import build_all

REPO = Path(__file__).resolve().parents[2]
ENTRY = "Journals/2024/03/life-index_2024-03-01_001.md"
TEXTS = ["-5度", "-旧书店", "--", "---\n-牛奶", "- 牛奶", "-x", "--not-an-option"]


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    path = tmp_path / ENTRY
    path.parent.mkdir(parents=True)
    path.write_text(
        "---\ntitle: note\ndate: 2024-03-01\ntopic: [life]\n---\n\n早上-5度，路过旧书店。\n",
        encoding="utf-8",
    )
    build_all(incremental=False)
    return tmp_path


def _cli(*arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "tools", *arguments], cwd=REPO, capture_output=True, timeout=120
    )


@pytest.mark.parametrize("command", ["search", "smart-search"])
def test_a_query_and_another_wording_may_start_with_a_dash(archive, command) -> None:
    done = _cli(command, "--query", "-5度", "--also", "-旧书店")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert json.loads(done.stdout)["overview"]["total_matches"] == 1


@pytest.mark.parametrize("option", ["--replace-content", "--append-content"])
def test_the_text_of_an_edit_may_start_with_a_dash(archive, option) -> None:
    done = _cli("edit", "--journal", ENTRY, option, "---\n-牛奶")
    assert done.returncode == 0, done.stdout.decode("utf-8", "replace")
    assert "---\n-牛奶" in (archive / ENTRY).read_text(encoding="utf-8")


@pytest.mark.parametrize("text", TEXTS)
def test_any_text_is_taken_as_written(text) -> None:
    from tools.lib.cli_args import parse_args

    args = parse_args(_parser(), ["--query", text, "--also", text, "--limit", "3", "--compact"])
    assert (args.query, args.also, args.limit, args.compact) == (text, [text], 3, True)


@pytest.mark.parametrize(
    "argv", [["--query", "--compact"], ["--query"], ["--query", "--limit=3"], ["--query", "-h"]]
)
def test_a_forgotten_value_is_still_reported(argv, capsys) -> None:
    from tools.lib.cli_args import parse_args

    with pytest.raises(SystemExit) as stopped:
        parse_args(_parser(), argv)
    assert stopped.value.code == 2
    assert "expected one argument" in capsys.readouterr().err


def _parser():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--query")
    parser.add_argument("--also", action="append")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--compact", action="store_true")
    return parser
