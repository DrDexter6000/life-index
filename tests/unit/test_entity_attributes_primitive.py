#!/usr/bin/env python3
"""Tests for the preview-first entity attribute patch primitive."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tools.entity.attributes import RESERVED_ATTRIBUTE_KEYS, run_update_attributes
from tools.lib.entity_graph import load_entity_graph, save_entity_graph


def _base_graph() -> list[dict[str, Any]]:
    return [
        {
            "id": "actor-alice",
            "type": "actor",
            "primary_name": "Alice",
            "aliases": [],
            "attributes": {"kind": "human", "street": "老街 1 号"},
            "relationships": [
                {
                    "target": "actor-bob",
                    "relation": "friend_of",
                    "source": "user",
                    "status": "confirmed",
                    "created_at": "2026-07-01T00:00:00+00:00",
                    "evidence": [],
                }
            ],
            "source": "user",
            "status": "confirmed",
        },
        {
            "id": "actor-bob",
            "type": "actor",
            "primary_name": "Bob",
            "aliases": [],
            "attributes": {"kind": "human"},
            "relationships": [],
            "source": "user",
            "status": "confirmed",
        },
    ]


def _save_graph(data_dir: Path, graph: list[dict[str, Any]] | None = None) -> Path:
    graph_path = data_dir / "entity_graph.yaml"
    save_entity_graph(graph or _base_graph(), graph_path)
    return graph_path


def _alice(graph_path: Path) -> dict[str, Any]:
    graph = load_entity_graph(graph_path)
    return next(entity for entity in graph if entity["id"] == "actor-alice")


def test_preview_reports_diff_without_mutating_disk(isolated_data_dir: Path) -> None:
    graph_path = _save_graph(isolated_data_dir)
    before_bytes = graph_path.read_bytes()

    result = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes={"street": "新街 2 号", "notes": "换了工作"},
        remove_attributes=["not-there"],
        preview=True,
        apply=False,
    )

    assert result["success"] is True
    data = result["data"]
    assert data["workflow"] == "maintain.update_attributes"
    assert data["preview"] is True
    assert data["applied"] is False
    assert data["before"] == {"kind": "human", "street": "老街 1 号"}
    assert data["after"] == {"kind": "human", "street": "新街 2 号", "notes": "换了工作"}
    assert data["changed_keys"] == ["notes", "street"]
    assert data["removed_keys"] == []
    assert data["unchanged_keys"] == ["kind"]
    assert graph_path.read_bytes() == before_bytes


def test_apply_merges_attributes_and_preserves_the_rest(isolated_data_dir: Path) -> None:
    graph_path = _save_graph(isolated_data_dir)

    result = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes={"street": "新街 2 号", "notes": "换了工作"},
        remove_attributes=None,
        preview=False,
        apply=True,
        backup=True,
    )

    assert result["success"] is True
    assert result["data"]["applied"] is True
    assert result["data"]["backup_path"] is not None
    assert Path(result["data"]["backup_path"]).exists()
    alice = _alice(graph_path)
    # New keys merged, existing unrelated keys and relationships untouched.
    assert alice["attributes"] == {
        "kind": "human",
        "street": "新街 2 号",
        "notes": "换了工作",
    }
    assert len(alice["relationships"]) == 1
    assert alice["relationships"][0]["target"] == "actor-bob"
    bob = next(entity for entity in load_entity_graph(graph_path) if entity["id"] == "actor-bob")
    assert bob["attributes"] == {"kind": "human"}


def test_remove_attributes_removes_only_the_named_keys(isolated_data_dir: Path) -> None:
    graph_path = _save_graph(isolated_data_dir)

    result = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes=None,
        remove_attributes=["street"],
        preview=False,
        apply=True,
    )

    assert result["success"] is True
    assert result["data"]["removed_keys"] == ["street"]
    alice = _alice(graph_path)
    assert alice["attributes"] == {"kind": "human"}
    assert len(alice["relationships"]) == 1


def test_reserved_self_anchor_keys_are_refused_without_writes(
    isolated_data_dir: Path,
) -> None:
    graph_path = _save_graph(isolated_data_dir)
    before_bytes = graph_path.read_bytes()

    for set_payload, remove_payload in (
        ({"self": True}, None),
        ({"self_source": "user"}, None),
        (None, ["self_created_at"]),
    ):
        result = run_update_attributes(
            graph_path=graph_path,
            entity_id="actor-alice",
            set_attributes=set_payload,
            remove_attributes=remove_payload,
            preview=False,
            apply=True,
        )

        assert result["success"] is False
        assert result["error"]["code"] == "ENTITY_ATTRIBUTES_RESERVED_KEY"
        assert "--set-self" in result["error"]["message"]
        assert "--unset-self" in result["error"]["message"]
        assert graph_path.read_bytes() == before_bytes


def test_reserved_keys_constant_matches_the_self_anchor_contract() -> None:
    assert RESERVED_ATTRIBUTE_KEYS == ("self", "self_source", "self_created_at")


def test_unknown_entity_returns_clean_not_found_without_writes(
    isolated_data_dir: Path,
) -> None:
    graph_path = _save_graph(isolated_data_dir)
    before_bytes = graph_path.read_bytes()

    result = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-missing",
        set_attributes={"street": "anywhere"},
        remove_attributes=None,
        preview=False,
        apply=True,
    )

    assert result["success"] is False
    assert result["error"]["code"] == "ENTITY_NOT_FOUND"
    assert result["data"] == {"entity_id": "actor-missing"}
    assert graph_path.read_bytes() == before_bytes


def test_mode_and_change_requirements_are_enforced(isolated_data_dir: Path) -> None:
    graph_path = _save_graph(isolated_data_dir)
    before_bytes = graph_path.read_bytes()

    both_modes = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes={"street": "x"},
        remove_attributes=None,
        preview=True,
        apply=True,
    )
    assert both_modes["error"]["code"] == "ENTITY_MAINTAIN_ATTRIBUTES_MODE_REQUIRED"

    no_mode = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes={"street": "x"},
        remove_attributes=None,
        preview=False,
        apply=False,
    )
    assert no_mode["error"]["code"] == "ENTITY_MAINTAIN_ATTRIBUTES_MODE_REQUIRED"

    no_change = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes=None,
        remove_attributes=None,
        preview=True,
        apply=False,
    )
    assert no_change["error"]["code"] == "ENTITY_MAINTAIN_ATTRIBUTES_CHANGE_REQUIRED"

    no_id = run_update_attributes(
        graph_path=graph_path,
        entity_id=None,
        set_attributes={"street": "x"},
        remove_attributes=None,
        preview=True,
        apply=False,
    )
    assert no_id["error"]["code"] == "ENTITY_MAINTAIN_ATTRIBUTES_ID_REQUIRED"

    assert graph_path.read_bytes() == before_bytes


def test_no_op_apply_does_not_touch_the_graph_file(isolated_data_dir: Path) -> None:
    graph_path = _save_graph(isolated_data_dir)
    before_bytes = graph_path.read_bytes()

    result = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes={"street": "老街 1 号"},
        remove_attributes=["absent-key"],
        preview=False,
        apply=True,
    )

    assert result["success"] is True
    assert result["data"]["applied"] is False
    assert result["data"]["changed_keys"] == []
    assert result["data"]["removed_keys"] == []
    assert graph_path.read_bytes() == before_bytes


def test_parse_attributes_payload_accepts_object_and_file(tmp_path: Path) -> None:
    from tools.entity.__main__ import _parse_attributes_payload

    inline = _parse_attributes_payload('{"street": "新街", "depth": 2}')
    assert inline == {"street": "新街", "depth": 2}

    payload_file = tmp_path / "attrs.json"
    payload_file.write_text('{"notes": "from file"}', encoding="utf-8")
    assert _parse_attributes_payload(f"@{payload_file}") == {"notes": "from file"}

    assert _parse_attributes_payload(None) is None

    with pytest.raises(SystemExit):
        _parse_attributes_payload("{not json")
    with pytest.raises(SystemExit):
        _parse_attributes_payload('["not an object"]')
    with pytest.raises(SystemExit):
        _parse_attributes_payload("@missing-file.json")


def test_parse_remove_attribute_keys_flattens_commas() -> None:
    from tools.entity.__main__ import _parse_remove_attribute_keys

    assert _parse_remove_attribute_keys([]) is None
    assert _parse_remove_attribute_keys(["a", " b , c "]) == ["a", "b", "c"]
    assert _parse_remove_attribute_keys([" , "]) is None


def test_conflicting_set_and_remove_keys_refused_without_mutating_graph(
    isolated_data_dir: Path,
) -> None:
    graph_path = _save_graph(isolated_data_dir)
    before_bytes = graph_path.read_bytes()

    result = run_update_attributes(
        graph_path=graph_path,
        entity_id="actor-alice",
        set_attributes={"street": "新街", "ghost": "v"},
        remove_attributes=["street", "ghost"],
        preview=False,
        apply=True,
        backup=True,
    )

    assert result["success"] is False
    assert result["error"]["code"] == "ENTITY_ATTRIBUTES_CONFLICTING_KEYS"
    assert result["data"]["conflicting_keys"] == ["ghost", "street"]
    assert graph_path.read_bytes() == before_bytes
    assert list(graph_path.parent.glob("*.backup_*")) == []
