"""Tests for CLI v2.1 cooperative deterministic primitives (handoff 004).

Covers:
- P0-2: MCP tool `_meta` (`operation_class` / `derived_state_effect`) &
        `index-tree discover` `canonical_topics`
- P1-4: O(1) `file_sha256` on `steward`/`user-profile`/`brief` session views
- P2-5: physically read-only `--dry-run` validation + structured diff preview
        on `steward write` and `user-profile write`
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools.brief.core import run_brief
from tools.host_agent_channel.registry import CAPABILITY_REGISTRY, projection_meta
from tools.index_tree.core import build_discover_payload
from tools.lib.topics import VALID_TOPICS
from tools.steward.show import show_steward
from tools.steward.write import write_steward
from tools.user_profile.show import show_user_profile
from tools.user_profile.write import write_user_profile

REPO_ROOT = Path(__file__).resolve().parents[2]
SEP = " ⤷ "


def _run_cli(args: list[str], data_dir: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["LIFE_INDEX_VALIDATION_MODE"] = "1"
    env["LIFE_INDEX_NO_NET"] = "1"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        timeout=30,
        check=False,
    )


def test_p0_2_registry_projection_meta_preserves_search_read_class() -> None:
    search_meta = projection_meta(CAPABILITY_REGISTRY["search"])
    assert search_meta == {
        "method_id": "search",
        "operation_class": "read",
        "derived_state_effect": "index_refresh",
        "derived_state_paths": [".index"],
        "derived_state_rebuildable": True,
    }
    frag_meta = projection_meta(CAPABILITY_REGISTRY["fragment.add"])
    assert frag_meta["operation_class"] == "write"
    assert frag_meta["derived_state_effect"] == "index_refresh"

    for method_id in ("health", "journal.get", "attachment.inspect", "brief"):
        meta = projection_meta(CAPABILITY_REGISTRY[method_id])
        assert meta["operation_class"] == "read"
        assert meta["derived_state_effect"] == "none"


def test_p0_2_discover_exposes_canonical_topics_even_when_archive_empty(
    isolated_data_dir: Path,
) -> None:
    payload = build_discover_payload()
    assert payload["success"] is True
    data = payload["data"]
    assert data["canonical_topics"] == sorted(VALID_TOPICS)
    assert set(data["canonical_topics"]) == {
        "work",
        "learn",
        "health",
        "relation",
        "think",
        "create",
        "life",
    }


def test_p1_4_session_views_and_brief_expose_file_sha256(
    isolated_data_dir: Path,
) -> None:
    assert show_steward("session")["file_sha256"] is None
    assert show_user_profile("session")["file_sha256"] is None
    brief_empty = run_brief("session")
    assert brief_empty["success"] is True
    assert brief_empty["steward"]["file_sha256"] is None
    assert brief_empty["user_profile"]["file_sha256"] is None

    steward_res = write_steward(
        {
            "text": (
                "## persona\nWarm\n\n## about\n## watch\n"
                f"## rules\n- a1b2c3d4 相处模式：亲密{SEP}inferred\n## open"
            ),
            "expected_sha256": None,
            "withdrawn": [],
        }
    )
    assert steward_res["success"] is True, steward_res
    profile_res = write_user_profile(
        {
            "text": (
                f"## identity\n- b1b2c3d4 Builder{SEP}-{SEP}inferred\n"
                "## preferences\n## wellbeing\n## focus"
            ),
            "expected_sha256": None,
            "withdrawn": [],
        }
    )
    assert profile_res["success"] is True, profile_res

    alfred_sha = hashlib.sha256((isolated_data_dir / "alfred.md").read_bytes()).hexdigest()
    profile_sha = hashlib.sha256((isolated_data_dir / "user_profile.md").read_bytes()).hexdigest()

    steward_session = show_steward("session")
    profile_session = show_user_profile("session")
    assert steward_session["file_sha256"] == alfred_sha
    assert profile_session["file_sha256"] == profile_sha
    assert "text" not in steward_session
    assert "revisions" not in steward_session

    brief_loaded = run_brief("session")
    assert brief_loaded["steward"]["file_sha256"] == alfred_sha
    assert brief_loaded["user_profile"]["file_sha256"] == profile_sha


def test_p2_5_steward_write_dry_run_is_physically_readonly_and_returns_diff(
    tmp_path: Path,
) -> None:
    nonexistent_root = tmp_path / "never-created-data-dir"
    payload_file = tmp_path / "steward_first.json"
    first_payload = {
        "text": (
            "## persona\nCalm\n\n## about\n## watch\n"
            f"## rules\n- 1111aaaa Keep replies concise{SEP}inferred\n"
            f"## open\n- 2222bbbb Review GUI 1.0{SEP}inferred"
        ),
        "expected_sha256": None,
        "withdrawn": [],
    }
    payload_file.write_text(json.dumps(first_payload, ensure_ascii=False), encoding="utf-8")

    proc = _run_cli(
        ["steward", "write", "--data-file", str(payload_file), "--dry-run"], nonexistent_root
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out: dict[str, Any] = json.loads(proc.stdout)
    assert out["success"] is True
    assert out["dry_run"] is True
    assert out["write_outcome"] == "preview"
    assert out["previous_sha256"] is None
    assert out["added"] == ["1111aaaa", "2222bbbb"]
    assert out["changed"] == []
    assert out["withdrawn"] == []
    assert [x["id"] for x in out["diff"]["added"]] == ["1111aaaa", "2222bbbb"]
    assert out["diff"]["changed"] == []
    assert out["diff"]["withdrawn"] == []
    assert not nonexistent_root.exists(), "dry-run must remain strictly physically read-only"

    proc_real = _run_cli(["steward", "write", "--data-file", str(payload_file)], nonexistent_root)
    assert proc_real.returncode == 0, proc_real.stdout + proc_real.stderr
    committed = json.loads(proc_real.stdout)
    committed_sha = committed["file_sha256"]
    before_bytes = (nonexistent_root / "alfred.md").read_bytes()

    update_payload = {
        "text": (
            "## persona\nCalm\n\n## about\n## watch\n"
            f"## rules\n- 1111aaaa Keep replies concise and warm{SEP}inferred\n"
            f"## open\n- 3333cccc Ship CLI 2.1{SEP}inferred"
        ),
        "expected_sha256": committed_sha,
        "withdrawn": ["2222bbbb"],
    }
    update_file = tmp_path / "steward_update.json"
    update_file.write_text(json.dumps(update_payload, ensure_ascii=False), encoding="utf-8")

    proc_diff = _run_cli(
        ["steward", "write", "--data-file", str(update_file), "--dry-run"], nonexistent_root
    )
    assert proc_diff.returncode == 0, proc_diff.stdout + proc_diff.stderr
    diff_out = json.loads(proc_diff.stdout)
    assert diff_out["dry_run"] is True
    assert diff_out["previous_sha256"] == committed_sha
    assert diff_out["added"] == ["3333cccc"]
    assert diff_out["changed"] == ["1111aaaa"]
    assert diff_out["withdrawn"] == ["2222bbbb"]
    assert diff_out["diff"]["added"] == [
        {"id": "3333cccc", "section": "open", "text": "Ship CLI 2.1"}
    ]
    assert diff_out["diff"]["changed"] == [
        {
            "id": "1111aaaa",
            "section": "rules",
            "before_section": "rules",
            "before_text": "Keep replies concise",
            "after_text": "Keep replies concise and warm",
        }
    ]
    assert diff_out["diff"]["withdrawn"] == [
        {"id": "2222bbbb", "section": "open", "text": "Review GUI 1.0"}
    ]
    assert (nonexistent_root / "alfred.md").read_bytes() == before_bytes
    assert not (nonexistent_root / ".revisions").exists()

    replay_payload = {**first_payload, "expected_sha256": committed_sha}
    replay_file = tmp_path / "steward_replay.json"
    replay_file.write_text(json.dumps(replay_payload, ensure_ascii=False), encoding="utf-8")
    proc_replay = _run_cli(
        ["steward", "write", "--data-file", str(replay_file), "--dry-run"], nonexistent_root
    )
    assert proc_replay.returncode == 0, proc_replay.stdout + proc_replay.stderr
    replay_out = json.loads(proc_replay.stdout)
    assert replay_out["deduplicated"] is True
    assert replay_out["dry_run"] is True
    assert replay_out["diff"] == {"added": [], "changed": [], "withdrawn": []}

    stale_payload = {**update_payload, "expected_sha256": "0" * 64}
    stale_file = tmp_path / "steward_stale.json"
    stale_file.write_text(json.dumps(stale_payload, ensure_ascii=False), encoding="utf-8")
    proc_stale = _run_cli(
        ["steward", "write", "--data-file", str(stale_file), "--dry-run"], nonexistent_root
    )
    assert proc_stale.returncode == 1
    stale_out = json.loads(proc_stale.stdout)
    assert stale_out["success"] is False
    assert stale_out["error"]["code"] == "E1000"


def test_p2_5_user_profile_write_dry_run_via_cli(tmp_path: Path) -> None:
    sandbox = tmp_path / "profile-sandbox"
    payload_file = tmp_path / "profile_first.json"
    payload_file.write_text(
        json.dumps(
            {
                "text": (
                    f"## identity\n- aaaa1111 Engineer{SEP}-{SEP}inferred\n"
                    "## preferences\n## wellbeing\n## focus"
                ),
                "expected_sha256": None,
                "withdrawn": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    proc = _run_cli(
        ["user-profile", "write", "--data-file", str(payload_file), "--dry-run"], sandbox
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = json.loads(proc.stdout)
    assert out["success"] is True
    assert out["dry_run"] is True
    assert out["write_outcome"] == "preview"
    assert out["diff"]["added"] == [{"id": "aaaa1111", "section": "identity", "text": "Engineer"}]
    assert not sandbox.exists()
