#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - Ranking
结果排序算法模块
"""

from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from ..lib.frontmatter import parse_journal_file
from ..lib.metadata_cache import get_backlinked_by, init_metadata_cache
from ..lib.path_contract import build_journal_path_fields
from ..lib.paths import get_journals_dir, get_user_data_dir
from ..lib.search_constants import (
    BM25_RELEVANCE_MIDPOINT,
    FTS_MIN_RELEVANCE,
    SOURCE_TIER_WEIGHTS,
    TIME_MATCH_WEIGHT,
)
from .utils import parse_frontmatter


def enrich_semantic_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """Lightweight metadata enrichment for legacy semantic-score inputs.

    Active search no longer calls a semantic backend, but ranking tests and
    adapter code can still pass precomputed semantic-like rows. Enrichment must
    stay deterministic and must not import model/vector runtime.
    """
    enriched = result.copy()
    path = enriched.get("path")
    if not path:
        return enriched

    try:
        file_path = Path(str(path))
        if not file_path.exists():
            return enriched
        metadata, _body = parse_frontmatter(file_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return enriched

    if not enriched.get("title") and metadata.get("title"):
        enriched["title"] = metadata["title"]

    for field in (
        "abstract",
        "tags",
        "topic",
        "mood",
        "project",
        "location",
        "weather",
        "people",
    ):
        if metadata.get(field):
            enriched[field] = metadata[field]
    enriched["metadata"] = metadata
    return enriched


def _compute_source_tier(result: dict[str, Any]) -> str:
    """Determine source tier from result path and metadata.

    Tiers reflect evidence quality: well-curated journals with rich frontmatter
    are primary sources; generated reports and attachments are secondary.
    """
    path = str(result.get("path", ""))
    metadata = result.get("metadata", {}) or {}
    if not isinstance(metadata, dict):
        metadata = {}

    # Generated reports / indexes (not currently in search corpus but future-proof)
    if "Abstracts/" in path or "by-topic/" in path:
        return "generated_report"
    if "attachments/" in path:
        return "attachment_ocr"

    # Journal entries: classify by frontmatter richness
    topic = metadata.get("topic")
    people = metadata.get("people")
    tags = metadata.get("tags")
    related = metadata.get("related_entries")

    has_topic = bool(topic)
    has_people = bool(people and ((isinstance(people, list) and people) or isinstance(people, str)))
    has_tags = bool(tags and ((isinstance(tags, list) and tags) or isinstance(tags, str)))
    has_related = bool(related and isinstance(related, list) and related)

    if has_topic and (has_people or has_tags or has_related):
        return "journal_rich"
    if has_topic or has_people or has_tags:
        return "journal_standard"
    return "journal_basic"


def _attach_relation_context(
    data: Dict[str, Any],
    *,
    metadata_conn: Any | None = None,
    source_backlinks: dict[str, list[str]] | None = None,
) -> Dict[str, Any]:
    """Attach related_entries and backlinked_by to final search result payload."""
    enriched = data.copy()
    metadata = enriched.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
        enriched["metadata"] = metadata

    rel_path = enriched.get("rel_path")
    related_entries = metadata.get("related_entries", enriched.get("related_entries", []))
    if not isinstance(related_entries, list):
        related_entries = []

    backlinked_by: list[str] = []
    if isinstance(rel_path, str) and rel_path and metadata_conn is not None:
        backlinked_by = get_backlinked_by(metadata_conn, rel_path)
    elif isinstance(rel_path, str) and rel_path and source_backlinks is not None:
        backlinked_by = source_backlinks.get(rel_path, [])

    enriched["related_entries"] = related_entries
    enriched["backlinked_by"] = backlinked_by
    metadata.setdefault("related_entries", related_entries)
    metadata["backlinked_by"] = backlinked_by
    return enriched


def _build_source_backlinks() -> dict[str, list[str]]:
    """Derive reverse journal relations directly from frontmatter.

    The fallback for a search that runs without the metadata cache, so it
    must see the same sources the cached path does: raw journals (the
    frontmatter scan below) AND admitted day digests
    (:func:`tools.digest.admission.scan_digest_admission` — the same
    enumeration ``index --rebuild`` projects into ``entry_relations``).
    """
    journals_dir = get_journals_dir()
    if not journals_dir.exists():
        return {}

    backlinks: dict[str, set[str]] = {}
    for journal_path in sorted(journals_dir.glob("*/*/life-index_*.md")):
        try:
            metadata = parse_journal_file(journal_path)
            related_entries = metadata.get("related_entries", [])
            if not isinstance(related_entries, list):
                continue
            source_rel_path = build_journal_path_fields(
                journal_path,
                journals_dir=journals_dir,
                user_data_dir=get_user_data_dir(),
            )["rel_path"]
        except (OSError, ValueError):
            continue

        for target_path in related_entries:
            if not isinstance(target_path, str) or not target_path:
                continue
            backlinks.setdefault(target_path, set()).add(source_rel_path)

    # Admitted day digests carry related_entries too; their outgoing links
    # are projected exactly like the cached path's rebuild does.
    from ..digest.admission import scan_digest_admission

    for digest in scan_digest_admission(journals_dir).admitted:
        for target_path in digest.file.related_entries:
            if not target_path:
                continue
            backlinks.setdefault(target_path, set()).add(digest.rel_path)

    return {target_path: sorted(sources) for target_path, sources in backlinks.items()}


# An entry holding everything asked for precedes one holding a part of it, however
# often the part occurs. BM25 alone says so only once an archive is large enough
# for its word statistics to mean something.
_FULLNESS = {"literal": 2, "all_terms": 1}


def _in_time_range(result: Dict[str, Any], date_range: Dict[str, str]) -> bool:
    day = str(result.get("date") or "")[:10]
    return bool(day) and date_range.get("since", "") <= day <= date_range.get("until", "9999")


def merge_and_rank_results(
    l1_results: List[Dict],
    l2_results: List[Dict],
    l3_results: List[Dict],
    query: Optional[str] = None,
    min_score: float = FTS_MIN_RELEVANCE,
    explain: bool = False,
    date_range: Optional[Dict[str, str]] = None,
    date_range_first: bool = False,
    enable_source_tier: bool = False,
    relation_context: Literal["cache", "source"] = "cache",
) -> List[Dict]:
    """
    合并各层结果并排序

    排序只有一个依据：文本匹配的 BM25 强度（``relevance``，见 ADR-009）。问句里带有
    时间说法时，处在那段时间里的日志再加一份固定证据（ADR-016）；整句就是某一天时
    （``date_range_first``），那一天的日志排在最前。同分时新的在前，再按路径，保证翻页
    稳定。没有文本匹配的条目（仅元数据或仅时间命中）排在后面；
    任何条目都不会因为分数低而被丢弃，除非调用方显式给了 ``min_score``。
    """
    entries: Dict[str, Dict[str, Any]] = {}
    for tier, rows in ((3, l3_results), (2, l2_results), (1, l1_results)):
        for row in rows:
            strength = 0.0
            if tier == 3:
                relevance = min(float(row.get("relevance", 0)), 99.99)
                strength = BM25_RELEVANCE_MIDPOINT * relevance / (100 - relevance)
            entries.setdefault(row["path"], {"data": row, "tier": tier, "strength": strength})

    if date_range:
        best = max((entry["strength"] for entry in entries.values()), default=0.0)
        bonus = TIME_MATCH_WEIGHT * (best or BM25_RELEVANCE_MIDPOINT)
        for entry in entries.values():
            if _in_time_range(entry["data"], date_range):
                entry["strength"] += bonus

    for entry in entries.values():
        entry["richness"] = (
            SOURCE_TIER_WEIGHTS.get(_compute_source_tier(entry["data"]), 1.0)
            if enable_source_tier
            else 1.0
        )
        entry["strength"] *= entry["richness"]
        strength = entry["strength"]
        entry["score"] = 100 * strength / (strength + BM25_RELEVANCE_MIDPOINT)

    ranked = [
        entry for entry in entries.values() if entry["tier"] < 3 or entry["score"] >= min_score
    ]
    # Two stable sorts: equals come newest first, and the path settles the rest,
    # which keeps pages from overlapping.
    ranked.sort(
        key=lambda e: (
            str(e["data"].get("date") or ""),
            str(
                e["data"].get("rel_path")
                or e["data"].get("journal_route_path")
                or e["data"]["path"]
            ),
        ),
        reverse=True,
    )
    ranked.sort(
        key=lambda e: (
            date_range_first and _in_time_range(e["data"], date_range or {}),
            _FULLNESS.get(e["data"].get("match_level", ""), 0) if e["tier"] == 3 else 0,
            e["strength"],
            e["tier"],
            e["richness"],
        ),
        reverse=True,
    )

    # 提取数据并添加排名信息
    merged = []
    if relation_context == "cache":
        metadata_conn = init_metadata_cache()
        source_backlinks: dict[str, list[str]] | None = None
    else:
        metadata_conn = None
        source_backlinks = _build_source_backlinks() if ranked else {}
    try:
        for rank, entry in enumerate(ranked, 1):
            data = _attach_relation_context(
                entry["data"],
                metadata_conn=metadata_conn,
                source_backlinks=source_backlinks,
            )
            score = round(entry["score"], 4)
            has_text_match = entry["tier"] == 3
            data["search_rank"] = rank
            data["rrf_score"] = 0.0  # No rank fusion; kept for compatibility.
            data["final_score"] = score
            data["relevance_score"] = score  # backward-compat alias
            data["fts_score"] = score
            data["semantic_score"] = 0.0
            data["source"] = "fts" if has_text_match else "none"
            # One word or an expression matches fully or not at all; a row that
            # only fits the filters or the time says nothing about the words.
            data["confidence"] = data.get("confidence", "high") if has_text_match else "low"
            if explain:
                data["explain"] = {
                    "keyword_pipeline": {"fts_score": score, "has_fts_match": has_text_match},
                    "semantic_pipeline": {"cosine_similarity": 0.0, "has_semantic_match": False},
                    "fusion": {"rrf_score": 0.0, "has_rrf": False},
                }
            merged.append(data)
    finally:
        if metadata_conn is not None:
            metadata_conn.close()

    return merged
