#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - L1 Index
一级索引搜索模块（live fragments + by-topic 索引合并）

Phase 2B-2: the primary source is the live fragments tree under
``Journals/`` — writers stopped regenerating the legacy human-readable
``by-topic/*.md`` indexes, so a by-topic-only scan would silently miss new
and edited entries. ``by-topic/*.md`` is still read when present and merged
in as an additional pointer source, so archives that already carry generated
indexes keep every pointer they earned.
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

# 导入配置 (relative imports from tools/lib)
from ..lib.frontmatter import parse_journal_file
from ..lib.journal_files import (
    JournalFileKind,
    fragment_date_from_filename,
    is_live_fragment_path,
    iter_journal_files_of_kind,
)
from ..lib.paths import get_user_data_dir, get_journals_dir, get_by_topic_dir
from ..lib.path_contract import merge_journal_path_fields
from ..lib.text_normalize import normalize_text_list
from ..write_journal.index_updater import build_index_filename
from .utils import annotate_kind_and_display_label

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
BY_TOPIC_DIR = get_by_topic_dir()
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()

# L1 index line shape: - [YYYY-MM-DD 标题](路径)
_INDEX_LINE_PATTERN = r"- \[(\d{4}-\d{2}-\d{2})\] \[(.*?)\]\((.*?)\)"

# query_type -> the fragment frontmatter list field it filters on
_QUERY_FIELD_BY_TYPE = {"topic": "topic", "project": "project", "tag": "tags"}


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


def _fragment_date(metadata: Dict[str, Any], path: Path) -> str:
    """The canonical fragment date: frontmatter first, filename fallback."""
    date_value = metadata.get("date")
    date_text = str(date_value).strip() if date_value is not None else ""
    if date_text:
        return date_text[:10]
    return fragment_date_from_filename(path) or ""


def _iter_live_fragments() -> Iterator[Tuple[Path, Dict[str, Any]]]:
    """Yield ``(path, parsed metadata)`` for every live fragment under Journals/.

    Never reads digests, derived indexes, or ``.revisions/``: the shared
    fragment iterator admits live fragments only. An unreadable fragment is
    skipped — a broken file must not poison the whole L1 scan.
    """
    journals_dir = get_journals_dir()
    for path in iter_journal_files_of_kind(journals_dir, kinds=(JournalFileKind.FRAGMENT,)):
        metadata = parse_journal_file(path)
        if "_error" in metadata:
            continue
        yield path, metadata


def _live_fragment_pointer(
    path: Path, metadata: Dict[str, Any], source: str
) -> Dict[str, Any] | None:
    """Normalize one live fragment into an L1 pointer-style result entry."""
    date_str = _fragment_date(metadata, path)
    if not date_str:
        return None
    title = str(metadata.get("_title") or path.stem)
    return merge_journal_path_fields(
        {"date": date_str, "title": title, "source": source},
        path,
        journals_dir=get_journals_dir(),
        user_data_dir=get_user_data_dir(),
    )


def _live_fragment_results(source: str) -> List[Dict[str, Any]]:
    """Every live fragment as a normalized L1 entry (scan mode: no filtering)."""
    pointers: List[Dict[str, Any]] = []
    for path, metadata in _iter_live_fragments():
        pointer = _live_fragment_pointer(path, metadata, source)
        if pointer is not None:
            pointers.append(pointer)
    return pointers


def _matching_live_fragment_results(query_type: str, query_value: str) -> List[Dict[str, Any]]:
    """Live fragments whose normalized topic/project/tags equal ``query_value``."""
    field = _QUERY_FIELD_BY_TYPE[query_type]
    source = f"index:{query_type}={query_value}"
    pointers: List[Dict[str, Any]] = []
    for path, metadata in _iter_live_fragments():
        values = normalize_text_list(metadata.get(field))
        if query_value in values:
            pointer = _live_fragment_pointer(path, metadata, source)
            if pointer is not None:
                pointers.append(pointer)
    return pointers


def _merge_unique(
    primary: List[Dict[str, Any]], extra: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Merge pointer lists by normalized path, keeping the first occurrence."""
    results: List[Dict[str, Any]] = []
    seen_paths: set[str] = set()
    for entry in [*primary, *extra]:
        path = str(entry.get("path") or "")
        if path in seen_paths:
            continue
        seen_paths.add(path)
        results.append(entry)
    return results


def _by_topic_scan_results() -> List[Dict[str, Any]]:
    """Parse every ``by-topic/*.md`` pointer line (legacy fallback source)."""
    results: List[Dict[str, Any]] = []
    _by_topic_dir = get_by_topic_dir()
    if not _by_topic_dir.exists():
        return results

    for index_file in _by_topic_dir.glob("*.md"):
        results.extend(_by_topic_pointer_entries(index_file, "index:all"))
    return results


def _by_topic_pointer_entries(index_file: Path, source: str) -> List[Dict[str, Any]]:
    """The valid pointer entries of one legacy by-topic index file."""
    entries: List[Dict[str, Any]] = []
    try:
        content = index_file.read_text(encoding="utf-8")
    except (OSError, IOError, UnicodeDecodeError):
        return entries

    _user_data_dir = get_user_data_dir()
    _journals_dir = get_journals_dir()
    for date_str, title, path in re.findall(_INDEX_LINE_PATTERN, content):
        entries.append(
            merge_journal_path_fields(
                {
                    "date": date_str,
                    "title": title,
                    "source": source,
                },
                _user_data_dir / Path(path),
                journals_dir=_journals_dir,
                user_data_dir=_user_data_dir,
            )
        )
    return entries


def scan_all_indices() -> List[Dict[str, Any]]:
    """
    扫描所有索引条目（L1 层全索引浏览）

    Primary source: live fragments under ``Journals/``. Legacy
    ``by-topic/*.md`` pointers are merged in when that directory exists.

    Returns:
        所有索引条目合并后的列表
    """
    results = _merge_unique(_live_fragment_results("index:all"), _by_topic_scan_results())

    # An index line is a pointer: kind comes from the file name and the label
    # from the metadata cache by path (file-name fallback), never from opening
    # the journal. A pointer whose target is not a fragment is not a result.
    return _fragment_pointers(annotate_kind_and_display_label(results))


def _has_live_frontmatter_file(path: Path) -> bool:
    """Whether ``path`` is an existing file carrying a YAML frontmatter block."""
    if not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            head = handle.read(4)
    except OSError:
        return False
    return head.startswith(b"---")


def search_l1_index(query_type: str, query_value: str) -> List[Dict[str, Any]]:
    """
    L1: 索引层搜索 - 快速定位可能包含目标的日志

    Primary source: live fragments matched by normalized ``topic`` /
    ``project`` / ``tags``. The legacy ``by-topic`` index file for the same
    query is merged in when it exists.

    Args:
        query_type: 'topic', 'project', 'tag'
        query_value: 查询值
    """
    results: List[Dict[str, Any]] = []

    if query_type in {"topic", "project", "tag"}:
        live_results = _matching_live_fragment_results(query_type, query_value)
        index_file = get_by_topic_dir() / build_index_filename(query_type, query_value)
        by_topic_results = (
            _by_topic_pointer_entries(index_file, f"index:{query_type}={query_value}")
            if index_file.exists()
            else []
        )
        # If a legacy by-topic pointer points to an existing live file with YAML
        # frontmatter, its live frontmatter already decided whether it matches
        # query_value; drop stale frozen pointers so edited/removed topics cannot
        # ghost back while keeping frontmatter-less legacy/synthetic fixtures working.
        filtered_by_topic = [
            entry
            for entry in by_topic_results
            if not _has_live_frontmatter_file(Path(str(entry.get("path") or "")))
        ]
        results = _merge_unique(live_results, filtered_by_topic)
    else:
        return results

    # Same pointer rule as scan_all_indices: file-name kind, cache label with
    # file-name fallback, and only fragment targets are results.
    return _fragment_pointers(annotate_kind_and_display_label(results))
