"""Single authority for the approved Host Agent capability surface.

This registry is intentionally closed.  Transports may project these methods,
but cannot add methods, schemas, or side-effect authority of their own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Literal, TypeAlias


class OperationClass(str, Enum):
    """The operation classes admitted for this closed channel."""

    READ = "read"
    WRITE = "write"


class DerivedStateEffect(str, Enum):
    """Explicitly bounded derived-state effects of a capability."""

    NONE = "none"
    INDEX_REFRESH = "index_refresh"


@dataclass(frozen=True)
class HealthParams:
    """The canonical health operation has no channel parameters."""


@dataclass(frozen=True)
class JournalGetParams:
    """One canonical journal selector: a relative path or a durable entry id."""

    path: str | None = field(
        default=None,
        metadata={"description": "Canonical journal relative path under Journals/."},
    )
    id: str | None = field(
        default=None,
        metadata={
            "description": (
                "Durable entry id: the `id` field of journal get/list output (32"
                " lowercase hex characters). A value starting with `Journals/` is"
                " treated as a relative path."
            )
        },
    )


@dataclass(frozen=True)
class SearchParams:
    """Typed, deterministic query inputs accepted by the channel search method."""

    query: str | None = field(
        default=None,
        metadata={
            "description": (
                "The user's question or words, as they said them. Omit query when "
                "enumerating all entries matching a filter such as has_attachments=true "
                "(passing query combines with filters via AND)."
            )
        },
    )
    also: tuple[str, ...] | None = field(
        default=None,
        metadata={
            "description": (
                "Other wordings of the same question (synonyms, colloquial names, "
                "another language). Searched together with query; they only add results."
            )
        },
    )
    topic: str | None = field(default=None, metadata={"description": "Topic filter."})
    project: str | None = field(default=None, metadata={"description": "Project filter."})
    tags: tuple[str, ...] | None = field(
        default=None,
        metadata={"description": "Tag filters."},
    )
    mood: tuple[str, ...] | None = field(
        default=None,
        metadata={"description": "Mood filters."},
    )
    people: tuple[str, ...] | None = field(
        default=None,
        metadata={"description": "People filters."},
    )
    date_from: str | None = field(
        default=None,
        metadata={"description": "Inclusive YYYY-MM-DD start."},
    )
    date_to: str | None = field(default=None, metadata={"description": "Inclusive YYYY-MM-DD end."})
    location: str | None = field(default=None, metadata={"description": "Location filter."})
    weather: str | None = field(default=None, metadata={"description": "Weather filter."})
    has_attachments: Literal[True] | None = field(
        default=None,
        metadata={
            "description": (
                "When true, return only entries that declare at least one local "
                "archive attachment (frontmatter or original body). Omit or pass null "
                "to search all entries (false is rejected). Omit query to list all "
                "entries with attachments."
            )
        },
    )
    year: int | None = field(default=None, metadata={"description": "L0 year prefilter."})
    month: int | None = field(default=None, metadata={"description": "L0 month prefilter."})
    level: Literal[1, 2, 3] = field(default=3, metadata={"description": "Search level."})
    use_index: bool = field(
        default=True,
        metadata={"description": "Use the FTS index when available."},
    )
    semantic: bool = field(
        default=False,
        metadata={"description": "Deprecated compatibility no-op."},
    )
    semantic_weight: float = field(
        default=1.0,
        metadata={"description": "Deprecated compatibility no-op."},
    )
    fts_weight: float = field(
        default=1.0,
        metadata={"description": "Deprecated compatibility no-op."},
    )
    explain: bool = field(
        default=False,
        metadata={"description": "Include deterministic diagnostics."},
    )
    semantic_policy: Literal["fallback", "hybrid"] = field(
        default="fallback",
        metadata={"description": "Deprecated compatibility no-op policy."},
    )
    enable_source_tier: bool = field(
        default=False,
        metadata={"description": "Enable the existing deterministic source-tier boost."},
    )
    limit: int = field(
        default=20,
        metadata={"description": "Page size; zero returns all matches."},
    )
    offset: int = field(default=0, metadata={"description": "Zero-based result offset."})
    compact: bool = field(
        default=False,
        metadata={
            "description": (
                "Return a slim single-array result projection without "
                "duplicating L2/L3 arrays or full metadata blobs."
            )
        },
    )


@dataclass(frozen=True)
class AttachmentInspectParams:
    """Typed read-only inputs accepted by the channel attachment.inspect method."""

    paths: tuple[str, ...] = field(
        metadata={
            "description": (
                "One or more archived attachment refs (attachments/...), local "
                "file paths, or local directory paths inspected non-recursively."
            )
        },
    )
    limit: int = field(
        default=50,
        metadata={
            "description": (
                "Batch-mode cap: maximum number of files to inspect (positive "
                "integer, default 50); extra candidates are counted, not inspected."
            )
        },
    )


@dataclass(frozen=True)
class FragmentAddParams:
    """Typed inputs accepted by the channel fragment.add method.

    Mirrors the canonical ``fragment add`` payload fields one-for-one plus the
    transport-neutral ``compact`` envelope switch.
    """

    text: str = field(
        metadata={
            "description": (
                "The user's own words; LF endings, boundary whitespace trimmed, "
                "nothing else changed; empty after trimming is refused."
            )
        }
    )
    expressed_at: str | None = field(
        default=None,
        metadata={
            "description": (
                "ISO 8601 date-time with a UTC offset (real calendar); "
                "default: now in the machine zone."
            )
        },
    )
    date: str | None = field(
        default=None,
        metadata={
            "description": (
                "Explicit archive calendar date (YYYY-MM-DD) or wall-clock "
                "date-time (YYYY-MM-DDTHH:MM[:SS], optional offset ignored for "
                "wall clock); defaults to expressed_at's wall clock; controls "
                "Journals/YYYY/MM/ and attachments/YYYY/MM/ filing."
            )
        },
    )
    occurred: dict[str, Any] | None = field(
        default=None,
        metadata={
            "description": (
                "The real-world time the words refer to: {from, to, precision} "
                "with precision one of year|month|day|time."
            )
        },
    )
    source: dict[str, Any] | None = field(
        default=None,
        metadata={
            "description": (
                "Where the words came from (channel, input, persona, message_id); "
                "channel + message_id turn on dedupe."
            )
        },
    )
    location: str | None = field(
        default=None,
        metadata={"description": "One line of location text; never defaulted."},
    )
    place: dict[str, Any] | None = field(
        default=None,
        metadata={
            "description": (
                "Coordinates of the moment: {lat, lon, from, observed_at?, "
                "carried_from?} with from one of device|stated|carried."
            )
        },
    )
    weather: str | None = field(
        default=None,
        metadata={"description": "One line of weather text; never looked up."},
    )
    reply_to: tuple[dict[str, Any], ...] | None = field(
        default=None,
        metadata={
            "description": (
                "What these words answer; each entry is exactly one of the id "
                "form {id, version?, quote?} or the prompt form {prompt, by?}."
            )
        },
    )
    attachments: tuple[dict[str, Any], ...] | None = field(
        default=None,
        metadata={
            "description": (
                "Local files to copy in: {source_path, description?}; a "
                "source_url entry is refused (never any network)."
            )
        },
    )
    compact: bool = field(
        default=False,
        metadata={
            "description": (
                "Lean success envelope: only the confirmation fields plus the "
                "exact stored text (stored_text); errors and degraded writes "
                "always return the full diagnostic envelope."
            )
        },
    )


@dataclass(frozen=True)
class BriefParams:
    """Typed read-only inputs accepted by the channel brief method."""

    view: Literal["session", "day"] = field(
        default="session",
        metadata={
            "description": (
                "Briefing view: 'session' (standing session snapshot) or 'day'"
                " (full daily facts packet)."
            )
        },
    )
    date: str | None = field(
        default=None,
        metadata={"description": "Optional YYYY-MM-DD anchor date (defaults to local today)."},
    )


CapabilityParams: TypeAlias = (
    HealthParams
    | JournalGetParams
    | SearchParams
    | AttachmentInspectParams
    | FragmentAddParams
    | BriefParams
)


@dataclass(frozen=True)
class CapabilityDefinition:
    """A transport-neutral capability description owned by this registry."""

    method_id: str
    description: str
    params_type: type[CapabilityParams]
    operation_class: OperationClass
    derived_state_effect: DerivedStateEffect
    derived_state_paths: tuple[str, ...] = ()
    derived_state_rebuildable: bool = False
    destructive: bool = False
    idempotent: bool = True
    open_world: bool = False


def projection_annotations(capability: CapabilityDefinition) -> dict[str, bool]:
    """Derive transport hints from registry-owned logical and physical effect facts."""
    return {
        "readOnlyHint": (
            capability.operation_class is OperationClass.READ
            and capability.derived_state_effect is DerivedStateEffect.NONE
        ),
        "destructiveHint": capability.destructive,
        "idempotentHint": capability.idempotent,
        "openWorldHint": capability.open_world,
    }


def projection_meta(capability: CapabilityDefinition) -> dict[str, Any]:
    """Derive transport-neutral registry metadata for MCP tool ``_meta``.

    Preserves the physical honesty of ``readOnlyHint`` (e.g. ``search`` stays
    ``readOnlyHint=False`` because it may refresh rebuildable ``.index`` state)
    while letting read-only clients filter canonically on
    ``operation_class == "read"`` without hardcoding tool names.
    """
    return {
        "method_id": capability.method_id,
        "operation_class": capability.operation_class.value,
        "derived_state_effect": capability.derived_state_effect.value,
        "derived_state_paths": list(capability.derived_state_paths),
        "derived_state_rebuildable": capability.derived_state_rebuildable,
    }


CAPABILITY_REGISTRY: Mapping[str, CapabilityDefinition] = MappingProxyType(
    {
        "health": CapabilityDefinition(
            method_id="health",
            description=(
                "Return the canonical Life Index health envelope. Logical read; it performs "
                "no derived-state write."
            ),
            params_type=HealthParams,
            operation_class=OperationClass.READ,
            derived_state_effect=DerivedStateEffect.NONE,
        ),
        "journal.get": CapabilityDefinition(
            method_id="journal.get",
            description=(
                "Read one canonical journal entry by durable entry id or relative path. "
                "Logical read; it performs no derived-state write."
            ),
            params_type=JournalGetParams,
            operation_class=OperationClass.READ,
            derived_state_effect=DerivedStateEffect.NONE,
        ),
        "search": CapabilityDefinition(
            method_id="search",
            description=(
                "Run canonical deterministic journal retrieval. Logical read; it may refresh only "
                "rebuildable `.index` derived state and cannot mutate journals, frontmatter, "
                "attachments, "
                "entity graph, metadata cache, or search metrics."
            ),
            params_type=SearchParams,
            operation_class=OperationClass.READ,
            derived_state_effect=DerivedStateEffect.INDEX_REFRESH,
            derived_state_paths=(".index",),
            derived_state_rebuildable=True,
            idempotent=False,
        ),
        "attachment.inspect": CapabilityDefinition(
            method_id="attachment.inspect",
            description=(
                "Probe EXIF/metadata for archived attachments, local image files, or "
                "local directories (non-recursive batch). Logical read over archived "
                "and local paths; it is physically read-only and performs no "
                "derived-state write."
            ),
            params_type=AttachmentInspectParams,
            operation_class=OperationClass.READ,
            derived_state_effect=DerivedStateEffect.NONE,
        ),
        "fragment.add": CapabilityDefinition(
            method_id="fragment.add",
            description=(
                "Commit the user's own words as a canonical create-only fragment under "
                "`Journals/` (plus optional staged local `attachments/`), with "
                "best-effort write-through to rebuildable derived state: the SQLite "
                "`.index` store (FTS row, metadata cache, relations) and the Index B "
                "`.life-index/index-b` navigation tree, identical to "
                "`life-index fragment add`. It never overwrites or deletes "
                "existing files, uses no network or LLM, and owns no intelligence."
            ),
            params_type=FragmentAddParams,
            operation_class=OperationClass.WRITE,
            derived_state_effect=DerivedStateEffect.INDEX_REFRESH,
            derived_state_paths=(".index", ".life-index/index-b"),
            derived_state_rebuildable=True,
            destructive=False,
            idempotent=False,
            open_world=False,
        ),
        "brief": CapabilityDefinition(
            method_id="brief",
            description=(
                "Serve the read-only session or daily briefing snapshot (steward and "
                "user-profile session payloads, calendar facts, standing-item ages, digest "
                "backlog status, the exact seven-day calendar window, archive activity, and "
                "prior-year on-this-day matches). Logical read; it performs no derived-state "
                "write and is physically read-only: no locks, no writes, no directories, and "
                "no subprocesses. It reports pure deterministic facts and owns no scheduling "
                "or cadence policy."
            ),
            params_type=BriefParams,
            operation_class=OperationClass.READ,
            derived_state_effect=DerivedStateEffect.NONE,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    }
)
