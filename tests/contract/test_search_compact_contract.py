#!/usr/bin/env python3
"""Contract: opt-in ``search --compact`` (CLI) and ``SearchParams.compact``.

The compact projection is an opt-in final presentation step only:

- Default search (CLI and MCP) output stays 100% unchanged — the full
  envelope with every level array, metadata blobs, and observability fields.
- ``compact=True`` keeps exactly one primary result array under its
  level-specific key and slims each item to its identity/ranking fields;
  retrieval, ranking, pagination, ``matched_in``, ``entry_kind``, coverage,
  and the fail-closed error envelope are untouched.
- Explicitly requested diagnostics are never stripped: ``explain=True`` and
  failed (``success=False``) results always keep the full envelope, and the
  CLI keeps the full envelope whenever ``--read-top`` is active.

All invocations run the real CLI surface in subprocesses against a temporary
LIFE_INDEX_DATA_DIR; the real user data directory is never touched.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_WIRE_TOOLS = {
    "health",
    "search",
    "journal_get",
    "attachment_inspect",
    "fragment_add",
    "brief",
}


# ── shared helpers ───────────────────────────────────────────────────────────


def _seed_journal(data_dir: Path, *, date: str, seq: int, title: str, body: str) -> str:
    year, month, _day = date.split("-")
    journal_dir = data_dir / "Journals" / year / month
    journal_dir.mkdir(parents=True, exist_ok=True)
    filename = f"life-index_{date}_{seq:03d}.md"
    (journal_dir / filename).write_text(
        "---\n"
        f'title: "{title}"\n'
        f"date: {date}\n"
        'topic: ["work"]\n'
        "tags: []\n"
        "people: []\n"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )
    return f"Journals/{year}/{month}/{filename}"


def _seed_by_topic_index(data_dir: Path, rel_paths: list[str]) -> None:
    """Seed the L1 ``by-topic`` index page the L1 search reads."""
    by_topic = data_dir / "by-topic"
    by_topic.mkdir(parents=True, exist_ok=True)
    lines = "".join(f"- [2026-05-27] [entry {i}]({rel})\n" for i, rel in enumerate(rel_paths))
    (by_topic / "主题_work.md").write_text(f"# work\n\n{lines}", encoding="utf-8")


def _write_fragment_with_note(data_dir: Path) -> str:
    """Write one fragment whose note text carries a token the body lacks."""
    from tools.lib.fragment_notes import generate_boundary, render_note_block

    filename = "life-index_2026-03-11_001.md"
    rel_path = f"Journals/2026/03/{filename}"
    boundary = generate_boundary()
    note = {
        "id": "a" * 32,
        "noted_at": "2026-03-11T09:30:00+01:00",
        "by": "host-agent",
        "based_on": [{"path": rel_path, "id": None, "quote": "周二开会。", "sha256": "b" * 64}],
    }
    block = render_note_block(boundary, note, "更正：不是 Monday，是 Tuesday。").decode("utf-8")
    path = data_dir / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        "date: 2026-03-11\n"
        f'notes_boundary: "{boundary}"\n'
        "---\n\n"
        f"今天把会议挪到了 Tuesday。\n\n"
        f"{block}",
        encoding="utf-8",
    )
    return rel_path


def _stable_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove observability values that are intentionally per invocation."""
    stable = deepcopy(payload)
    for key in ("events", "_trace", "provenance"):
        stable.pop(key, None)
    performance = stable.get("performance")
    if isinstance(performance, dict):
        performance.clear()
    return stable


def _run_cli(*args: str, data_dir: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    # The sandbox data directory owns the configuration; a developer-machine
    # default location must not leak into the sandboxed CLI run.
    env.pop("LIFE_INDEX_DEFAULT_LOCATION", None)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(
        [sys.executable, "-m", "tools", "search", *args],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        env=env,
    )


def _cli_payload(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    return json.loads(result.stdout)


@pytest.fixture
def optional_mcp_sdk() -> None:
    """Skip only the runtime projection checks without the pinned optional SDK."""
    from importlib.metadata import PackageNotFoundError, version

    pinned = "1.27.2"
    try:
        installed_version = version("mcp")
    except PackageNotFoundError:
        pytest.skip(f"requires optional mcp=={pinned}")
    if installed_version != pinned:
        pytest.skip(f"requires optional mcp=={pinned}; found mcp=={installed_version}")


def _mcp_search(arguments: dict[str, Any]) -> tuple[dict[str, Any], str]:
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()
    result = asyncio.run(server.call_tool("search", arguments))
    if isinstance(result, tuple):
        result = result[0]
    assert isinstance(result, list) and result
    text = result[0].text
    assert isinstance(text, str)
    return json.loads(text), text


# ── default output is 100% unchanged ────────────────────────────────────────


def _seed_three_needle_entries(data_dir: Path) -> None:
    _seed_journal(data_dir, date="2026-05-27", seq=1, title="needle target", body="needle one.")
    _seed_journal(data_dir, date="2026-05-28", seq=1, title="quiet entry", body="nothing here.")
    _seed_journal(data_dir, date="2026-05-29", seq=1, title="third", body="needle three.")


def test_default_cli_search_output_is_unchanged(isolated_data_dir: Path) -> None:
    """Without ``--compact`` the CLI prints the full envelope, byte-shape intact."""
    from tools.search_journals.__main__ import run_search

    _seed_three_needle_entries(isolated_data_dir)
    run_search(query="needle")  # warm the sandbox FTS/derived state once

    payload = _cli_payload(_run_cli("--query", "needle", data_dir=isolated_data_dir))

    assert payload["success"] is True
    assert payload["total_matches"] == 2
    # Every level array, metadata blob, and observability field survives.
    for key in (
        "l1_results",
        "l2_results",
        "l3_results",
        "semantic_results",
        "merged_results",
        "provenance",
        "performance",
        "_trace",
        "search_plan",
        "ambiguity",
        "display_summary",
        "schema_version",
        "query_params",
        "total_matches",
        "total_found",
        "total_available",
        "has_more",
        "retrieval_coverage",
        "warnings",
    ):
        assert key in payload, key
    assert "compact" not in payload
    merged_item = payload["merged_results"][0]
    assert isinstance(merged_item["metadata"], dict)
    assert merged_item["path"]
    assert "search_rank" in merged_item and "final_score" in merged_item


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_default_mcp_search_output_is_unchanged(isolated_data_dir: Path) -> None:
    """The MCP search tool still returns the full envelope on the default path."""
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_three_needle_entries(isolated_data_dir)
    dispatch("search", {"query": "needle"})  # warm the sandbox FTS/derived state once

    mcp_payload, mcp_text = _mcp_search({"query": "needle"})
    direct = dispatch("search", {"query": "needle"})

    assert _stable_payload(mcp_payload) == _stable_payload(direct)
    assert "compact" not in mcp_payload
    for key in ("l1_results", "l2_results", "l3_results", "merged_results"):
        assert key in mcp_payload, key
    assert isinstance(mcp_payload["merged_results"][0]["metadata"], dict)


# ── compact across levels via the typed channel ─────────────────────────────


def test_compact_channel_search_level3_keeps_exactly_one_primary_array(
    isolated_data_dir: Path,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.search_journals.__main__ import _project_compact_search_result

    _seed_three_needle_entries(isolated_data_dir)
    dispatch("search", {"query": "needle"})  # warm the sandbox FTS/derived state once

    full = dispatch("search", {"query": "needle"})
    compact = dispatch("search", {"query": "needle", "compact": True})

    assert compact["success"] is True
    assert compact["compact"] is True
    assert compact["total_matches"] == full["total_matches"] == 2
    assert compact["has_more"] == full["has_more"]
    assert compact["retrieval_coverage"] == full["retrieval_coverage"]
    assert compact["query_params"] == full["query_params"]
    # Exactly one primary array; the duplicate level arrays are gone.
    assert "merged_results" in compact
    for key in ("l1_results", "l2_results", "l3_results", "semantic_results"):
        assert key not in compact, key
    # The channel compact result is the pure projection of the full result.
    assert _stable_payload(compact) == _stable_payload(_project_compact_search_result(full))

    (item,) = [i for i in compact["merged_results"] if i["rel_path"].endswith("05-27_001.md")] or [
        compact["merged_results"][0]
    ]
    assert item["title"] == "needle target"
    assert item["kind"] == "fragment"
    assert item["entry_kind"]
    assert item["snippet"]
    assert "search_rank" in item and "final_score" in item and "confidence" in item
    assert "metadata" not in item
    assert "path" not in item
    assert "provenance" not in compact
    assert "performance" not in compact
    assert "_trace" not in compact
    assert "search_plan" not in compact
    assert "ambiguity" not in compact


def test_compact_channel_search_level2_keeps_l2_results(isolated_data_dir: Path) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_three_needle_entries(isolated_data_dir)

    compact = dispatch("search", {"topic": "work", "level": 2, "compact": True})

    assert compact["success"] is True
    assert compact["compact"] is True
    assert compact["total_matches"] == 3
    assert compact["has_more"] is False
    assert compact["retrieval_coverage"]["status"] == "complete"
    assert "l2_results" in compact
    for key in ("l1_results", "l3_results", "merged_results"):
        assert key not in compact, key
    assert len(compact["l2_results"]) == 3
    for item in compact["l2_results"]:
        assert {"rel_path", "title", "display_label", "date", "kind"} <= set(item)
        assert item["entry_kind"]
        assert "metadata" not in item
        assert "path" not in item


def test_compact_channel_search_level1_keeps_l1_results(isolated_data_dir: Path) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    rel_paths = [
        _seed_journal(data_dir=isolated_data_dir, date="2026-05-27", seq=1, title="one", body="x"),
        _seed_journal(data_dir=isolated_data_dir, date="2026-05-28", seq=1, title="two", body="y"),
        _seed_journal(
            data_dir=isolated_data_dir, date="2026-05-29", seq=1, title="three", body="z"
        ),
    ]
    _seed_by_topic_index(isolated_data_dir, rel_paths)

    compact = dispatch("search", {"topic": "work", "level": 1, "compact": True})

    assert compact["success"] is True
    assert compact["compact"] is True
    assert compact["total_matches"] == 3
    assert compact["has_more"] is False
    assert compact["retrieval_coverage"]["status"] == "complete"
    assert "l1_results" in compact
    for key in ("l2_results", "l3_results", "merged_results"):
        assert key not in compact, key
    assert len(compact["l1_results"]) == 3
    for item in compact["l1_results"]:
        # L1 pointers carry exactly the identity fields (no rank/score window).
        assert item == {
            "rel_path": item["rel_path"],
            "title": item["title"],
            "display_label": item["display_label"],
            "date": item["date"],
            "kind": item["kind"],
        }
        assert item["kind"] == "fragment"


def test_compact_channel_search_keeps_matched_in_for_fragment_notes(
    isolated_data_dir: Path,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    _write_fragment_with_note(isolated_data_dir)

    compact = dispatch("search", {"query": "Monday", "compact": True})

    assert compact["total_matches"] == 1
    (item,) = compact["merged_results"]
    assert item["matched_in"] == "note"
    assert item["snippet"]
    assert "metadata" not in item


def test_limit_zero_compact_returns_all_matches_slimmed(isolated_data_dir: Path) -> None:
    """``--limit 0 --compact`` keeps every match — no silent cap, just slim items."""
    _seed_three_needle_entries(isolated_data_dir)

    payload = _cli_payload(
        _run_cli("--query", "needle", "--limit", "0", "--compact", data_dir=isolated_data_dir)
    )

    assert payload["success"] is True
    assert payload["compact"] is True
    assert payload["total_matches"] == 2
    assert len(payload["merged_results"]) == 2
    assert payload["has_more"] is False
    assert payload["retrieval_coverage"]["returned"] == 2
    assert payload["retrieval_coverage"]["observed_total"] == 2
    assert payload["retrieval_coverage"]["limits_applied"] == []
    for item in payload["merged_results"]:
        assert "metadata" not in item and "path" not in item


# ── explicit diagnostics always keep the full envelope ──────────────────────


def test_explain_preserves_full_output_even_with_compact(isolated_data_dir: Path) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_three_needle_entries(isolated_data_dir)

    result = dispatch("search", {"query": "needle", "compact": True, "explain": True})

    assert "compact" not in result
    for key in ("l1_results", "l2_results", "l3_results", "merged_results", "diagnostics"):
        assert key in result, key
    assert isinstance(result["merged_results"][0]["metadata"], dict)
    assert "provenance" in result and "_trace" in result and "performance" in result


def test_failed_search_preserves_full_output_even_with_compact(
    isolated_data_dir: Path,
) -> None:
    """A fail-closed search keeps the closed error envelope, compact or not."""
    from tools.search_journals.__main__ import run_search

    token = "guardtoken"
    for i in range(3):
        _seed_journal(
            isolated_data_dir,
            date=f"2026-01-{i + 1:02d}",
            seq=i + 1,
            title=f"guard {i}",
            body=f"{token} appears here on line one.\n\n{token} appears again on line three.",
        )

    with patch("tools.search_journals.keyword_pipeline.FTS_MAX_RETRIEVAL_BOUND", 2):
        result = run_search(
            query=token, use_index=False, limit=0, compact=True, include_events=False
        )

    assert result["success"] is False
    assert result["error"]["code"] == "E0301"
    assert result["error"]["details"]["reason"] == "retrieval_resource_bound"
    # The full closed envelope is preserved; no compact marker is injected.
    assert "compact" not in result
    assert result["merged_results"] == []
    assert "warnings" in result and "performance" in result


def test_read_top_cli_run_keeps_the_full_envelope(isolated_data_dir: Path) -> None:
    """An explicitly active ``--read-top`` never gets the compact projection."""
    from tools.search_journals.__main__ import run_search

    _seed_three_needle_entries(isolated_data_dir)
    run_search(query="needle")  # warm the sandbox derived state once

    payload = _cli_payload(
        _run_cli("--query", "needle", "--read-top", "1", "--compact", data_dir=isolated_data_dir)
    )

    assert "compact" not in payload
    assert "l2_results" in payload and "l3_results" in payload
    top_item = payload["merged_results"][0]
    assert "full_content" in top_item or "path" in top_item
    assert "metadata" in top_item


# ── CLI / channel / MCP compact parity ──────────────────────────────────────


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_cli_compact_matches_channel_and_mcp_compact_payloads(
    isolated_data_dir: Path,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.search_journals.__main__ import run_search

    _seed_three_needle_entries(isolated_data_dir)
    run_search(query="needle")  # warm the sandbox derived state once

    cli_payload = _cli_payload(
        _run_cli("--query", "needle", "--compact", data_dir=isolated_data_dir)
    )
    channel = dispatch("search", {"query": "needle", "compact": True})
    mcp_payload, mcp_text = _mcp_search({"query": "needle", "compact": True})

    assert _stable_payload(cli_payload) == _stable_payload(channel)
    assert _stable_payload(mcp_payload) == _stable_payload(channel)
    assert cli_payload["compact"] is True and mcp_payload["compact"] is True
    # MCP compact text stays a single compact JSON line.
    assert "\n" not in mcp_text


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_compact_json_is_single_line_and_significantly_smaller(
    isolated_data_dir: Path,
) -> None:
    _seed_three_needle_entries(isolated_data_dir)

    _full_payload, full_text = _mcp_search({"query": "needle"})
    _compact_payload, compact_text = _mcp_search({"query": "needle", "compact": True})

    assert "\n" not in compact_text
    assert "\n  " not in compact_text
    assert len(compact_text) < len(full_text)
    # The duplicated level arrays and metadata blobs are the bulk of the payload.
    assert len(compact_text) < 0.6 * len(full_text)


# ── strict compact parameter validation ─────────────────────────────────────


def test_search_params_compact_defaults_to_false() -> None:
    from tools.host_agent_channel.registry import SearchParams

    params = SearchParams()
    assert params.compact is False
    description = {field.name: field for field in __import__("dataclasses").fields(SearchParams)}[
        "compact"
    ].metadata["description"]
    assert "single-array" in description


@pytest.mark.parametrize("bad_compact", ["true", 1, 0, ["true"], None, {"compact": True}])
def test_non_boolean_compact_is_rejected_before_core_execution(
    monkeypatch: pytest.MonkeyPatch,
    bad_compact: Any,
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher
    from tools.host_agent_channel.dispatcher import InvalidParameters, validate_params

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid compact parameter reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(InvalidParameters, match="compact must be a boolean"):
        validate_params("search", {"query": "needle", "compact": bad_compact})
    with pytest.raises(InvalidParameters):
        dispatcher.dispatch("search", {"query": "needle", "compact": bad_compact})


@pytest.mark.usefixtures("optional_mcp_sdk")
@pytest.mark.parametrize("bad_compact", ["true", 1])
def test_mcp_rejects_non_boolean_compact_with_structured_invalid_parameters(
    isolated_data_dir: Path,
    bad_compact: Any,
) -> None:
    from mcp.server.fastmcp.exceptions import ToolError

    _seed_three_needle_entries(isolated_data_dir)

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(_mcp_search_raises({"query": "needle", "compact": bad_compact}))
    structured = json.loads(str(exc_info.value))
    assert structured["success"] is False
    assert structured["error"]["code"] == "INVALID_PARAMETERS"
    assert structured["error"]["method"] == "search"
    assert "compact must be a boolean" in structured["error"]["message"]


async def _mcp_search_raises(arguments: dict[str, Any]) -> None:
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()
    await server.call_tool("search", arguments)


# ── MCP search tool schema carries the compact parameter ────────────────────


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_search_tool_schema_includes_compact_boolean() -> None:
    from dataclasses import fields as dc_fields

    from tools.host_agent_channel.registry import CAPABILITY_REGISTRY, SearchParams
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert set(tools) == EXPECTED_WIRE_TOOLS

    schema = tools["search"].inputSchema
    expected_fields = {field.name for field in dc_fields(SearchParams)}
    assert set(schema.get("properties", {})) == expected_fields
    compact_property = schema["properties"]["compact"]
    assert compact_property["type"] == "boolean"
    assert compact_property["default"] is False
    assert (
        compact_property["description"]
        == {field.name: field for field in dc_fields(SearchParams)}["compact"].metadata[
            "description"
        ]
    )
    assert "compact" not in schema.get("required", [])
    assert CAPABILITY_REGISTRY["search"].method_id == "search"
