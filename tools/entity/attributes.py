"""Preview-first user-confirmed entity attribute patching."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.lib.entity_graph import load_entity_graph, save_entity_graph
from tools.lib.entity_schema import EntityGraphValidationError, validate_entity_graph_payload

WORKFLOW = "maintain.update_attributes"

# The identity-anchor keys are owned by the self-anchor primitives
# (`life-index entity --set-self` / `--unset-self`); an attribute patch
# never touches them.
RESERVED_ATTRIBUTE_KEYS: tuple[str, ...] = ("self", "self_source", "self_created_at")


def run_update_attributes(
    *,
    graph_path: Path,
    entity_id: str | None,
    set_attributes: dict[str, Any] | None,
    remove_attributes: list[str] | None,
    preview: bool,
    apply: bool,
    backup: bool = False,
) -> dict[str, Any]:
    """Preview or apply an explicit attribute patch on one entity.

    The patch is additive and surgical: only the named ``set_attributes``
    keys are written and only the named ``remove_attributes`` keys are
    removed; every other attribute and every relationship stays untouched.
    The reserved identity-anchor keys are refused. A no-op patch (every set
    value already equal, every removed key already absent) and every preview
    leave ``entity_graph.yaml`` untouched.
    """
    if not entity_id:
        return _error(
            "ENTITY_MAINTAIN_ATTRIBUTES_ID_REQUIRED",
            "--update-attributes requires --id ENTITY_ID.",
        )
    if preview == apply:
        return _error(
            "ENTITY_MAINTAIN_ATTRIBUTES_MODE_REQUIRED",
            "Specify exactly one of --preview or --apply.",
        )
    if not set_attributes and not remove_attributes:
        return _error(
            "ENTITY_MAINTAIN_ATTRIBUTES_CHANGE_REQUIRED",
            "--update-attributes requires at least one of --attributes or --remove-attributes.",
        )

    reserved = sorted(
        (set(set_attributes or {}) | set(remove_attributes or [])) & set(RESERVED_ATTRIBUTE_KEYS)
    )
    if reserved:
        return _error(
            "ENTITY_ATTRIBUTES_RESERVED_KEY",
            "Attribute keys "
            + ", ".join(reserved)
            + " are the self-anchor identity keys; manage them with "
            "`life-index entity --set-self` / `life-index entity --unset-self`.",
            data={"entity_id": entity_id, "reserved_keys": reserved},
        )

    conflicting = sorted(set(set_attributes or {}) & set(remove_attributes or []))
    if conflicting:
        return _error(
            "ENTITY_ATTRIBUTES_CONFLICTING_KEYS",
            "Attribute keys cannot appear in both --attributes and --remove-attributes: "
            + ", ".join(conflicting),
            data={"entity_id": entity_id, "conflicting_keys": conflicting},
        )

    try:
        graph = load_entity_graph(graph_path)
    except (EntityGraphValidationError, OSError) as exc:
        return _error(
            "ENTITY_GRAPH_LOAD_FAILED",
            str(exc),
            data={"entity_id": entity_id},
        )
    entity = next((item for item in graph if item["id"] == entity_id), None)
    if entity is None:
        return _error(
            "ENTITY_NOT_FOUND",
            f"Entity not found: {entity_id}",
            data={"entity_id": entity_id},
        )

    before = dict(entity.get("attributes") or {})
    after = dict(before)
    for key, value in (set_attributes or {}).items():
        after[key] = value
    for key in remove_attributes or []:
        after.pop(key, None)

    changed_keys = sorted(
        key for key in (set_attributes or {}) if key not in before or after.get(key) != before[key]
    )
    removed_keys = sorted(key for key in (remove_attributes or []) if key in before)
    unchanged_keys = sorted(
        key for key in before if key not in changed_keys and key not in removed_keys
    )
    changed = bool(changed_keys or removed_keys)

    if preview or not changed:
        # A no-op patch computes ``after`` equal to ``before``: nothing to write.
        return _success(
            entity=entity,
            before=before,
            after=after,
            changed_keys=changed_keys,
            removed_keys=removed_keys,
            unchanged_keys=unchanged_keys,
            preview=preview,
            applied=False,
            backup_path=None,
        )

    entity["attributes"] = after
    try:
        validate_entity_graph_payload({"entities": graph})
    except EntityGraphValidationError as exc:
        entity["attributes"] = before
        return _error(
            "ENTITY_GRAPH_INVALID",
            str(exc),
            data={"entity_id": entity_id},
        )
    try:
        backup_path = _create_backup(graph_path) if backup else None
        _write_graph_atomically(graph_path=graph_path, entities=graph)
    except OSError as exc:
        return _error(
            "ENTITY_GRAPH_WRITE_FAILED",
            str(exc),
            data={"entity_id": entity_id},
        )
    return _success(
        entity=entity,
        before=before,
        after=after,
        changed_keys=changed_keys,
        removed_keys=removed_keys,
        unchanged_keys=unchanged_keys,
        preview=False,
        applied=True,
        backup_path=backup_path,
    )


def _write_graph_atomically(*, graph_path: Path, entities: list[dict[str, Any]]) -> None:
    tmp_path = graph_path.with_name(f"{graph_path.name}.tmp")
    save_entity_graph(entities, tmp_path)
    tmp_path.replace(graph_path)


def _create_backup(graph_path: Path) -> Path:
    """A timestamped copy of entity_graph.yaml (same form as maintain --delete)."""
    graph_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = graph_path.with_name(f"{graph_path.name}.backup_{timestamp}")
    index = 1
    while backup_path.exists():
        backup_path = graph_path.with_name(f"{graph_path.name}.backup_{timestamp}_{index}")
        index += 1
    backup_path.write_bytes(graph_path.read_bytes() if graph_path.exists() else b"entities: []\n")
    return backup_path


def _success(
    *,
    entity: dict[str, Any],
    before: dict[str, Any],
    after: dict[str, Any],
    changed_keys: list[str],
    removed_keys: list[str],
    unchanged_keys: list[str],
    preview: bool,
    applied: bool,
    backup_path: Path | None,
) -> dict[str, Any]:
    return {
        "success": True,
        "data": {
            "workflow": WORKFLOW,
            "preview": preview,
            "applied": applied,
            "entity_id": entity["id"],
            "entity_name": entity.get("primary_name", ""),
            "before": before,
            "after": after,
            "changed_keys": changed_keys,
            "removed_keys": removed_keys,
            "unchanged_keys": unchanged_keys,
            "backup_path": str(backup_path) if backup_path is not None else None,
        },
        "error": None,
    }


def _error(
    code: str,
    message: str,
    *,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "success": False,
        "data": data,
        "error": {
            "code": code,
            "message": message,
        },
    }
