#!/usr/bin/env python3
"""
Entity Runtime View — Round 7 Phase 1 Task 1.

Provides a derived serving layer over entity_graph.yaml:
- by_lookup: dict mapping any lookup key (id, primary_name, alias) → entity dict
- reverse_relationships: dict mapping target_id → [(source_id, relation)]
- phrase_patterns: registered relationship/role phrase patterns
- entities: the original entity list

This is a read-only derived view. It never writes back to YAML.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from tools.lib.entity_graph import load_entity_graph

# ---------------------------------------------------------------------------
# Phrase Pattern Registry
# ---------------------------------------------------------------------------

# Maps a Chinese suffix pattern to the relation type it implies.
# Used by search expansion to resolve "X的老婆" → spouse_of, etc.
#
# Fields:
#   suffix:      The Chinese suffix to match (e.g. "的老婆").
#   relation:    The canonical relation type.
#   direction:   How to traverse the graph:
#                "symmetric" — forward + reverse (for spouse_of).
#                "forward"   — only source's own relationships.
#                "reverse"   — only reverse_relationships (who points to source).
#   role_filter: Optional dict filtering by family_role_labels, e.g.
#                {"child_perspective": ["妈妈", "母亲"]}.
RELATION_PHRASE_PATTERNS: list[dict[str, Any]] = [
    {
        "suffix": "的老婆",
        "relation": "spouse_of",
        "direction": "symmetric",
        "role_filter": {"spouse_perspective": ["老婆", "妻子"]},
    },
    {
        "suffix": "的妻子",
        "relation": "spouse_of",
        "direction": "symmetric",
        "role_filter": {"spouse_perspective": ["老婆", "妻子"]},
    },
    {
        "suffix": "的老公",
        "relation": "spouse_of",
        "direction": "symmetric",
        "role_filter": {"spouse_perspective": ["老公", "丈夫"]},
    },
    {
        "suffix": "的丈夫",
        "relation": "spouse_of",
        "direction": "symmetric",
        "role_filter": {"spouse_perspective": ["老公", "丈夫"]},
    },
    {
        "suffix": "的妈妈",
        "relation": "parent_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["妈妈", "母亲"]},
    },
    {
        "suffix": "的母亲",
        "relation": "parent_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["妈妈", "母亲"]},
    },
    {
        "suffix": "的爸爸",
        "relation": "parent_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["爸爸", "父亲"]},
    },
    {
        "suffix": "的父亲",
        "relation": "parent_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["爸爸", "父亲"]},
    },
    {
        "suffix": "的奶奶",
        "relation": "grandmother_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["奶奶", "外婆"]},
    },
    {
        "suffix": "的爷爷",
        "relation": "grandfather_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["爷爷", "外公"]},
    },
    {
        "suffix": "的外婆",
        "relation": "grandmother_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["外婆", "姥姥"]},
    },
    {
        "suffix": "的姥姥",
        "relation": "grandmother_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["外婆", "姥姥"]},
    },
    {
        "suffix": "的外公",
        "relation": "grandfather_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["外公", "姥爷"]},
    },
    {
        "suffix": "的姥爷",
        "relation": "grandfather_of",
        "direction": "reverse",
        "role_filter": {"child_perspective": ["外公", "姥爷"]},
    },
    {
        "suffix": "的女儿",
        "relation": "child_of",
        "direction": "reverse",
        "role_filter": {"parent_perspective": ["女儿"]},
    },
    {
        "suffix": "的儿子",
        "relation": "child_of",
        "direction": "reverse",
        "role_filter": {"parent_perspective": ["儿子"]},
    },
    {
        "suffix": "的孩子",
        "relation": "child_of",
        "direction": "reverse",
        "role_filter": {"parent_perspective": ["女儿", "儿子"]},
    },
    {
        "suffix": "的老家",
        "relation": "hometown",
        "direction": "symmetric",
        "role_filter": None,
    },
]

# Role labels that can directly map to an entity (e.g., "老婆" → wife entity)
# These are common Chinese kinship/role terms that should expand to entity aliases
ROLE_LABELS: frozenset[str] = frozenset(
    {
        "老婆",
        "妻子",
        "老公",
        "丈夫",
        "妈妈",
        "母亲",
        "爸",
        "爸爸",
        "父亲",
        "女儿",
        "儿子",
        "孩子",
        "奶奶",
        "爷爷",
        "外婆",
        "外公",
        "姥姥",
        "姥爷",
        "老家",
    }
)


_ASCII_WORD_BOUNDARY = r"A-Za-z0-9_"


def _uses_ascii_word_boundaries(term: str) -> bool:
    """Return true when a term should use ASCII token boundaries."""
    return term.isascii() and any(ch.isalnum() for ch in term)


def iter_entity_term_spans(text: str, term: str) -> Iterator[tuple[int, int]]:
    """Yield case-insensitive spans for an entity term in text.

    ASCII terms use alphanumeric boundaries so aliases like ``LI`` and ``Ali``
    do not match inside words such as ``life`` or ``Alibaba``. Non-ASCII terms
    keep the previous substring behavior because CJK text is not whitespace
    tokenized in the same way.
    """
    if not text or not term:
        return

    if _uses_ascii_word_boundaries(term):
        left_boundary = rf"(?<![{_ASCII_WORD_BOUNDARY}])"
        right_boundary = rf"(?![{_ASCII_WORD_BOUNDARY}])"
        pattern = re.compile(
            f"{left_boundary}{re.escape(term)}{right_boundary}",
            re.IGNORECASE,
        )
        for match in pattern.finditer(text):
            yield match.span()
        return

    text_lower = text.lower()
    term_lower = term.lower()
    pos = 0
    while True:
        idx = text_lower.find(term_lower, pos)
        if idx == -1:
            break
        yield (idx, idx + len(term))
        pos = idx + 1


def contains_entity_term(text: str, term: str) -> bool:
    """Return true if text contains term according to entity matching rules."""
    return any(iter_entity_term_spans(text, term))


SCHEMA_VERSION = "v1.1.1"


@dataclass
class EntityExpansion:
    """Entity expansion intermediate structure (v1.1.1 contract).

    Carries the entity hints produced during query entity resolution
    together with schema version metadata for contract stability.
    """

    entity_hints: list[dict[str, Any]] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "entity_hints": self.entity_hints,
        }


@dataclass
class EntityRuntimeView:
    """Derived serving view over entity graph data.

    Attributes:
        entities: The original entity list.
        by_lookup: Maps any lookup key (id, primary_name, alias) → entity dict.
        reverse_relationships: Maps target_id → [(source_id, relation)].
        phrase_patterns: Registered relationship/role phrase patterns.
    """

    entities: list[dict[str, Any]]
    by_lookup: dict[str, dict[str, Any]] = field(default_factory=dict)
    ambiguous_lookups: set[str] = field(default_factory=set)
    reverse_relationships: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    phrase_patterns: list[dict[str, Any]] = field(default_factory=list)
    self_entity_id: str | None = None
    schema_version: str = SCHEMA_VERSION


def _matches_role_filter(
    entity: dict[str, Any],
    role_filter: dict[str, list[str]] | None,
    observer_id: str | None = None,
) -> bool:
    """Check whether an entity matches a family_role_labels filter.

    Supports observer-scoped labels via ``by_observer``:
    ``family_role_labels.by_observer.<observer_id> = {"primary": "...", "aliases": [...]}``.

    Resolution order:
    1. If ``observer_id`` is given and the entity has a matching
       ``by_observer`` entry, use that label data exclusively.
    2. Otherwise fallback to the legacy perspective-based labels
       (``child_perspective``, ``parent_perspective``, etc.).

    Backward-compatible: entities without family_role_labels are allowed
    to pass through. Only entities that *have* relevant labels but don't
    match are filtered out.
    """
    if not role_filter:
        return True

    family_role_labels = entity.get("attributes", {}).get("family_role_labels", {})
    if not family_role_labels:
        return True  # No labels to filter against; allow for backward compat.

    # 1. Observer-scoped labels (D7+)
    if observer_id:
        by_observer = family_role_labels.get("by_observer", {})
        observer_label_data = by_observer.get(observer_id)
        if observer_label_data:
            all_labels = [observer_label_data.get("primary", "")] + observer_label_data.get(
                "aliases", []
            )
            for allowed in role_filter.values():
                if any(label in allowed for label in all_labels if label):
                    return True
            # Observer-scoped label exists but doesn't match -> filter out
            return False

    # 2. Fallback to legacy perspective-based labels
    has_relevant_perspective = False
    for perspective, allowed in role_filter.items():
        label_data = family_role_labels.get(perspective)
        if not label_data:
            continue
        has_relevant_perspective = True
        primary = label_data.get("primary", "")
        aliases = label_data.get("aliases", [])
        all_labels = [primary] + aliases
        if any(label in allowed for label in all_labels if label):
            return True

    # Entity has family_role_labels but none of the relevant perspectives matched.
    return not has_relevant_perspective


def get_matching_role_labels(
    entity: dict[str, Any],
    role_filter: dict[str, list[str]] | None,
    observer_id: str | None = None,
) -> list[str]:
    """Return the specific role labels that matched the filter.

    Used by query expansion to include observer-scoped role labels
    (e.g. 外婆, 姥姥) as local retrieval terms alongside the entity's
    primary_name and aliases.

    Returns a deduplicated list of matching labels. Empty list means
    no matching labels were found (or role_filter is None).
    """
    if not role_filter:
        return []

    family_role_labels = entity.get("attributes", {}).get("family_role_labels", {})
    if not family_role_labels:
        return []

    matched: list[str] = []

    def _collect(labels: list[str]) -> None:
        for label in labels:
            if label and label not in matched:
                matched.append(label)

    # 1. Observer-scoped labels (D7+)
    if observer_id:
        by_observer = family_role_labels.get("by_observer", {})
        observer_label_data = by_observer.get(observer_id)
        if observer_label_data:
            all_labels = [observer_label_data.get("primary", "")] + observer_label_data.get(
                "aliases", []
            )
            for allowed in role_filter.values():
                for label in all_labels:
                    if label and label in allowed:
                        _collect([label])
            return matched

    # 2. Legacy perspective-based labels
    for perspective, allowed in role_filter.items():
        label_data = family_role_labels.get(perspective)
        if not label_data:
            continue
        primary = label_data.get("primary", "")
        aliases = label_data.get("aliases", [])
        for label in [primary] + aliases:
            if label and label in allowed:
                _collect([label])

    return matched


def expand_related_entities(
    *,
    source: dict[str, Any],
    relation: str,
    view: Any,
    direction: str = "symmetric",
    role_filter: dict[str, list[str]] | None = None,
    observer_id: str | None = None,
) -> list[dict[str, Any]]:
    """Find entities related to source by the given relation.

    Args:
        source: The source entity dict.
        relation: Canonical relation to match.
        view: The runtime view.
        direction: Traversal direction:
            "symmetric" — forward (source's own relationships) + reverse.
            "forward"   — only source's own relationships.
            "reverse"   — only reverse_relationships (who points to source).
        role_filter: Optional family_role_labels filter.
        observer_id: Optional observer entity ID for observer-scoped role
            labels (``by_observer``). When provided, the filter is resolved
            from the observer's perspective rather than the target entity's
            generic perspective.

    Returns:
        List of matched entity dicts.
    """
    from tools.lib.entity_relations import normalize_relation

    related_entities: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _match(actual: str) -> bool:
        return normalize_relation(actual) == normalize_relation(relation)

    def _add(target: dict[str, Any] | None) -> None:
        if (
            target
            and target["id"] not in seen_ids
            and _matches_role_filter(target, role_filter, observer_id=observer_id)
        ):
            related_entities.append(target)
            seen_ids.add(target["id"])

    if direction in ("symmetric", "forward"):
        for rel in source.get("relationships", []):
            if rel.get("status", "confirmed") != "confirmed":
                continue
            if _match(str(rel.get("relation", ""))):
                _add(resolve_via_runtime(rel["target"], view))

    if direction in ("symmetric", "reverse"):
        for source_id, reverse_relation in view.reverse_relationships.get(source["id"], []):
            if _match(reverse_relation):
                _add(resolve_via_runtime(source_id, view))

    return related_entities


def build_runtime_view(graph: list[dict[str, Any]]) -> EntityRuntimeView:
    """Build a runtime view from an entity graph list.

    Args:
        graph: List of entity dicts (as returned by load_entity_graph).

    Returns:
        EntityRuntimeView with populated lookup maps and reverse relationships.
    """
    by_lookup: dict[str, dict[str, Any]] = {}
    reverse_relationships: dict[str, list[tuple[str, str]]] = {}

    serving_entities = [
        entity for entity in graph if entity.get("status", "confirmed") == "confirmed"
    ]
    serving_ids = {entity["id"] for entity in serving_entities}
    self_entity = next(
        (
            entity
            for entity in serving_entities
            if (entity.get("attributes") or {}).get("self") is True
        ),
        None,
    )

    lookup_owners: dict[str, set[str]] = {}
    entity_lookup_keys: list[tuple[dict[str, Any], set[str]]] = []
    for entity in serving_entities:
        lookup_keys = {
            str(entity["id"]),
            str(entity["primary_name"]),
            *(str(alias) for alias in entity.get("aliases", [])),
        }
        entity_lookup_keys.append((entity, lookup_keys))
        for key in lookup_keys:
            normalized = key.strip().lower()
            lookup_owners.setdefault(normalized, set()).add(entity["id"])

    ambiguous_lookups = {
        key for key, owners in lookup_owners.items() if len(owners) > 1
    }

    for entity, lookup_keys in entity_lookup_keys:
        for key in lookup_keys:
            if key.strip().lower() in ambiguous_lookups:
                continue
            by_lookup[key] = entity
            by_lookup[key.lower()] = entity

        for rel in entity.get("relationships", []):
            if rel.get("status", "confirmed") != "confirmed":
                continue
            target_id = rel["target"]
            if target_id not in serving_ids:
                continue
            relation = rel["relation"]
            if target_id not in reverse_relationships:
                reverse_relationships[target_id] = []
            reverse_relationships[target_id].append((entity["id"], relation))

    if self_entity is not None:
        for pronoun in ("我", "本人", "自己", "me", "myself"):
            if pronoun.lower() in ambiguous_lookups:
                continue
            by_lookup.setdefault(pronoun, self_entity)
            by_lookup.setdefault(pronoun.lower(), self_entity)

    return EntityRuntimeView(
        entities=list(serving_entities),  # shallow copy
        by_lookup=by_lookup,
        ambiguous_lookups=ambiguous_lookups,
        reverse_relationships=reverse_relationships,
        phrase_patterns=list(RELATION_PHRASE_PATTERNS),
        self_entity_id=self_entity["id"] if self_entity is not None else None,
    )


def load_runtime_view(graph_path: Path) -> EntityRuntimeView:
    """Load entity graph from YAML and build runtime view.

    Returns an empty view if the file doesn't exist.

    Args:
        graph_path: Path to entity_graph.yaml.

    Returns:
        EntityRuntimeView built from the loaded graph.
    """
    graph = load_entity_graph(graph_path)
    return build_runtime_view(graph)


def resolve_via_runtime(query: str, view: EntityRuntimeView) -> dict[str, Any] | None:
    """Resolve an entity by any lookup key using the runtime view.

    Lookup is case-insensitive: query keys are normalized to lowercase
    before dictionary lookup. Original entity payload values (primary_name,
    aliases) are preserved in the returned dict.

    Args:
        query: id, primary_name, or alias to look up.
        view: The runtime view to search.

    Returns:
        Entity dict if found, None otherwise.
    """
    stripped = query.strip()
    result = view.by_lookup.get(stripped)
    if result is not None:
        return result
    return view.by_lookup.get(stripped.lower())


# Backward-compat aliases: the pre-promotion private names, kept only so
# existing unit tests importing them keep working untouched.
_contains_entity_term = contains_entity_term
_expand_related_entities = expand_related_entities
_get_matching_role_labels = get_matching_role_labels
_iter_entity_term_spans = iter_entity_term_spans

__all__ = [
    "EntityExpansion",
    "EntityRuntimeView",
    "build_runtime_view",
    "load_runtime_view",
    "resolve_via_runtime",
    "contains_entity_term",
    "expand_related_entities",
    "get_matching_role_labels",
    "iter_entity_term_spans",
    "_matches_role_filter",
    "RELATION_PHRASE_PATTERNS",
    "ROLE_LABELS",
]
