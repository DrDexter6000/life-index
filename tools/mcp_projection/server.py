"""Build the optional generic MCP projection from the canonical registry."""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Mapping
from dataclasses import MISSING, fields
from typing import Annotated, Any, Callable, cast, get_type_hints

from tools.host_agent_channel.dispatcher import (
    InvalidParameters,
    MethodNotAllowed,
    dispatch,
    validate_params,
)
from tools.host_agent_channel.registry import (
    CAPABILITY_REGISTRY,
    CapabilityDefinition,
    projection_annotations,
    projection_meta,
)

# MCP wire tool names are the canonical dotted method ids with the dots
# replaced by underscores. The canonical registry (CAPABILITY_REGISTRY) stays
# the single source of truth; this projection never adds or renames methods.
WIRE_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class OptionalMcpDependencyError(RuntimeError):
    """Raised only when the optional projection entrypoint lacks its SDK."""


def wire_name_for(method_id: str) -> str:
    """Project one canonical dotted method id onto its MCP wire tool name."""
    return method_id.replace(".", "_")


def build_wire_to_canonical(registry: Mapping[str, CapabilityDefinition]) -> dict[str, str]:
    """Derive the collision-checked 1:1 wire-name → canonical-id mapping.

    Every registered capability must project onto a distinct, MCP-safe wire
    name; a collision or an unsafe name is a registry bug that must fail the
    server build instead of silently shadowing a tool.
    """
    wire_to_canonical: dict[str, str] = {}
    for method_id in registry:
        wire_name = wire_name_for(method_id)
        if not WIRE_NAME_PATTERN.fullmatch(wire_name):
            raise ValueError(
                f"Registry method {method_id!r} projects onto an invalid "
                f"MCP wire name: {wire_name!r}"
            )
        clash = wire_to_canonical.get(wire_name)
        if clash is not None:
            raise ValueError(
                f"Registry methods {clash!r} and {method_id!r} both project onto "
                f"the same MCP wire name {wire_name!r}"
            )
        wire_to_canonical[wire_name] = method_id
    return wire_to_canonical


def _load_mcp_components() -> tuple[Any, Any, Any, Any]:
    """Import the optional SDK only when a projection is actually created."""
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.server.fastmcp.exceptions import ToolError
        from mcp.types import TextContent, ToolAnnotations
    except ModuleNotFoundError as exc:
        raise OptionalMcpDependencyError(
            "The optional MCP projection requires mcp==1.27.2; "
            "install Life Index with the mcp extra."
        ) from exc
    return FastMCP, ToolAnnotations, ToolError, TextContent


def _registry_tool_callable(
    capability: CapabilityDefinition, field_factory: Callable[..., Any]
) -> Callable[..., dict[str, Any]]:
    """Create an SDK callable whose signature comes exclusively from the registry."""
    type_hints = get_type_hints(capability.params_type)
    signature_params: list[inspect.Parameter] = []
    annotated = cast(Any, Annotated)
    for definition in fields(capability.params_type):
        default = definition.default
        if default is MISSING:
            default = inspect.Parameter.empty
        annotation = annotated[
            type_hints[definition.name],
            field_factory(description=definition.metadata["description"]),
        ]
        signature_params.append(
            inspect.Parameter(
                definition.name,
                kind=inspect.Parameter.KEYWORD_ONLY,
                default=default,
                annotation=annotation,
            )
        )

    def invoke(**params: Any) -> dict[str, Any]:
        return dispatch(
            capability.method_id,
            {name: value for name, value in params.items() if value is not None},
            emit_validation_trace=False,
        )

    invoke.__name__ = wire_name_for(capability.method_id)
    invoke.__doc__ = capability.description
    invoke.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        parameters=signature_params,
        return_annotation=dict[str, Any],
    )
    return invoke


def _compact_json_text(result: dict[str, Any]) -> str:
    """Serialize one canonical envelope as compact single-line UTF-8 JSON."""
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def create_mcp_server() -> Any:
    """Create a stdio-capable MCP server with exactly the registered tools."""
    FastMCP, ToolAnnotations, ToolError, TextContent = _load_mcp_components()
    from pydantic import Field

    wire_to_canonical = build_wire_to_canonical(CAPABILITY_REGISTRY)

    class _StrictRegistryFastMCP(FastMCP):  # type: ignore[misc, valid-type]
        async def call_tool(
            self,
            name: str,
            arguments: dict[str, Any] | None = None,
        ) -> Any:
            tool = self._tool_manager.get_tool(name)
            canonical_method = wire_to_canonical.get(name)
            if tool is None or canonical_method is None:
                # Never fabricate a mapping: only the exact projected wire names
                # are callable (a raw dotted canonical id is unknown here too).
                raise ToolError(f"Unknown tool: {name}")
            raw_arguments = {} if arguments is None else arguments
            try:
                validate_params(canonical_method, raw_arguments)
            except (InvalidParameters, MethodNotAllowed) as exc:
                # Keep the structured refusal parseable: the ToolError text is
                # one JSON object so host agents can read error.code,
                # error.method, and the exact original error.message.
                raise ToolError(
                    json.dumps(
                        {
                            "success": False,
                            "error": {
                                "code": (
                                    "METHOD_NOT_ALLOWED"
                                    if isinstance(exc, MethodNotAllowed)
                                    else "INVALID_PARAMETERS"
                                ),
                                "method": canonical_method,
                                "message": str(exc),
                            },
                        },
                        ensure_ascii=False,
                    )
                ) from exc
            try:
                result = dispatch(
                    canonical_method,
                    {key: value for key, value in raw_arguments.items() if value is not None},
                    emit_validation_trace=False,
                )
                # Direct compact single-line JSON text: same dict fields and
                # isError semantics as the SDK conversion, without its
                # indent=2 whitespace bloat and without monkey-patching FastMCP.
                return [TextContent(type="text", text=_compact_json_text(result))]
            except Exception as exc:
                raise ToolError(
                    json.dumps(
                        {
                            "success": False,
                            "error": {
                                "code": "TOOL_EXECUTION_ERROR",
                                "method": canonical_method,
                                "message": str(exc),
                            },
                        },
                        ensure_ascii=False,
                    )
                ) from exc

    server = _StrictRegistryFastMCP("Life Index Core Projection")
    for capability in CAPABILITY_REGISTRY.values():
        server.add_tool(
            _registry_tool_callable(capability, Field),
            name=wire_name_for(capability.method_id),
            description=capability.description,
            annotations=ToolAnnotations(**projection_annotations(capability)),
            meta=projection_meta(capability),
            structured_output=False,
        )
    return server


def run_stdio() -> None:
    """Run the optional SDK-managed stdio projection."""
    create_mcp_server().run(transport="stdio")
