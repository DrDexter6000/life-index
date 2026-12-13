"""Pure-Python entity name normalization and confirmed duplicate counting.

Kept free of YAML and filesystem/storage imports so degraded health diagnostics
can report missing optional/runtime dependencies without triggering cascading
import failures.
"""

from __future__ import annotations

from typing import Any


def normalize_entity_name(value: Any) -> str:
    """Case/whitespace-fold a raw entity name for duplicate comparisons."""
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    return ""


def confirmed_entities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return entities whose status is confirmed (default when omitted)."""
    return [entity for entity in entities if entity.get("status", "confirmed") == "confirmed"]


def reviewed_distinct_pairs(entities: list[dict[str, Any]]) -> set[frozenset[str]]:
    """Entity-id pairs the human reviewer marked as distinct (not duplicates)."""
    return {
        frozenset([entity["id"], record.get("target", "")])
        for entity in entities
        for record in entity.get("not_duplicate_of", []) or []
        if record.get("target")
    }


def entity_names(entity: dict[str, Any]) -> set[str]:
    """Normalized, non-empty names of one entity (primary_name + aliases)."""
    values = [entity.get("primary_name", ""), *entity.get("aliases", [])]
    names = {normalize_entity_name(value) for value in values}
    names.discard("")
    return names


def count_confirmed_duplicate_names(entities: list[dict[str, Any]]) -> int:
    """Count normalized confirmed names shared by entities not reviewed as distinct.

    A name counts as duplicated when at least one unordered pair of distinct
    confirmed entities carries it (via ``primary_name`` or ``aliases``, compared
    case/whitespace-insensitively) and the pair was not exempted by
    ``not_duplicate_of``.
    """
    confirmed = confirmed_entities(entities)
    reviewed_pairs = reviewed_distinct_pairs(confirmed)

    name_to_ids: dict[str, set[str]] = {}
    for entity in confirmed:
        for name in entity_names(entity):
            name_to_ids.setdefault(name, set()).add(entity["id"])

    duplicated_names = 0
    for ids in name_to_ids.values():
        ordered = sorted(ids)
        if any(
            frozenset([ordered[i], ordered[j]]) not in reviewed_pairs
            for i in range(len(ordered))
            for j in range(i + 1, len(ordered))
        ):
            duplicated_names += 1
    return duplicated_names


__all__ = [
    "confirmed_entities",
    "count_confirmed_duplicate_names",
    "entity_names",
    "normalize_entity_name",
    "reviewed_distinct_pairs",
]
