#!/usr/bin/env python3

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from tools.lib.entity_schema import EntityGraphValidationError
from tools.lib.entity_schema import validate_entity_graph_payload

BUILD_FROM_JOURNALS_PREVIEW_COMMAND = "life-index entity build --from-journals --preview --json"
ENTITY_AUDIT_COMMAND = "life-index entity audit --json"

_GraphCacheKey = tuple[str, bool]
_GraphCacheEntry = tuple[tuple[int, int], list[dict[str, Any]]]
# Process-level memo: resolved path + allow_legacy flag -> ((mtime_ns, size), parse).
# The stat signature is re-checked on every load, so a long-lived host never
# serves a parse whose file changed or disappeared. Values are private copies;
# each load returns its own deep copy so callers may edit their result freely.
_GRAPH_CACHE: dict[_GraphCacheKey, _GraphCacheEntry] = {}


def _resolved_graph_path(path: Path) -> Path:
    try:
        return Path(path).resolve()
    except (OSError, RuntimeError):
        return Path(path).absolute()


def _drop_graph_cache_entries(resolved: Path) -> None:
    resolved_key = str(resolved)
    for key in [cached_key for cached_key in _GRAPH_CACHE if cached_key[0] == resolved_key]:
        del _GRAPH_CACHE[key]


def _cache_graph(path: Path, entities: list[dict[str, Any]]) -> None:
    """Record a parse of path for the default (schema-current) load mode."""
    resolved = _resolved_graph_path(path)
    try:
        info = resolved.stat()
    except OSError:
        _drop_graph_cache_entries(resolved)
        return
    # Writing a graph invalidates every cached parse of that path (including the
    # legacy-mode one), even if the new stat signature happens to look identical.
    _drop_graph_cache_entries(resolved)
    _GRAPH_CACHE[(str(resolved), False)] = (
        (info.st_mtime_ns, info.st_size),
        deepcopy(entities),
    )


def load_entity_graph(
    path: Path,
    *,
    allow_legacy_entity_types: bool = False,
) -> list[dict[str, Any]]:
    resolved = _resolved_graph_path(path)
    try:
        info = resolved.stat()
    except OSError:
        # The graph disappeared (or was never there): do not serve a stale parse.
        _drop_graph_cache_entries(resolved)
        return []

    signature = (info.st_mtime_ns, info.st_size)
    key = (str(resolved), allow_legacy_entity_types)
    cached = _GRAPH_CACHE.get(key)
    if cached is not None and cached[0] == signature:
        return deepcopy(cached[1])

    try:
        with resolved.open("r", encoding="utf-8") as f:
            raw_payload = yaml.safe_load(f)
        payload = {"entities": []} if raw_payload is None else raw_payload
        if not isinstance(payload, dict):
            raise EntityGraphValidationError(
                f"entity graph root must be a mapping, got {type(payload).__name__}"
            )
        entities = validate_entity_graph_payload(
            payload,
            allow_legacy_entity_types=allow_legacy_entity_types,
        )
    except EntityGraphValidationError:
        raise
    except yaml.YAMLError as exc:
        raise EntityGraphValidationError(f"invalid entity graph YAML: {exc}") from exc
    except (AttributeError, TypeError, UnicodeError) as exc:
        raise EntityGraphValidationError(f"invalid entity graph structure: {exc}") from exc

    # Keep a private copy so a caller mutating the returned list (several write
    # paths edit entity dicts in place before saving) cannot corrupt the memo.
    _GRAPH_CACHE[key] = (signature, deepcopy(entities))
    return entities


def _collect_alias_conflict_diagnostics(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect cross-entity alias/primary overlap diagnostics for read-only search."""
    all_claimants: dict[str, set[str]] = {}
    alias_claimants: dict[str, set[str]] = {}
    for entity in entities:
        entity_id = entity["id"]
        all_claimants.setdefault(entity["primary_name"], set()).add(entity_id)
        for alias in entity.get("aliases", []):
            all_claimants.setdefault(alias, set()).add(entity_id)
            alias_claimants.setdefault(alias, set()).add(entity_id)

    return [
        {
            "code": "ambiguous_alias",
            "label": label,
            "entity_ids": sorted(all_claimants[label]),
        }
        for label, owners in sorted(alias_claimants.items())
        if len(owners) > 1 or len(all_claimants[label]) > 1
    ]


def load_entity_graph_for_search(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load graph for read-only search, isolating cross-entity alias conflicts."""
    try:
        entities = load_entity_graph(path)
        return entities, _collect_alias_conflict_diagnostics(entities)
    except EntityGraphValidationError as exc:
        if "alias conflict:" not in str(exc):
            return [], [{"code": "invalid_entity_graph", "message": str(exc)}]

    try:
        with Path(path).open("r", encoding="utf-8") as f:
            raw_payload = yaml.safe_load(f)
        payload = {"entities": []} if raw_payload is None else raw_payload
        entities = validate_entity_graph_payload(payload, allow_alias_conflicts=True)
    except (EntityGraphValidationError, yaml.YAMLError, OSError, AttributeError, TypeError) as exc:
        return [], [{"code": "invalid_entity_graph", "message": str(exc)}]

    return entities, _collect_alias_conflict_diagnostics(entities)


def save_entity_graph(entities: list[dict[str, Any]], path: Path) -> None:
    validated = validate_entity_graph_payload(
        {"entities": entities}, check_primary_alias_overlap=True
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump({"entities": validated}, f, allow_unicode=True, sort_keys=False)
    _cache_graph(path, validated)


def entity_graph_source_hash(graph_path: Path) -> str:
    """The graph file's content hash; the staleness key for generated profiles."""
    data = graph_path.read_bytes() if graph_path.exists() else b""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def resolve_entity(query: str, graph: list[dict[str, Any]]) -> dict[str, Any] | None:
    needle = query.strip()
    for entity in graph:
        if needle in {entity["id"], entity["primary_name"], *entity.get("aliases", [])}:
            return entity
    return None


def resolve_relationship(
    source_id: str, relation: str, graph: list[dict[str, Any]]
) -> dict[str, Any] | None:
    source = resolve_entity(source_id, graph)
    if source is None:
        return None

    for relationship in source.get("relationships", []):
        if relationship.get("relation") == relation:
            return resolve_entity(relationship["target"], graph)
    return None


def check_graph_status(graph_path: Path) -> dict[str, Any]:
    """
    Check entity graph initialization status.

    Returns:
        {
            "status": "initialized" | "not_initialized" | "empty" | "invalid",
            "entity_count": int,
            "suggested_action": dict | None,
        }
    """
    result: dict[str, Any] = {
        "status": "not_initialized",
        "entity_count": 0,
        "suggested_action": {
            "command": BUILD_FROM_JOURNALS_PREVIEW_COMMAND,
            "reason": (
                "entity graph not found; preview journal-derived candidates before any graph write"
            ),
        },
    }

    if not graph_path.exists():
        return result

    try:
        entities = load_entity_graph(graph_path)
        validate_entity_graph_payload({"entities": entities}, check_primary_alias_overlap=True)
    except EntityGraphValidationError as exc:
        result["status"] = "invalid"
        result["entity_count"] = 0
        result["error"] = str(exc)
        if exc.code == "ENTITY_SCHEMA_LEGACY":
            result["suggested_action"] = {
                "command": "life-index entity maintain --normalize --preview --json",
                "reason": (
                    "entity graph uses legacy entity types; preview maintain --normalize "
                    "before applying a schema cutover migration"
                ),
            }
        else:
            result["suggested_action"] = {
                "command": ENTITY_AUDIT_COMMAND,
                "reason": (
                    f"entity graph file exists but failed validation: {exc}; "
                    "run read-only entity audit to inspect YAML/schema/alias conflicts "
                    "and repair the existing graph instead of rebuilding over it"
                ),
            }
        serving_entities, _diagnostics = load_entity_graph_for_search(graph_path)
        if serving_entities:
            result["serving_status"] = "degraded"
            result["entity_count"] = len(serving_entities)
        return result

    result["entity_count"] = len(entities)

    if len(entities) == 0:
        result["status"] = "empty"
        return result

    result["status"] = "initialized"
    result["suggested_action"] = None
    return result
