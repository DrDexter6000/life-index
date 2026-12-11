"""A piped payload is UTF-8, never the console code page (review item C2).

Under a GBK console a UTF-8 payload read through ``sys.stdin`` becomes mojibake
(or fails to decode); both CLIs therefore read stdin's bytes and decode UTF-8.
Each test runs the real CLI as a subprocess with ``PYTHONIOENCODING=gbk`` and
``PYTHONUTF8=0`` so the console code page is genuinely GBK.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.unit.digest_test_support import FRAGMENT_A_ID, fragment_content, marker, write_fragment

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
DAY = "2026-03-07"
CJK_TEXT = "我说😀我会带笔记。"


def _gbk_env(data_dir: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in ("PYTHONUTF8",)}
    env.pop("PYTHONIOENCODING", None)
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["PYTHONIOENCODING"] = "gbk"
    env["PYTHONUTF8"] = "0"
    return env


def _run(args: list[str], data_dir: Path, stdin: bytes) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        cwd=WORKTREE_ROOT,
        env=_gbk_env(data_dir),
        capture_output=True,
        input=stdin,
        timeout=180,
    )


def _payload(result: subprocess.CompletedProcess) -> dict:
    # The child answers in GBK (or with an ASCII-only fallback, which is a
    # subset of it); decode with the code page it was told to use.
    return json.loads(result.stdout.decode("gbk"))


def payload_json(payload: dict) -> bytes:
    """The UTF-8 bytes a caller would pipe in."""
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def test_fragment_add_stdin_is_read_as_utf8(tmp_path: Path):
    """``fragment add --data -`` stores the piped UTF-8 bytes, not GBK mojibake."""
    data_dir = tmp_path / "Life-Index"
    payload = {"text": CJK_TEXT, "expressed_at": f"{DAY}T10:00:00+08:00"}

    result = _run(["fragment", "add", "--data", "-"], data_dir, payload_json(payload))
    assert result.returncode == 0, result.stderr.decode("gbk", "replace")
    envelope = _payload(result)
    assert envelope["success"] is True, envelope

    stored = data_dir / "Journals" / "2026" / "03" / f"life-index_{DAY}_001.md"
    raw = stored.read_bytes()
    assert CJK_TEXT.encode("utf-8") in raw
    assert raw.decode("utf-8").rstrip().endswith(CJK_TEXT)


def test_digest_write_stdin_is_read_as_utf8(tmp_path: Path):
    """``digest write --data -`` stores the piped UTF-8 body verbatim."""
    data_dir = tmp_path / "Life-Index"
    write_fragment(
        data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text=CJK_TEXT),
    )
    prepared = _payload(_run(["digest", "prepare", "--date", DAY], data_dir, b""))
    assert prepared["success"] is True, prepared
    body = f"> {CJK_TEXT} {marker(FRAGMENT_A_ID)}\n\n今天的心情很好。\n"
    payload = {
        "date": DAY,
        "body": body,
        "snapshot": prepared["snapshot"],
    }

    result = _run(["digest", "write", "--data", "-"], data_dir, payload_json(payload))
    assert result.returncode == 0, result.stderr.decode("gbk", "replace")
    envelope = _payload(result)
    assert envelope["success"] is True, envelope
    assert envelope["quoted_ids"] == [FRAGMENT_A_ID]

    digest = data_dir / "Journals" / "2026" / "03" / f"digest_{DAY}.md"
    stored = digest.read_bytes()
    assert body.strip().encode("utf-8") in stored
    assert "今天的心情很好。".encode("utf-8") in stored


def test_non_utf8_stdin_is_an_invalid_input_refusal(tmp_path: Path):
    """Bytes that are not UTF-8 are ``E0001`` on both routes, never a traceback."""
    data_dir = tmp_path / "Life-Index"
    for args in (["fragment", "add", "--data", "-"], ["digest", "write", "--data", "-"]):
        result = _run(args, data_dir, b"\xff\xfe\x00")
        assert result.returncode == 1, (args, result.stderr)
        envelope = _payload(result)
        assert envelope["success"] is False
        assert envelope["error"]["code"] == "E0001"
        assert "UTF-8" in envelope["error"]["message"]
