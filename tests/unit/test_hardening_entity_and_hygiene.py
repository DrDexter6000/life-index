#!/usr/bin/env python3
"""Hardening tests for entity graph fault isolation and lazy hygiene reminders."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tools.lib.entity_schema import EntityGraphValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import tools.search_journals.l2_metadata as l2_metadata
    from tools.search_journals import core as core_module
    from tools.lib.index_freshness import FreshnessReport

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LIFE_INDEX_L2_CACHE", "1")
    monkeypatch.setattr(l2_metadata, "ENABLE_CACHE", True)
    fresh_report = FreshnessReport(
        fts_fresh=True,
        vector_fresh=True,
        overall_fresh=True,
        issues=[],
    )
    monkeypatch.setattr(
        "tools.lib.index_freshness.check_full_freshness",
        lambda *_args, **_kwargs: fresh_report,
    )
    monkeypatch.setattr(
        "tools.lib.pending_writes.has_pending",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(core_module, "_emit_search_metrics", lambda *_a, **_k: None)
    return tmp_path


def _entity(
    entity_id: str,
    primary_name: str,
    *,
    aliases: list[str] | None = None,
    entity_type: str = "actor",
) -> dict:
    return {
        "id": entity_id,
        "type": entity_type,
        "primary_name": primary_name,
        "aliases": list(aliases or []),
        "relationships": [],
    }


def _write_raw_graph(data_dir: Path, entities: list[dict]) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    graph_path = data_dir / "entity_graph.yaml"
    graph_path.write_text(
        yaml.safe_dump({"entities": entities}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return graph_path


def _write_journal(
    root: Path,
    rel_name: str,
    *,
    body: str,
    people: list[str] | None = None,
    date: str = "2026-03-01",
) -> Path:
    path = root / "Journals" / "2026" / "03" / rel_name
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", f"date: {date}"]
    if people is not None:
        lines.append(f"people: {json.dumps(people, ensure_ascii=False)}")
    lines.append("---")
    path.write_text("\n".join(lines) + f"\n\n{body}\n", encoding="utf-8")
    return path


def _populate_cache() -> None:
    from tools.lib.metadata_cache import ensure_cache_version_current, get_cache_stats

    ensure_cache_version_current()
    assert get_cache_stats()["total_entries"] > 0


def _names(result: dict) -> set[str]:
    return {Path(item["path"]).name for item in result["merged_results"]}


# ── Fix 1: corrupt YAML / non-mapping root must never crash write/search/check ──


@pytest.mark.parametrize(
    "bad_yaml",
    [
        "entities:\n  - id: e1\n    type: actor\n      primary_name: broken\n    aliases: [\n",
        "- just\n- a\n- top-level-list\n",
        "just a plain scalar\n",
    ],
    ids=["bad-indentation", "top-level-list", "top-level-string"],
)
def test_corrupt_yaml_hardening_end_to_end(
    sandbox: Path,
    bad_yaml: str,
) -> None:
    from tools.entity.check import run_check
    from tools.lib.entity_graph import (
        check_graph_status,
        load_entity_graph,
        load_entity_graph_for_search,
    )

    graph_path = sandbox / "entity_graph.yaml"
    graph_path.write_text(bad_yaml, encoding="utf-8")

    with pytest.raises(EntityGraphValidationError):
        load_entity_graph(graph_path)

    entities, diagnostics = load_entity_graph_for_search(graph_path)
    assert entities == []
    assert diagnostics and diagnostics[0]["code"] == "invalid_entity_graph"

    check_result = run_check(graph_path=graph_path)
    assert check_result["success"] is False
    assert check_result["data"]["summary"]["schema_issues"] >= 1
    assert check_result["data"]["issues"]
    assert check_result["error"] is not None

    status = check_graph_status(graph_path)
    assert status["status"] == "invalid"
    assert status["suggested_action"]["command"] == "life-index entity audit --json"


def test_corrupt_yaml_write_search_and_entity_check_cli(
    sandbox: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tools.entity.__main__ import main as entity_main
    from tools.search_journals.core import hierarchical_search
    from tools.write_journal.core import write_journal

    bad_yaml = "entities:\n  - id: e1\n    type: actor\n   broken: [\n"
    graph_path = sandbox / "entity_graph.yaml"
    graph_path.write_text(bad_yaml, encoding="utf-8")

    entity_main(["--check"])
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["success"] is False
    assert cli_payload["data"]["issues"]

    write_result = write_journal(
        {
            "title": "坏图谱也要写入",
            "content": "正文包含唯一暗号词corrupttoken，图谱坏了也不能丢。",
            "date": "2026-03-15T10:00:00",
            "topic": ["life"],
        }
    )
    assert write_result.get("success") or write_result.get("write_outcome") == "success"
    written_path = Path(write_result["journal_path"])
    assert written_path.exists()
    assert "唯一暗号词corrupttoken" in written_path.read_text(encoding="utf-8")
    # Strict loader never rewrites the corrupt file with a degraded graph.
    assert graph_path.read_text(encoding="utf-8") == bad_yaml

    search_res = hierarchical_search(
        query="corrupttoken",
        level=3,
        use_index=False,
        use_metadata_cache=False,
        emit_metrics=False,
    )
    assert search_res["success"] is True
    assert _names(search_res) == {written_path.name}
    assert search_res["entity_graph_status"]["status"] == "invalid"
    assert any("entity_graph_invalid" in w for w in search_res["warnings"])

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.search_journals",
            "--query",
            "corrupttoken",
            "--no-index",
        ],
        cwd=str(REPO_ROOT),
        env={**os.environ, "LIFE_INDEX_DATA_DIR": str(sandbox), "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    cli_search = json.loads(proc.stdout)
    assert cli_search["success"] is True
    assert written_path.name in _names(cli_search)


def test_entity_check_cli_subprocess_no_traceback_on_bad_yaml(sandbox: Path) -> None:
    (sandbox / "entity_graph.yaml").write_text("- broken\n- list\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "tools.entity", "--check", "--json"],
        cwd=str(REPO_ROOT),
        env={**os.environ, "LIFE_INDEX_DATA_DIR": str(sandbox), "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert "Traceback" not in proc.stderr
    assert "Traceback" not in proc.stdout
    payload = json.loads(proc.stdout)
    assert payload["success"] is False
    assert payload["data"]["summary"]["schema_issues"] >= 1


def test_invalid_graph_status_and_single_entity_failure_closed(sandbox: Path) -> None:
    from tools.lib.entity_graph import check_graph_status, load_entity_graph_for_search

    graph_path = sandbox / "entity_graph.yaml"
    graph_path.write_text(
        yaml.safe_dump(
            {
                "entities": [
                    _entity("p1", "张三", aliases=["小李"]),
                    _entity("p2", "李四", aliases=["小李"]),
                    {"id": "bad", "type": "actor", "primary_name": "坏实体", "aliases": "oops"},
                ]
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    entities, diagnostics = load_entity_graph_for_search(graph_path)
    assert entities == []
    assert diagnostics[0]["code"] == "invalid_entity_graph"

    status = check_graph_status(graph_path)
    assert status["status"] == "invalid"
    assert status["entity_count"] == 0
    assert "serving_status" not in status
    assert status["suggested_action"]["command"] == "life-index entity audit --json"


# ── Fix 2: strict writes, local ambiguity isolation on search/read ─────────────


@pytest.mark.parametrize("overlap_mode", ["shared_alias", "primary_vs_alias"])
def test_strict_save_rejects_conflicts_without_touching_existing_file(
    tmp_path: Path, overlap_mode: str
) -> None:
    from tools.lib.entity_graph import load_entity_graph, save_entity_graph

    graph_path = tmp_path / "entity_graph.yaml"
    baseline = [_entity("p-sq", "苏晴", aliases=["晴晴"])]
    save_entity_graph(baseline, graph_path)
    original_bytes = graph_path.read_bytes()

    if overlap_mode == "shared_alias":
        conflicting = [
            _entity("p1", "张三", aliases=["小李"]),
            _entity("p2", "李四", aliases=["小李"]),
        ]
    else:
        conflicting = [
            _entity("p1", "小李"),
            _entity("p2", "李四", aliases=["小李"]),
        ]

    with pytest.raises(EntityGraphValidationError):
        save_entity_graph(conflicting, graph_path)
    assert graph_path.read_bytes() == original_bytes

    # Duplicate primary_name without alias collision is allowed (same-name people).
    same_name = [_entity("p-a", "小李"), _entity("p-b", "小李")]
    save_entity_graph(same_name, graph_path)
    assert len(load_entity_graph(graph_path)) == 2

    # Historical primary/alias overlap on disk is still loadable by default loader.
    historical_overlap = [
        _entity("p-c", "小李"),
        _entity("p-d", "李四", aliases=["小李"]),
    ]
    _write_raw_graph(tmp_path, historical_overlap)
    assert len(load_entity_graph(graph_path)) == 2


@pytest.mark.parametrize("overlap_mode", ["shared_alias", "primary_vs_alias"])
def test_search_isolates_ambiguous_alias_and_preserves_innocent_entities(
    sandbox: Path, overlap_mode: str
) -> None:
    from tools.lib.entity_graph import (
        check_graph_status,
        load_entity_graph_for_search,
    )
    from tools.lib.entity_runtime import build_runtime_view, resolve_via_runtime
    from tools.lib.facet_canonicalization import load_facet_canonicalizer
    from tools.search_journals.core import (
        expand_query_with_entity_graph,
        hierarchical_search,
        resolve_query_entities,
    )

    if overlap_mode == "shared_alias":
        entities = [
            _entity("p-zs", "张三", aliases=["小李"]),
            _entity("p-ls", "李四", aliases=["小李"]),
            _entity("p-sq", "苏晴", aliases=["晴晴"]),
        ]
    else:
        entities = [
            _entity("p-zs", "小李"),
            _entity("p-ls", "李四", aliases=["小李"]),
            _entity("p-sq", "苏晴", aliases=["晴晴"]),
        ]
    _write_raw_graph(sandbox, entities)

    _write_journal(sandbox, "life-index_2026-03-01_001.md", people=["苏晴"], body="苏晴工作日记录")
    _write_journal(sandbox, "life-index_2026-03-02_002.md", people=["晴晴"], body="晴晴周末散步")
    _write_journal(
        sandbox, "life-index_2026-03-03_003.md", people=["张三"], body="张三专属纯字面记录"
    )
    _write_journal(
        sandbox, "life-index_2026-03-04_004.md", people=["李四"], body="李四专属纯字面记录"
    )
    _write_journal(
        sandbox, "life-index_2026-03-05_005.md", people=["小李"], body="小李字面本人来访"
    )

    projected, diagnostics = load_entity_graph_for_search(sandbox / "entity_graph.yaml")
    assert len(projected) == 3
    view = build_runtime_view(projected)
    assert resolve_via_runtime("小李", view) is None
    assert expand_query_with_entity_graph("小李") == "小李"
    assert resolve_query_entities("小李") == []
    assert resolve_query_entities("苏晴")[0]["entity_id"] == "p-sq"

    canon = load_facet_canonicalizer(sandbox)
    assert canon.status == "active"
    assert canon.canonicalize("people", "晴晴").value == "苏晴"
    assert canon.equivalent_raw_labels("people", "小李") == {"小李"}

    status = check_graph_status(sandbox / "entity_graph.yaml")
    assert status["status"] == "invalid"
    assert status["serving_status"] == "degraded"
    assert status["entity_count"] == 3
    assert status["suggested_action"]["command"] == "life-index entity audit --json"

    assert diagnostics
    assert any(
        item["code"] == "ambiguous_alias" and item["label"] == "小李" for item in diagnostics
    )

    _populate_cache()
    expected_sq = {
        "life-index_2026-03-01_001.md",
        "life-index_2026-03-02_002.md",
    }
    for use_cache in (True, False):
        for people_query in ("苏晴", "晴晴"):
            res = hierarchical_search(
                people=[people_query],
                use_index=False,
                use_metadata_cache=use_cache,
                emit_metrics=False,
            )
            assert res["success"] is True
            assert _names(res) == expected_sq
            assert res["total_matches"] == 2
            if use_cache and overlap_mode == "shared_alias":
                assert any("ambiguous_alias" in w and "小李" in w for w in res["warnings"])

        people_lit = hierarchical_search(
            people=["小李"],
            use_index=False,
            use_metadata_cache=use_cache,
            emit_metrics=False,
        )
        assert _names(people_lit) == {"life-index_2026-03-05_005.md"}

        query_lit = hierarchical_search(
            query="小李",
            use_index=False,
            use_metadata_cache=use_cache,
            emit_metrics=False,
        )
        assert query_lit["entity_hints"] == []
        assert "expanded_query" not in query_lit["query_params"]
        # Must not pull canonical-only 张三/李四 entries via wrong alias expansion.
        assert "life-index_2026-03-03_003.md" not in _names(query_lit)
        assert "life-index_2026-03-04_004.md" not in _names(query_lit)
        assert "life-index_2026-03-05_005.md" in _names(query_lit)


# ── Fix 3: lazy by-topic + Entities opt-in profile staleness ───────────────────


def test_ensure_dirs_lazy_by_topic_and_profiles_stale_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.lib import paths as paths_module
    from tools.lib.entity_graph import entity_graph_source_hash, save_entity_graph
    from tools.lib.event_detectors import check_entity_profiles_stale

    data_dir = tmp_path / "fresh"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    paths_module.ensure_dirs()

    assert (data_dir / "Journals").is_dir()
    assert (data_dir / "attachments").is_dir()
    assert (data_dir / ".life-index").is_dir()
    assert not (data_dir / "by-topic").exists()

    # Existing by-topic content is never removed.
    by_topic = data_dir / "by-topic"
    by_topic.mkdir()
    (by_topic / "主题_keep.md").write_text("keep", encoding="utf-8")
    paths_module.ensure_dirs()
    assert (by_topic / "主题_keep.md").read_text(encoding="utf-8") == "keep"

    save_entity_graph([_entity("p1", "苏晴", aliases=["晴晴"])], data_dir / "entity_graph.yaml")
    assert check_entity_profiles_stale({"data_dir": data_dir}) == []

    entities_dir = data_dir / "Entities"
    entities_dir.mkdir()
    events = check_entity_profiles_stale({"data_dir": data_dir})
    assert len(events) == 1
    assert events[0].type == "entity_profiles_stale"
    assert events[0].data["reason"] == "missing_profiles"

    index_path = entities_dir / "index.md"
    index_path.write_text("---\ngenerated_by: test\n---\n# Profiles\n", encoding="utf-8")
    events = check_entity_profiles_stale({"data_dir": data_dir})
    assert len(events) == 1 and events[0].data["reason"] == "missing_source_hash"

    index_path.write_text(
        f'---\nsource_hash: "{entity_graph_source_hash(data_dir / "entity_graph.yaml")}"\n---\n',
        encoding="utf-8",
    )
    assert check_entity_profiles_stale({"data_dir": data_dir}) == []


def test_top_level_list_yaml_does_not_crash_tokenizer_or_audit_or_entity_add(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.entity.audit import audit_entity_graph
    from tools.entity.audit_facade import build_audit_facade
    from tools.lib.chinese_tokenizer import _extract_entity_names
    from tools.lib.entity_schema import EntityGraphValidationError

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    graph_path = tmp_path / "entity_graph.yaml"

    # 1. Top-level list YAML: tokenizer degrades cleanly; audit raises typed ValueError
    #    and audit_facade reports red + component_errors["audit"] with zero traceback.
    graph_path.write_text("- id: bad_list\n  primary_name: 列表\n", encoding="utf-8")
    assert _extract_entity_names(graph_path) == []
    with pytest.raises(EntityGraphValidationError):
        audit_entity_graph(graph_path)
    list_facade = build_audit_facade(graph_path=graph_path)
    assert list_facade["success"] is True
    assert list_facade["data"]["traffic_light"] == "red"
    assert list_facade["data"]["structural_issue_count"] >= 1
    assert "audit" in list_facade["data"]["component_errors"]

    # 2. Bad-indent YAML: audit raises typed EntityGraphValidationError (not raw yaml.YAMLError)
    #    and audit_facade reports red + component_errors["audit"].
    graph_path.write_text("entities:\n  - id: bad\n   primary_name: broken\n", encoding="utf-8")
    with pytest.raises(EntityGraphValidationError):
        audit_entity_graph(graph_path)
    bad_facade = build_audit_facade(graph_path=graph_path)
    assert bad_facade["success"] is True
    assert bad_facade["data"]["traffic_light"] == "red"
    assert bad_facade["data"]["structural_issue_count"] >= 1
    assert "audit" in bad_facade["data"]["component_errors"]

    # 3. entity --add rejecting alias conflict must return structured JSON + exit 1 (no traceback)
    from tools.lib.entity_graph import save_entity_graph

    save_entity_graph([_entity("p_lm", "李明", aliases=["小李"])], graph_path)
    env = dict(os.environ, LIFE_INDEX_DATA_DIR=str(tmp_path), PYTHONUTF8="1")
    conflicting = json.dumps(
        {
            "id": "p_lh",
            "type": "actor",
            "primary_name": "小李",
            "aliases": ["李华"],
            "attributes": {"kind": "human"},
            "relationships": [],
        },
        ensure_ascii=False,
    )
    proc = subprocess.run(
        [sys.executable, "-m", "tools", "entity", "--add", conflicting, "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["success"] is False
    assert "alias conflict" in payload["error"]["message"]
