"""Contract: an out-of-vocabulary topic is saved, warned about, and easy to fix.

``write`` / ``edit`` never refuse an entry because of its topic (Save-First).
They return one ``warnings`` item that names the bad values, lists the valid
ones, and carries the in-place correction command. A valid topic, an absent
topic, and an edit that does not touch topic add no ``warnings`` key.
"""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tools.lib.frontmatter import parse_frontmatter
from tools.lib.topics import VALID_TOPICS

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def cli(tmp_path):
    env = dict(os.environ)
    env.update(
        LIFE_INDEX_DATA_DIR=str(tmp_path / "Life-Index"),
        LIFE_INDEX_NO_NET="1",
        PYTHONUTF8="1",
    )

    def run(*args):
        proc = subprocess.run(
            [sys.executable, "-m", "tools", *args],
            cwd=REPO_ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        return proc.returncode, json.loads(proc.stdout)

    return run


def _write(cli, *flags, **fields):
    payload = {
        "title": "t",
        "content": "body",
        "date": "2026-04-01",
        "location": "X",
        "weather": "Y",
        **fields,
    }
    return cli("write", "--data", json.dumps(payload), *flags)


def _run_suggested(cli, warning, topics):
    """Execute the command the program handed out, exactly as an agent would.

    Renaming the command or its flag is allowed; handing out a command that no
    longer works is not.
    """
    placeholder = "<topic>[,<topic>]"
    assert placeholder in warning["suggested_command"]
    program, *args = shlex.split(warning["suggested_command"].replace(placeholder, topics))
    assert program == "life-index"
    return cli(*args)


def _stored_topic(path):
    return parse_frontmatter(Path(path).read_text(encoding="utf-8"))[0].get("topic")


@pytest.mark.parametrize(
    "topic, invalid",
    [(["nonsense"], ["nonsense"]), (["work", "nonsense"], ["nonsense"]), (["Work"], ["Work"])],
)
def test_write_saves_and_warns(cli, topic, invalid):
    rc, result = _write(cli, topic=topic)

    assert (rc, result["success"]) == (0, True)
    assert _stored_topic(result["journal_path"]) == topic
    [warning] = result["warnings"]
    assert warning["code"] == "topic_not_in_vocabulary"
    assert warning["field"] == "topic"
    assert warning["invalid_values"] == invalid
    assert warning["valid_values"] == sorted(VALID_TOPICS)

    rc, fixed = _run_suggested(cli, warning, "work,learn")
    assert (rc, fixed["success"]) == (0, True)
    assert "warnings" not in fixed
    assert _stored_topic(result["journal_path"]) == ["work", "learn"]


@pytest.mark.parametrize("fields", [{"topic": ["work", "life"]}, {"topic": "work"}, {}])
def test_write_without_a_bad_topic_has_no_warnings_key(cli, fields):
    rc, result = _write(cli, **fields)

    assert rc == 0
    assert "warnings" not in result


def test_compact_write_stays_slim_but_keeps_the_warning(cli):
    _, result = _write(cli, "--compact", topic=["nonsense"])

    assert "metrics" not in result
    assert result["warnings"][0]["invalid_values"] == ["nonsense"]


def test_dry_run_warns_without_a_command_for_a_file_that_does_not_exist(cli):
    _, result = _write(cli, "--dry-run", topic=["nonsense"])

    assert result["warnings"][0]["suggested_command"] is None


def test_edit_saves_and_warns_then_the_correction_clears_it(cli):
    _, written = _write(cli, topic=["work"])
    path = written["journal_path"]

    rc, bad = cli("edit", "--journal", path, "--set-topic", "nonsense")
    assert (rc, bad["success"]) == (0, True)
    assert _stored_topic(path) == ["nonsense"]
    assert bad["warnings"][0]["invalid_values"] == ["nonsense"]

    _, untouched = cli("edit", "--journal", path, "--set-title", "new")
    assert "warnings" not in untouched

    rc, fixed = _run_suggested(cli, bad["warnings"][0], "learn")
    assert (rc, fixed["success"]) == (0, True)
    assert "warnings" not in fixed
    assert _stored_topic(path) == ["learn"]
