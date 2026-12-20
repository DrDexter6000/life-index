#!/usr/bin/env python3
"""
Life Index - Write Journal Tool - Index Updater
索引更新模块
"""

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..lib.config import get_index_prefixes
from ..lib.paths import get_by_topic_dir, get_user_data_dir
from ..lib.errors import ErrorCode, create_error_response
from ..lib.frontmatter import get_summary
from ..lib.journal_files import display_label
from ..lib.path_contract import safe_relative_path
from ..lib.staging import fsync_directory, replace_with_retry, stage_bytes, unlink_quietly
from ..lib.text_normalize import normalize_text_list

# Primary link at the start of an index entry:
#   - [YYYY-MM-DD] [Title](rel/path.md) ...
#   - [Title](rel/path.md) ...
# Captures only the primary link's (title, target) so cross-references inside
# the trailing " — summary" text never match another journal's row.
_PRIMARY_ENTRY_RE = re.compile(r"^-\s+(?:\[[^\[\]]*\]\s+)?\[(.*?)\]\(([^)]+)\)(?:\s|—|$)")


def build_entry(data: Dict[str, Any], journal_path: Path) -> str:
    """Build a by-topic entry line with optional summary.

    The bracket text is the one display label (title, else first body line,
    else file name); ``title`` itself is never invented here.

    Public on purpose: ``tools.generate_index`` replays this SSOT by-topic row
    writer during ``--rebuild`` backfill (cross-package imports must use
    public names — see ``tests/contract/test_layer_invariants.py``).
    """
    date_str = str(data.get("date") or "")[:10]
    title = display_label(
        str(data.get("title") or ""), str(data.get("content") or ""), journal_path
    )
    rel_path = safe_relative_path(journal_path, get_user_data_dir())
    summary = (get_summary(data) or "").replace("\r\n", "\n").replace("\r", "\n")
    if summary:
        return f"- [{date_str}] [{title}]({rel_path}) — {summary}"
    return f"- [{date_str}] [{title}]({rel_path})"


# Backward-compatible alias (historical in-module name).
_build_entry = build_entry


def _extract_primary_link(line: str) -> Optional[Tuple[str, str]]:
    """Return ``(title, target)`` for an index row's primary link only."""
    stripped = line.strip()
    if not stripped.startswith("- "):
        return None
    match = _PRIMARY_ENTRY_RE.match(stripped)
    if match is None:
        return None
    return match.group(1), match.group(2)


def entry_matches_journal(line: str, journal_filename: str, rel_path: str | None = None) -> bool:
    """Return True when an index list row's primary link refers to this exact journal."""
    primary = _extract_primary_link(line)
    if primary is None:
        return False
    title, target = primary
    norm_target = target.replace("\\", "/")
    if rel_path is not None and norm_target == rel_path.replace("\\", "/"):
        return True
    if norm_target == journal_filename or norm_target.endswith(f"/{journal_filename}"):
        return True
    # Explicit legacy fallback: older index rows placed the exact filename in
    # the primary link label with a placeholder link target.
    return title == journal_filename


def split_index_blocks(content: str) -> List[Tuple[bool, List[str]]]:
    """Split an index page into ``(is_entry, lines)`` blocks.

    An entry block starts at a markdown list item (``- ...``) and includes any
    immediately following non-empty continuation lines (e.g. multiline summaries)
    up to the next blank line, list item, or heading.

    Public on purpose: ``tools.generate_index`` reuses this SSOT block rule
    when deciding whether a by-topic row needs an upsert (cross-package
    imports must use public names — see
    ``tests/contract/test_layer_invariants.py``).
    """
    lines = content.splitlines()
    blocks: List[Tuple[bool, List[str]]] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("- "):
            block = [lines[i]]
            i += 1
            while i < len(lines):
                nxt = lines[i].strip()
                if not nxt or nxt.startswith("- ") or nxt.startswith("#"):
                    break
                block.append(lines[i])
                i += 1
            blocks.append((True, block))
        else:
            blocks.append((False, [lines[i]]))
            i += 1
    return blocks


# Backward-compatible alias (historical in-module name).
_split_index_blocks = split_index_blocks


def _write_index_file_atomic(index_file: Path, content: str) -> None:
    """Publish a rewritten index page atomically via the shared staging primitive."""
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    temp_path = stage_bytes(
        index_file.parent, normalized.encode("utf-8"), prefix=f".{index_file.name}."
    )
    try:
        replace_with_retry(temp_path, index_file)
        fsync_directory(index_file.parent)
    except BaseException:
        unlink_quietly(temp_path)
        raise


def _upsert_index_entry(index_file: Path, header: str, journal_path: Path, entry: str) -> None:
    """Insert or replace one journal's row block in a by-topic index atomically."""
    rel_path = safe_relative_path(journal_path, get_user_data_dir())
    journal_filename = journal_path.name
    entry_lines = entry.splitlines()
    if index_file.exists():
        content = index_file.read_text(encoding="utf-8")
        blocks = _split_index_blocks(content)
        new_lines: List[str] = []
        replaced = False
        for is_entry, block in blocks:
            if is_entry and entry_matches_journal(block[0], journal_filename, rel_path):
                if not replaced:
                    new_lines.extend(entry_lines)
                    replaced = True
                continue
            new_lines.extend(block)
        if not replaced:
            new_lines.extend(entry_lines)
        updated_content = "\n".join(new_lines) + "\n"
        if updated_content != content.replace("\r\n", "\n").replace("\r", "\n"):
            _write_index_file_atomic(index_file, updated_content)
    else:
        _write_index_file_atomic(index_file, f"{header}\n\n{entry}\n")


def remove_index_entry(
    index_file: Path, journal_filename: str, rel_path: str | None = None
) -> bool:
    """Atomically remove one journal's row block from a by-topic index file."""
    if not index_file.exists():
        return False

    content = index_file.read_text(encoding="utf-8")
    blocks = _split_index_blocks(content)
    new_lines: List[str] = []
    removed = False
    for is_entry, block in blocks:
        if is_entry and entry_matches_journal(block[0], journal_filename, rel_path):
            removed = True
            continue
        new_lines.extend(block)

    if removed:
        updated_content = ("\n".join(new_lines) + "\n") if new_lines else ""
        _write_index_file_atomic(index_file, updated_content)

    return removed


def _sanitize_index_name(value: str) -> str:
    text = str(value or "").strip()
    return text.replace("/", "_").replace("\\", "_")


def sanitize_index_name(value: str) -> str:
    """Public SSOT helper for index-safe topic/project/tag names."""
    return _sanitize_index_name(value)


def build_index_filename(kind: str, value: str) -> str:
    prefixes = get_index_prefixes()
    default_prefixes = {"topic": "主题_", "project": "项目_", "tag": "标签_"}
    prefix = prefixes.get(kind, default_prefixes[kind])
    safe_value = sanitize_index_name(value)
    return f"{prefix}{safe_value}.md"


def update_topic_index(topic: Any, journal_path: Path, data: Dict[str, Any]) -> List[Path]:
    """更新主题索引文件 - 支持单个主题或主题列表"""
    topics = normalize_text_list(topic)
    if not topics:
        return []

    entry = _build_entry(data, journal_path)

    updated: List[Path] = []
    seen_files: set[Path] = set()
    for t in topics:
        if not t:
            continue
        get_by_topic_dir().mkdir(parents=True, exist_ok=True)
        index_file = get_by_topic_dir() / build_index_filename("topic", str(t))
        if index_file in seen_files:
            continue
        seen_files.add(index_file)
        _upsert_index_entry(index_file, f"# 主题: {t}", journal_path, entry)
        updated.append(index_file)

    return updated


def update_project_index(project: str, journal_path: Path, data: Dict[str, Any]) -> Optional[Path]:
    """更新项目索引文件"""
    if not project:
        return None

    # 获取可配置的前缀
    get_by_topic_dir().mkdir(parents=True, exist_ok=True)
    index_file = get_by_topic_dir() / build_index_filename("project", project)

    entry = _build_entry(data, journal_path)
    _upsert_index_entry(index_file, f"# 项目: {project}", journal_path, entry)

    return index_file


def update_tag_indices(tags: Any, journal_path: Path, data: Dict[str, Any]) -> List[Path]:
    """更新标签索引文件"""
    updated: List[Path] = []
    seen_files: set[Path] = set()

    # 获取可配置的前缀
    for tag in normalize_text_list(tags):
        if not tag:
            continue

        get_by_topic_dir().mkdir(parents=True, exist_ok=True)
        index_file = get_by_topic_dir() / build_index_filename("tag", str(tag))
        if index_file in seen_files:
            continue
        seen_files.add(index_file)

        entry = _build_entry(data, journal_path)
        _upsert_index_entry(index_file, f"# 标签: {tag}", journal_path, entry)

        updated.append(index_file)

    return updated


def update_index(year: int, month: int, dry_run: bool = False) -> Dict[str, Any]:
    """
    Update index tree after journal write.

    Touches 3 files:
    1. index_YYYY-MM.md — monthly index
    2. index_YYYY.md — yearly index
    3. INDEX.md — root anchor

    Args:
        year: Year
        month: Month
        dry_run: Preview mode

    Returns:
        {
            "success": bool,
            "monthly_index": dict,
            "yearly_index": dict,
            "root_index": dict,
        }
    """
    from ..generate_index import (
        generate_monthly_index,
        generate_yearly_index,
        generate_root_index,
    )

    result: Dict[str, Any] = {"success": True}

    try:
        # 1. Monthly index
        monthly = generate_monthly_index(year=year, month=month, dry_run=dry_run)
        result["monthly_index"] = monthly

        # 2. Yearly index
        yearly = generate_yearly_index(year=year, dry_run=dry_run)
        result["yearly_index"] = yearly

        # 3. Root index
        root = generate_root_index(dry_run=dry_run)
        result["root_index"] = root

        # Mark degraded if any layer failed
        if not all(r.get("success", False) for r in [monthly, yearly, root] if r is not None):
            result["success"] = False

    except Exception as e:
        result["success"] = False
        result.update(
            create_error_response(
                ErrorCode.INDEX_BUILD_FAILED,
                f"Index tree update failed: {e}",
                {"year": year, "month": month},
                "Index update is non-blocking; next write or rebuild will retry",
            )
        )

    return result


def refresh_index_b(dry_run: bool = False) -> Dict[str, Any]:
    """Refresh deterministic Index B navigation docs after journal changes.

    Index B is rebuildable derived data. Refresh failures must be visible but
    non-blocking for write/edit flows; consumers can still fall back to journal
    pointers through index-tree ensure.
    """

    try:
        from ..index_tree.materialize import build_materialize_payload

        payload = build_materialize_payload(dry_run=dry_run, incremental=True)
        return {
            "success": True,
            "updated": not dry_run,
            "artifact": "index-b",
            "payload": payload,
        }
    except Exception as exc:
        return {
            "success": False,
            "updated": False,
            "artifact": "index-b",
            **create_error_response(
                ErrorCode.INDEX_BUILD_FAILED,
                f"Index B refresh failed: {exc}",
                {},
                "Index B refresh is non-blocking; run life-index index-tree ensure to retry",
            ),
        }


# Backward-compatible alias
update_monthly_abstract = update_index


def update_vector_index(journal_path: Path, data: Dict[str, Any]) -> bool:
    """Deprecated compatibility no-op.

    Life Index no longer maintains an in-tool vector index.  The function
    remains importable for older callers, but it intentionally performs no
    embedding/model work and reports successful no-op completion.
    """
    _ = (journal_path, data)
    return True
