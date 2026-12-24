"""
Life Index - Search Constants Module
====================================
Centralized constants for search pipelines with ADR rationale.

This module is the SSOT for all search-related magic numbers.
Any change to these values must be documented with the rationale.

ADR-002 / ADR-005 / ADR-010: Deprecated semantic compatibility defaults
-----------------------------------------------------------------------
Semantic/vector retrieval has been removed from the active tool pipeline.
These values remain only as defaults for deprecated CLI/API parameters so
old callers can pass `--semantic*` flags without breaking.

ADR-003: FTS min_relevance=0
----------------------------
Search never drops a match for its score (CHARTER §1.11); weak matches are
ranked last. An explicit threshold from a caller still applies and is reported.

ADR-004: Deprecated RRF min_score=0.008
---------------------------------------
Retained only as a default for the deprecated `rrf_min_score` compatibility
parameter. Active search no longer runs an RRF or hybrid ranking path.

ADR-005: Deprecated semantic top_k=30
------------------------------------
Retained only as a default for deprecated semantic compatibility parameters.
Active search does not retrieve semantic candidates.

ADR-006: Max results=20
-----------------------
Maximum results returned to user. Beyond 20, cognitive load increases while
marginal value decreases sharply.

Users can paginate or refine queries if they need more.

ADR-007: FTS fallback threshold=5
---------------------------------
When FTS returns fewer than 5 results, we supplement with full-corpus scan.
This catches body-only keyword matches that might be missed by stale index.

5 is low enough to avoid unnecessary scans, but high enough to catch
legitimate low-recall scenarios.

ADR-008: One ranking signal
---------------------------
Results are ordered by BM25 over all columns, with nothing added by hand. The
former title/tag/location/entity/topic bonuses each repaired one ranking and
disturbed another; BM25 with label weights (ADR-009) covers the same evidence.

ADR-009: BM25 relevance formula
-------------------------------
SQLite reports BM25 as a negative number, better matches further below zero.
relevance = 100 * s / (s + 10) with s = -bm25 shows it on a 0-100 scale. The
curve never saturates, so it keeps the BM25 order; 10 only places the middle of
the scale and has no effect on ranking.

Column weights: what the author (or their agent) chose as a label - title, tags,
people, place, project - counts double; running text and the remaining metadata
count once. Set by that reasoning, not fitted to a query set; on independently
written questions weights of 1, 2 and 5 rank almost identically.

ADR-010: Snippet length=120 characters
--------------------------------------
Enough to recognise the entry; the window with the most different query words is
shown. Built outside SQLite, whose ``snippet()`` slows down with the square of
the number of hits.

ADR-011: Tokenizer version for index freshness detection
---------------------------------------------------------
A TOKENIZER_VERSION integer is stored alongside the FTS index. When the way
text is cut into tokens or the stored form of the indexed text changes,
bumping this version triggers an automatic full rebuild (v3: lossless body
column, word boundaries as U+001F; v4: one token per Chinese character, so
matching no longer depends on how a word segmenter cut the text).

ADR-013: Query term cap=256
---------------------------
A pasted page would otherwise become thousands of alternatives. 256 distinct
terms cover any question; beyond that the last terms are dropped and the
coverage object says so (``query_too_long``). An entry containing the whole text
is still found, because it contains the terms that were kept.

ADR-016: Time in a question is evidence, not a filter
-----------------------------------------------------
"去年夏天游泳" may be answered by an entry of that summer, or by one written later
that looks back on it. Entries of the named time gain half the strength of the
best text match: enough to lead among similar matches, not enough to bury a much
better one. Half is the neutral choice, not a fitted value.
"""

# =============================================================================
# Deprecated RRF Compatibility Defaults
# =============================================================================

# Accepted no-op default retained for the deprecated rrf_min_score parameter.
RRF_MIN_SCORE: float = 0.008


# =============================================================================
# Deprecated Semantic Compatibility Defaults
# =============================================================================

# Accepted no-op flag default retained for CLI/API compatibility.
SEMANTIC_MIN_SIMILARITY: float = 0.40

# Accepted no-op flag default retained for CLI/API compatibility.
SEMANTIC_TOP_K_DEFAULT: int = 30

# Accepted no-op flag default retained for CLI/API compatibility.
SEMANTIC_WEIGHT_DEFAULT: float = 1.0


# =============================================================================
# FTS (Full-Text Search) Constants
# =============================================================================

# ADR-003: Minimum BM25 relevance (0-100) for FTS results
FTS_MIN_RELEVANCE: int = 0

# Accepted no-op default retained for the deprecated fts_weight parameter.
FTS_WEIGHT_DEFAULT: float = 1.0

# Maximum FTS results to retrieve
FTS_LIMIT: int = 100

# ADR-007: FTS fallback threshold (supplement with full scan if below)
FTS_FALLBACK_THRESHOLD: int = 5

# ADR-014: Retrieval materialization safety bound.
# Phase 1 materializes the full admitted candidate set before paginating
# (CHARTER §1.11), so FTS_LIMIT no longer silently caps retrieval. A
# pathologically large corpus could exhaust memory; this bound is a fail-closed
# backstop only — when exceeded the retrieval raises rather than returning a
# truncated subset that could be mistaken for the complete set. It is far above
# any realistic journal corpus and never reached by the synthetic fixtures.
FTS_MAX_RETRIEVAL_BOUND: int = 100_000

# Length of the passage shown per result, and how many hits of one term are
# looked at to choose it.
SNIPPET_CHARS: int = 120
SNIPPET_MAX_HITS_PER_TERM: int = 50

# ADR-013: distinct terms one plain query may search for
MAX_QUERY_TERMS: int = 256


# =============================================================================
# Ranking Constants
# =============================================================================

# ADR-016: an entry from the time the question names gains half the strength of
# the best text match.
TIME_MATCH_WEIGHT: float = 0.5

# Supplement a question that names a time with the entries of that time.
STRUCTURED_RETRIEVAL_ENABLED: bool = True


# =============================================================================
# Result Limits
# =============================================================================

# ADR-006: Maximum results returned to user
MAX_RESULTS_DEFAULT: int = 20


# =============================================================================
# BM25 Relevance Conversion Constants
# =============================================================================

# ADR-009: relevance = 100 * s / (s + BM25_RELEVANCE_MIDPOINT), s = -bm25
BM25_RELEVANCE_MIDPOINT: float = 10.0

# ADR-009: BM25 weight of the author's own labels; every other column counts 1.
FTS_LABEL_WEIGHT: float = 2.0

# A match that starts inside a word ("art" in "start") ranks behind real words.
FTS_MIDWORD_SCORE_FACTOR: float = 0.01


# =============================================================================
# Tokenizer Version (Round 8 Phase 1)
# =============================================================================

# ADR-011: Tokenizer version for index freshness detection
# v1 = no segmentation (pre-jieba), v2 = jieba Chinese segmentation,
# v3 = lossless body column (original characters + invisible word boundaries),
# v4 = one token per Chinese character
# When this value changes, index must be rebuilt automatically.
TOKENIZER_VERSION: int = 4

# Invisible word boundary in the body column. FTS5 unicode61 treats this control
# character as a token separator; removing it restores the original text.
FTS_WORD_BOUNDARY: str = "\x1f"


# =============================================================================
# Confidence label
# =============================================================================

# An entry holding at least half of the words asked for is a "medium" match.
CONFIDENCE_MIN_TERM_SHARE: float = 0.5


# =============================================================================
# L3 Fallback Scoring (migrated from l3_content.py)
# =============================================================================

# Fallback search relevance scoring for file-scan results.
# Migrated from l3_content.py per CHARTER §4.3 compliance.
L3_TITLE_MATCH_BONUS: int = 40
L3_BODY_MATCH_PER_HIT: int = 10
L3_MAX_FALLBACK_SCORE: int = 80
L3_MIN_FALLBACK_RELEVANCE: int = 15


# =============================================================================
# Orchestrator Constants (Round 17 Phase 5)
# =============================================================================

# Maximum deterministic candidates returned in the host-agent evidence scaffold.
# The bound limits payload size while preserving the observed-availability metadata.
ORCHESTRATOR_MAX_CANDIDATES: int = 15


# =============================================================================
# Fuzzy Typo Correction Constants (Round 19 Phase 1-D C1-fuzzy)
# =============================================================================

# Canonical strings for fuzzy typo correction fallback.
# Only "life index" is in scope per plan §3.C1a.1; expansion is R1+ territory.
FUZZY_TYPO_CANONICALS: tuple[str, ...] = ("life index",)

# Standard Levenshtein normalized similarity threshold for fuzzy correction.
# Queries with similarity >= this value are auto-corrected to the canonical.
# Per plan §3.C1a.1 and Mode A Option B (exchange no.11 audit).
FUZZY_TYPO_RATIO_THRESHOLD: float = 0.85

# Maximum allowed length difference between query and canonical.
# Prevents false corrections on extended phrases (e.g. "Life Index 2.0").
FUZZY_TYPO_LEN_DIFF_MAX: int = 2

# Lower bound for Rule 8 typo_near_noise gate.
# Mid-similarity queries in [LOW, THRESHOLD) are blocked as near-typo noise.
NOISE_GATE_TYPO_NEAR_LOW: float = 0.65


# =============================================================================
# Source-tier Ranking Boost (gbrain absorption Phase B)
# =============================================================================

# ADR-017: Evidence-quality multipliers applied to final_score when
# --enable-source-tier is passed. Higher values promote well-curated primary
# sources (journals with rich frontmatter) over sparse or generated content.
SOURCE_TIER_WEIGHTS = {
    "journal_rich": 1.08,  # topic + (people|tags|related_entries)
    "journal_standard": 1.04,  # topic or people or tags
    "journal_basic": 1.00,  # minimal metadata
    "generated_report": 0.95,  # abstracts, indexes (future-proof)
    "attachment_ocr": 0.90,  # external attachments (future-proof)
}


# =============================================================================
# Related-Entry Candidate Scoring (Slice 2, day-digest logical links)
# =============================================================================

# ADR-018: deterministic related-entry candidate weights and caps.
#
# The scorer (tools/lib/related_candidates.py) stays pure and imports only
# from tools.lib — never from tools.digest or any feature package. These
# constants are the single source of truth for its weights. The thematic
# signals (single exact tag, separator-bounded root tag, lightweight lexical
# concept overlap) exist to fix cross-month conceptual recall (e.g. tags
# "低熵体" / "熵增" / "熵") without digest FTS5 ingestion.
#
# Anti-crowding: candidates whose only evidence is time proximity are never
# returned, and ranking is by (evidence_score, score, -distance, rel_path) so
# a cross-month entry with real thematic evidence outranks a crowd of recent
# topic-only entries while time still breaks ties among equal-evidence peers.

# Core structural signals (preserved from the pre-Slice-2 engine).
RELATED_SAME_PEOPLE_SCORE: int = 40
RELATED_SAME_PROJECT_SCORE: int = 30
RELATED_SAME_TOPIC_SCORE: int = 20

# Exact tag overlap (NFKC + casefold normalized comparison). One signal,
# non-stacking: >= 2 shared tags score 15, exactly 1 shared tag scores 10.
RELATED_TAG_OVERLAP_MULTI_SCORE: int = 15
RELATED_TAG_OVERLAP_SINGLE_SCORE: int = 10

# Separator-bounded root/hierarchy tag overlap ("ai/agents" matches "ai" or
# "ai/memory"; ONLY explicit hierarchy/compound separators split a tag, never
# arbitrary substrings — "art" never matches "start"). Capped once per
# candidate; tags already matched by exact tag_overlap are excluded.
RELATED_ROOT_TAG_SEPARATORS: tuple[str, ...] = ("/", ":", "-", "_", " ")
RELATED_ROOT_TAG_OVERLAP_SCORE: int = 6

# Lightweight lexical concept overlap on title + tags + abstract (query-mode
# segmentation; never digest bodies, never FTS5).
RELATED_LEXICAL_TITLE_TAGS_SINGLE: int = 8  # one distinct title/tags concept hit
RELATED_LEXICAL_TITLE_TAGS_CAP: int = 12  # two or more distinct title/tags hits
RELATED_LEXICAL_ABSTRACT_SINGLE: int = 3  # abstract-only supplementary hit
RELATED_LEXICAL_ABSTRACT_CAP: int = 4  # two or more abstract-only hits
RELATED_LEXICAL_TOTAL_CAP: int = 12

# Time proximity: distance <= 30 days scores 10..1 (closer is higher).
RELATED_CLOSE_IN_TIME_MAX_DAYS: int = 30
RELATED_CLOSE_IN_TIME_MAX_SCORE: int = 10
RELATED_CLOSE_IN_TIME_MIN_SCORE: int = 1
# A candidate without a parsable date sorts as if it were this far away.
RELATED_UNKNOWN_DISTANCE_DAYS: int = 9999

# Lexical token filters.
RELATED_MIN_TOKEN_CHARS: int = 2
# Common English function words (the Chinese ones are filtered by the shared
# tokenizer in query mode and by the single-char list below).
RELATED_ENGLISH_STOP_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "am",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "i",
        "you",
        "he",
        "she",
        "we",
        "they",
        "my",
        "your",
        "his",
        "her",
        "our",
        "their",
        "at",
        "as",
        "by",
        "from",
        "not",
        "no",
        "but",
        "so",
        "if",
        "then",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "will",
        "would",
        "can",
        "could",
        "should",
        "may",
        "might",
    }
)
# High-frequency generic single CJK characters. A 1-char CJK token outside
# this list can still match when it is a distinctive rare concept (see the
# rules below) — e.g. "熵" matches, "的"/"低"/"体" never do.
RELATED_CJK_SINGLE_CHAR_STOP_WORDS: frozenset[str] = frozenset(
    {
        "的",
        "了",
        "在",
        "是",
        "我",
        "你",
        "他",
        "她",
        "它",
        "们",
        "有",
        "和",
        "与",
        "或",
        "也",
        "都",
        "就",
        "很",
        "不",
        "没",
        "人",
        "大",
        "小",
        "多",
        "少",
        "好",
        "坏",
        "新",
        "旧",
        "高",
        "低",
        "长",
        "短",
        "上",
        "下",
        "中",
        "前",
        "后",
        "里",
        "外",
        "日",
        "月",
        "年",
        "天",
        "时",
        "分",
        "体",
        "增",
        "减",
        "做",
        "去",
        "来",
        "看",
        "说",
        "想",
        "用",
        "为",
        "把",
        "被",
        "给",
        "到",
        "从",
        "向",
        "对",
        "于",
        "等",
        "着",
        "过",
        "这",
        "那",
        "一",
        "二",
        "三",
        "四",
        "五",
        "六",
        "七",
        "八",
        "九",
        "十",
        "个",
        "次",
        "件",
        "篇",
    }
)
# Distinctive-rare single CJK character thresholds: a kept 1-char CJK token
# matches only when it is a standalone exact tag somewhere in the pool/current
# entry, or when its document frequency across the pool is low AND it appears
# in the title/tags surface of both sides.
RELATED_SINGLE_CJK_SMALL_POOL_SIZE: int = 4  # pools smaller than this are "small"
RELATED_SINGLE_CJK_SMALL_POOL_MAX_DF: int = 2  # df <= 2 in small pools
RELATED_SINGLE_CJK_DF_FLOOR: int = 3  # df <= max(floor, len(entries) * ratio)
RELATED_SINGLE_CJK_DF_RATIO: float = 0.15

# Candidate defaults.
RELATED_DEFAULT_MAX_CANDIDATES: int = 5


# =============================================================================
# Export all constants
# =============================================================================

__all__ = [
    # Deprecated RRF compatibility defaults
    "RRF_MIN_SCORE",
    # Semantic
    "SEMANTIC_MIN_SIMILARITY",
    "SEMANTIC_TOP_K_DEFAULT",
    "SEMANTIC_WEIGHT_DEFAULT",
    # FTS
    "FTS_MIN_RELEVANCE",
    "FTS_WEIGHT_DEFAULT",
    "FTS_LIMIT",
    "FTS_FALLBACK_THRESHOLD",
    "SNIPPET_CHARS",
    "SNIPPET_MAX_HITS_PER_TERM",
    "MAX_QUERY_TERMS",
    # Ranking
    "TIME_MATCH_WEIGHT",
    "STRUCTURED_RETRIEVAL_ENABLED",
    # Limits
    "MAX_RESULTS_DEFAULT",
    # BM25
    "BM25_RELEVANCE_MIDPOINT",
    "FTS_LABEL_WEIGHT",
    "FTS_MIDWORD_SCORE_FACTOR",
    # Tokenizer
    "TOKENIZER_VERSION",
    "FTS_WORD_BOUNDARY",
    # Confidence label
    "CONFIDENCE_MIN_TERM_SHARE",
    # L3 Fallback Scoring
    "L3_TITLE_MATCH_BONUS",
    "L3_BODY_MATCH_PER_HIT",
    "L3_MAX_FALLBACK_SCORE",
    "L3_MIN_FALLBACK_RELEVANCE",
    # Orchestrator
    "ORCHESTRATOR_MAX_CANDIDATES",
    # Fuzzy Typo Correction
    "FUZZY_TYPO_CANONICALS",
    "FUZZY_TYPO_RATIO_THRESHOLD",
    "FUZZY_TYPO_LEN_DIFF_MAX",
    "NOISE_GATE_TYPO_NEAR_LOW",
    # Source-tier ranking boost (gbrain absorption Phase B)
    "SOURCE_TIER_WEIGHTS",
    # Related-entry candidate scoring (Slice 2, day-digest logical links)
    "RELATED_SAME_PEOPLE_SCORE",
    "RELATED_SAME_PROJECT_SCORE",
    "RELATED_SAME_TOPIC_SCORE",
    "RELATED_TAG_OVERLAP_MULTI_SCORE",
    "RELATED_TAG_OVERLAP_SINGLE_SCORE",
    "RELATED_ROOT_TAG_SEPARATORS",
    "RELATED_ROOT_TAG_OVERLAP_SCORE",
    "RELATED_LEXICAL_TITLE_TAGS_SINGLE",
    "RELATED_LEXICAL_TITLE_TAGS_CAP",
    "RELATED_LEXICAL_ABSTRACT_SINGLE",
    "RELATED_LEXICAL_ABSTRACT_CAP",
    "RELATED_LEXICAL_TOTAL_CAP",
    "RELATED_CLOSE_IN_TIME_MAX_DAYS",
    "RELATED_CLOSE_IN_TIME_MAX_SCORE",
    "RELATED_CLOSE_IN_TIME_MIN_SCORE",
    "RELATED_UNKNOWN_DISTANCE_DAYS",
    "RELATED_MIN_TOKEN_CHARS",
    "RELATED_ENGLISH_STOP_WORDS",
    "RELATED_CJK_SINGLE_CHAR_STOP_WORDS",
    "RELATED_SINGLE_CJK_SMALL_POOL_SIZE",
    "RELATED_SINGLE_CJK_SMALL_POOL_MAX_DF",
    "RELATED_SINGLE_CJK_DF_FLOOR",
    "RELATED_SINGLE_CJK_DF_RATIO",
    "RELATED_DEFAULT_MAX_CANDIDATES",
]
