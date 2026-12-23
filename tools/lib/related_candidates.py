#!/usr/bin/env python3
"""Deterministic related-entry candidate scoring (pure, R1-safe).

This module is the single scorer behind ``write`` suggestions and the
``digest candidates`` projections. R1 rule: it stays pure and imports only
from ``tools.lib`` — never from ``tools.digest`` or any feature package — so
every consumer can call it without dragging the digest machinery in.

Slice 2 (CHARTER v1.21.0 C1/C3, day-digest logical bidirectional links):

- Core structural weights are preserved (people 40, project 30, topic 20,
  >= 2 shared tags 15, time proximity within 30 days 10..1).
- Thematic signals fix cross-month conceptual recall (e.g. tags ``"低熵体"``
  / ``"熵增"`` / ``"熵"``) without digest FTS5 ingestion:
  * a single exact tag overlap (NFKC + casefold) scores 10 (the >= 2 tags
    signal stays 15; the two are one non-stacking ``tag_overlap`` item);
  * a separator-bounded root/hierarchy tag overlap scores 6 (only explicit
    separators split a tag — ``ai/agents`` matches ``ai``, never ``art``
    matching ``start``), capped once per candidate and skipping tags that
    already matched exactly;
  * a lightweight lexical concept overlap on ``title`` + ``tags`` +
    ``abstract`` (query-mode segmentation, NFKC + casefold; never digest
    bodies, never FTS5) scores up to 12, with rare distinct single CJK
    characters kept when they are a standalone tag somewhere or a low
    document-frequency concept present in both sides' title/tags.
- Anti-crowding: a candidate whose only evidence is time proximity is never
  returned, and ranking is by ``(evidence_score, score, -distance_days,
  rel_path)`` so a cross-month entry with real thematic evidence outranks a
  crowd of recent weak entries while time still breaks ties among
  equal-evidence peers.

All weights and caps live in ``tools.lib.search_constants`` (ADR-018).
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .chinese_tokenizer import is_cjk, segment_for_fts
from .path_contract import normalize_candidate_rel_path
from .paths import get_user_data_dir
from .search_constants import (
    RELATED_CLOSE_IN_TIME_MAX_DAYS,
    RELATED_CLOSE_IN_TIME_MAX_SCORE,
    RELATED_CLOSE_IN_TIME_MIN_SCORE,
    RELATED_CJK_SINGLE_CHAR_STOP_WORDS,
    RELATED_DEFAULT_MAX_CANDIDATES,
    RELATED_ENGLISH_STOP_WORDS,
    RELATED_LEXICAL_ABSTRACT_CAP,
    RELATED_LEXICAL_ABSTRACT_SINGLE,
    RELATED_LEXICAL_TITLE_TAGS_CAP,
    RELATED_LEXICAL_TITLE_TAGS_SINGLE,
    RELATED_LEXICAL_TOTAL_CAP,
    RELATED_MIN_TOKEN_CHARS,
    RELATED_ROOT_TAG_OVERLAP_SCORE,
    RELATED_ROOT_TAG_SEPARATORS,
    RELATED_SAME_PEOPLE_SCORE,
    RELATED_SAME_PROJECT_SCORE,
    RELATED_SINGLE_CJK_DF_FLOOR,
    RELATED_SINGLE_CJK_DF_RATIO,
    RELATED_SINGLE_CJK_SMALL_POOL_MAX_DF,
    RELATED_SINGLE_CJK_SMALL_POOL_SIZE,
    RELATED_SAME_TOPIC_SCORE,
    RELATED_TAG_OVERLAP_MULTI_SCORE,
    RELATED_TAG_OVERLAP_SINGLE_SCORE,
    RELATED_UNKNOWN_DISTANCE_DAYS,
)


def _to_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _date_distance_days(left: str, right: str) -> int | None:
    try:
        left_dt = datetime.fromisoformat(left[:10])
        right_dt = datetime.fromisoformat(right[:10])
    except (TypeError, ValueError):
        return None
    return abs((left_dt - right_dt).days)


def _normalize_tag(value: str) -> str:
    """The one exact-tag comparison form: NFKC, casefold, stripped."""
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _split_root_tags(tags: Iterable[str]) -> set[str]:
    """Split tags into hierarchy parts on explicit separators only.

    Only ``RELATED_ROOT_TAG_SEPARATORS`` bound a part — never arbitrary
    substrings — so ``ai/agents`` yields ``{ai, agents}`` while ``start``
    stays exactly ``{start}`` and can never be matched by ``art``.
    """
    parts: set[str] = set()
    for tag in tags:
        normalized = _normalize_tag(tag)
        if not normalized:
            continue
        piece = ""
        for char in normalized:
            if char in RELATED_ROOT_TAG_SEPARATORS:
                if piece:
                    parts.add(piece)
                piece = ""
            else:
                piece += char
        if piece:
            parts.add(piece)
    return parts


def _is_content_token(token: str) -> bool:
    """A lexical token must carry content: no pure digits or punctuation."""
    if not token or token.isdigit():
        return False
    return any(char.isalnum() or is_cjk(char) for char in token)


def _tokenize_concepts(text: str) -> set[str]:
    """NFKC + casefolded query-mode concept tokens of one text surface.

    Segmentation failure (jieba unavailable) degrades to no tokens, which
    simply turns the lexical signal off for this call — the structural
    signals are unaffected.
    """
    if not text:
        return set()
    try:
        segmented = segment_for_fts(unicodedata.normalize("NFKC", text), mode="query")
    except (ImportError, MemoryError):
        return set()
    return {token.casefold() for token in segmented.split() if _is_content_token(token)}


class _EntrySurfaces:
    """Tokenized lexical surfaces of one entry (current or candidate)."""

    __slots__ = ("title_tags", "full")

    def __init__(self, entry: dict[str, Any]) -> None:
        title = str(entry.get("title") or "")
        tags = _to_list(entry.get("tags"))
        abstract = str(entry.get("abstract") or "")
        self.title_tags: set[str] = _tokenize_concepts(" ".join([title, *tags]))
        self.full: set[str] = self.title_tags | _tokenize_concepts(abstract)


def _single_cjk_df_threshold(pool_size: int) -> int:
    """The low-document-frequency ceiling for a rare single CJK character."""
    if pool_size >= RELATED_SINGLE_CJK_SMALL_POOL_SIZE:
        return max(RELATED_SINGLE_CJK_DF_FLOOR, int(pool_size * RELATED_SINGLE_CJK_DF_RATIO))
    return RELATED_SINGLE_CJK_SMALL_POOL_MAX_DF


def _lexical_hit_tokens(
    common: set[str],
    *,
    current: _EntrySurfaces,
    candidate: _EntrySurfaces,
    standalone_tags: frozenset[str],
    df: Counter[str],
    pool_size: int,
) -> list[str]:
    """The matched concept tokens this pair may score on, filters applied.

    Multi-character tokens match directly (stopwords and pure digits /
    punctuation already filtered). A single CJK character survives only when
    it is not a high-frequency generic char AND either it is a standalone
    exact tag somewhere in the pool or the current entry, or its document
    frequency across the pool is low and it appears in both sides'
    title/tags surface. Single non-CJK characters never match.
    """
    hits: list[str] = []
    df_threshold = _single_cjk_df_threshold(pool_size)
    for token in common:
        if len(token) >= RELATED_MIN_TOKEN_CHARS:
            if token not in RELATED_ENGLISH_STOP_WORDS:
                hits.append(token)
            continue
        if len(token) != 1 or not is_cjk(token):
            continue
        if token in RELATED_CJK_SINGLE_CHAR_STOP_WORDS:
            continue
        if token in standalone_tags:
            hits.append(token)
            continue
        if (
            token in current.title_tags
            and token in candidate.title_tags
            and df[token] <= df_threshold
        ):
            hits.append(token)
    return hits


def _lexical_overlap_score(
    *,
    current: _EntrySurfaces,
    candidate: _EntrySurfaces,
    exact_tag_tokens: frozenset[str],
    standalone_tags: frozenset[str],
    df: Counter[str],
    pool_size: int,
) -> tuple[int, list[str]]:
    """The ``lexical_overlap`` signal: (score, matched tokens).

    Tags already matched by the exact ``tag_overlap`` signal are not
    re-counted here (their tokens are subtracted first), and one concept
    found across title + tags + abstract is never counted more than once.
    """
    cur_lexical = current.full - exact_tag_tokens
    cand_lexical = candidate.full - exact_tag_tokens
    common = cur_lexical & cand_lexical
    hits = _lexical_hit_tokens(
        common,
        current=current,
        candidate=candidate,
        standalone_tags=standalone_tags,
        df=df,
        pool_size=pool_size,
    )
    title_tags_hits = [
        token for token in hits if token in current.title_tags and token in candidate.title_tags
    ]
    abstract_hits = len(hits) - len(title_tags_hits)
    if len(title_tags_hits) >= 2:
        score = RELATED_LEXICAL_TITLE_TAGS_CAP
    elif len(title_tags_hits) == 1:
        score = RELATED_LEXICAL_TITLE_TAGS_SINGLE
    else:
        score = 0
    if abstract_hits:
        score += (
            RELATED_LEXICAL_ABSTRACT_CAP if abstract_hits >= 2 else RELATED_LEXICAL_ABSTRACT_SINGLE
        )
    return min(score, RELATED_LEXICAL_TOTAL_CAP), hits


def _normalized_rel_path_set(values: Iterable[Any], *, base_dir: Path | None = None) -> set[str]:
    """Comparison keys in the one normalized contract form.

    Same-root absolute paths normalize against ``base_dir`` so self-exclusion
    and already-linked/excluded dropping stay aligned with candidate
    ``rel_path`` values; foreign-root absolute paths fail closed.
    """
    normalized: set[str] = set()
    for value in values:
        rel_path = normalize_candidate_rel_path(str(value or ""), base_dir=base_dir)
        if rel_path:
            normalized.add(rel_path)
    return normalized


def suggest_related_entries(
    current_entry: dict[str, Any],
    entries: list[dict[str, Any]],
    *,
    max_candidates: int = RELATED_DEFAULT_MAX_CANDIDATES,
    excluded_rel_paths: Iterable[str] | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Score ``entries`` against ``current_entry`` and return the best candidates.

    Advisory output for the host agent. Candidates whose only evidence is
    time proximity are never returned; every returned candidate carries
    ``entry_kind`` (``"digest"`` for day digests, ``"journal"`` otherwise)
    and ``evidence_score`` (the sum of all non-time signals), and ``score``
    always equals ``sum(item["score"] for item in score_breakdown)``.

    Every emitted ``rel_path`` is the normalized data-relative POSIX form
    (``Journals/...``): candidate rows whose stored path is an absolute path
    are accepted only when proved inside ``base_dir`` (defaulting to the
    active user data directory) and fail closed otherwise — never guessed by
    slicing ``/Journals/`` and never leaked as host absolute paths.
    """
    effective_base_dir = get_user_data_dir() if base_dir is None else base_dir
    excluded = _normalized_rel_path_set(excluded_rel_paths or [], base_dir=effective_base_dir)
    current_rel_path = normalize_candidate_rel_path(
        str(current_entry.get("rel_path") or current_entry.get("path") or ""),
        base_dir=effective_base_dir,
    )
    existing_relations = _normalized_rel_path_set(
        _to_list(current_entry.get("related_entries")), base_dir=effective_base_dir
    )
    current_people = set(_to_list(current_entry.get("people")))
    current_topics = set(_to_list(current_entry.get("topic")))
    current_tags_raw = _to_list(current_entry.get("tags"))
    current_tags_normalized = {_normalize_tag(tag) for tag in current_tags_raw}
    current_tags_normalized.discard("")
    current_project = str(current_entry.get("project") or "").strip()
    current_date = str(current_entry.get("date") or "").strip()

    current_surfaces = _EntrySurfaces(current_entry)
    candidate_surfaces = {id(entry): _EntrySurfaces(entry) for entry in entries}
    standalone_tags: set[str] = set(current_tags_normalized)
    df: Counter[str] = Counter()
    for entry in entries:
        standalone_tags.update(
            _normalize_tag(tag) for tag in _to_list(entry.get("tags")) if _normalize_tag(tag)
        )
        df.update(candidate_surfaces[id(entry)].full)
    standalone = frozenset(standalone_tags)
    pool_size = len(entries)

    scored: list[tuple[int, int, int, str, dict[str, Any]]] = []
    for entry in entries:
        rel_path = normalize_candidate_rel_path(
            str(entry.get("rel_path") or entry.get("path") or ""),
            base_dir=effective_base_dir,
        )
        if not rel_path:
            continue
        if rel_path == current_rel_path:
            continue
        if rel_path in existing_relations:
            continue
        if rel_path in excluded:
            continue

        score = 0
        reasons: list[str] = []
        structured_reasons: list[dict[str, Any]] = []
        score_breakdown: list[dict[str, Any]] = []

        people_overlap = current_people & set(_to_list(entry.get("people")))
        if people_overlap:
            score += RELATED_SAME_PEOPLE_SCORE
            reasons.append("same people")
            structured_reasons.append(
                {
                    "type": "same_people",
                    "label": "same people",
                    "value": sorted(people_overlap),
                }
            )
            score_breakdown.append({"type": "same_people", "score": RELATED_SAME_PEOPLE_SCORE})

        entry_project = str(entry.get("project") or "").strip()
        if current_project and entry_project and current_project == entry_project:
            score += RELATED_SAME_PROJECT_SCORE
            reasons.append("same project")
            structured_reasons.append(
                {
                    "type": "same_project",
                    "label": "same project",
                    "value": entry_project,
                }
            )
            score_breakdown.append({"type": "same_project", "score": RELATED_SAME_PROJECT_SCORE})

        topic_overlap = current_topics & set(_to_list(entry.get("topic")))
        if topic_overlap:
            score += RELATED_SAME_TOPIC_SCORE
            reasons.append("same topic")
            structured_reasons.append(
                {
                    "type": "same_topic",
                    "label": "same topic",
                    "value": sorted(topic_overlap),
                }
            )
            score_breakdown.append({"type": "same_topic", "score": RELATED_SAME_TOPIC_SCORE})

        # Exact tag overlap: normalized (NFKC + casefold), one non-stacking
        # signal — >= 2 shared tags 15, exactly 1 shared tag 10.
        entry_tags_raw = _to_list(entry.get("tags"))
        entry_tags_normalized = {_normalize_tag(tag) for tag in entry_tags_raw}
        entry_tags_normalized.discard("")
        matched_tags = current_tags_normalized & entry_tags_normalized
        matched_tag_tokens: frozenset[str] = frozenset()
        if matched_tags:
            raw_values = sorted(
                {
                    raw
                    for raw in [*current_tags_raw, *entry_tags_raw]
                    if _normalize_tag(raw) in matched_tags
                }
            )
            if len(matched_tags) >= 2:
                score += RELATED_TAG_OVERLAP_MULTI_SCORE
                tag_score = RELATED_TAG_OVERLAP_MULTI_SCORE
            else:
                score += RELATED_TAG_OVERLAP_SINGLE_SCORE
                tag_score = RELATED_TAG_OVERLAP_SINGLE_SCORE
            reasons.append("tag overlap")
            structured_reasons.append(
                {
                    "type": "tag_overlap",
                    "label": "tag overlap",
                    "value": raw_values,
                }
            )
            score_breakdown.append({"type": "tag_overlap", "score": tag_score})
            # Tokens contributed by tags that already matched exactly are
            # excluded from the lexical signal (no double counting).
            token_sets = [_tokenize_concepts(tag) for tag in raw_values]
            if token_sets:
                matched_tag_tokens = frozenset().union(*token_sets)

        # Separator-bounded root/hierarchy tag overlap, capped once, skipping
        # tags already matched by the exact tag_overlap signal.
        if entry_tags_raw:
            remaining_current = {
                tag for tag in current_tags_raw if _normalize_tag(tag) not in matched_tags
            }
            remaining_entry = {
                tag for tag in entry_tags_raw if _normalize_tag(tag) not in matched_tags
            }
            root_overlap = _split_root_tags(remaining_current) & _split_root_tags(remaining_entry)
            root_overlap -= matched_tags
            if root_overlap:
                score += RELATED_ROOT_TAG_OVERLAP_SCORE
                reasons.append("root tag overlap")
                structured_reasons.append(
                    {
                        "type": "root_tag_overlap",
                        "label": "root tag overlap",
                        "value": sorted(root_overlap),
                    }
                )
                score_breakdown.append(
                    {"type": "root_tag_overlap", "score": RELATED_ROOT_TAG_OVERLAP_SCORE}
                )

        # Lightweight lexical concept overlap on title + tags + abstract.
        lexical_score, lexical_hits = _lexical_overlap_score(
            current=current_surfaces,
            candidate=candidate_surfaces[id(entry)],
            exact_tag_tokens=matched_tag_tokens,
            standalone_tags=standalone,
            df=df,
            pool_size=pool_size,
        )
        if lexical_score > 0:
            score += lexical_score
            reasons.append("lexical concept overlap")
            structured_reasons.append(
                {
                    "type": "lexical_overlap",
                    "label": "lexical concept overlap",
                    "value": sorted(lexical_hits),
                }
            )
            score_breakdown.append({"type": "lexical_overlap", "score": lexical_score})

        time_score = 0
        distance_days = _date_distance_days(current_date, str(entry.get("date") or ""))
        if distance_days is not None and distance_days <= RELATED_CLOSE_IN_TIME_MAX_DAYS:
            time_score = max(
                RELATED_CLOSE_IN_TIME_MIN_SCORE,
                RELATED_CLOSE_IN_TIME_MAX_SCORE
                - min(distance_days, RELATED_CLOSE_IN_TIME_MAX_SCORE - 1),
            )
            score += time_score
            reasons.append("close in time")
            structured_reasons.append(
                {
                    "type": "close_in_time",
                    "label": "close in time",
                    "value": distance_days,
                }
            )
            score_breakdown.append({"type": "close_in_time", "score": time_score})

        # Anti-crowding: time-proximity-only candidates are never returned,
        # and ranking puts non-time evidence first.
        evidence_score = score - time_score
        if score <= 0 or evidence_score <= 0:
            continue

        scored.append(
            (
                evidence_score,
                score,
                -(distance_days if distance_days is not None else RELATED_UNKNOWN_DISTANCE_DAYS),
                rel_path,
                {
                    "rel_path": rel_path,
                    "title": str(entry.get("title") or ""),
                    "display_label": str(entry.get("display_label") or "") or Path(rel_path).stem,
                    "date": str(entry.get("date") or ""),
                    "abstract": str(entry.get("abstract") or ""),
                    "score": score,
                    "evidence_score": evidence_score,
                    "entry_kind": str(entry.get("entry_kind") or "journal"),
                    "match_reason": ", ".join(reasons),
                    "reasons": structured_reasons,
                    "score_breakdown": score_breakdown,
                },
            )
        )

    scored.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=True)

    candidates = [item[4] for item in scored[:max_candidates]]
    for index, candidate in enumerate(candidates, start=1):
        candidate["candidate_id"] = index

    return candidates
