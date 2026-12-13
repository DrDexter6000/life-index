#!/usr/bin/env python3
"""Eval test: golden rejection queries must produce no/low-confidence results.

Advisory only: the rejection query corpus is local/private data, so the test
never runs unless ``LIFE_INDEX_RUN_PRIVATE_EVAL=1`` is set explicitly
(``scripts/run_eval_advisory.sh`` does exactly that). The opt-in is checked
before any path probe, so a plain run never even looks for the corpus, and a
push gate can never block on private data.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from tools.eval.private_data import get_golden_rejection_queries_path


def _caller_data_dir(request: pytest.FixtureRequest) -> Path | None:
    """Recover the caller's pre-conftest LIFE_INDEX_DATA_DIR, if any."""
    root_conftest_path = (Path(__file__).resolve().parents[2] / "conftest.py").resolve()
    for plugin in request.config.pluginmanager.get_plugins():
        plugin_file = getattr(plugin, "__file__", None)
        if plugin_file and Path(plugin_file).resolve() == root_conftest_path:
            orig = getattr(plugin, "_ORIG_LIFE_INDEX_DATA_DIR", None)
            if orig:
                return Path(orig)
            break
    return None


@pytest.fixture(scope="module")
def rejection_queries(request: pytest.FixtureRequest) -> list[dict]:
    # The opt-in comes first: without it the private corpus is not probed at all.
    if os.environ.get("LIFE_INDEX_RUN_PRIVATE_EVAL") != "1":
        pytest.skip(
            "advisory private eval not requested; set LIFE_INDEX_RUN_PRIVATE_EVAL=1 "
            "to run the local rejection query set (scripts/run_eval_advisory.sh)"
        )
    caller_dir = None if os.environ.get("LIFE_INDEX_EVAL_DATA_DIR") else _caller_data_dir(request)
    path = get_golden_rejection_queries_path(data_dir=caller_dir)
    if not path.exists():
        pytest.skip(
            f"local/private rejection query set not found at {path} "
            "(set LIFE_INDEX_EVAL_DATA_DIR to point to your private .eval directory)"
        )
    with path.open("r", encoding="utf-8") as file:
        data = yaml.safe_load(file)
    return data["queries"]


@pytest.fixture(scope="module")
def search_func(tmp_path_factory: pytest.TempPathFactory):
    """Set up isolated data dir with test journals and return search function."""
    tmp = tmp_path_factory.mktemp("life_index_rejection")
    # The data directory is resolved from the environment at call time, so the
    # patch must stay active while the searches run; the context restores
    # LIFE_INDEX_DATA_DIR at fixture teardown. No module reloads.
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp))

        from tools.build_index import build_all
        from tools.search_journals.core import hierarchical_search
        from tools.write_journal.core import write_journal

        test_journals = [
            {
                "title": "Life Index 架构重构",
                "content": "重构搜索模块，使用 RRF 融合算法。边缘计算部署测试。AI 算力优化。",
                "date": "2026-03-01",
                "topic": "work",
            },
            {
                "title": "回忆海边花园",
                "content": "想念晴岚，那个可爱的孩子。",
                "date": "2026-03-02",
                "topic": "life",
            },
            {
                "title": "回忆小风筝",
                "content": "看到女儿小时候的照片，感慨万分。小风筝长大了。",
                "date": "2026-03-03",
                "topic": "think",
            },
            {
                "title": "海边过生日",
                "content": "在重庆庆祝生日，记忆索引的思考。",
                "date": "2026-03-04",
                "topic": "life",
            },
            {
                "title": "晴岚不认真吃饭",
                "content": "今天晴岚又不认真吃饭了，真是头疼。",
                "date": "2026-03-05",
                "topic": "life",
            },
            {
                "title": "Google Stitch 集成测试",
                "content": "Google Stitch 集成测试成功。OpenClaw deployment optimization.",
                "date": "2026-03-06",
                "topic": "work",
            },
            {
                "title": "OpenClaw 部署优化",
                "content": "优化 OpenClaw 的 deployment 流程。Dynamic loading 改进。",
                "date": "2026-03-07",
                "topic": "work",
            },
            {
                "title": "读《星际寓言》有感",
                "content": "读了星际寓言，思考记忆索引和宇宙文明。",
                "date": "2026-03-08",
                "topic": "learn",
            },
            {
                "title": "人工智能伦理讨论",
                "content": "参加 AI 伦理讨论会，关于 AI 算力的道德问题。",
                "date": "2026-03-09",
                "topic": "think",
            },
            {
                "title": "LobsterAI 项目启动",
                "content": "LobsterAI 项目正式启动，AI 算力投资策略讨论。",
                "date": "2026-03-10",
                "topic": "work",
            },
        ]

        for journal in test_journals:
            write_journal(
                {
                    "title": journal["title"],
                    "content": journal["content"],
                    "date": journal["date"],
                    "topic": journal["topic"],
                }
            )

        build_all(incremental=False, fts_only=True)
        yield hierarchical_search


def test_rejection_pass_rate(rejection_queries: list[dict], search_func) -> None:
    """At least 90% of rejection queries must pass (no/low confidence results)."""
    passed = 0
    failed: list[dict[str, object]] = []

    for item in rejection_queries:
        result = search_func(query=item["query"], level=3)
        merged = result.get("merged_results", [])
        expected = item["expected"]

        ok = True

        if "max_results" in expected and len(merged) > expected["max_results"]:
            ok = False

        if expected.get("require_no_confident_match") and not result.get(
            "no_confident_match", False
        ):
            ok = False

        if ok:
            passed += 1
        else:
            failed.append(
                {
                    "id": item["id"],
                    "query": item["query"],
                    "results": len(merged),
                    "no_confident_match": result.get("no_confident_match"),
                }
            )

    total = len(rejection_queries)
    rate = passed / total if total else 0.0

    assert rate >= 0.90, (
        f"Rejection pass-rate {rate:.1%} ({passed}/{total}) < 90% threshold.\n"
        f"Failed queries:\n"
        + "\n".join(
            f"  {item['id']}: '{item['query']}' → {item['results']} results, "
            f"no_confident_match={item['no_confident_match']}"
            for item in failed
        )
    )
