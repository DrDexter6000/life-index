#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - L1 Index
一级索引搜索模块（by-topic索引）
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, List

# 导入配置 (relative imports from tools/lib)
from ..lib.paths import get_user_data_dir, get_journals_dir, get_by_topic_dir
from ..lib.journal_files import (
    JournalFileKind,
    is_live_fragment_path,
)
from ..lib.path_contract import merge_journal_path_fields
from ..write_journal.index_updater import build_index_filename
from .utils import annotate_kind_and_display_label

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
BY_TOPIC_DIR = get_by_topic_dir()
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()


def _fragment_pointers(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop index-pointer results whose target is not a live fragment.

    ``kind`` is the one shared file-name kind attached by
    :func:`annotate_kind_and_display_label`; the shared live-admission rule
    (the same predicate the derived stores use) additionally rejects a pointer
    into a dot-directory such as ``.revisions/``, even when its file name looks
    like a fragment's.
    """
    journals_dir = Path(os.path.normpath(get_journals_dir())).resolve()
    admitted: List[Dict[str, Any]] = []
    for item in items:
        if item.get("kind") != JournalFileKind.FRAGMENT.value:
            continue
        target = Path(str(item.get("path") or "")).resolve()
        if is_live_fragment_path(target, journals_dir):
            admitted.append(item)
    return admitted


def scan_all_indices() -> List[Dict[str, Any]]:
    """
    扫描所有索引文件（L1 层全索引浏览）

    Returns:
        所有索引条目合并后的列表
    """
    results: List[Dict[str, Any]] = []
    seen_paths: set[str] = set()

    _by_topic_dir = get_by_topic_dir()
    if not _by_topic_dir.exists():
        return results

    # 扫描所有索引文件
    for index_file in _by_topic_dir.glob("*.md"):
        try:
            content = index_file.read_text(encoding="utf-8")
            # 解析索引条目: - [YYYY-MM-DD 标题](路径)
            pattern = r"- \[(\d{4}-\d{2}-\d{2})\] \[(.*?)\]\((.*?)\)"
            matches = re.findall(pattern, content)

            for date_str, title, path in matches:
                _user_data_dir = get_user_data_dir()
                _journals_dir = get_journals_dir()
                normalized = merge_journal_path_fields(
                    {
                        "date": date_str,
                        "title": title,
                        "source": "index:all",
                    },
                    _user_data_dir / Path(path),
                    journals_dir=_journals_dir,
                    user_data_dir=_user_data_dir,
                )
                if normalized["path"] not in seen_paths:
                    seen_paths.add(normalized["path"])
                    results.append(normalized)
        except (OSError, IOError):
            continue

    # An index line is a pointer: kind comes from the file name and the label
    # from the metadata cache by path (file-name fallback), never from opening
    # the journal. A pointer whose target is not a fragment is not a result.
    return _fragment_pointers(annotate_kind_and_display_label(results))


def search_l1_index(query_type: str, query_value: str) -> List[Dict[str, Any]]:
    """
    L1: 索引层搜索 - 快速定位可能包含目标的日志

    Args:
        query_type: 'topic', 'project', 'tag'
        query_value: 查询值
    """
    results: List[Dict[str, Any]] = []

    _by_topic_dir = get_by_topic_dir()
    if query_type in {"topic", "project", "tag"}:
        index_file = _by_topic_dir / build_index_filename(query_type, query_value)
    else:
        return results

    if not index_file.exists():
        return results

    content = index_file.read_text(encoding="utf-8")

    # 解析索引条目: - [YYYY-MM-DD] [标题](路径)
    pattern = r"- \[(\d{4}-\d{2}-\d{2})\] \[(.*?)\]\((.*?)\)"
    matches = re.findall(pattern, content)

    for date_str, title, path in matches:
        _user_data_dir = get_user_data_dir()
        _journals_dir = get_journals_dir()
        results.append(
            merge_journal_path_fields(
                {
                    "date": date_str,
                    "title": title,
                    "source": f"index:{query_type}={query_value}",
                },
                _user_data_dir / Path(path),
                journals_dir=_journals_dir,
                user_data_dir=_user_data_dir,
            )
        )

    # Same pointer rule as scan_all_indices: file-name kind, cache label with
    # file-name fallback, and only fragment targets are results.
    return _fragment_pointers(annotate_kind_and_display_label(results))
