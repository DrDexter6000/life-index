#!/usr/bin/env python3
"""Confidence classification for search results (D10 absolute rules).

Provides deterministic, reproducible confidence labels for each merged result.
Same input always produces same output — no randomness or model calls.
"""

from __future__ import annotations

from typing import Literal

from ..lib.search_constants import CONFIDENCE_MIN_TERM_SHARE

ConfidenceLevel = Literal["high", "medium", "low"]


def classify_confidence(match_level: str, matched_share: float) -> ConfidenceLevel:
    """How much of a multi-word question an entry answers. A label, never a filter.

    ``high``: the entry contains everything asked for. ``medium``: at least half
    of the words. ``low``: fewer.
    """
    if match_level != "partial":
        return "high"
    return "medium" if matched_share >= CONFIDENCE_MIN_TERM_SHARE else "low"


def compute_no_confident_match(results: list[dict]) -> bool:
    """Determine if no result has confident match.

    Phase 4 T4.3 tightening: When FTS has no results (all fts_score == 0) and
    the top result's confidence is ≤ medium, reject even if some results have
    medium confidence. Only high semantic confidence overrides FTS absence.

    Old logic: reject when ALL results have low/none confidence.
    New logic: also reject when FTS=0 + top confidence ≤ medium.
    """
    if not results:
        return True

    # Check if FTS has any results (any fts_score > 0)
    has_fts = any(float(r.get("fts_score", 0.0)) > 0 for r in results)

    # If FTS has results, use per-result confidence (old logic)
    if has_fts:
        return all(result.get("confidence") in {"low", "none"} for result in results)

    # Phase 4 tightening: FTS=0, check top result confidence
    top_confidence = results[0].get("confidence", "none")
    return top_confidence in {"low", "medium", "none"}
