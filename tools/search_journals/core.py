#!/usr/bin/env python3
"""
Life Index - Search Journals Tool - Core
核心协调模块

分层搜索架构（keyword/entity only；--semantic* 为兼容 no-op）:
  Pipeline A (关键词): L1 索引过滤 → L2 元数据过滤 → L3 FTS5 内容匹配
"""

import logging
import os
import time
from datetime import date
from importlib import import_module
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence

from ..lib.entity_graph import load_entity_graph_for_search
from ..lib.entity_runtime import (
    EntityRuntimeView,
    build_runtime_view,
    expand_related_entities,
    get_matching_role_labels,
    iter_entity_term_spans,
    resolve_via_runtime,
)
from ..lib.entity_relations import normalize_relation, relation_aliases
from ..lib.entity_schema import EntityGraphValidationError
from ..lib.errors import ErrorCode, LifeIndexError
from ..lib.fts_search import bound_fts_query
from ..lib.search_constants import (
    MAX_QUERY_NESTING,
    SEMANTIC_TOP_K_DEFAULT,
    SEMANTIC_MIN_SIMILARITY,
    RRF_MIN_SCORE,
    SEMANTIC_WEIGHT_DEFAULT,
    FTS_WEIGHT_DEFAULT,
    STRUCTURED_RETRIEVAL_ENABLED,
)

# 导入子模块
from .l1_index import scan_all_indices, search_l1_index
from .l2_metadata import search_l2_metadata
from .ranking import merge_and_rank_results
from .keyword_pipeline import (
    _has_explicit_fts_operator,
    _lex_fts_query,
    _quote_fts_literal,
    run_keyword_pipeline,
)

# 导入 logger
try:
    from ..lib.logger import get_logger

    logger = get_logger("search_journals")
except ImportError:
    logger = logging.getLogger("search_journals")


SEARCH_PLAN_SCHEMA_VERSION = "v1.1.1"
ALLOWED_SEARCH_ENTRY_KINDS = frozenset({"journal", "fragment"})
SEMANTIC_DEPRECATED_NOOP_WARNING = (
    "deprecated_noop: --semantic* flags are accepted for compatibility but ignored; "
    "search now uses keyword + Entity Graph only."
)


def _emit_search_metrics(result: Dict[str, Any]) -> None:
    metrics_module = import_module("tools.lib.search_metrics")
    metrics_module.emit_search_metrics(result)


def _compute_no_confident_match(results: list[dict[str, Any]]) -> bool:
    confidence_module = import_module("tools.search_journals.confidence")
    result: bool = confidence_module.compute_no_confident_match(results)
    return result


def _normalize_candidate_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def normalize_entry_kind_filter(entry_kind: Any) -> list[str] | None:
    """Normalize repeatable/comma-separated entry-kind filters to journal/fragment.

    Rejects ``digest`` and every other value with a structured ``E0001`` error so
    digests can never enter search results through this filter.
    """
    if entry_kind is None:
        return None
    raw_items = [entry_kind] if isinstance(entry_kind, str) else list(entry_kind)
    if not raw_items:
        return None
    normalized: list[str] = []
    invalid: list[str] = []
    for raw in raw_items:
        text = str(raw)
        for part in text.replace("，", ",").split(","):
            token = part.strip().lower()
            if token in ALLOWED_SEARCH_ENTRY_KINDS:
                if token not in normalized:
                    normalized.append(token)
            else:
                invalid.append(part.strip())
    if invalid:
        raise LifeIndexError(
            ErrorCode.INVALID_INPUT,
            f"Invalid --entry-kind value(s): {invalid}; allowed values: journal, fragment",
            details={
                "field": "entry_kind",
                "invalid": invalid,
                "allowed": ["journal", "fragment"],
                "input": raw_items,
            },
            suggestion=(
                "use --entry-kind journal or --entry-kind fragment "
                "(repeatable or comma-separated); digest is never searchable"
            ),
        )
    return normalized or None


def normalize_has_attachments_filter(has_attachments: Any) -> Literal[True] | None:
    """Validate ``has_attachments`` filter (only ``True`` or ``None`` allowed).

    Rejecting ``False`` protects weak host-agent models from accidentally
    filling an optional boolean with ``false`` and silently hiding every
    journal/fragment that carries attachments (CHARTER §1.11).
    """
    if has_attachments is None:
        return None
    if has_attachments is True:
        return True
    raise LifeIndexError(
        ErrorCode.INVALID_INPUT,
        f"Invalid has_attachments value: {has_attachments!r}; "
        "only true or omitted/null is supported",
        details={"field": "has_attachments", "input": has_attachments, "allowed": [True, None]},
        suggestion=(
            "pass --has-attachments (or has_attachments=true) to filter for entries with "
            "attachments, or omit it to search all entries"
        ),
    )


def _date_range(
    date_from: str | None, date_to: str | None, year: int | None, month: int | None
) -> tuple[str | None, str | None]:
    """The one date range that ``year``/``month`` and the given dates leave."""
    if year is None:
        return date_from, date_to
    first, last = (month, month) if month is not None else (1, 12)
    return (
        max(date_from or "", f"{year:04d}-{first:02d}-01"),
        min(date_to or "9999", f"{year:04d}-{last:02d}-31"),
    )


def build_l0_candidate_set(
    *,
    year: int | None = None,
    month: int | None = None,
    topic: str | None = None,
    project: str | None = None,
    tags: list[str] | None = None,
    people: list[str] | None = None,
    mood: list[str] | None = None,
    location: str | None = None,
    weather: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    use_metadata_cache: bool = True,
    entry_kind: list[str] | None = None,
    has_attachments: bool | None = None,
) -> set[str] | None:
    candidate_sets: list[set[str]] = []

    # Every date filter reads the entry's own date (the one date rule of the
    # index), not its folder or file name: an entry whose date was corrected
    # later still sits in its first folder.
    date_from, date_to = _date_range(date_from, date_to, year, month)
    if date_from is not None or date_to is not None:
        dated = search_l2_metadata(
            date_from=date_from, date_to=date_to, use_cache=use_metadata_cache
        )
        candidate_sets.append(
            {_normalize_candidate_path(Path(row["path"])) for row in dated["results"]}
        )

    # Metadata filters narrow the candidate set from the entries' own
    # frontmatter fields (the same L2 filter the metadata layer applies), never
    # from a derived by-topic/project/tag page: a missing or hand-edited page
    # must not silently switch the filter off or return other topics.
    if any(
        [
            topic,
            project,
            tags,
            people,
            mood,
            location,
            weather,
            entry_kind,
            has_attachments is not None,
        ]
    ):
        metadata_kwargs: dict[str, Any] = {
            "topic": topic,
            "project": project,
            "tags": tags,
            "people": people,
            "mood": mood,
            "location": location,
            "weather": weather,
        }
        if entry_kind:
            metadata_kwargs["entry_kind"] = entry_kind
        if has_attachments is not None:
            metadata_kwargs["has_attachments"] = has_attachments
        if not use_metadata_cache:
            metadata_kwargs["use_cache"] = False
        metadata_response = search_l2_metadata(**metadata_kwargs)
        candidate_sets.append(
            {
                _normalize_candidate_path(Path(item["path"]))
                for item in metadata_response["results"]
                if item.get("path")
            }
        )

    if not candidate_sets:
        return None

    intersection = set(candidate_sets[0])
    for candidate_set in candidate_sets[1:]:
        intersection &= candidate_set
    return intersection


def _filter_results_by_candidates(
    results: list[dict[str, Any]], candidate_paths: set[str] | None
) -> list[dict[str, Any]]:
    if candidate_paths is None:
        return results

    filtered_results: list[dict[str, Any]] = []
    for item in results:
        path_value = item.get("path") or item.get("journal_route_path") or item.get("rel_path")
        if not path_value:
            continue
        normalized = _normalize_candidate_path(Path(str(path_value)))
        if normalized in candidate_paths:
            filtered_results.append(item)
    return filtered_results


def _merge_multi_word_entity_tokens(
    raw_tokens: list[str],
    view: EntityRuntimeView,
    max_window: int = 4,
) -> list[str]:
    tokens: list[str] = []
    skip: set[int] = set()
    for i in range(len(raw_tokens)):
        if i in skip:
            continue
        merged = False
        for window_len in range(min(len(raw_tokens) - i, max_window), 1, -1):
            if i + window_len > len(raw_tokens):
                continue
            candidate = " ".join(raw_tokens[i : i + window_len])
            if resolve_via_runtime(candidate, view) is not None:
                tokens.append(candidate)
                for k in range(1, window_len):
                    skip.add(i + k)
                merged = True
                break
        if not merged:
            tokens.append(raw_tokens[i])
    return tokens


def _join_entity_expanded_tokens_for_fts(expanded_tokens: list[str]) -> str:
    """Join entity-expanded fragments with explicit FTS5 AND where needed.

    Caller-supplied explicit AND/OR/NOT tokens are preserved as operators;
    adjacent operands/clauses are joined with explicit ``AND`` instead of
    relying on whitespace adjacency (which produced malformed ``)token``
    boundaries around parenthesized OR groups).
    """
    operators = {"AND", "OR", "NOT"}
    joined: list[str] = []
    prev_was_operator = False
    for token in expanded_tokens:
        token_str = str(token).strip()
        if not token_str:
            continue
        is_operator = token_str in operators
        if not joined:
            joined.append(token_str)
        elif is_operator or prev_was_operator or token_str == ")":
            joined.append(" " + token_str)
        else:
            joined.append(" AND " + token_str)
        prev_was_operator = is_operator or token_str == "("
    return "".join(joined).strip()


def _format_entity_or_group(terms: list[str]) -> str:
    quoted_terms = [_quote_fts_literal(str(term).strip()) for term in terms if str(term).strip()]
    return "(" + " OR ".join(quoted_terms) + ")"


def _entity_expansion_terms(entity: dict[str, Any], *, min_alias_length: int = 1) -> list[str]:
    terms = [str(entity["primary_name"]).strip()]
    for alias in entity.get("aliases", []):
        alias_str = str(alias).strip()
        if len(alias_str) >= min_alias_length:
            terms.append(alias_str)

    deduped: list[str] = []
    for term in terms:
        if term and term not in deduped:
            deduped.append(term)
    return deduped


def _bare_relation_suffix(pattern: dict[str, Any]) -> str:
    suffix = str(pattern.get("suffix") or "").strip()
    if suffix.startswith("的"):
        return suffix[1:]
    return suffix


def _relation_patterns_for_token(token: str, view: EntityRuntimeView) -> list[dict[str, Any]]:
    token_str = token.strip()
    if not token_str:
        return []

    direct_patterns = [
        pattern for pattern in view.phrase_patterns if _bare_relation_suffix(pattern) == token_str
    ]
    if direct_patterns:
        return direct_patterns

    canonical = normalize_relation(token_str)
    if canonical == token_str and not relation_aliases(canonical):
        return []

    return [
        pattern
        for pattern in view.phrase_patterns
        if normalize_relation(str(pattern.get("relation") or "")) == canonical
    ]


def _relation_token_entities(token: str, view: EntityRuntimeView) -> list[dict[str, Any]]:
    """Resolve a bare relation term to confirmed one-hop related entities."""

    matches: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for pattern in _relation_patterns_for_token(token, view):
        relation = str(pattern["relation"])
        direction = str(pattern.get("direction", "symmetric"))
        role_filter = pattern.get("role_filter")
        for source in view.entities:
            for target in expand_related_entities(
                source=source,
                relation=relation,
                view=view,
                direction=direction,
                role_filter=role_filter,
                observer_id=source["id"],
            ):
                entity_id = str(target["id"])
                if entity_id in seen_ids:
                    continue
                seen_ids.add(entity_id)
                matches.append(target)
    return matches


def _expand_token_substrings(
    token: str,
    serving_graph: list[dict[str, Any]],
    ambiguous_lookups: set[str] | None = None,
) -> str:
    """Position-aware, non-overlapping entity substring expansion for one token."""
    ambiguous = ambiguous_lookups or set()
    if token.strip().lower() in ambiguous:
        return token
    spans: list[tuple[int, int, dict[str, Any]]] = []
    for entity in serving_graph:
        for name in [entity["primary_name"], *entity.get("aliases", [])]:
            if len(str(name).strip()) < 2 or str(name).strip().lower() in ambiguous:
                continue
            for idx, end in iter_entity_term_spans(token, str(name)):
                spans.append((idx, end, entity))

    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))

    accepted: list[tuple[int, int, dict[str, Any]]] = []
    last_end = 0
    for start, end, ent in spans:
        if start < last_end:
            continue
        if accepted and accepted[-1][0] == start:
            continue
        accepted.append((start, end, ent))
        last_end = end

    if not accepted:
        return token

    parts: list[str] = []
    cursor = 0
    for start, end, ent in accepted:
        prefix = token[cursor:start]
        if prefix:
            parts.append(prefix)
        parts.append(_format_entity_or_group(_entity_expansion_terms(ent, min_alias_length=2)))
        cursor = end
    suffix = token[cursor:]
    if suffix:
        parts.append(suffix)
    return " AND ".join(parts)


def expand_query_with_entity_graph(query: str) -> str:
    """Expand a search query using entity graph aliases and relationship phrases.

    Uses the runtime view for O(1) lookup instead of linear scanning.
    Supports phrase patterns from the registry (e.g., X的老婆, X的奶奶, X的妈妈).
    Gracefully degrades if graph is missing or invalid.
    """
    # Read user data dir dynamically via lazy getter to support test isolation
    from ..lib.paths import get_user_data_dir

    graph_path = get_user_data_dir() / "entity_graph.yaml"
    try:
        graph, _graph_diagnostics = load_entity_graph_for_search(graph_path)
    except EntityGraphValidationError as exc:
        logger.warning("Skipping entity graph expansion due to invalid graph: %s", exc)
        return query
    if not graph:
        return query

    view = build_runtime_view(graph)
    serving_graph = view.entities

    def _asked_or(token: str, names: list[str]) -> str:
        """The names of an entity next to the user's own spelling, never instead of it."""
        asked = token.strip('"')
        known = {name.casefold() for name in names}
        return _format_entity_or_group(names if asked.casefold() in known else [*names, asked])

    def _expand_entity_names(token: str, entity: dict[str, Any]) -> str:
        return _asked_or(token, _entity_expansion_terms(entity, min_alias_length=2))

    def _iter_subject_candidates(token: str, suffix: str) -> list[str]:
        subjects: list[str] = []
        if token.endswith(suffix):
            subjects.append(token[: -len(suffix)].strip())

        if suffix.startswith("的"):
            bare_suffix = suffix[1:]
            if bare_suffix and token.endswith(bare_suffix):
                bare_subject = token[: -len(bare_suffix)].strip()
                if bare_subject and bare_subject not in subjects:
                    subjects.append(bare_subject)

        return [subject for subject in subjects if subject]

    # 1. Whole-query exact match (unchanged behavior)
    whole_match = resolve_via_runtime(query, view)
    if whole_match:
        return bound_fts_query(_expand_entity_names(query, whole_match))

    # 2. Token-level expansion
    # In an expression, operators, parentheses and quoted parts stay as written.
    lexed = _lex_fts_query(query)
    as_written = {token.text for token in lexed if token.kind != "TERM"}
    is_expression = any(token.kind in ("OP", "PHRASE") for token in lexed)
    raw_tokens = [token.text for token in lexed] if is_expression else query.split()

    tokens = _merge_multi_word_entity_tokens(raw_tokens, view)
    expanded_tokens: list[str] = []

    def _expand_phrase_pattern(token: str) -> str | None:
        """Try to match a relationship phrase pattern like X的老婆, X的奶奶."""
        for pattern in view.phrase_patterns:
            suffix = pattern["suffix"]
            relation = pattern["relation"]
            direction = pattern.get("direction", "symmetric")
            role_filter = pattern.get("role_filter")
            deduped_names: list[str] = []
            for subject in _iter_subject_candidates(token, suffix):
                source = resolve_via_runtime(subject, view)
                if source is None:
                    continue
                observer_id = source["id"]
                for target in expand_related_entities(
                    source=source,
                    relation=relation,
                    view=view,
                    direction=direction,
                    role_filter=role_filter,
                    observer_id=observer_id,
                ):
                    for name in [target["primary_name"], *target.get("aliases", [])]:
                        if name not in deduped_names:
                            deduped_names.append(name)
                    for label in get_matching_role_labels(
                        target, role_filter, observer_id=observer_id
                    ):
                        if label not in deduped_names:
                            deduped_names.append(label)

            if deduped_names:
                return _asked_or(token, deduped_names)
        return None

    for token in tokens:
        if is_expression and token in as_written:
            expanded_tokens.append(token)
            continue

        # Try phrase pattern expansion first (e.g., 晴岚的奶奶)
        phrase_expansion = _expand_phrase_pattern(token)
        if phrase_expansion:
            expanded_tokens.append(phrase_expansion)
            continue

        # Try direct entity match (e.g., 老婆 as alias)
        matched_entity = resolve_via_runtime(token, view)
        if matched_entity:
            expanded_tokens.append(_expand_entity_names(token, matched_entity))
        else:
            relation_entities = _relation_token_entities(token, view)
            if relation_entities:
                relation_terms: list[str] = []
                for entity in relation_entities:
                    for term in _entity_expansion_terms(entity, min_alias_length=2):
                        if term not in relation_terms:
                            relation_terms.append(term)
                expanded_tokens.append(_asked_or(token, relation_terms))
                continue

            expanded_tokens.append(
                _expand_token_substrings(token, serving_graph, view.ambiguous_lookups)
            )

    # No entity/phrase/relation matched any token: preserve the original query
    # verbatim so the pipeline does not misclassify it as entity-expanded.
    if expanded_tokens == tokens:
        return query

    # FTS5 requires explicit AND at parenthesized group boundaries.
    # Paths 2/3 produce standalone (OR group) fragments; path 1 already
    # has explicit AND internally via " AND ".join(parts). When adjacent
    # tokens produce )token or token( boundaries, FTS5 throws syntax error.
    expanded = _join_entity_expanded_tokens_for_fts(expanded_tokens)
    result = expanded or query
    if result != query:
        result = bound_fts_query(result)
    return result


def resolve_query_entities(query: str) -> list[dict[str, Any]]:
    """Resolve entity hints from a query string.

    Returns structured entity hint objects for CLI/Agent consumption.
    Does NOT modify the query — only observes what entities were matched.

    Each hint contains:
        - matched_term: the token that matched
        - entity_id: the resolved entity's id
        - primary_name: deterministic display name for the entity
        - entity_type: actor/place/project/event/artifact/concept
        - expansion_terms: all names/aliases for the entity
        - reason: how the match happened (alias_match / primary_name_match / phrase_match)
    """
    if not query or not query.strip():
        return []

    from ..lib.paths import get_user_data_dir

    graph_path = get_user_data_dir() / "entity_graph.yaml"
    try:
        graph, _graph_diagnostics = load_entity_graph_for_search(graph_path)
    except EntityGraphValidationError:
        return []
    if not graph:
        return []

    view = build_runtime_view(graph)
    serving_graph = view.entities
    hints: list[dict[str, Any]] = []
    seen_entity_ids: set[str] = set()

    def _add_hint(entity: dict[str, Any], matched_term: str, reason: str) -> None:
        if entity["id"] in seen_entity_ids:
            return
        seen_entity_ids.add(entity["id"])
        hints.append(
            {
                "matched_term": matched_term,
                "entity_id": entity["id"],
                "primary_name": entity["primary_name"],
                "entity_type": entity["type"],
                "expansion_terms": _entity_expansion_terms(entity),
                "reason": reason,
            }
        )

    def _iter_subject_candidates(token: str, suffix: str) -> list[str]:
        subjects: list[str] = []
        if token.endswith(suffix):
            subjects.append(token[: -len(suffix)].strip())

        if suffix.startswith("的"):
            bare_suffix = suffix[1:]
            if bare_suffix and token.endswith(bare_suffix):
                bare_subject = token[: -len(bare_suffix)].strip()
                if bare_subject and bare_subject not in subjects:
                    subjects.append(bare_subject)

        return [subject for subject in subjects if subject]

    def _match_relation(actual_relation: str, expected_relation: str) -> bool:
        return normalize_relation(actual_relation) == normalize_relation(expected_relation)

    # Check whole-query match first
    whole_match = resolve_via_runtime(query.strip(), view)
    if whole_match:
        reason = (
            "primary_name_match" if query.strip() == whole_match["primary_name"] else "alias_match"
        )
        _add_hint(whole_match, query.strip(), reason)
        return hints

    # Token-level matching
    tokens = [t for t in query.split() if t.strip()]

    for token in tokens:
        # Try phrase patterns
        phrase_matched = False
        for pattern in view.phrase_patterns:
            suffix = pattern["suffix"]
            relation = pattern["relation"]
            direction = pattern.get("direction", "symmetric")
            role_filter = pattern.get("role_filter")
            matched_any = False
            for subject in _iter_subject_candidates(token, suffix):
                source = resolve_via_runtime(subject, view)
                if source is None:
                    continue

                for target in expand_related_entities(
                    source=source,
                    relation=relation,
                    view=view,
                    direction=direction,
                    role_filter=role_filter,
                    observer_id=source["id"],
                ):
                    _add_hint(target, token, "phrase_match")
                    matched_any = True

            if matched_any:
                phrase_matched = True
                break
        if phrase_matched:
            continue

        # Direct entity match
        matched = resolve_via_runtime(token, view)
        if matched:
            reason = "primary_name_match" if token == matched["primary_name"] else "alias_match"
            _add_hint(matched, token, reason)
        else:
            relation_entities = _relation_token_entities(token, view)
            if relation_entities:
                for entity in relation_entities:
                    _add_hint(entity, token, "relation_match")
                continue

            # Substring scanning for entity names embedded in unsplit CJK tokens.
            # Mirrors expand_query_with_entity_graph's Path 1 logic with
            # identical guardrails: two-char minimum, position-aware
            # non-overlapping, longest-match-wins, ASCII word boundaries.
            spans: list[tuple[int, int, dict[str, Any]]] = []
            for entity in serving_graph:
                for name in [entity["primary_name"], *entity.get("aliases", [])]:
                    if (
                        len(str(name).strip()) < 2
                        or str(name).strip().lower() in view.ambiguous_lookups
                    ):
                        continue
                    for idx, end in iter_entity_term_spans(token, str(name)):
                        spans.append((idx, end, entity))

            spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))

            accepted: list[tuple[int, int, dict[str, Any]]] = []
            last_end = 0
            for start, end, ent in spans:
                if start < last_end:
                    continue
                if accepted and accepted[-1][0] == start:
                    continue
                accepted.append((start, end, ent))
                last_end = end

            for _, _, ent in accepted:
                _add_hint(ent, token, "embedded_name_match")

    # Multi-word window: try adjacent token spans for entities whose primary
    # name or alias contains spaces (e.g. "Life Index", "Life Index Project").
    # Longer windows tried first so "Life Index Project" is preferred over
    # the shorter "Life Index".
    consumed: set[int] = set()
    for window_len in range(len(tokens), 1, -1):
        for start in range(len(tokens) - window_len + 1):
            if any(start + k in consumed for k in range(window_len)):
                continue
            candidate = " ".join(tokens[start : start + window_len])
            matched = resolve_via_runtime(candidate, view)
            if matched:
                reason = (
                    "primary_name_match" if candidate == matched["primary_name"] else "alias_match"
                )
                _add_hint(matched, candidate, reason)
                for k in range(window_len):
                    consumed.add(start + k)

    return hints


def _finalize_level_scope(result: Dict[str, Any], results_key: str) -> None:
    """Build retrieval_coverage.v1 for an early-return level (1/2) result.

    The level's own complete result array (``l1_results`` / ``l2_results``) is
    the admitted set: ``observed_total`` is its length, and the legacy
    ``total_*`` / ``has_more`` fields are projections of the coverage authority
    so no second totals truth exists. The presentation layer re-scopes
    ``returned``/``offset`` for a paginated window and re-projects.
    """
    from .coverage import build_coverage_for_result, project_legacy_from_coverage

    total = len(result[results_key])
    result["total_matches"] = total
    result["retrieval_coverage"] = build_coverage_for_result(result, returned=total, offset=0)
    result.update(project_legacy_from_coverage(result["retrieval_coverage"]))


def _search_level_1(
    *,
    result: Dict[str, Any],
    topic: Optional[str],
    project: Optional[str],
    tags: Optional[List[str]],
    start_time: float,
    candidate_paths: set[str] | None = None,
) -> Dict[str, Any]:
    """Level 1: 索引层搜索"""
    l1_start = time.time()

    if topic:
        result["l1_results"].extend(search_l1_index("topic", topic))
    if project:
        result["l1_results"].extend(search_l1_index("project", project))
    if tags:
        for tag in tags:
            result["l1_results"].extend(search_l1_index("tag", tag))

    if not topic and not project and not tags:
        result["l1_results"].extend(scan_all_indices())

    seen_paths: set = set()
    unique_l1: List[Dict] = []
    for item in result["l1_results"]:
        if item["path"] not in seen_paths:
            seen_paths.add(item["path"])
            unique_l1.append(item)
    if candidate_paths is not None:
        unique_l1 = _filter_results_by_candidates(unique_l1, candidate_paths)
    result["l1_results"] = unique_l1

    result["performance"]["l1_time_ms"] = round((time.time() - l1_start) * 1000, 2)
    _finalize_level_scope(result, "l1_results")
    result["performance"]["total_time_ms"] = round((time.time() - start_time) * 1000, 2)
    return result


def _search_level_2(
    *,
    result: Dict[str, Any],
    query: Optional[str],
    topic: Optional[str],
    project: Optional[str],
    tags: Optional[List[str]],
    mood: Optional[List[str]],
    people: Optional[List[str]],
    date_from: Optional[str],
    date_to: Optional[str],
    location: Optional[str],
    weather: Optional[str],
    start_time: float,
    use_metadata_cache: bool = True,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
) -> Dict[str, Any]:
    """Level 2: 索引 + 元数据搜索"""
    l1_start = time.time()

    if topic:
        result["l1_results"].extend(search_l1_index("topic", topic))
    if project:
        result["l1_results"].extend(search_l1_index("project", project))
    if tags:
        for tag in tags:
            result["l1_results"].extend(search_l1_index("tag", tag))

    seen_paths: set = set()
    unique_l1: List[Dict] = []
    for item in result["l1_results"]:
        if item["path"] not in seen_paths:
            seen_paths.add(item["path"])
            unique_l1.append(item)
    result["l1_results"] = unique_l1
    result["performance"]["l1_time_ms"] = round((time.time() - l1_start) * 1000, 2)

    l2_start = time.time()
    l2_kwargs: dict[str, Any] = {
        "date_from": date_from,
        "date_to": date_to,
        "location": location,
        "weather": weather,
        "topic": topic,
        "project": project,
        "tags": tags,
        "mood": mood,
        "people": people,
        "query": query,
    }
    if entry_kind:
        l2_kwargs["entry_kind"] = entry_kind
    if has_attachments is not None:
        l2_kwargs["has_attachments"] = has_attachments
    if not use_metadata_cache:
        l2_kwargs["use_cache"] = False
    l2_response = search_l2_metadata(
        **l2_kwargs,
    )
    result["l2_results"] = l2_response["results"]
    if l2_response.get("truncated"):
        result["l2_truncated"] = True
        result["l2_total_available"] = l2_response.get("total_available", 0)

    result["performance"]["l2_time_ms"] = round((time.time() - l2_start) * 1000, 2)
    _finalize_level_scope(result, "l2_results")
    result["performance"]["total_time_ms"] = round((time.time() - start_time) * 1000, 2)
    return result


def _build_search_diagnostics(result: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic diagnostics dict for search --explain output."""
    performance = result.get("performance", {})
    latency_ms: dict[str, float] = {
        "total": performance.get("total_time_ms", 0),
    }
    if "l1_time_ms" in performance:
        latency_ms["l1"] = performance["l1_time_ms"]
    if "l2_time_ms" in performance:
        latency_ms["l2"] = performance["l2_time_ms"]
    if "l3_time_ms" in performance:
        latency_ms["l3"] = performance["l3_time_ms"]
    input_count = result.get("total_available", result.get("total_found", 0))
    fts_error = bool(performance.get("fts_error"))

    return {
        "input_count": input_count,
        "filter_drops": {},
        "cache_hits": 0,
        "cache_misses": 0,
        "latency_ms": latency_ms,
        "fallback_path": "content_scan" if fts_error else None,
        "fts_error": fts_error,
    }


def _eval_anchor() -> date | None:
    """Return the eval anchor date from the environment, or None."""
    env = os.environ.get("LIFE_INDEX_TIME_ANCHOR")
    if env:
        return date.fromisoformat(env)
    return None


def _date_range_dict_from_plan(plan: Any | None) -> dict[str, str] | None:
    """Extract a flat date-range dict from a SearchPlan for ranking kwargs.

    Returns None if the plan has no usable date_range.
    """
    if plan is None or plan.date_range is None:
        return None
    dr: dict[str, str] = {}
    if plan.date_range.since:
        dr["since"] = plan.date_range.since
    if plan.date_range.until:
        dr["until"] = plan.date_range.until
    return dr if dr else None


def _is_pure_temporal_query(plan: Any | None) -> bool:
    """Return True when the query contains only a time expression.

    Detects queries like '四月份', '3月4号', '2026-01-28' where the
    entire meaningful content is a temporal expression.  In these cases
    the keyword pipeline should fall back to date-only L2 retrieval.
    """
    if plan is None or plan.date_range is None:
        return False
    from .query_preprocessor import extract_time_expression

    keywords = getattr(plan, "keywords", None)
    if not keywords:
        return True
    return all(extract_time_expression(kw) == kw for kw in keywords)


def _asks_for_one_day(plan: Any | None) -> bool:
    """Whether the question is one calendar day and nothing else ("12月21日").

    Whoever types only a day wants that day; entries that merely mention it
    follow.
    """
    return (
        _is_pure_temporal_query(plan)
        and plan.date_range.source == "absolute_date_parse"  # type: ignore[union-attr]
        and plan.date_range.since == plan.date_range.until  # type: ignore[union-attr]
    )


def _augment_with_structured_metadata(
    l2_results: list[dict[str, Any]],
    candidate_paths: set[str] | None,
    plan: Any | None,
    time_range: dict[str, str] | None,
    result: dict[str, Any],
    use_metadata_cache: bool = True,
) -> list[str]:
    """Supplement L2 with entries of the time the question asks about.

    "上个月的工作" also means entries of that month filed under that topic, and a
    question that is only a time means every entry of that time, whatever words
    they use.

    Returns list of added paths. Mutates l2_results in place; additions are
    restricted to candidate_paths when a candidate set is provided.
    """
    added: list[str] = []
    if not (STRUCTURED_RETRIEVAL_ENABLED and plan and time_range):
        return added
    topics: list[str | None] = list(plan.topic_hints or [])
    if _is_pure_temporal_query(plan):
        topics = [None]
    known = {row["path"] for row in l2_results}
    for topic in topics:
        filters: dict[str, Any] = {
            "date_from": time_range.get("since"),
            "date_to": time_range.get("until"),
            "query": None,
        }
        if topic:
            filters["topic"] = topic
        if not use_metadata_cache:
            filters["use_cache"] = False
        for row in search_l2_metadata(**filters)["results"]:
            path = row.get("path")
            if not path or path in known:
                continue
            if candidate_paths is not None:
                if _normalize_candidate_path(Path(path)) not in candidate_paths:
                    continue
            row["source"] = "structured_metadata"
            l2_results.append(row)
            known.add(path)
            added.append(path)
    if added:
        result["warnings"].append(
            "structured_metadata: added " f"{len(added)} candidates from date_range+topic_hints"
        )
    return added


def _finalize_level3_results(
    result: dict[str, Any],
    query: str | None,
    start_time: float,
    explain: bool,
    is_fallback: bool = False,
    emit_metrics: bool = True,
) -> None:
    """Promote, explain, and log merged results. Mutates result in place.

    Date-only results are sorted by freshness (date descending).
    Truncation is deferred to the presentation layer (__main__.py).
    This layer records total_matches (complete candidate set count) and
    leaves merged_results at full size.  Per CHARTER §1.11 rule #2 and
    §3.1, the retrieval/ranking layer must NOT hard-cap the candidate
    set.
    """
    if not query:
        result["merged_results"].sort(
            key=lambda r: str(r.get("date") or r.get("metadata", {}).get("date", "")),
            reverse=True,
        )

    total_matches = len(result["merged_results"])
    result["total_matches"] = total_matches
    result["total_available"] = total_matches
    result["total_found"] = total_matches
    result["has_more"] = False

    # Phase 1: establish retrieval_coverage.v1 as the single authority for
    # completeness, then PROJECT the legacy total_*/has_more fields from it so
    # they cannot drift. The presentation layer re-scopes ``returned``/``offset``
    # for a paginated response window and re-projects.
    from .coverage import build_coverage_for_result, project_legacy_from_coverage

    result["retrieval_coverage"] = build_coverage_for_result(
        result, returned=total_matches, offset=0
    )
    result.update(project_legacy_from_coverage(result["retrieval_coverage"]))

    result["no_confident_match"] = _compute_no_confident_match(result["merged_results"])

    if explain:
        from .ranking_reason import compose as compose_reason

        for r in result["merged_results"]:
            r["query"] = query or ""
            r["ranking_reason"] = compose_reason(r)
            del r["query"]

    result["performance"]["total_time_ms"] = round((time.time() - start_time) * 1000, 2)

    if explain:
        result["diagnostics"] = _build_search_diagnostics(result)

    if emit_metrics:
        _emit_search_metrics(result)

    total_time = result["performance"]["total_time_ms"]
    l1_time = result["performance"].get("l1_time_ms", 0)
    l2_time = result["performance"].get("l2_time_ms", 0)
    l3_time = result["performance"].get("l3_time_ms", 0)
    suffix = f" (fallback={result['semantic_fallback_used']})" if is_fallback else ""
    logger.info(
        f"[SearchPerf] Total: {total_time}ms "
        f"(L1:{l1_time} L2:{l2_time} L3:{l3_time}) "
        f"| Results: {result['total_found']}{suffix}"
    )


def _index_update_failure_reason(build_result: dict[str, Any]) -> str:
    """Extract a stable failure identifier from an unsuccessful build result.

    Prefers the structured error code (e.g. ``E0005`` for a LockTimeout-style
    envelope) so the recorded warning stays stable across environments instead
    of embedding paths, timeouts, or exception text.
    """
    error = build_result.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        if code:
            return str(code)
        return str(error.get("message") or "unknown index update failure")
    if error:
        return str(error)
    fts_error = (build_result.get("fts") or {}).get("error")
    if fts_error:
        return str(fts_error)
    return "unknown index update failure"


def _semantic_noop_requested(
    semantic: bool,
    semantic_policy: Literal["hybrid", "fallback"],
    semantic_weight: float,
) -> bool:
    """Return True when a caller requested now-deprecated semantic behavior."""

    return semantic or semantic_policy != "fallback" or semantic_weight != SEMANTIC_WEIGHT_DEFAULT


def _build_entity_expansion_attribution(entity_hints: list[dict[str, Any]]) -> dict[str, Any]:
    """Build caller-facing attribution for deterministic Entity Graph expansion."""

    expansions: list[dict[str, Any]] = []
    for hint in entity_hints:
        reason = hint.get("reason")
        if reason not in {
            "alias_match",
            "primary_name_match",
            "embedded_name_match",
            "relation_match",
            "phrase_match",
        }:
            continue
        matched_term = str(hint.get("matched_term") or "").strip()
        if not matched_term:
            continue
        targets: list[str] = []
        for term in hint.get("expansion_terms") or []:
            term_str = str(term).strip()
            if term_str and term_str != matched_term and term_str not in targets:
                targets.append(term_str)
        if not targets:
            continue
        expansions.append(
            {
                "from": matched_term,
                "to": targets,
                "via": "relation" if reason in {"relation_match", "phrase_match"} else "alias",
                "entity_id": hint.get("entity_id"),
                "primary_name": hint.get("primary_name"),
            }
        )
    return {"applied": bool(expansions), "expansions": expansions}


def _checked_expression(query: str) -> str:
    """The query with ``AND NOT`` in the one form the index knows (``NOT``).

    An expression that cannot be applied as written is refused: dropping its
    ``NOT`` would return exactly the entries it excludes.
    """
    depth = deepest = 0
    for char in query:
        depth += (char == "(") - (char == ")")
        deepest = max(deepest, depth)
    if deepest > MAX_QUERY_NESTING:
        raise LifeIndexError(
            ErrorCode.INVALID_INPUT,
            f"Query has {deepest} nested parentheses; at most {MAX_QUERY_NESTING} are supported",
            details={"field": "query", "nesting": deepest, "bound": MAX_QUERY_NESTING},
        )
    tokens = _lex_fts_query(query)
    kept: list[str] = []
    for token in tokens:
        if token.kind == "OP" and token.text == "NOT":
            if kept and kept[-1] == "AND":
                kept.pop()
            if not kept or kept[-1] in ("(", "OR", "NOT"):
                raise LifeIndexError(
                    ErrorCode.INVALID_INPUT,
                    "NOT excludes entries from what stands before it: write 'A NOT B', "
                    "or put the word in double quotes to search for it",
                    details={"field": "query", "operator": "NOT"},
                )
        kept.append(token.text)
    return query if len(kept) == len(tokens) else " ".join(kept)


def _finalize_fail_closed(
    result: Dict[str, Any], exc: "LifeIndexError", start_time: float, *, emit_metrics: bool = True
) -> None:
    """Fail closed: refuse a potentially-truncated subset. Mutates result in place.

    The retrieval hit the high-cardinality safety bound. Rather than return a
    truncated subset that could be mistaken for the complete set, surface a
    closed, machine-readable resource failure through the EXISTING search error
    envelope (``LifeIndexError`` → E0301 + ``details.reason =
    retrieval_resource_bound``). No merged_results subset and no false-complete
    coverage object are emitted; the error envelope is the authority here.
    """
    err = exc.to_json()
    result["success"] = False
    result["error"] = err["error"]
    result["merged_results"] = []
    result["semantic_results"] = []
    result["total_matches"] = 0
    result["total_found"] = 0
    result["total_available"] = 0
    result["has_more"] = False
    result["no_confident_match"] = True
    result["performance"]["total_time_ms"] = round((time.time() - start_time) * 1000, 2)
    result["warnings"].append(
        "retrieval_resource_bound: observed candidate set exceeded the safety "
        "bound; refusing to return a potentially-truncated subset"
    )
    if emit_metrics:
        _emit_search_metrics(result)


def hierarchical_search(  # noqa: C901 - unified orchestrator over pipeline branches
    query: Optional[str] = None,
    topic: Optional[str] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    project: Optional[str] = None,
    tags: Optional[List[str]] = None,
    mood: Optional[List[str]] = None,
    people: Optional[List[str]] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    location: Optional[str] = None,
    weather: Optional[str] = None,
    level: int = 3,
    use_index: bool = True,
    semantic: bool = False,
    semantic_weight: float = SEMANTIC_WEIGHT_DEFAULT,
    fts_weight: float = FTS_WEIGHT_DEFAULT,
    # Web-only recall overrides
    semantic_top_k: int = SEMANTIC_TOP_K_DEFAULT,
    semantic_min_similarity: float = SEMANTIC_MIN_SIMILARITY,
    # Phase 1 (#1): the default effective token-match relevance threshold is 0.
    # Neither the FTS layer nor the merge/ranking layer may drop low-relevance
    # token-matches via a dynamic threshold by default. An explicit nonzero
    # value still applies (and is counted) — see keyword_pipeline + coverage.
    fts_min_relevance: int = 0,
    rrf_min_score: float = RRF_MIN_SCORE,
    explain: bool = False,  # Task 2.1: explain mode
    semantic_policy: Literal["hybrid", "fallback"] = "fallback",
    enable_source_tier: bool = False,  # gbrain Phase B: opt-in source-tier boost
    emit_metrics: bool = True,
    use_metadata_cache: bool = True,
    derived_index_only: bool = False,
    entry_kind: Optional[List[str]] = None,
    has_attachments: Optional[bool] = None,
    also: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """
    分层搜索（keyword/entity only；--semantic* 已废弃为空操作）

    Pipeline A: L1 索引过滤 → L2 元数据过滤 → L3 FTS5 内容匹配

    当 level=1 或 level=2 时，按原逻辑提前返回（向后兼容）。
    level=3（默认）运行关键词 + Entity Graph 管道。semantic 参数保留为兼容 no-op。

    ``also`` 是同一问题的其他说法（同义词、口语、别名、另一种语言），由调用方给出；
    它们与原话一起搜索，只增加结果，不替换原话。
    """
    also = [text.strip() for text in also or () if text and text.strip()]
    if also and not (query and query.strip()):
        query, also = also[0], also[1:]
    try:
        entry_kind = normalize_entry_kind_filter(entry_kind)
        has_attachments = normalize_has_attachments_filter(has_attachments)
        expression = _checked_expression(query or "")
    except LifeIndexError as exc:
        return {
            "success": False,
            "error": exc.to_json()["error"],
            "merged_results": [],
            "l1_results": [],
            "l2_results": [],
            "l3_results": [],
            "total_matches": 0,
            "total_found": 0,
            "total_available": 0,
            "has_more": False,
        }
    semantic_noop_requested = _semantic_noop_requested(
        semantic=semantic,
        semantic_policy=semantic_policy,
        semantic_weight=semantic_weight,
    )
    result: Dict[str, Any] = {
        "success": True,
        "query_params": {
            "query": query,
            "topic": topic,
            "year": year,
            "month": month,
            "project": project,
            "tags": tags,
            "mood": mood,
            "people": people,
            "date_from": date_from,
            "date_to": date_to,
            "level": level,
            "semantic": semantic,
            "enable_source_tier": enable_source_tier,
        },
        "l1_results": [],
        "l2_results": [],
        "l3_results": [],
        "semantic_results": [],
        "merged_results": [],
        "total_found": 0,
        "total_matches": 0,
        "total_available": 0,
        "has_more": False,
        "semantic_available": False,
        "performance": {},
        "warnings": [],  # Phase 2C: 降级警告收集
        "entity_hints": [],  # Round 7 Phase 1: structured entity suggestion hints
        "entity_expansion": {"applied": False, "expansions": []},
        # Round 11 Phase 0: query understanding output placeholders
        "search_plan": None,  # Phase 1 implementation: structured query understanding
        "ambiguity": {"has_ambiguity": False, "items": []},  # Phase 2 implementation
        "hints": [],  # Phase 2 implementation: invocation-time hints
        "semantic_policy": semantic_policy,
        "semantic_fallback_used": False,
        "semantic_effective_policy": "deprecated_noop" if semantic_noop_requested else "off",
    }
    if entry_kind:
        result["query_params"]["entry_kind"] = entry_kind
    if has_attachments is not None:
        result["query_params"]["has_attachments"] = has_attachments
    if also:
        result["query_params"]["also"] = also

    # Round 10 T1.2: Expose entity graph status
    from ..lib.entity_graph import check_graph_status
    from ..lib.paths import get_user_data_dir

    graph_path = get_user_data_dir() / "entity_graph.yaml"
    graph_status = check_graph_status(graph_path)
    result["entity_graph_status"] = graph_status
    if graph_status.get("status") == "invalid":
        result["warnings"].append(
            f"entity_graph_invalid: {graph_status.get('error', 'entity graph failed validation')}"
        )
    _search_entities, graph_diagnostics = load_entity_graph_for_search(graph_path)
    for diagnostic in graph_diagnostics:
        if diagnostic.get("code") == "ambiguous_alias":
            owners = ", ".join(str(item) for item in diagnostic.get("entity_ids", []))
            result["warnings"].append(
                f"ambiguous_alias: label={diagnostic.get('label')!r} "
                f"entity_ids=[{owners}] kept literal without cross-entity expansion"
            )

    result["semantic_note"] = (
        "in-tool semantic/vector search is disabled; using keyword + Entity Graph."
    )
    if semantic_noop_requested:
        result["warnings"].append(SEMANTIC_DEPRECATED_NOOP_WARNING)

    # F1: Eval anchor deterministic injection
    # Resolve a single anchor date for all time-dependent subsystems.
    _now = _eval_anchor() or date.today()

    query = expression if query else query
    date_from, date_to = _date_range(date_from, date_to, year, month)
    _user_query = query

    # Round 7 Phase 1: Resolve entity hints before expansion
    entity_hints = resolve_query_entities(query) if query else []
    result["entity_hints"] = entity_hints
    result["entity_expansion"] = _build_entity_expansion_attribution(entity_hints)

    # Round 11 Phase 0→1: Query understanding via preprocessor
    _plan = None
    if query:
        from .query_preprocessor import build_search_plan as _build_plan

        _plan = _build_plan(query, reference_date=_now)
        _plan.entity_hints_used = entity_hints
        _sp_dict = _plan.to_dict()
        _sp_dict["schema_version"] = SEARCH_PLAN_SCHEMA_VERSION
        result["search_plan"] = _sp_dict
        # C1-a/b: Propagate typo-corrected / alias-expanded query into pipeline
        if _plan.normalized_query and _plan.normalized_query != query:
            query = _plan.normalized_query

    # Round 11 Phase 2: Ambiguity detection + hints
    if _plan is not None:
        from .ambiguity_detector import detect_ambiguity as _detect_amb
        from .hints_builder import build_hints as _build_hints

        _ambiguity = _detect_amb(_plan, query or "", entity_hints)
        result["ambiguity"] = _ambiguity.to_dict()
        _hints = _build_hints(_plan, _ambiguity)
        result["hints"] = [h.to_dict() for h in _hints]

    # Known names are extra evidence, never a condition: the other names of a
    # recognised person or place are searched next to the user's own words.
    # Only a query with its own operators is rewritten in place, because there a
    # name has to keep its position in the expression.
    _other_names: list[str] = []
    if query and _has_explicit_fts_operator(query):
        expanded_query = expand_query_with_entity_graph(query)
        if expanded_query != query:
            result["query_params"]["expanded_query"] = expanded_query
            query = expanded_query
    elif query:
        _other_names = [
            str(term) for hint in entity_hints for term in hint.get("expansion_terms") or []
        ]
        if result["entity_expansion"]["applied"]:
            result["query_params"]["expanded_query"] = " OR ".join(
                dict.fromkeys([query, *map(_quote_fts_literal, _other_names)])
            )

    start_time = time.time()

    # Round 12 Phase 3: Unified freshness guard + pending consumption.
    # Freshness is decided by per-fragment (mtime, size) signatures (one
    # read-only directory scan + two indexed DB reads), never by timestamps or
    # manifest row counts. A non-empty pending queue always repairs.
    from ..lib.pending_writes import (
        ack_pending as _ack_pending,
        has_pending as _has_pending,
        get_pending_generations as _get_pending_generations,
    )
    from ..lib.index_freshness import check_full_freshness as _check_full_freshness
    from ..lib.paths import get_user_data_dir as _get_user_data_dir

    _index_dir = _get_user_data_dir() / ".index"
    # Verdict forwarded to the L3 fallback gate. It is only known after the
    # read-only signature check (preflight or the check run again after a
    # repair build); a test-double report without a real signature check
    # leaves it None.
    _index_fallback_verdict: bool | None = None

    def _refresh_fallback_verdict() -> None:
        """Re-run the read-only signature check; never trust a build result."""
        nonlocal _index_fallback_verdict
        try:
            _post_build = _check_full_freshness(_index_dir)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Post-repair signature check failed: %s", exc)
            _index_fallback_verdict = False
            return
        if getattr(_post_build, "signature_checked", False):
            # A path still queued has a row the write-through could not
            # refresh; its signature may match all the same, so the queue
            # must be empty too.
            _index_fallback_verdict = _post_build.fts_fresh and not _has_pending()

    # Step 1: If pending writes, trigger build and acknowledge the snapshot
    if _has_pending():
        result["index_status"] = {
            "pending_before_search": True,
            "auto_updated": False,
            "pending_consumed": False,
        }
        try:
            from ..build_index import build_all as _build_all

            logger.info("Pending writes detected, triggering incremental index update")
            # Snapshot with generations: only a path whose generation is
            # still the one read and whose file was actually repaired may
            # leave the queue. A path re-queued during the build keeps its
            # newer generation and survives for the next search.
            _pending_snapshot = _get_pending_generations()
            build_kwargs: dict[str, Any] = {"incremental": True, "fts_only": True}
            if derived_index_only:
                build_kwargs["derived_index_only"] = True
            build_result = _build_all(**build_kwargs)
            build_success = (
                build_result.get("success", True) if isinstance(build_result, dict) else True
            )
            if build_success:
                _fts_result = build_result.get("fts") if isinstance(build_result, dict) else None
                _repaired = (
                    _fts_result.get("pending_repaired") if isinstance(_fts_result, dict) else None
                )
                # D6: a build result without a repaired list acknowledges
                # nothing; there is no permissive "trust the scan" mode.
                _ack_pending(
                    _pending_snapshot,
                    only=_repaired if isinstance(_repaired, list) else [],
                )
                _queue_empty = not _has_pending()
                result["pending_consumed"] = _queue_empty
                result["index_status"]["auto_updated"] = True
                result["index_status"]["pending_consumed"] = _queue_empty
            else:
                error = _index_update_failure_reason(build_result)
                logger.warning("Pending index update returned unsuccessful: %s", error)
                result["warnings"].append(f"pending_index_update_failed: {error}")
                result["pending_consumed"] = False
        except Exception as exc:
            logger.warning("Pending index update failed, continuing with stale index: %s", exc)
            result["warnings"].append(f"pending_index_update_failed: {exc}")
            result["pending_consumed"] = False
        finally:
            # D2: the L3 fallback verdict always comes from the read-only
            # signature check run again after the build, never from the
            # build's own success flag.
            _refresh_fallback_verdict()
    else:
        # Step 2: signature check (read-only) + repair only when not current
        _freshness = _check_full_freshness(_index_dir)
        result["index_status"] = {
            "freshness": _freshness.to_dict(),
        }
        if getattr(_freshness, "signature_checked", False):
            _index_fallback_verdict = _freshness.fts_fresh
        if not _freshness.overall_fresh:
            for issue in _freshness.issues:
                result["warnings"].append(f"index_stale: {issue}")
            try:
                from ..build_index import build_all as _build_all

                logger.info(
                    "Index stale, triggering incremental update: %s",
                    ", ".join(_freshness.issues),
                )
                build_kwargs = {"incremental": True, "fts_only": True}
                if derived_index_only:
                    build_kwargs["derived_index_only"] = True
                build_result = _build_all(**build_kwargs)
                build_success = (
                    build_result.get("success", True) if isinstance(build_result, dict) else True
                )
                if build_success:
                    result.setdefault("index_status", {})["auto_updated"] = True
                else:
                    # A structured failure (e.g. LockTimeout error envelope with
                    # success=false) is NOT a self-healed index: keep
                    # auto_updated=false so the retrieval stays honestly
                    # partial (index_not_fresh) and record a stable warning.
                    failure = _index_update_failure_reason(build_result)
                    logger.warning("Auto index update returned unsuccessful: %s", failure)
                    result.setdefault("index_status", {})["auto_updated"] = False
                    result["warnings"].append(f"index_update_failed: {failure}")
            except Exception as exc:
                logger.warning("Auto index update failed: %s", exc)
                result.setdefault("index_status", {})["auto_updated"] = False
            finally:
                _refresh_fallback_verdict()

    # D4: record what the read-only signature check already proved. ``None``
    # means no real signature check ran (e.g. a test-double report), so the key
    # stays absent and coverage keeps its previous behaviour. ``false`` means
    # the index was still not current after any repair — a completed build does
    # not make the retrieval complete.
    if _index_fallback_verdict is not None:
        result.setdefault("index_status", {})["signature_current"] = _index_fallback_verdict

    # A time expression inside the question is a guess about the user's intent
    # ("第一天上学" is not a date), so it ranks entries of that time higher and
    # hides nothing (CHARTER §1.11). Only explicit date arguments filter.
    _time_range: dict[str, str] | None = None
    if _user_query and not date_from and not date_to:
        if _plan and _plan.date_range:
            _time_range = _date_range_dict_from_plan(_plan)
            _matched_span = _plan.date_range.source
        else:
            from ..lib.time_parser import parse_time_expression

            _time_hint = parse_time_expression(_user_query, now=_now)
            if _time_hint:
                _time_range = {
                    "since": _time_hint.date_range.start.isoformat(),
                    "until": _time_hint.date_range.end.isoformat(),
                }
                _matched_span = _time_hint.matched_span
    if _time_range:
        result["time_parsed"] = {
            "matched_span": _matched_span,
            "date_from": _time_range.get("since"),
            "date_to": _time_range.get("until"),
            "applied_as": "ranking",
        }

    # ── Level 1: 索引层（向后兼容，提前返回） ──
    if level == 1:
        l1_candidates = (
            build_l0_candidate_set(
                year=year,
                month=month,
                topic=topic,
                project=project,
                tags=tags,
                people=people,
                mood=mood,
                location=location,
                weather=weather,
                date_from=date_from,
                date_to=date_to,
                use_metadata_cache=use_metadata_cache,
                entry_kind=entry_kind,
                has_attachments=has_attachments,
            )
            if has_attachments is not None or entry_kind
            else None
        )
        level_1_result = _search_level_1(
            result=result,
            topic=topic,
            project=project,
            tags=tags,
            start_time=start_time,
            candidate_paths=l1_candidates,
        )
        if explain:
            level_1_result["diagnostics"] = _build_search_diagnostics(level_1_result)
        if emit_metrics:
            _emit_search_metrics(level_1_result)
        return level_1_result

    # ── Level 2: 索引 + 元数据（向后兼容，提前返回） ──
    if level == 2:
        level_2_result = _search_level_2(
            result=result,
            query=query,
            topic=topic,
            project=project,
            tags=tags,
            mood=mood,
            people=people,
            date_from=date_from,
            date_to=date_to,
            location=location,
            weather=weather,
            start_time=start_time,
            use_metadata_cache=use_metadata_cache,
            entry_kind=entry_kind,
            has_attachments=has_attachments,
        )
        if explain:
            level_2_result["diagnostics"] = _build_search_diagnostics(level_2_result)
        if emit_metrics:
            _emit_search_metrics(level_2_result)
        return level_2_result

    candidate_paths = build_l0_candidate_set(
        year=year,
        month=month,
        topic=topic,
        project=project,
        tags=tags,
        people=people,
        mood=mood,
        location=location,
        weather=weather,
        date_from=date_from,
        date_to=date_to,
        use_metadata_cache=use_metadata_cache,
        entry_kind=entry_kind,
        has_attachments=has_attachments,
    )

    # ── Level 3: 全文检索（keyword/entity only） ──
    # Phase 1 (#6): a high-cardinality / resource-bound failure inside the
    # retrieval pipeline raises a structured LifeIndexError. Fail CLOSED — surface
    # it via the standard error envelope (success=false, E0301) instead of
    # returning a truncated subset or letting a bare exception escape.
    try:
        (
            l1_results,
            l2_results,
            l3_results,
            l2_truncated,
            l2_total_available,
            kw_perf,
        ) = run_keyword_pipeline(
            query=query,
            topic=topic,
            project=project,
            tags=tags,
            mood=mood,
            people=people,
            date_from=date_from,
            date_to=date_to,
            location=location,
            weather=weather,
            use_index=use_index,
            fts_min_relevance=fts_min_relevance,
            candidate_paths=candidate_paths,
            fallback_query=_user_query if _user_query != query else None,
            also_terms=_other_names,
            wordings=also,
            use_metadata_cache=use_metadata_cache,
            index_signature_current=_index_fallback_verdict,
            entry_kind=entry_kind,
            has_attachments=has_attachments,
        )

        # R1-Prep: Structured metadata retrieval (shared helper)
        _augment_with_structured_metadata(
            l2_results,
            candidate_paths,
            _plan,
            _time_range,
            result,
            use_metadata_cache=use_metadata_cache,
        )

        l1_results = _filter_results_by_candidates(l1_results, candidate_paths)
        l2_results = _filter_results_by_candidates(l2_results, candidate_paths)
        l3_results = _filter_results_by_candidates(l3_results, candidate_paths)

        result["l1_results"] = l1_results
        result["l2_results"] = l2_results
        result["l3_results"] = l3_results
        result["semantic_results"] = []
        result["semantic_available"] = False
        if l2_truncated:
            result["l2_truncated"] = True
            result["l2_total_available"] = l2_total_available
        result["performance"].update(kw_perf)
        if kw_perf.get("fts_error"):
            result["warnings"].append(
                "fts_query_error: FTS query failed; results may rely on content fallback"
            )

        result["merged_results"] = merge_and_rank_results(
            l1_results,
            l2_results,
            l3_results,
            query,
            min_score=fts_min_relevance,
            explain=explain,
            date_range=_time_range,
            date_range_first=_asks_for_one_day(_plan),
            enable_source_tier=enable_source_tier,
            relation_context="cache" if use_metadata_cache else "source",
        )

        _finalize_level3_results(result, query, start_time, explain, emit_metrics=emit_metrics)
    except LifeIndexError as exc:
        _finalize_fail_closed(result, exc, start_time, emit_metrics=emit_metrics)

    return result
