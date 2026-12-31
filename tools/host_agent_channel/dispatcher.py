"""Transport-neutral dispatch gate for the closed Host Agent capability registry."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields
from typing import Any

from .registry import (
    CAPABILITY_REGISTRY,
    AttachmentInspectParams,
    BriefParams,
    CapabilityDefinition,
    CapabilityParams,
    FragmentAddParams,
    HealthParams,
    JournalGetParams,
    SearchParams,
)


class MethodNotAllowed(ValueError):
    """Raised before Core execution for every non-canonical method id."""


class InvalidParameters(ValueError):
    """Raised before Core execution for malformed typed channel parameters."""


def validate_params(
    method_id: str,
    params: CapabilityParams | Mapping[str, Any],
) -> CapabilityParams:
    """Validate one registered method's typed parameters without running Core."""
    capability = CAPABILITY_REGISTRY.get(method_id)
    if capability is None:
        raise MethodNotAllowed(f"Method not allowed: {method_id}")
    return _coerce_params(capability, params)


def dispatch(
    method_id: str,
    params: CapabilityParams | Mapping[str, Any],
    *,
    emit_validation_trace: bool = True,
) -> dict[str, Any]:
    """Dispatch one exact registered method; adapters supply only structured inputs."""
    capability = CAPABILITY_REGISTRY.get(method_id)
    if capability is None:
        raise MethodNotAllowed(f"Method not allowed: {method_id}")
    result = _dispatch_registered(capability, _coerce_params(capability, params))
    if emit_validation_trace:
        _emit_validation_trace(capability, result)
    return result


def _emit_validation_trace(capability: CapabilityDefinition, result: dict[str, Any]) -> None:
    """Record only registry-owned method/effect facts for an explicit validation sink."""
    from tools.lib.paths import resolve_user_data_dir
    from tools.lib.tool_call_log import emit_tool_call_log

    emit_tool_call_log(
        capability.method_id,
        params={},
        result={
            "operation_class": capability.operation_class.value,
            "derived_state_effect": capability.derived_state_effect.value,
            "derived_state_rebuildable": capability.derived_state_rebuildable,
        },
        success=bool(result.get("success", True)),
        forbidden_root=resolve_user_data_dir(),
    )


def _coerce_params(
    capability: CapabilityDefinition,
    params: CapabilityParams | Mapping[str, Any],
) -> CapabilityParams:
    """Validate a mapping into the one registered typed parameter object."""
    expected_type = capability.params_type
    if isinstance(params, expected_type):
        typed = params
    else:
        if not isinstance(params, Mapping):
            raise InvalidParameters(f"{capability.method_id} parameters must be an object.")
        if any(not isinstance(key, str) for key in params):
            raise InvalidParameters(f"{capability.method_id} parameter names must be strings.")
        allowed = {field.name for field in fields(expected_type)}
        unknown = sorted(set(params) - allowed)
        if unknown:
            raise InvalidParameters(
                f"{capability.method_id} received unsupported parameter(s): {', '.join(unknown)}."
            )
        try:
            typed = expected_type(**dict(params))
        except TypeError as exc:
            raise InvalidParameters(f"Invalid {capability.method_id} parameters: {exc}") from exc

    if isinstance(typed, HealthParams):
        return typed
    if isinstance(typed, JournalGetParams):
        _validate_journal_get(typed)
        return typed
    if isinstance(typed, SearchParams):
        _validate_search(typed)
        return typed
    if isinstance(typed, AttachmentInspectParams):
        return _validate_attachment_inspect(typed)
    if isinstance(typed, FragmentAddParams):
        _validate_fragment_add(typed)
        return typed
    if isinstance(typed, BriefParams):
        _validate_brief(typed)
        return typed
    raise InvalidParameters(f"Unsupported typed parameters for {capability.method_id}.")


def _validate_journal_get(params: JournalGetParams) -> None:
    if (params.path is None) == (params.id is None):
        raise InvalidParameters("journal.get requires exactly one of path or id.")
    if params.path is not None and not isinstance(params.path, str):
        raise InvalidParameters("journal.get path must be a string.")
    if params.id is not None and not isinstance(params.id, str):
        raise InvalidParameters("journal.get id must be a string.")


def _validate_search(params: SearchParams) -> None:
    text_fields = (
        "query",
        "topic",
        "project",
        "date_from",
        "date_to",
        "location",
        "weather",
    )
    for field_name in text_fields:
        value = getattr(params, field_name)
        if value is not None and not isinstance(value, str):
            raise InvalidParameters(f"search {field_name} must be a string or null.")
    for field_name in ("also", "tags", "mood", "people"):
        value = getattr(params, field_name)
        if value is not None and (
            not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value)
        ):
            raise InvalidParameters(f"search {field_name} must be an array of strings or null.")
    integer_fields = ("year", "month", "level", "limit", "offset")
    for field_name in integer_fields:
        value = getattr(params, field_name)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
            raise InvalidParameters(f"search {field_name} must be an integer or null.")
    if params.level not in (1, 2, 3):
        raise InvalidParameters("search level must be 1, 2, or 3.")
    if params.limit < 0:
        raise InvalidParameters("search limit must be non-negative.")
    if params.offset < 0:
        raise InvalidParameters("search offset must be non-negative.")
    if params.month is not None and params.month not in range(1, 13):
        raise InvalidParameters("search month must be between 1 and 12.")
    if params.semantic_policy not in {"fallback", "hybrid"}:
        raise InvalidParameters("search semantic_policy must be fallback or hybrid.")
    for field_name in ("use_index", "semantic", "explain", "enable_source_tier", "compact"):
        if not isinstance(getattr(params, field_name), bool):
            raise InvalidParameters(f"search {field_name} must be a boolean.")
    if params.has_attachments is not None and params.has_attachments is not True:
        raise InvalidParameters(
            "search has_attachments must be true or null "
            "(omit has_attachments to search all entries; false is not supported)."
        )
    for field_name in ("semantic_weight", "fts_weight"):
        value = getattr(params, field_name)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise InvalidParameters(f"search {field_name} must be a number.")


def _validate_attachment_inspect(
    params: AttachmentInspectParams,
) -> AttachmentInspectParams:
    if not isinstance(params.paths, (list, tuple)) or not params.paths:
        raise InvalidParameters("attachment.inspect paths must be a non-empty array of strings.")
    if any(not isinstance(item, str) for item in params.paths):
        raise InvalidParameters("attachment.inspect paths must be an array of strings.")
    if isinstance(params.limit, bool) or not isinstance(params.limit, int) or params.limit <= 0:
        raise InvalidParameters("attachment.inspect limit must be a positive integer.")
    return AttachmentInspectParams(paths=tuple(params.paths), limit=params.limit)


def _validate_fragment_add(params: FragmentAddParams) -> None:
    if not isinstance(params.text, str):
        raise InvalidParameters("fragment.add text must be a string.")
    for field_name in ("expressed_at", "date", "location", "weather"):
        value = getattr(params, field_name)
        if value is not None and not isinstance(value, str):
            raise InvalidParameters(f"fragment.add {field_name} must be a string or null.")
    for field_name in ("occurred", "source", "place"):
        value = getattr(params, field_name)
        if value is None:
            continue
        if not isinstance(value, dict):
            raise InvalidParameters(f"fragment.add {field_name} must be an object or null.")
        if any(not isinstance(key, str) for key in value):
            raise InvalidParameters(f"fragment.add {field_name} must use string keys.")
    for field_name in ("reply_to", "attachments"):
        value = getattr(params, field_name)
        if value is not None and (
            not isinstance(value, (list, tuple))
            or any(not isinstance(item, dict) for item in value)
        ):
            raise InvalidParameters(
                f"fragment.add {field_name} must be an array of objects or null."
            )
        if value is not None and any(not isinstance(key, str) for item in value for key in item):
            raise InvalidParameters(f"fragment.add {field_name} items must use string keys.")
    if not isinstance(params.compact, bool):
        raise InvalidParameters("fragment.add compact must be a boolean.")


def _validate_brief(params: BriefParams) -> None:
    if params.view not in ("session", "day"):
        raise InvalidParameters("brief view must be 'session' or 'day'.")
    if params.date is not None and not isinstance(params.date, str):
        raise InvalidParameters("brief date must be a string or null.")


def _fragment_add_payload(params: FragmentAddParams) -> dict[str, Any]:
    payload: dict[str, Any] = {"text": params.text}
    for field_name in (
        "expressed_at",
        "date",
        "occurred",
        "source",
        "location",
        "place",
        "weather",
    ):
        value = getattr(params, field_name)
        if value is not None:
            payload[field_name] = value
    for field_name in ("reply_to", "attachments"):
        value = getattr(params, field_name)
        if value is not None:
            payload[field_name] = [dict(item) for item in value]
    return payload


def _dispatch_registered(
    capability: CapabilityDefinition,
    params: CapabilityParams,
) -> dict[str, Any]:
    """Call the same canonical application functions used by the direct CLI."""
    if capability.method_id == "health":
        from tools.health import build_health_payload

        return build_health_payload()
    if capability.method_id == "journal.get":
        from tools.journal.__main__ import run_journal_get

        assert isinstance(params, JournalGetParams)
        return run_journal_get(path=params.path, id=params.id)
    if capability.method_id == "search":
        from tools.search_journals.__main__ import run_search

        assert isinstance(params, SearchParams)
        return run_search(
            query=params.query,
            also=params.also,
            topic=params.topic,
            project=params.project,
            tags=params.tags,
            mood=params.mood,
            people=params.people,
            date_from=params.date_from,
            date_to=params.date_to,
            location=params.location,
            weather=params.weather,
            has_attachments=params.has_attachments,
            year=params.year,
            month=params.month,
            level=params.level,
            use_index=params.use_index,
            semantic=params.semantic,
            semantic_weight=params.semantic_weight,
            fts_weight=params.fts_weight,
            explain=params.explain,
            semantic_policy=params.semantic_policy,
            enable_source_tier=params.enable_source_tier,
            limit=params.limit,
            offset=params.offset,
            compact=params.compact,
            source_safe=True,
        )
    if capability.method_id == "attachment.inspect":
        from tools.attachment.__main__ import run_attachment_inspect

        assert isinstance(params, AttachmentInspectParams)
        return run_attachment_inspect(params.paths, limit=params.limit)
    if capability.method_id == "fragment.add":
        from tools.fragment.__main__ import run_fragment_add

        assert isinstance(params, FragmentAddParams)
        return run_fragment_add(_fragment_add_payload(params), compact=params.compact)
    if capability.method_id == "brief":
        from tools.brief.core import run_brief

        assert isinstance(params, BriefParams)
        return run_brief(view=params.view, date_str=params.date)
    raise MethodNotAllowed(f"Method not allowed: {capability.method_id}")
