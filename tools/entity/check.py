#!/usr/bin/env python3
"""
Entity graph integrity check — Round 7 Phase 3 Task 9.

Provides `entity --check` CLI command for quick integrity validation.

CLI entry: `life-index entity --check`

Unlike `--audit` (which focuses on quality issues like duplicates, candidates,
and incomplete relationships), `--check` focuses on structural integrity:
dangling refs, schema violations, and lookup consistency.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tools.lib.paths import resolve_user_data_dir

try:
    from tools.lib.logger import get_logger

    logger = get_logger("entity_check")
except ImportError:
    import logging

    logger = logging.getLogger("entity_check")

import yaml

from tools.lib.entity_schema import EntityGraphValidationError, validate_entity_graph_payload

SELF_ANCHOR_COMMAND = "life-index entity --set-self --id ENTITY_ID --json"


def _default_graph_path() -> Path:
    return resolve_user_data_dir() / "entity_graph.yaml"


def _self_anchor_info(entities: list[dict[str, Any]]) -> list[dict[str, str]]:
    has_confirmed_human_actor = any(
        entity.get("type") == "actor"
        and entity.get("status", "confirmed") == "confirmed"
        and (entity.get("attributes") or {}).get("kind", "human") == "human"
        for entity in entities
    )
    has_self = any(
        isinstance(entity.get("attributes"), dict)
        and entity["attributes"].get("self") is True
        for entity in entities
    )
    if not has_confirmed_human_actor or has_self:
        return []
    return [
        {
            "type": "self_anchor_missing",
            "severity": "info",
            "message": "Entity graph has confirmed actor entities but no self anchor.",
            "suggested_command": SELF_ANCHOR_COMMAND,
        }
    ]


def run_check(
    *,
    graph_path: Path | None = None,
) -> dict[str, Any]:
    """Run entity graph integrity check.

    Checks for:
    - Dangling relationship targets (references to non-existent entities)
    - Duplicate lookup entries (same alias/primary_name resolving to multiple entities)
    - Schema field completeness

    Args:
        graph_path: Optional override for entity graph path (testing).

    Returns:
        Structured check result with issues list and summary.
    """
    graph_path = graph_path or _default_graph_path()

    # Read raw YAML — check must be able to inspect malformed graphs
    # that would fail load_entity_graph's validation
    if not graph_path.exists():
        return {
            "success": True,
            "data": {
                "total_entities": 0,
                "issues": [],
                "info": [],
                "summary": {
                    "dangling_relationships": 0,
                    "duplicate_lookups": 0,
                    "schema_issues": 0,
                },
            },
            "error": None,
        }

    def _invalid_result(message: str) -> dict[str, Any]:
        issue = {
            "type": "schema_issue",
            "severity": "high",
            "code": "ENTITY_SCHEMA_INVALID",
            "description": message,
        }
        return {
            "success": False,
            "data": {
                "total_entities": 0,
                "issues": [issue],
                "info": [],
                "summary": {
                    "dangling_relationships": 0,
                    "duplicate_lookups": 0,
                    "schema_issues": 1,
                },
            },
            "error": {"code": "ENTITY_SCHEMA_INVALID", "message": message},
        }

    try:
        with graph_path.open("r", encoding="utf-8") as f:
            raw_data = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        return _invalid_result(f"Invalid YAML in entity graph: {exc}")
    except (OSError, UnicodeError) as exc:
        return _invalid_result(f"Unable to read entity graph YAML: {exc}")

    data = {"entities": []} if raw_data is None else raw_data
    if not isinstance(data, dict):
        return _invalid_result(
            f"Entity graph root must be a mapping, got {type(data).__name__}"
        )

    raw_entities = data.get("entities", [])
    if raw_entities is None:
        raw_entities = []
    if not isinstance(raw_entities, list):
        return _invalid_result("Entity graph field 'entities' must be a list")

    entities: list[dict[str, Any]] = [e for e in raw_entities if isinstance(e, dict)]
    issues: list[dict[str, Any]] = []
    for index, item in enumerate(raw_entities):
        if not isinstance(item, dict):
            issues.append(
                {
                    "type": "schema_issue",
                    "severity": "high",
                    "entity_id": "<unknown>",
                    "description": f"Entity at index {index} must be an object",
                }
            )

    schema_error: EntityGraphValidationError | None = None
    if not raw_entities:
        try:
            validate_entity_graph_payload(data)
        except EntityGraphValidationError as exc:
            schema_error = exc
        if schema_error is None:
            return {
                "success": True,
                "data": {
                    "total_entities": 0,
                    "issues": [],
                    "info": [],
                    "summary": {
                        "dangling_relationships": 0,
                        "duplicate_lookups": 0,
                        "schema_issues": 0,
                    },
                },
                "error": None,
            }

    entity_ids = {e["id"] for e in entities if isinstance(e.get("id"), str)}
    names_by_id = {
        e["id"]: e.get("primary_name", "")
        for e in entities
        if isinstance(e.get("id"), str)
    }

    # 1. Dangling relationships
    for entity in entities:
        relationships = entity.get("relationships", [])
        if not isinstance(relationships, list):
            continue
        for rel in relationships:
            if not isinstance(rel, dict):
                continue
            target = rel.get("target", "")
            if target and isinstance(target, str) and target not in entity_ids and "id" in entity:
                issues.append(
                    {
                        "type": "dangling_relationship",
                        "severity": "high",
                        "entity_id": entity["id"],
                        "primary_name": entity.get("primary_name", ""),
                        "target": target,
                        "relation": rel.get("relation", ""),
                        "description": (
                            f"Entity {entity['id']} references " f"non-existent target {target}"
                        ),
                    }
                )

    # 2. Duplicate lookups (same name/alias resolving to multiple entities)
    name_to_ids: dict[str, list[str]] = {}
    for entity in entities:
        if not isinstance(entity.get("id"), str):
            continue
        primary = entity.get("primary_name", "")
        if isinstance(primary, str) and primary:
            name_to_ids.setdefault(primary, []).append(entity["id"])
        aliases = entity.get("aliases", [])
        if isinstance(aliases, list):
            for alias in aliases:
                alias_name = alias.get("name") if isinstance(alias, dict) else alias
                if isinstance(alias_name, str) and alias_name:
                    name_to_ids.setdefault(alias_name, []).append(entity["id"])

    for name, ids in name_to_ids.items():
        unique_ids = list(set(ids))
        if len(unique_ids) > 1:
            issues.append(
                {
                    "type": "duplicate_lookup",
                    "severity": "medium",
                    "name": name,
                    "entity_ids": unique_ids,
                    "entities": [
                        {"entity_id": entity_id, "primary_name": names_by_id.get(entity_id, "")}
                        for entity_id in unique_ids
                    ],
                    "description": f"Name '{name}' resolves to multiple entities: {unique_ids}",
                }
            )

    # 3. Schema completeness (missing required fields)
    required_fields = {"id", "type", "primary_name"}
    for entity in entities:
        missing = required_fields - set(entity.keys())
        if not missing and not isinstance(entity.get("id"), str):
            missing = {"id"}
        if missing:
            issues.append(
                {
                    "type": "schema_issue",
                    "severity": "high",
                    "entity_id": entity.get("id", "<unknown>"),
                    "missing_fields": sorted(missing),
                    "description": f"Entity missing required fields: {sorted(missing)}",
                }
            )

    try:
        validate_entity_graph_payload(data)
    except (EntityGraphValidationError, AttributeError, TypeError) as exc:
        code = exc.code if isinstance(exc, EntityGraphValidationError) else "ENTITY_SCHEMA_INVALID"
        if not str(exc).startswith("unknown relationship target:"):
            issue: dict[str, Any] = {
                "type": "schema_issue",
                "severity": "high",
                "code": code,
                "description": str(exc),
                "details": exc.details if isinstance(exc, EntityGraphValidationError) else {},
            }
            replacement_command = (
                exc.details.get("replacement_command")
                if isinstance(exc, EntityGraphValidationError)
                else None
            )
            if replacement_command:
                issue["suggested_action"] = {"command": replacement_command}
            issues.append(issue)

    # Summary
    summary = {
        "dangling_relationships": sum(1 for i in issues if i["type"] == "dangling_relationship"),
        "duplicate_lookups": sum(1 for i in issues if i["type"] == "duplicate_lookup"),
        "schema_issues": sum(1 for i in issues if i["type"] == "schema_issue"),
    }

    if schema_error is not None and not any(i["type"] == "schema_issue" for i in issues):
        issues.append(
            {
                "type": "schema_issue",
                "severity": "high",
                "code": schema_error.code,
                "description": str(schema_error),
                "details": schema_error.details,
            }
        )
        summary["schema_issues"] += 1

    return {
        "success": True,
        "data": {
            "total_entities": len(entities),
            "issues": issues,
            "info": _self_anchor_info(entities),
            "summary": summary,
        },
        "error": None,
    }
