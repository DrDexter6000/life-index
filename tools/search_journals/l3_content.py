#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - L3 Content
三级内容搜索模块（全文搜索）
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

# 导入配置 (relative imports from tools/lib)
from ..lib.paths import get_user_data_dir, get_journals_dir
from ..lib.fragment_notes import original_and_note_texts, split_fragment_notes
from ..lib.frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
)
from ..lib.journal_files import (
    classify_journal_path,
    display_label,
    is_live_fragment_path,
    iter_journal_files,
)
from ..lib.path_contract import build_journal_path_fields
from ..lib.search_constants import (
    L3_TITLE_MATCH_BONUS,
    L3_BODY_MATCH_PER_HIT,
    L3_MAX_FALLBACK_SCORE,
    L3_MIN_FALLBACK_RELEVANCE,
)

from .utils import parse_frontmatter

# Deprecated aliases — kept for monkeypatch compatibility (Round 13 lesson)
USER_DATA_DIR = get_user_data_dir()
JOURNALS_DIR = get_journals_dir()


def _compute_fallback_relevance(title_match: bool, body_match_count: int) -> int:
    """Estimate fallback search relevance conservatively for file-scan results.

    Every result the scan produces is a literal match (the query occurs in the
    title or a body line), and a literal match is never dropped on a relevance
    floor: a match that clears only the floor is scored at the floor and
    admitted. Results that already scored above the floor keep their score.
    """
    if not title_match and not body_match_count:
        return 0
    score = 0
    if title_match:
        score += L3_TITLE_MATCH_BONUS
    score += min(body_match_count, 3) * L3_BODY_MATCH_PER_HIT
    return max(L3_MIN_FALLBACK_RELEVANCE, min(score, L3_MAX_FALLBACK_SCORE))


def search_l3_content(query: str, paths: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """
    L3: 内容层搜索 - 全文检索

    Args:
        query: 搜索关键词
        paths: 限定搜索范围（如果为None则搜索全部）
    """
    results = []
    query_lower = query.lower()

    journals_dir = Path(os.path.normpath(get_journals_dir()))
    if paths:
        # A caller-supplied path list is still admitted by the one shared rule:
        # a digest, a derived index or a dot-directory copy is never scanned.
        # The admission check resolves both sides (the candidate set other
        # callers pass is already resolved) while the scanned path keeps the
        # caller's form, so result path fields are unchanged.
        admission_root = journals_dir.resolve()
        files_to_search = []
        for raw_path in paths:
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = get_user_data_dir() / candidate
            candidate = Path(os.path.normpath(candidate))
            if not candidate.exists():
                continue
            if is_live_fragment_path(candidate.resolve(), admission_root):
                files_to_search.append(candidate)
    else:
        # The one journals-tree walker: an entry file at any depth is a live
        # fragment, so the fallback scan sees the same set every other reader
        # sees (the month layout is not a rule of its own).
        files_to_search = list(iter_journal_files(journals_dir))

    for journal_file in files_to_search:
        try:
            # D6: decode strictly first. Bytes that are not UTF-8 cost the whole
            # fragment's metadata (same as its FTS raw-text row): the replaced
            # text is the searchable body, nothing is parsed from it.
            metadata: Dict[str, Any]
            body: str
            original: str
            try:
                content = journal_file.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                metadata = {}
                body = journal_file.read_text(encoding="utf-8", errors="replace")
                original = body
                indexable = empty_indexable_metadata()
            else:
                metadata, body = parse_frontmatter(content)
                parsed_indexable = normalize_indexable_metadata(metadata)
                if parsed_indexable is None:
                    # Same treatment as the fragment's FTS row: the whole file is
                    # searchable text, no metadata, date from the one date rule.
                    metadata, body = {}, content
                    parsed_indexable = empty_indexable_metadata()
                indexable = parsed_indexable
                # L3 content search matches the original text plus the note
                # texts (a search for the corrected word finds the fragment);
                # headers, markers, ``by``, ids and quotes are never searched
                # and never shown as context. The display label keeps coming
                # from the original text alone.
                original = split_fragment_notes(metadata, body).original_text
                body = original_and_note_texts(metadata, body)

            date = indexable_date(indexable, journal_file)

            # 在标题中搜索
            title_match = False
            title = indexable["title"]
            if query_lower in title.lower():
                title_match = True

            # 在正文中搜索
            body_matches = []
            lines = body.split("\n")
            for i, line in enumerate(lines, 1):
                if query_lower in line.lower():
                    # 提取上下文
                    start = max(0, i - 2)
                    end = min(len(lines), i + 1)
                    context = "\n".join(lines[start:end])
                    body_matches.append({"line": i, "context": context.strip()})

            relevance = _compute_fallback_relevance(title_match, len(body_matches))

            if relevance >= L3_MIN_FALLBACK_RELEVANCE:
                path_fields = build_journal_path_fields(
                    journal_file,
                    journals_dir=get_journals_dir(),
                    user_data_dir=get_user_data_dir(),
                )

                results.append(
                    {
                        "date": date,
                        "title": title,
                        "kind": classify_journal_path(journal_file).value,
                        "display_label": display_label(title, original, journal_file),
                        **path_fields,
                        "title_match": title_match,
                        "body_matches": body_matches,
                        "match_count": len(body_matches) + (1 if title_match else 0),
                        "relevance": relevance,
                        "source": "content_search",
                        # 补充元数据字段
                        "location": indexable["location"],
                        "weather": indexable["weather"],
                        "mood": indexable["mood"],
                        "people": indexable["people"],
                        "tags": indexable["tags"],
                        "topic": indexable["topic"],
                        "abstract": indexable["abstract"],
                        "project": indexable["project"],
                        # 保留完整的 metadata 供后续使用
                        "metadata": metadata,
                    }
                )

        except (OSError, IOError):
            continue

    # 按匹配度排序
    results.sort(key=lambda x: x["match_count"], reverse=True)

    return results
