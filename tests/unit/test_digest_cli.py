"""The ``digest`` CLI surface: JSON stdout purity and read-only side effects.

Rows 58-59 of the digest test matrix.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    fragment_content,
    marker,
    write_fragment,
    write_payload,
)
from tools.digest.prepare import prepare_day
from tools.digest.write import write_digest

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
DAY = "2026-03-07"


def _run(args: list[str], data_dir: Path, *, console_encoding: str = "utf-8"):
    """Run one digest CLI command with a fixed console encoding for its output."""
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["PYTHONIOENCODING"] = console_encoding
    return subprocess.run(
        [sys.executable, "-m", "tools", "digest", *args],
        capture_output=True,
        text=True,
        encoding=console_encoding,
        errors="replace",
        cwd=WORKTREE_ROOT,
        env=env,
        timeout=120,
    )


def test_stdout_is_pure_json_under_gbk(isolated_data_dir: Path):
    """CJK text and 〔〕 survive a GBK console as parseable JSON."""
    fragment = write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="今天下雨了，我带了伞。"
        ),
    )
    result = _run(["prepare", "--date", DAY], isolated_data_dir, console_encoding="gbk")
    assert result.returncode == 0, result.stderr
    prepared = json.loads(result.stdout)
    assert prepared["success"] is True
    assert prepared["fragments"][0]["text"] == "今天下雨了，我带了伞。"
    assert fragment.is_file()

    # The same console encoding for a write whose body carries CJK and a marker.
    prepared = prepare_day(DAY)
    body = f"## 今天\n\n> 今天下雨了，我带了伞。 {marker(FRAGMENT_A_ID)}\n"
    payload_path = isolated_data_dir / "payload.json"
    payload_path.write_text(
        json.dumps(write_payload(prepared, body), ensure_ascii=False), encoding="utf-8"
    )
    written = _run(
        ["write", "--data-file", str(payload_path)], isolated_data_dir, console_encoding="gbk"
    )
    assert written.returncode == 0, written.stderr
    envelope = json.loads(written.stdout)
    assert envelope["success"] is True
    assert envelope["quoted_ids"] == [FRAGMENT_A_ID]


def test_prepare_creates_no_directories(tmp_path: Path):
    """``digest prepare`` on a missing data directory creates nothing."""
    data_dir = tmp_path / "Life-Index"
    assert not data_dir.exists()

    result = _run(["prepare", "--date", DAY], data_dir)
    assert result.returncode == 0, result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["success"] is True
    assert envelope["snapshot"] == {
        "complete": True,
        "day_boundary": "00:00",
        "inputs": [],
        "existing": None,
    }
    assert envelope["fragments"] == []
    assert not data_dir.exists()


def test_prepare_refusal_exits_one(isolated_data_dir: Path):
    """A refusal is one JSON envelope on stdout and exit code 1."""
    result = _run(["prepare", "--date", "2026-02-30"], isolated_data_dir)
    assert result.returncode == 1
    envelope = json.loads(result.stdout)
    assert envelope["success"] is False
    assert envelope["schema_version"] == "m16.digest.v1"
    assert envelope["error"]["code"] == "E0001"
    assert envelope["error"]["details"] == {"field": "date", "value": "2026-02-30"}


def test_write_refusal_exits_one_and_reports_json(isolated_data_dir: Path, tmp_path: Path):
    """A write refusal is parseable JSON with a code and a recovery strategy."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="the words"
        ),
    )
    payload = {
        "date": DAY,
        "body": "> not the words 〔deadbeef〕\n",
        "snapshot": {
            "complete": True,
            "day_boundary": "00:00",
            "inputs": [
                {
                    "id": FRAGMENT_A_ID,
                    "path": f"Journals/2026/03/life-index_{DAY}_001.md",
                    "sha256": "0" * 64,
                }
            ],
            "existing": None,
        },
    }
    payload_path = tmp_path / "bad-write.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    result = _run(["write", "--data-file", str(payload_path)], isolated_data_dir)
    assert result.returncode == 1
    envelope = json.loads(result.stdout)
    assert envelope["success"] is False
    assert envelope["error"]["code"] in {"E0901", "E0904"}
    assert envelope["error"]["recovery_strategy"] == "ask_user"


def test_write_accepts_a_stdin_payload(isolated_data_dir: Path):
    """``--data -`` reads the payload from stdin, like ``fragment add``."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="the words"
        ),
    )
    prepared = prepare_day(DAY)
    body = f"> the words {marker(FRAGMENT_A_ID)}\n"
    payload = write_payload(prepared, body)
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(isolated_data_dir)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-m", "tools", "digest", "write", "--data", "-"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=WORKTREE_ROOT,
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["success"] is True


def test_bad_json_payload_is_reported(isolated_data_dir: Path):
    """A malformed payload is one E0001 envelope with the raw input prefix."""
    env = os.environ.copy()
    env["LIFE_INDEX_DATA_DIR"] = str(isolated_data_dir)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-m", "tools", "digest", "write", "--data", "{not json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=WORKTREE_ROOT,
        env=env,
        timeout=120,
    )
    assert result.returncode == 1
    envelope = json.loads(result.stdout)
    assert envelope["error"]["code"] == "E0001"
    assert envelope["error"]["details"]["raw_input"].startswith("{not json")


def test_digest_is_registered_on_the_main_cli():
    """``python -m tools digest --help`` shows the group and its subcommands."""
    result = _invoke_main(["--help"])
    assert result.returncode == 0
    assert "digest" in result.stdout

    digest_help = _invoke_main(["digest", "--help"])
    assert digest_help.returncode == 0
    for subcommand in ("pending", "prepare", "write", "show"):
        assert subcommand in digest_help.stdout


def _invoke_main(args: list[str]):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=WORKTREE_ROOT,
        env=env,
        timeout=120,
    )


def test_show_and_pending_are_read_only_cli_routes(isolated_data_dir: Path):
    """``show`` and ``pending`` are JSON routes, not argparse refusals."""
    result = _run(["show", "--date", DAY], isolated_data_dir)
    assert result.returncode == 1
    envelope = json.loads(result.stdout)
    assert envelope["error"]["code"] == "E0906"

    pending = _run(["pending"], isolated_data_dir)
    assert pending.returncode == 0
    payload = json.loads(pending.stdout)
    assert payload["success"] is True
    assert payload["pending"] == []


def test_show_and_pending_are_pure_json_under_gbk(isolated_data_dir: Path):
    """CJK output survives a GBK console for the two readers as well."""
    _write_fragment_with_cjk(isolated_data_dir)
    prepared = prepare_day(DAY)
    body = f"## 今天\n\n> 今天下雨了，我带了伞。 {marker(FRAGMENT_A_ID)}\n"
    written = write_digest(write_payload(prepared, body, snapshot=dict(prepared["snapshot"])))
    assert written["success"] is True, written

    shown = _run(["show", "--date", DAY], isolated_data_dir, console_encoding="gbk")
    assert shown.returncode == 0, shown.stderr
    envelope = json.loads(shown.stdout)
    assert envelope["digest"]["body"] == body.strip()
    assert envelope["digest"]["quotes"][0]["verified"] is True

    pending = _run(["pending"], isolated_data_dir, console_encoding="gbk")
    assert pending.returncode == 0, pending.stderr
    assert json.loads(pending.stdout)["success"] is True


def _write_fragment_with_cjk(data_dir: Path) -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="今天下雨了，我带了伞。"
        ),
    )


def test_show_and_pending_create_no_directories(tmp_path: Path):
    """Neither reader creates anything under a missing data directory."""
    data_dir = tmp_path / "Life-Index"
    assert not data_dir.exists()

    shown = _run(["show", "--date", DAY], data_dir)
    assert shown.returncode == 1
    assert json.loads(shown.stdout)["error"]["code"] == "E0906"

    pending = _run(["pending", "--range", "2026-03-01..2026-03-31"], data_dir)
    assert pending.returncode == 0
    assert json.loads(pending.stdout)["success"] is True
    assert not data_dir.exists()


def test_cli_write_continues_from_the_in_process_document(isolated_data_dir: Path):
    """The CLI path sees the document the in-process path wrote (revision 2)."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="the words"
        ),
    )
    prepared = prepare_day(DAY)
    body = f"> the words {marker(FRAGMENT_A_ID)}\n"
    in_process = write_digest(write_payload(prepared, body))
    assert in_process["success"] is True
    cli_body = body + "\nAnother paragraph the CLI writes.\n"
    payload_path = isolated_data_dir / "payload.json"
    payload_path.write_text(json.dumps(write_payload(prepare_day(DAY), cli_body)), encoding="utf-8")
    cli = _run(["write", "--data-file", str(payload_path)], isolated_data_dir)
    assert cli.returncode == 0, cli.stderr
    envelope = json.loads(cli.stdout)
    assert envelope["revision"] == 2
    assert (isolated_data_dir / "Journals/2026/03/digest_2026-03-07.md").is_file()


# ---------------------------------------------------------------------------
# M3 Slice A: --help documents every descriptive field; the CLI accepts them
# ---------------------------------------------------------------------------


def test_write_help_documents_every_descriptive_field():
    """The rendered payload table carries all nine flat descriptive keys."""
    result = _invoke_main(["digest", "write", "--help"])
    assert result.returncode == 0
    for field, kind in (
        ("title", "string"),
        ("abstract", "string"),
        ("location", "string"),
        ("weather", "string"),
        ("project", "string"),
        ("topic", "string or array"),
        ("mood", "array"),
        ("tags", "array"),
        ("people", "array"),
    ):
        assert f"{field} ({kind}, optional)" in result.stdout, field
    assert "required with any descriptive field" in result.stdout


def test_cli_write_accepts_a_descriptive_payload(isolated_data_dir: Path):
    """The CLI route stores the descriptive fields like the module route."""
    write_fragment(
        isolated_data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text="the words"
        ),
    )
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, f"> the words {marker(FRAGMENT_A_ID)}\n")
    payload.update(
        {
            "title": "CLI day",
            "mood": ["calm"],
            "topic": ["work"],
            "people": ["李雷"],
        }
    )
    payload_path = isolated_data_dir / "payload.json"
    payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(["write", "--data-file", str(payload_path)], isolated_data_dir)
    assert result.returncode == 0, result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["success"] is True

    from tools.digest.files import read_digest_file

    stored = read_digest_file(isolated_data_dir / "Journals/2026/03/digest_2026-03-07.md")
    assert stored.problems == ()
    assert stored.descriptive == {
        "title": "CLI day",
        "mood": ["calm"],
        "topic": ["work"],
        "people": ["李雷"],
    }
