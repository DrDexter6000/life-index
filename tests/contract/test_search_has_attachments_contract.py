#!/usr/bin/env python3
"""Contract: deterministic attachment search filter and ``attachment_count`` projection.

Covers Handoff 007 and every design/safety invariant:
- Canonical zero-disk-IO dual-source dedup counting (frontmatter + original body,
  excluding external URIs, bare directory mentions, and notes regions).
- Malformed frontmatter resilience (``attachments: 5``, ``"a.png"``, ``[null]``).
- CLI ``--has-attachments`` and MCP ``SearchParams.has_attachments`` (only ``True``
  or ``None`` accepted; ``False`` rejected to protect recall-first semantics).
- Filter-only enumeration (>100 entries with no 100-item cap), strict L1/L2/L3 AND
  intersection, ``--no-index`` parity, and ``retrieval_coverage.v1``.
- ``source_safe=True`` (MCP) reading live files for window annotations instead of
  stale cache rows (preventing ``has_attachments=True`` returning ``attachment_count=0``).
- Automatic ``v2.3.0 -> v2.4.0`` metadata cache schema upgrade.
- Cross-surface ``attachment_count`` parity across ``search``, ``search --compact``,
  ``smart-search``, ``journal get``, ``journal batch-get``, and ``journal list``.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

from tools.host_agent_channel.dispatcher import InvalidParameters, dispatch
from tools.lib.attachment import count_entry_attachments, normalize_attachment_entries
from tools.lib.fragment_notes import generate_boundary, render_note_block
from tools.lib.metadata_cache import (
    CACHE_VERSION_SCHEMA_VERSION,
    get_cache_version_path,
    get_metadata_db_path,
)
from tools.search_journals.__main__ import run_search


def _write_entry(
    data_dir: Path,
    rel_path: str,
    frontmatter: str,
    body: str,
) -> Path:
    path = data_dir / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter.strip()}\n---\n\n{body}\n", encoding="utf-8")
    return path


def test_count_entry_attachments_dual_source_dedup_and_exclusions() -> None:
    entry_path = Path("Journals/2026/05/life-index_2026-05-20_001.md")
    boundary = generate_boundary()
    note_block = render_note_block(
        boundary,
        {
            "id": "a" * 32,
            "noted_at": "2026-05-20T10:00:00+08:00",
            "by": "host-agent",
            "based_on": [
                {"path": entry_path.as_posix(), "id": None, "quote": "hi", "sha256": "b" * 64}
            ],
        },
        "注记里提到 ![](../../../attachments/2026/05/only_in_note.png)",
    ).decode("utf-8")
    metadata = {
        "notes_boundary": boundary,
        "attachments": [
            {"rel_path": "../../../attachments/2026/05/photo.jpg", "filename": "photo.jpg"},
            {"rel_path": "https://example.com/external.png", "filename": "external.png"},
            "attachments/2026/05/doc%20one.pdf",
        ],
    }
    body = (
        "正文重复引用 ![](../../../attachments/2026/05/photo.jpg) 和 "
        "![legacy](photo.jpg) 和 [doc](<../../../attachments/2026/05/doc one.pdf>)\n"
        "还有一个仅正文引用的本地图 ![](../../../attachments/2026/05/body_only.png)\n"
        "外链不算 ![ext](https://cdn.example.com/a.png) ![data](data:image/png;base64,AAA)\n"
        "纯目录提及不算：所有附件都放在 attachments/2026/05 目录下。\n\n"
        f"{note_block}"
    )

    assert count_entry_attachments(metadata, body, entry_path=entry_path) == 3


def test_malformed_frontmatter_attachments_never_crash_normalizer_or_search(
    isolated_data_dir: Path,
) -> None:
    assert normalize_attachment_entries(5, mode="stored_metadata") == []
    assert normalize_attachment_entries(True, mode="stored_metadata") == []
    assert normalize_attachment_entries([None, 5, True], mode="stored_metadata") == []
    assert len(normalize_attachment_entries("a.png", mode="stored_metadata")) == 1

    _write_entry(
        isolated_data_dir,
        "Journals/2026/05/life-index_2026-05-01_001.md",
        "title: 坏标量\ndate: 2026-05-01\nattachments: 5",
        "正文里有坏字段。",
    )
    _write_entry(
        isolated_data_dir,
        "Journals/2026/05/life-index_2026-05-02_001.md",
        "title: 单字符串\ndate: 2026-05-02\nattachments: single.png",
        "单字符串附件。",
    )
    _write_entry(
        isolated_data_dir,
        "Journals/2026/05/life-index_2026-05-03_001.md",
        "title: 空列表项\ndate: 2026-05-03\nattachments:\n  - null",
        "空列表项。",
    )

    for source_safe in (False, True):
        res = run_search(has_attachments=True, source_safe=source_safe)
        assert res["success"] is True
        assert [(r["rel_path"], r["attachment_count"]) for r in res["merged_results"]] == [
            ("Journals/2026/05/life-index_2026-05-02_001.md", 1)
        ]


def test_has_attachments_filter_across_cli_mcp_levels_and_compact(
    isolated_data_dir: Path,
) -> None:
    fm_rel = "Journals/2026/08/life-index_2026-08-11_001.md"
    body_rel = "Journals/2026/10/life-index_2026-10-19_001.md"
    frag_rel = "Journals/2026/12/life-index_2026-12-20_001.md"
    plain_rel = "Journals/2026/02/life-index_2026-02-08_001.md"

    _write_entry(
        isolated_data_dir,
        fm_rel,
        "title: 夏日出游\ndate: 2026-08-11\ntopic: [life]\nattachments:\n"
        "- rel_path: ../../../attachments/2026/08/lake.jpg\n  filename: lake.jpg\n"
        "- rel_path: ../../../attachments/2026/08/ticket.pdf\n  filename: ticket.pdf",
        "湖边散步。",
    )
    _write_entry(
        isolated_data_dir,
        body_rel,
        "title: 秋日老日志\ndate: 2026-10-19\ntopic: [life]",
        "只在正文里贴了一张图 ![](../../../attachments/2026/10/autumn.jpg)",
    )
    _write_entry(
        isolated_data_dir,
        frag_rel,
        "kind: fragment\nid: 0123456789abcdef0123456789abcdef\ndate: 2026-12-20\nattachments:\n"
        "- rel_path: ../../../attachments/2026/12/snow.jpg\n  filename: snow.jpg",
        "今天下雪了。",
    )
    _write_entry(
        isolated_data_dir,
        plain_rel,
        "title: 外婆的旧相册\ndate: 2026-02-08\ntopic: [life]",
        "翻看外婆的旧相册，但没有真正存附件文件；目录在 attachments/2026/02。",
    )
    # Digest must never appear in search results
    _write_entry(
        isolated_data_dir,
        "Journals/2026/08/digest_2026-08-11.md",
        "kind: digest\ndate: 2026-08-11",
        "整理稿里提到 ![](../../../attachments/2026/08/lake.jpg)",
    )

    expected = {fm_rel: 2, body_rel: 1, frag_rel: 1}

    # CLI cached, CLI --no-index, CLI --compact, MCP source_safe (default + compact)
    for res in (
        run_search(has_attachments=True),
        run_search(has_attachments=True, use_index=False),
        run_search(has_attachments=True, compact=True),
        dispatch("search", {"has_attachments": True}),
        dispatch("search", {"has_attachments": True, "compact": True}),
    ):
        assert res["success"] is True
        assert res["query_params"]["has_attachments"] is True
        assert res["retrieval_coverage"]["status"] == "complete"
        got = {r["rel_path"]: r["attachment_count"] for r in res["merged_results"]}
        assert got == expected

    # Combined AND intersection with entry_kind and query
    frag_only = run_search(has_attachments=True, entry_kind=["fragment"])
    assert [r["rel_path"] for r in frag_only["merged_results"]] == [frag_rel]

    # Unfiltered query still carries attachment_count (including 0 for plain_rel)
    all_album = run_search(query="相册", compact=True)
    assert [(r["rel_path"], r["attachment_count"]) for r in all_album["merged_results"]] == [
        (plain_rel, 0)
    ]

    # Level 1 and Level 2 respect has_attachments (never silently drop filter)
    l1 = run_search(topic="life", has_attachments=True, level=1)
    assert {r["rel_path"] for r in l1["l1_results"]} == {fm_rel, body_rel}
    assert plain_rel not in {r["rel_path"] for r in l1["l1_results"]}

    l2 = run_search(topic="life", has_attachments=True, level=2)
    assert {r["rel_path"]: r["attachment_count"] for r in l2["l2_results"]} == {
        fm_rel: 2,
        body_rel: 1,
    }


def test_has_attachments_false_is_rejected_on_cli_and_mcp(isolated_data_dir: Path) -> None:
    res = run_search(has_attachments=False)
    assert res["success"] is False
    assert res["error"]["code"] == "E0001"

    with pytest.raises(InvalidParameters, match="has_attachments"):
        dispatch("search", {"has_attachments": False})


def test_filter_only_has_attachments_exceeds_100_without_truncation(
    isolated_data_dir: Path,
) -> None:
    for idx in range(1, 106):
        day = ((idx - 1) % 28) + 1
        month = ((idx - 1) // 28) + 1
        _write_entry(
            isolated_data_dir,
            f"Journals/2026/{month:02d}/life-index_2026-{month:02d}-{day:02d}_{idx:03d}.md",
            f"title: 批量{idx}\ndate: 2026-{month:02d}-{day:02d}\n"
            f"attachments: [../../../attachments/2026/{month:02d}/f{idx}.jpg]",
            f"第 {idx} 篇带附件。",
        )

    res = run_search(has_attachments=True, limit=0)
    assert res["success"] is True
    assert res["total_matches"] == 105
    assert len(res["merged_results"]) == 105
    assert res["retrieval_coverage"]["status"] == "complete"
    assert res["retrieval_coverage"]["observed_total"] == 105


def test_source_safe_reads_live_file_instead_of_stale_cache(isolated_data_dir: Path) -> None:
    rel = "Journals/2026/05/life-index_2026-05-10_001.md"
    entry_file = _write_entry(
        isolated_data_dir,
        rel,
        "title: 初始无图\ndate: 2026-05-10",
        "关键词：星空观测。",
    )
    # Warm CLI cache while file is a journal with 0 attachments
    first = run_search(query="星空观测")
    assert first["merged_results"][0]["entry_kind"] == "journal"
    assert first["merged_results"][0]["attachment_count"] == 0

    # Mutate file externally into a fragment with an attachment without updating cache
    entry_file.write_text(
        "---\nkind: fragment\nid: fedcba9876543210fedcba9876543210\ndate: 2026-05-10\n"
        "attachments:\n- rel_path: ../../../attachments/2026/05/star.jpg\n---\n\n"
        "关键词：星空观测。\n",
        encoding="utf-8",
    )

    # MCP source_safe=True must project live disk values (1 and fragment), never stale cache
    mcp_res = dispatch("search", {"query": "星空观测", "has_attachments": True})
    assert len(mcp_res["merged_results"]) == 1
    item = mcp_res["merged_results"][0]
    assert item["rel_path"] == rel
    assert item["attachment_count"] == 1
    assert item["entry_kind"] == "fragment"


def test_legacy_v230_cache_auto_upgrades_to_v240(isolated_data_dir: Path) -> None:
    rel = "Journals/2026/06/life-index_2026-06-15_001.md"
    entry_file = _write_entry(
        isolated_data_dir,
        rel,
        "title: 升级前日志\ndate: 2026-06-15\nattachments: [../../../attachments/2026/06/old.png]",
        "旧缓存测试。",
    )

    # Simulate a pre-v2.4.0 cache DB missing the attachment_count column
    db_path = get_metadata_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE metadata_cache (
            file_path TEXT PRIMARY KEY,
            date TEXT,
            title TEXT,
            display_label TEXT,
            entry_kind TEXT,
            location TEXT,
            weather TEXT,
            topic TEXT,
            project TEXT,
            tags TEXT,
            mood TEXT,
            people TEXT,
            abstract TEXT,
            links TEXT,
            related_entries TEXT,
            word_count INTEGER,
            file_mtime REAL,
            file_size INTEGER,
            cached_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)
    stat = entry_file.stat()
    conn.execute(
        "INSERT INTO metadata_cache (file_path, date, title, display_label, entry_kind, "
        "file_mtime, file_size) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            str(entry_file),
            "2026-06-15",
            "升级前日志",
            "升级前日志",
            "journal",
            stat.st_mtime,
            stat.st_size,
        ),
    )
    conn.commit()
    conn.close()

    ver_path = get_cache_version_path()
    ver_path.parent.mkdir(parents=True, exist_ok=True)
    ver_path.write_text(json.dumps({"schema_version": "v2.3.0"}), encoding="utf-8")

    res = run_search(has_attachments=True)
    assert res["success"] is True
    assert [(r["rel_path"], r["attachment_count"]) for r in res["merged_results"]] == [(rel, 1)]
    upgraded = json.loads(ver_path.read_text(encoding="utf-8"))
    assert upgraded["schema_version"] == CACHE_VERSION_SCHEMA_VERSION == "v2.4.0"


def test_cross_surface_attachment_count_parity_with_journal_and_smart_search(
    isolated_data_dir: Path,
) -> None:
    from tools.journal.__main__ import run_journal_get
    from tools.search_journals.orchestrator import SmartSearchOrchestrator

    rel = "Journals/2026/07/life-index_2026-07-04_001.md"
    _write_entry(
        isolated_data_dir,
        rel,
        "title: 烟花之夜\ndate: 2026-07-04\nattachments:\n"
        "- rel_path: ../../../attachments/2026/07/firework.jpg\n  filename: firework.jpg",
        "海边看烟花，另附一张 ![](../../../attachments/2026/07/beach.jpg)",
    )

    got_get = run_journal_get(path=rel)
    assert got_get["success"] is True
    assert len(got_get["data"]["attachments"]) == 1  # frontmatter SSOT untouched
    assert got_get["data"]["attachment_count"] == 2  # canonical dual-source count

    got_search = run_search(has_attachments=True, compact=True)
    assert got_search["merged_results"][0]["attachment_count"] == 2

    got_smart = SmartSearchOrchestrator().search("烟花")
    assert got_smart["filtered_results"][0]["attachment_count"] == 2


def test_mcp_list_tools_and_call_tool_expose_and_enforce_has_attachments(
    isolated_data_dir: Path,
) -> None:
    pytest.importorskip("mcp")
    from mcp.server.fastmcp.exceptions import ToolError
    from tools.mcp_projection.server import create_mcp_server

    _write_entry(
        isolated_data_dir,
        "Journals/2026/09/life-index_2026-09-01_001.md",
        "title: 开学\ndate: 2026-09-01\nattachments: [../../../attachments/2026/09/bag.jpg]",
        "新书包。",
    )
    _write_entry(
        isolated_data_dir,
        "Journals/2026/09/life-index_2026-09-02_001.md",
        "title: 无附件\ndate: 2026-09-02",
        "纯文字。",
    )

    server = create_mcp_server()
    tools = asyncio.run(server.list_tools())
    search_tool = next(t for t in tools if t.name == "search")
    assert "has_attachments" in search_tool.inputSchema["properties"]

    ok_blocks = asyncio.run(server.call_tool("search", {"has_attachments": True, "compact": True}))
    payload = json.loads(ok_blocks[0].text)
    assert payload["success"] is True
    assert [(r["rel_path"], r["attachment_count"]) for r in payload["merged_results"]] == [
        ("Journals/2026/09/life-index_2026-09-01_001.md", 1)
    ]

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(server.call_tool("search", {"has_attachments": False}))
    err = json.loads(str(exc_info.value))
    assert err["error"]["code"] == "INVALID_PARAMETERS"
