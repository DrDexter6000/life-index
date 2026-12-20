"""Contract tests for the transport-neutral Host Agent capability registry."""

from __future__ import annotations

from dataclasses import MISSING, FrozenInstanceError, fields
from types import MappingProxyType
from typing import Any, cast

import pytest


def test_registry_is_the_single_exact_closed_authority() -> None:
    """Exactly the approved six method IDs may be exposed by the registry."""
    from tools.host_agent_channel.registry import (
        CAPABILITY_REGISTRY,
        AttachmentInspectParams,
        BriefParams,
        DerivedStateEffect,
        FragmentAddParams,
        HealthParams,
        JournalGetParams,
        OperationClass,
        SearchParams,
        projection_annotations,
    )

    assert tuple(CAPABILITY_REGISTRY) == (
        "health",
        "journal.get",
        "search",
        "attachment.inspect",
        "fragment.add",
        "brief",
    )
    assert "write" not in CAPABILITY_REGISTRY
    assert isinstance(CAPABILITY_REGISTRY, MappingProxyType)
    assert OperationClass.READ.value == "read"
    assert OperationClass.WRITE.value == "write"

    assert CAPABILITY_REGISTRY["health"].params_type is HealthParams
    assert CAPABILITY_REGISTRY["journal.get"].params_type is JournalGetParams
    assert CAPABILITY_REGISTRY["search"].params_type is SearchParams
    assert CAPABILITY_REGISTRY["attachment.inspect"].params_type is AttachmentInspectParams
    assert CAPABILITY_REGISTRY["fragment.add"].params_type is FragmentAddParams
    assert CAPABILITY_REGISTRY["brief"].params_type is BriefParams

    assert {capability.operation_class for capability in CAPABILITY_REGISTRY.values()} == {
        OperationClass.READ,
        OperationClass.WRITE,
    }
    for method_id in ("health", "journal.get", "search", "attachment.inspect", "brief"):
        assert CAPABILITY_REGISTRY[method_id].operation_class is OperationClass.READ
    assert CAPABILITY_REGISTRY["fragment.add"].operation_class is OperationClass.WRITE

    assert CAPABILITY_REGISTRY["health"].derived_state_effect is DerivedStateEffect.NONE
    assert CAPABILITY_REGISTRY["journal.get"].derived_state_effect is DerivedStateEffect.NONE
    assert CAPABILITY_REGISTRY["search"].derived_state_effect is DerivedStateEffect.INDEX_REFRESH
    assert CAPABILITY_REGISTRY["attachment.inspect"].derived_state_effect is DerivedStateEffect.NONE
    assert (
        CAPABILITY_REGISTRY["fragment.add"].derived_state_effect is DerivedStateEffect.INDEX_REFRESH
    )
    assert CAPABILITY_REGISTRY["brief"].derived_state_effect is DerivedStateEffect.NONE

    assert CAPABILITY_REGISTRY["health"].derived_state_paths == ()
    assert CAPABILITY_REGISTRY["journal.get"].derived_state_paths == ()
    assert CAPABILITY_REGISTRY["search"].derived_state_paths == (".index",)
    assert CAPABILITY_REGISTRY["search"].derived_state_rebuildable is True
    assert CAPABILITY_REGISTRY["attachment.inspect"].derived_state_paths == ()
    assert CAPABILITY_REGISTRY["attachment.inspect"].derived_state_rebuildable is False
    # Phase 2B-2: fragment.add now also refreshes the Index B navigation tree.
    assert CAPABILITY_REGISTRY["fragment.add"].derived_state_paths == (
        ".index",
        ".life-index/index-b",
    )
    assert CAPABILITY_REGISTRY["fragment.add"].derived_state_rebuildable is True
    assert CAPABILITY_REGISTRY["brief"].derived_state_paths == ()
    assert CAPABILITY_REGISTRY["brief"].derived_state_rebuildable is False

    for capability in CAPABILITY_REGISTRY.values():
        assert capability.destructive is False
        assert capability.open_world is False
    for method_id in ("health", "journal.get", "attachment.inspect", "brief"):
        assert CAPABILITY_REGISTRY[method_id].idempotent is True
    for method_id in ("search", "fragment.add"):
        assert CAPABILITY_REGISTRY[method_id].idempotent is False

    assert {
        method_id: projection_annotations(capability)
        for method_id, capability in CAPABILITY_REGISTRY.items()
    } == {
        "health": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "journal.get": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "search": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "attachment.inspect": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "fragment.add": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "brief": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }


def test_parameter_dataclasses_are_frozen_typed_and_fully_described() -> None:
    """Every projected field carries a description; new params are immutable."""
    from tools.host_agent_channel.registry import (
        AttachmentInspectParams,
        BriefParams,
        FragmentAddParams,
    )

    inspect_fields = {definition.name: definition for definition in fields(AttachmentInspectParams)}
    assert set(inspect_fields) == {"paths", "limit"}
    assert inspect_fields["paths"].default is MISSING
    assert inspect_fields["limit"].default == 50
    for definition in inspect_fields.values():
        assert isinstance(definition.metadata.get("description"), str)
        assert definition.metadata["description"]

    fragment_fields = {definition.name: definition for definition in fields(FragmentAddParams)}
    assert set(fragment_fields) == {
        "text",
        "expressed_at",
        "date",
        "occurred",
        "source",
        "location",
        "place",
        "weather",
        "reply_to",
        "attachments",
        "compact",
    }
    assert fragment_fields["text"].default is MISSING
    assert fragment_fields["compact"].default is False
    for definition in fragment_fields.values():
        assert isinstance(definition.metadata.get("description"), str)
        assert definition.metadata["description"]

    inspect_params = AttachmentInspectParams(paths=("photo.jpg",))
    assert inspect_params.limit == 50
    with pytest.raises(FrozenInstanceError):
        cast(Any, inspect_params).limit = 2

    fragment_params = FragmentAddParams(text="记一下")
    assert fragment_params.compact is False
    with pytest.raises(FrozenInstanceError):
        cast(Any, fragment_params).text = "改一下"

    brief_fields = {definition.name: definition for definition in fields(BriefParams)}
    assert set(brief_fields) == {"view", "date"}
    assert brief_fields["view"].default == "session"
    assert brief_fields["date"].default is None
    for definition in brief_fields.values():
        assert isinstance(definition.metadata.get("description"), str)
        assert definition.metadata["description"]

    brief_params = BriefParams()
    assert brief_params.view == "session"
    assert brief_params.date is None
    with pytest.raises(FrozenInstanceError):
        cast(Any, brief_params).view = "day"


def test_registry_is_runtime_immutable_and_owns_capability_descriptions() -> None:
    """The closed registry rejects mutation and owns the projection facts."""
    from tools.host_agent_channel.registry import CAPABILITY_REGISTRY

    mutable_registry = cast(Any, CAPABILITY_REGISTRY)
    try:
        with pytest.raises(TypeError):
            mutable_registry["write"] = CAPABILITY_REGISTRY["health"]
    finally:
        if isinstance(mutable_registry, dict):
            mutable_registry.pop("write", None)

    search = CAPABILITY_REGISTRY["search"]
    assert "Logical read" in search.description
    assert "may refresh only rebuildable `.index` derived state" in search.description
    for protected_target in (
        "journals",
        "frontmatter",
        "attachments",
        "entity graph",
        "metadata cache",
        "search metrics",
    ):
        assert protected_target in search.description

    for method_id in ("health", "journal.get", "attachment.inspect", "brief"):
        description = CAPABILITY_REGISTRY[method_id].description
        assert "Logical read" in description
        assert "no derived-state write" in description

    attachment = CAPABILITY_REGISTRY["attachment.inspect"]
    assert "physically read-only" in attachment.description

    brief = CAPABILITY_REGISTRY["brief"]
    assert "physically read-only" in brief.description
    assert "no subprocesses" in brief.description

    fragment = CAPABILITY_REGISTRY["fragment.add"]
    for token in (
        "canonical create-only fragment",
        "`Journals/`",
        "`attachments/`",
        "rebuildable derived state",
        "`.index`",
        "`.life-index/index-b`",
        "`life-index fragment add`",
        "never overwrites or deletes",
        "no network or LLM",
    ):
        assert token in fragment.description


def test_forbidden_method_is_rejected_before_any_core_handler_runs(monkeypatch) -> None:
    """Write/case-variant methods never reach the registered-handler boundary."""
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("a forbidden method reached a Core handler")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.MethodNotAllowed, match="write"):
        dispatcher.dispatch("write", {"title": "must not run"})
    with pytest.raises(dispatcher.MethodNotAllowed, match="SEARCH"):
        dispatcher.dispatch("SEARCH", {"query": "must not run"})
