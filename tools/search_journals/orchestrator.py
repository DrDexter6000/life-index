#!/usr/bin/env python3
"""Deterministic smart-search orchestration over keyword and entity retrieval.

Host agents and Skills own planning, filtering, interpretation, and synthesis.
This module only builds a bounded, provider-free evidence scaffold.

Phase 2A: the smart-search response consumes each search child's
``retrieval_coverage.v1`` as the only completeness authority and scopes its own
top-level ``retrieval_coverage`` to the delivered window. A partial window
carries an executable ``next_offset`` continuation cursor (public
``search(..., offset=...)`` / CLI ``--offset``). Revision 4 semantics: legacy
``has_more`` / ``total_*`` fields are compatibility projections of the coverage
object — ``has_more`` only means a mechanical next page
(``next_offset is not None``); completeness is governed solely by
``retrieval_coverage.status`` / ``partial_reasons`` (closed vocabulary in
``coverage.py``). A child that fails, or answers without a valid coverage
authority, fails closed via ``child_failed`` plus a safe warning carrying no
user query or journal content.
"""

from __future__ import annotations

import inspect
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Sequence, TypedDict, cast

from ..lib.search_constants import ORCHESTRATOR_MAX_CANDIDATES
from ..lib.planner_types import (
    QueryPlan,
    StageRecord,
    build_planner_record_from_stages,
    merge_planner_into_search_plan,
)
from .coverage import (
    REASON_CHILD_FAILED,
    REASON_INDEX_NOT_FRESH,
    REASON_QUERY_TOO_LONG,
    REASON_SOURCE_CAP,
    REASON_THRESHOLD_EXCLUDED,
    REASON_UNREAD_PAGE,
    SCHEMA_VERSION as COVERAGE_SCHEMA_VERSION,
    build_retrieval_coverage,
    project_legacy_from_coverage,
)
from .overview import build_overview, searched_wordings

# The closed Revision 4 partial-reason vocabulary, built from the centralized
# ``coverage.py`` constants — an authority object may carry no other reason.
_CLOSED_PARTIAL_REASONS = frozenset(
    {
        REASON_UNREAD_PAGE,
        REASON_THRESHOLD_EXCLUDED,
        REASON_SOURCE_CAP,
        REASON_INDEX_NOT_FRESH,
        REASON_QUERY_TOO_LONG,
        REASON_CHILD_FAILED,
    }
)

_SUBQUERY_FAILED_WARNING = (
    "subquery_failed: 1 sub-query returned a failure envelope; the result set "
    "is partial and total_available is an observed lower bound."
)
_SUBQUERY_COVERAGE_MISSING_WARNING = (
    "subquery_coverage_missing: 1 sub-query returned no valid "
    "retrieval_coverage.v1; completeness cannot be proven and total_available "
    "is an observed lower bound."
)

_search_fn = None
logger = logging.getLogger(__name__)


def _is_nonnegative_int(value: Any) -> bool:
    """An actual int (bool excluded) that is not negative."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_authority_coverage(value: Any) -> bool:
    """True when ``value`` is a well-formed ``retrieval_coverage.v1`` object.

    The public strongly-typed contract: every required field present with its
    documented type (``observed_total`` / ``returned`` / ``next_offset`` are
    nonnegative ints, bool excluded; ``next_offset`` may be null), the closed
    Revision 4 partial-reason vocabulary, string-only ``limits_applied``, no
    ``returned`` above ``observed_total``, and a ``status`` matching the
    completeness invariant in BOTH directions — ``complete`` iff
    ``returned == observed_total``, ``next_offset`` is null, and both
    ``partial_reasons`` and ``limits_applied`` are empty; any other shape must
    say ``partial``. Unknown additive keys are tolerated; anything else is not
    an authority and the child fails closed via ``child_failed``.
    """
    if not isinstance(value, dict):
        return False
    if value.get("schema_version") != COVERAGE_SCHEMA_VERSION:
        return False
    if value.get("status") not in {"complete", "partial"}:
        return False
    required_fields = (
        "observed_total",
        "returned",
        "next_offset",
        "partial_reasons",
        "limits_applied",
    )
    if any(field not in value for field in required_fields):
        return False

    observed_total = value["observed_total"]
    returned = value["returned"]
    next_offset = value["next_offset"]
    reasons = value["partial_reasons"]
    limits = value["limits_applied"]

    if not _is_nonnegative_int(observed_total) or not _is_nonnegative_int(returned):
        return False
    if next_offset is not None and not _is_nonnegative_int(next_offset):
        return False
    if not isinstance(reasons, list):
        return False
    if any(reason not in _CLOSED_PARTIAL_REASONS for reason in reasons):
        return False
    if not isinstance(limits, list):
        return False
    if any(not isinstance(limit, str) for limit in limits):
        return False

    # A response cannot return more than it observed.
    if returned > observed_total:
        return False
    # Two-way iff (public contract): the completeness invariant derives the
    # only truthful status, so a hand-made claim in either direction — a
    # 'complete' with a remainder, or a 'partial' that proves completeness —
    # is self-inconsistent and not an authority.
    expected_complete = (
        returned == observed_total and next_offset is None and not reasons and not limits
    )
    return bool(value["status"] == ("complete" if expected_complete else "partial"))


def _get_search_fn() -> Any:
    """Lazy-load hierarchical_search to allow focused test substitution."""
    global _search_fn
    if _search_fn is None:
        from .core import hierarchical_search

        _search_fn = hierarchical_search
    return _search_fn


@dataclass
class SmartSearchResult:
    """Structured output for the smart-search command."""

    success: bool = True
    query: str = ""
    rewritten_query: str = ""
    filtered_results: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    citations: list[str] = field(default_factory=list)
    agent_decisions: list[dict[str, Any]] = field(default_factory=list)
    agent_unavailable: bool = True
    performance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "query": self.query,
            "rewritten_query": self.rewritten_query,
            "filtered_results": self.filtered_results,
            "summary": self.summary,
            "citations": self.citations,
            "agent_decisions": self.agent_decisions,
            "agent_unavailable": self.agent_unavailable,
            "performance": self.performance,
        }


class _RewrittenPlan(TypedDict, total=False):
    query: str
    also: list[str]
    rewritten_query: str
    names_a_time: bool


class _SearchExecution(TypedDict):
    raw_results: dict[str, Any]
    candidates: list[dict[str, Any]]
    total_available: int
    strategy: str
    retrieval_coverage: dict[str, Any]
    overview: dict[str, Any]


@dataclass(frozen=True)
class _EvidenceBuild:
    data: dict[str, Any] | None = None
    elapsed_ms: float = 0.0
    error: str | None = None


def _build_agent_instructions(mode: str) -> dict[str, Any]:
    """Build deterministic instructions for the calling host agent."""
    return {
        "schema_version": "smart_search.agent_instructions.v1",
        "role": "calling_agent",
        "mode": mode,
        "steps": [
            (
                "Read overview first: how many entries match, how fully, in which years. "
                "One page is not the whole answer; next_offset fetches the next one."
            ),
            "Use filtered_results as bounded evidence; do not cite outside returned results.",
            (
                "Not found yet: search again with the user's own words plus other wordings "
                "(--also: synonyms, colloquial names, another language)."
            ),
            (
                "Stop when a round brings nothing new, at most after three rounds. Then say "
                "which wordings were tried and ask the user; never invent evidence."
            ),
        ],
    }


def _build_answer_scaffold(query: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    """Build provider-free response guidance for host-agent consumers."""
    return {
        "schema_version": "smart_search.answer_scaffold.v1",
        "query": query,
        "citation_policy": "cite_only_returned_results",
        "result_count": len(results),
        "suggested_response_shape": {
            "summary": "brief evidence-backed answer",
            "citations": "file/date references from filtered_results",
            "limitations": "explicitly name missing evidence or low recall",
        },
    }


class SmartSearchOrchestrator:
    """Build a deterministic smart-search scaffold."""

    def rewrite_query(self, query: str, also: Sequence[str] = ()) -> _RewrittenPlan:
        """Describe how the question is understood; it is searched as asked."""
        from .query_preprocessor import build_search_plan

        plan = build_search_plan(query)
        return {
            "query": query,
            "also": list(also),
            "rewritten_query": plan.expanded_query or plan.normalized_query or query,
            "names_a_time": plan.date_range is not None,
        }

    @staticmethod
    def _child_accepts_offset(search_fn: Any) -> bool:
        """Whether the retrieval backend can apply a continuation offset itself.

        The production backend (``hierarchical_search``) returns the full
        admitted set and takes no ``offset``; the smart-search layer then
        applies the window itself. Only a backend that declares an explicit
        ``offset`` parameter receives the cursor directly — a ``**kwargs``
        sink is not proof that the backend pages, so it never triggers
        forwarding.
        """
        try:
            parameters = inspect.signature(search_fn).parameters
        except (TypeError, ValueError):
            return False
        param = parameters.get("offset")
        return param is not None and param.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        )

    @staticmethod
    def _consume_child_coverage(
        result: dict[str, Any],
        child_items: list[dict[str, Any]],
    ) -> tuple[list[str], list[str], int, bool, bool]:
        """Consume one child retrieval's completeness signals.

        The child's ``retrieval_coverage.v1`` is the only completeness
        authority: its ``partial_reasons`` / ``limits_applied`` propagate and
        its ``observed_total`` names the admitted set. A child that fails, or
        answers without a valid coverage authority, fails closed for
        completeness via the closed-vocabulary ``child_failed`` reason —
        legacy ``has_more`` / ``total_*`` projections are compatibility inputs
        that can never prove completeness.

        Returns ``(partial_reasons, limits_applied, observed_total,
        failed_envelope, authority_missing)``.
        """
        reasons: list[str] = []
        applied: list[str] = []
        failed_envelope = result.get("success") is False
        if failed_envelope:
            reasons.append(REASON_CHILD_FAILED)

        coverage = result.get("retrieval_coverage")
        if _is_authority_coverage(coverage):
            # ``_is_authority_coverage`` proved the dict shape; ``cast`` only
            # narrows the type and is a runtime no-op.
            authority = cast(dict[str, Any], coverage)
            observed_total = int(authority.get("observed_total", len(child_items)) or 0)
            for reason in authority.get("partial_reasons") or []:
                value = str(reason)
                if value and value not in reasons:
                    reasons.append(value)
            applied = [str(limit) for limit in authority.get("limits_applied") or []]
            return reasons, applied, observed_total, failed_envelope, False

        # Missing/invalid authority: completeness cannot be proven, so fail
        # closed via ``child_failed`` (Revision 4 closed vocabulary — no
        # invented reason) and derive only conservative legacy signals.
        if REASON_CHILD_FAILED not in reasons:
            reasons.append(REASON_CHILD_FAILED)
        observed_total = int(result.get("total_available", 0) or 0)
        if observed_total <= 0:
            observed_total = int(result.get("total_matches", 0) or 0)
        if observed_total <= 0:
            observed_total = len(child_items)
        if bool(result.get("has_more", False)) or observed_total > len(child_items):
            if REASON_UNREAD_PAGE not in reasons:
                reasons.append(REASON_UNREAD_PAGE)
        return reasons, applied, observed_total, failed_envelope, True

    @staticmethod
    def _build_window_coverage(
        *,
        observed_total: int,
        returned: int,
        offset: int,
        reasons: list[str],
        limits: list[str],
    ) -> dict[str, Any]:
        """Build the smart-search window coverage from consumed child signals.

        The delivered window carries at most ``ORCHESTRATOR_MAX_CANDIDATES``
        items. A window that truly bound the response (the offset alone did
        not) is recorded as ``result_limit:<n>``, mirroring the search
        presentation-layer convention.
        """
        applied = list(limits)
        if offset + ORCHESTRATOR_MAX_CANDIDATES < observed_total:
            applied.append(f"result_limit:{ORCHESTRATOR_MAX_CANDIDATES}")
        return build_retrieval_coverage(
            observed_total=observed_total,
            returned=returned,
            offset=offset,
            partial_reasons=reasons,
            limits_applied=applied,
        )

    def execute_search(self, rewritten: _RewrittenPlan, offset: int = 0) -> _SearchExecution:
        """Ask the one search engine the whole question and deliver one window of it.

        ``offset`` is the public continuation cursor: the delivered window is
        ``[offset, offset + ORCHESTRATOR_MAX_CANDIDATES)`` of the same
        deterministic ranked list, so pages neither repeat nor omit candidates
        while the corpus is unchanged. The response always carries the
        ``retrieval_coverage`` authority scoped to that window.
        """
        search_fn = _get_search_fn()
        child_kwargs: dict[str, Any] = {}
        if rewritten.get("also"):
            child_kwargs["also"] = rewritten["also"]
        forwarded_offset = offset > 0 and self._child_accepts_offset(search_fn)
        if forwarded_offset:
            child_kwargs["offset"] = offset
        result = search_fn(query=rewritten["query"], **child_kwargs)
        child_items = result.get("merged_results", [])
        reasons, applied, observed_total, failed, authority_missing = self._consume_child_coverage(
            result, child_items
        )
        warnings = [str(warning) for warning in result.get("warnings", []) if warning]
        if failed:
            warnings.append(_SUBQUERY_FAILED_WARNING)
        elif authority_missing:
            warnings.append(_SUBQUERY_COVERAGE_MISSING_WARNING)
        # A backend that takes the offset has already applied the window itself.
        start = 0 if forwarded_offset else offset
        window = child_items[start : start + ORCHESTRATOR_MAX_CANDIDATES]
        coverage = self._build_window_coverage(
            observed_total=observed_total,
            returned=len(window),
            offset=offset,
            reasons=reasons,
            limits=applied,
        )
        raw_results = {
            "query_params": {"query": rewritten["query"]},
            **result,
            "merged_results": window,
            "warnings": warnings,
            "retrieval_coverage": coverage,
            # Revision 4: legacy compatibility fields are projections of the
            # coverage authority — has_more only means a mechanical next page.
            **project_legacy_from_coverage(coverage),
        }
        return {
            "raw_results": raw_results,
            "candidates": window,
            "total_available": observed_total,
            "strategy": "keyword_temporal" if rewritten.get("names_a_time") else "keyword_only",
            "retrieval_coverage": coverage,
            "overview": build_overview(
                child_items,
                coverage,
                offset=offset,
                performance=result.get("performance"),
                wordings=searched_wordings(result),
            ),
        }

    @staticmethod
    def _try_aggregate(query: str) -> dict[str, Any] | None:
        """Return a deterministic aggregate result or fall back to search."""
        from .aggregate_router import try_route_aggregate

        aggregate_route = try_route_aggregate(query)
        if aggregate_route is None:
            return None
        try:
            from tools.aggregate.core import run_aggregate

            return run_aggregate(
                range_str=aggregate_route.range_str,
                unit=aggregate_route.unit,
                predicate=aggregate_route.predicate,
                query=aggregate_route.query,
            )
        except Exception as exc:
            logger.warning("[Orchestrator] Aggregate delegation failed: %s", exc)
            return None

    @staticmethod
    def _build_aggregate_envelope(
        query: str,
        aggregate_result: dict[str, Any],
        start_time: float,
    ) -> dict[str, Any]:
        """Build the stable smart-search envelope for aggregate delegation."""
        result = SmartSearchResult(
            query=query,
            rewritten_query=query,
            performance={
                "total_time_ms": round((time.time() - start_time) * 1000, 2),
                "rewrite_time_ms": 0,
                "filter_time_ms": 0,
                "search_time_ms": 0,
                "total_available": 0,
            },
        ).to_dict()
        result["smart_search_mode"] = "deterministic_aggregate"
        result["agent_instructions"] = _build_agent_instructions(result["smart_search_mode"])
        result["answer_scaffold"] = _build_answer_scaffold(query, [])
        result["query_plan"] = QueryPlan(
            raw_query=query,
            expanded_query=query,
            sub_queries=[query],
            strategy="deterministic_aggregate",
            fallback_decision=False,
        ).to_dict()
        result["aggregate_result"] = aggregate_result
        return result

    @staticmethod
    def _build_evidence(
        query: str,
        rewritten: _RewrittenPlan,
        search_result: _SearchExecution,
    ) -> _EvidenceBuild:
        """Build evidence best-effort without affecting search success."""
        from tools.evidence.adapter import extract_evidence_from_orchestrator

        evidence_started = time.time()
        try:
            evidence_pack = extract_evidence_from_orchestrator(
                search_result["raw_results"],
                smart_result={
                    "rewritten_query": rewritten.get("rewritten_query"),
                    "original_query": query,
                },
            )
            evidence_data = evidence_pack.to_dict()
            rewritten_query = evidence_data.pop("rewritten_query", None)
            if rewritten_query:
                evidence_data.setdefault("query_context", {})["rewritten_query"] = rewritten_query
            return _EvidenceBuild(
                data=evidence_data,
                elapsed_ms=(time.time() - evidence_started) * 1000,
            )
        except Exception as exc:
            logger.warning("[Orchestrator] Evidence build failed: %s", exc)
            return _EvidenceBuild(
                elapsed_ms=(time.time() - evidence_started) * 1000,
                error=str(exc),
            )

    @staticmethod
    def _build_search_envelope(
        query: str,
        rewritten: _RewrittenPlan,
        search_result: _SearchExecution,
        planner_stages: list[StageRecord],
        evidence: _EvidenceBuild,
        *,
        include_evidence: bool,
        start_time: float,
    ) -> dict[str, Any]:
        """Assemble planner provenance, performance, evidence, and stable fields."""
        candidates = search_result["candidates"]
        from .__main__ import _attach_entry_kind

        _attach_entry_kind({"merged_results": candidates})
        planner_record = build_planner_record_from_stages(planner_stages)
        evidence_data = evidence.data
        if evidence_data is not None:
            query_context = evidence_data.setdefault("query_context", {})
            existing_plan = query_context.get("search_plan")
            query_context["search_plan"] = merge_planner_into_search_plan(
                existing_plan,
                planner_record,
            )

        result = SmartSearchResult(
            query=query,
            rewritten_query=rewritten.get("rewritten_query", query),
            filtered_results=candidates,
            performance={
                "total_time_ms": round((time.time() - start_time) * 1000, 2),
                "rewrite_time_ms": 0,
                "filter_time_ms": 0,
                "search_time_ms": search_result["raw_results"]
                .get("performance", {})
                .get("total_time_ms", 0),
                "total_available": search_result["total_available"],
            },
        ).to_dict()
        raw_fallback = search_result["raw_results"].get("semantic_fallback_used")
        if raw_fallback is not None:
            result["semantic_fallback_used"] = bool(raw_fallback)
        result["smart_search_mode"] = "deterministic_scaffold"
        result["agent_instructions"] = _build_agent_instructions(result["smart_search_mode"])
        result["answer_scaffold"] = _build_answer_scaffold(query, candidates)
        result["query_plan"] = QueryPlan(
            raw_query=query,
            expanded_query=rewritten.get("rewritten_query"),
            sub_queries=[query, *rewritten.get("also", [])],
            strategy=search_result.get("strategy", "keyword_only"),
            fallback_decision=False,
        ).to_dict()
        # Phase 2A: the smart-search window coverage is the additive public
        # completeness authority for this response.
        result["retrieval_coverage"] = search_result["retrieval_coverage"]
        if evidence_data is not None:
            result["performance"]["evidence_build_ms"] = round(evidence.elapsed_ms, 2)
            result["evidence_pack"] = evidence_data
        elif include_evidence:
            result["performance"]["evidence_build_ms"] = round(evidence.elapsed_ms, 2)
            result["performance"]["evidence_error"] = evidence.error
        # Ahead of the results: a host may cut a long output.
        return {"success": result["success"], "overview": search_result["overview"], **result}

    def search(
        self,
        query: str,
        *,
        include_evidence: bool = False,
        synthesize: bool = False,
        offset: int = 0,
        also: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Execute deterministic smart-search; ``synthesize`` is a compatibility no-op.

        ``also`` holds other wordings of the same question from the host agent.
        They are searched together with ``query`` and never replace it.

        ``offset`` is the public continuation cursor: pass the previous
        response's ``retrieval_coverage.next_offset`` to fetch the next window
        of the same deterministic query/filter/date semantics. The tool holds
        no snapshot between pages; each page recomputes against the current
        admitted set and stays honest about it.
        """
        offset = int(offset)
        if offset < 0:
            raise ValueError("smart-search continuation offset must be non-negative")
        start_time = time.time()
        aggregate_result = self._try_aggregate(query)
        if aggregate_result is not None:
            return self._build_aggregate_envelope(query, aggregate_result, start_time)

        rewritten = self.rewrite_query(query, also)
        planner_stages = [
            StageRecord(
                name="rewrite",
                status="success",
                latency_ms=0.0,
                parameters={"deterministic": True},
            )
        ]
        search_started = time.time()
        search_result = self.execute_search(rewritten, offset=offset)
        candidates = search_result["candidates"]
        planner_stages.append(
            StageRecord(
                name="search",
                status="success",
                latency_ms=round((time.time() - search_started) * 1000, 2),
                parameters={
                    "total_available": search_result["total_available"],
                    "candidates_returned": len(candidates),
                },
            )
        )
        evidence = (
            self._build_evidence(query, rewritten, search_result)
            if include_evidence
            else _EvidenceBuild()
        )
        if include_evidence:
            planner_stages.append(
                StageRecord(
                    name="evidence",
                    status="success" if evidence.data is not None else "failed",
                    latency_ms=round(evidence.elapsed_ms, 2),
                )
            )
        planner_stages.append(
            StageRecord(
                name="filter",
                status="success" if candidates else "skipped",
                latency_ms=0.0,
                parameters={"input_candidates": len(candidates)},
            )
        )
        return self._build_search_envelope(
            query,
            rewritten,
            search_result,
            planner_stages,
            evidence,
            include_evidence=include_evidence,
            start_time=start_time,
        )
