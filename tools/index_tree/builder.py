#!/usr/bin/env python3
"""Shared deterministic Index Tree model builder.

This module builds machine-readable node data from journals and existing index
tree freshness metadata. It is read-only and does not define a public CLI
contract by itself.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from tools.index_tree.navigation import IndexNode, build_month_node_ref, enumerate_index_nodes
from tools.lib.fragment_notes import split_fragment_notes
from tools.lib.frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
    parse_frontmatter,
)
from tools.lib.journal_files import display_label, is_live_fragment_path
from tools.lib.paths import get_user_data_dir

NAVIGABLE_SIGNALS = ("topic", "people", "project")


def safe_relative_path(path: Path, data_dir: Path | None = None) -> str:
    """Return a POSIX relative path confined to the Life Index data dir."""
    root = data_dir or get_user_data_dir()
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return ""
    if not rel or any(part == ".." for part in PurePosixPath(rel).parts):
        return ""
    if rel.startswith("/") or rel.startswith("//") or re.match(r"^[A-Za-z]:/", rel):
        return ""
    return rel


def _parse_file_frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}, ""
    if not text.startswith("---\n"):
        return {}, ""
    try:
        metadata, body = parse_frontmatter(text)
    except (TypeError, ValueError):
        return {}, ""
    # The body every consumer gets is the user's original text: a fragment's
    # notes region is removed by the one shared splitter.
    return metadata, split_fragment_notes(metadata, body).original_text


def _iter_field_values(value: Any) -> Iterable[str]:
    if isinstance(value, list):
        for item in value:
            text = str(item).strip()
            if text:
                yield text
        return
    text = str(value or "").strip()
    if text:
        yield text


def _journal_files_for_node(node: IndexNode, data_dir: Path) -> list[Path]:
    journals_dir = data_dir / "Journals"
    if node.level == "root":
        scope_dir = journals_dir
    elif node.level == "year" and node.year is not None:
        scope_dir = journals_dir / f"{node.year:04d}"
    elif node.level == "month" and node.year is not None and node.month is not None:
        scope_dir = journals_dir / f"{node.year:04d}" / f"{node.month:02d}"
    else:
        return []
    if not scope_dir.exists():
        return []
    return sorted(
        path
        for path in scope_dir.rglob("life-index_*.md")
        if is_live_fragment_path(path, journals_dir)
    )


def _entry_node_ref(node: IndexNode) -> dict[str, str] | None:
    if node.year is None or node.month is None:
        return None
    return build_month_node_ref(f"{node.year:04d}", f"{node.month:02d}")


def build_entry_ref(path: Path, node: IndexNode, data_dir: Path) -> dict[str, Any] | None:
    rel = safe_relative_path(path, data_dir)
    if not rel:
        return None
    metadata, body = _parse_file_frontmatter(path)
    signals = {field: list(_iter_field_values(metadata.get(field))) for field in NAVIGABLE_SIGNALS}
    indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
    payload: dict[str, Any] = {
        "relative_path": rel,
        "date": indexable_date(indexable, path),
        "title": indexable["title"],
        "display_label": display_label(indexable["title"], body, path),
        "signals": {k: v for k, v in signals.items() if v},
    }
    node_ref = _entry_node_ref(node)
    if node_ref is not None:
        payload["node_ref"] = node_ref
    return payload


# Historical underscore name kept so callers (and the
# tools.generate_index.builder compatibility shim) can import the entry-ref
# builder under its established private name without a cross-package private
# import.
_entry_ref = build_entry_ref


def _signal_counts(entries: list[dict[str, Any]], field: str) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for entry in entries:
        counter.update(entry.get("signals", {}).get(field, []))
    return dict(counter.most_common())


def _signal_coverage(entries: list[dict[str, Any]], field: str) -> dict[str, int]:
    present = 0
    parseable = 0
    for entry in entries:
        values = entry.get("signals", {}).get(field, [])
        if values:
            present += 1
            parseable += 1
    return {
        "entries_in_scope": len(entries),
        "present": present,
        "parseable": parseable,
    }


def _node_model(node: IndexNode, data_dir: Path) -> dict[str, Any]:
    entries = [
        entry
        for path in _journal_files_for_node(node, data_dir)
        for entry in [build_entry_ref(path, node, data_dir)]
        if entry is not None
    ]
    return {
        "node_id": node.node_id,
        "level": node.level,
        "relative_path": safe_relative_path(node.path, data_dir),
        "year": node.year,
        "month": node.month,
        "entry_count": node.entry_count,
        "date_range": node.date_range,
        "has_index": node.has_index,
        "freshness": node.freshness,
        "topics": node.topics,
        "entry_refs": entries,
        "frontmatter_signals": {
            "topic_counts": _signal_counts(entries, "topic"),
            "people_counts": _signal_counts(entries, "people"),
            "project_counts": _signal_counts(entries, "project"),
        },
        "signal_coverage": {field: _signal_coverage(entries, field) for field in NAVIGABLE_SIGNALS},
    }


def build_index_tree_model(level: str = "all") -> dict[str, Any]:
    """Build a deterministic, journal-derived Index Tree model."""
    data_dir = get_user_data_dir()
    nodes = [_node_model(node, data_dir) for node in enumerate_index_nodes(level=level)]
    return {
        "source": {"truth_source": "journals", "builder": "deterministic"},
        "level": level,
        "nodes": nodes,
    }
