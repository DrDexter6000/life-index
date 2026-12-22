"""Contract tests for the removable generic MCP projection."""

from __future__ import annotations

import ast
import asyncio
import json
import re
from copy import deepcopy
from dataclasses import fields
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECTION_ROOT = REPO_ROOT / "tools" / "mcp_projection"
MCP_SDK_VERSION = "1.27.2"

# The MCP wire names are the canonical dotted registry ids with dots replaced
# by underscores; the dotted canonical ids themselves are never exposed.
EXPECTED_WIRE_NAMES = {
    "health",
    "search",
    "journal_get",
    "attachment_inspect",
    "fragment_add",
    "brief",
}
WIRE_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


@pytest.fixture
def optional_mcp_sdk() -> None:
    """Skip only the runtime projection checks without the pinned optional SDK."""
    try:
        installed_version = version("mcp")
    except PackageNotFoundError:
        pytest.skip(f"requires optional mcp=={MCP_SDK_VERSION}")
    if installed_version != MCP_SDK_VERSION:
        pytest.skip(f"requires optional mcp=={MCP_SDK_VERSION}; found mcp=={installed_version}")


def _tool_map(server: Any) -> dict[str, Any]:
    return {tool.name: tool for tool in asyncio.run(server.list_tools())}


def _seed_journal(data_dir: Path) -> str:
    journal_path = data_dir / "Journals" / "2026" / "05" / "life-index_2026-05-28_001.md"
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    journal_path.write_text(
        "---\n"
        'title: "bounded projection entry"\n'
        "date: 2026-05-28\n"
        'topic: ["work"]\n'
        "---\n"
        "needle is present in this journal.\n",
        encoding="utf-8",
    )
    return journal_path.relative_to(data_dir).as_posix()


def _make_probe_photo(path: Path) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[271] = "Apple"
    exif[272] = "iPhone 15 Pro"
    exif.get_ifd(0x8769)[36867] = "2026:09:08 18:45:00"
    exif.get_ifd(0x8769)[0x9011] = "+08:00"
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (29.0, 33.0, 45.0)
    gps_ifd[3] = "E"
    gps_ifd[4] = (106.0, 33.0, 12.0)
    Image.new("RGB", (24, 32), (10, 20, 30)).save(path, format="JPEG", exif=exif.tobytes())
    return path


def _call_tool_json(server: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = asyncio.run(server.call_tool(name, arguments))
    if isinstance(result, tuple):
        result = result[0]
    assert isinstance(result, list) and result
    text = result[0].text
    assert isinstance(text, str)
    return json.loads(text)


def _roundtrip_call_tool(server: Any, name: str, arguments: dict[str, Any]) -> Any:
    from mcp.shared.memory import create_connected_server_and_client_session

    async def call() -> Any:
        async with create_connected_server_and_client_session(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(call())


def _call_tool_result_json(result: Any) -> dict[str, Any]:
    assert result.isError is False
    content = result.content
    assert content
    text = content[0].text
    assert isinstance(text, str)
    return json.loads(text)


def _fragment_files(data_dir: Path) -> list[Path]:
    journals = data_dir / "Journals"
    if not journals.exists():
        return []
    return sorted(journals.rglob("life-index_*.md"))


def _snapshot(root: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        snapshot[f"{relative}/" if path.is_dir() else relative] = (
            "directory" if path.is_dir() else sha256(path.read_bytes()).hexdigest()
        )
    return snapshot


def _non_index_snapshot(snapshot: dict[str, str]) -> dict[str, str]:
    return {
        path: value
        for path, value in snapshot.items()
        if path != ".index/" and not path.startswith(".index/")
    }


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_projection_exposes_only_registry_tools_with_registry_owned_metadata() -> None:
    from tools.host_agent_channel.registry import (
        CAPABILITY_REGISTRY,
        projection_annotations,
        projection_meta,
    )
    from tools.mcp_projection.server import create_mcp_server, wire_name_for

    server = create_mcp_server()
    tools = _tool_map(server)

    expected_annotations = {
        "health": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["health"].idempotent,
            "openWorldHint": False,
        },
        "journal_get": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["journal.get"].idempotent,
            "openWorldHint": False,
        },
        "search": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["search"].idempotent,
            "openWorldHint": False,
        },
        "attachment_inspect": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["attachment.inspect"].idempotent,
            "openWorldHint": False,
        },
        "fragment_add": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["fragment.add"].idempotent,
            "openWorldHint": False,
        },
        "brief": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["brief"].idempotent,
            "openWorldHint": False,
        },
    }

    assert set(tools) == EXPECTED_WIRE_NAMES
    for method_id, capability in CAPABILITY_REGISTRY.items():
        wire_name = wire_name_for(method_id)
        assert wire_name == method_id.replace(".", "_")
        tool = tools[wire_name]
        assert tool.description == capability.description
        assert tool.annotations is not None
        assert tool.annotations.model_dump(exclude_none=True) == expected_annotations[wire_name]
        assert projection_annotations(capability) == expected_annotations[wire_name]
        assert tool.meta == projection_meta(capability)
        assert tool.meta["method_id"] == method_id
        assert tool.meta["operation_class"] == capability.operation_class.value
        assert tool.meta["derived_state_effect"] == capability.derived_state_effect.value
        properties = tool.inputSchema.get("properties", {})
        expected_fields = {field.name: field for field in fields(capability.params_type)}
        assert set(properties) == set(expected_fields)
        for name, definition in expected_fields.items():
            assert properties[name]["description"] == definition.metadata["description"]

    search = CAPABILITY_REGISTRY["search"]
    assert tools["search"].description == search.description
    assert "may refresh only rebuildable `.index` derived state" in search.description

    inspect_schema = tools["attachment_inspect"].inputSchema
    assert inspect_schema["required"] == ["paths"]
    inspect_properties = inspect_schema["properties"]
    assert inspect_properties["paths"]["type"] == "array"
    assert inspect_properties["paths"]["items"]["type"] == "string"
    assert inspect_properties["limit"]["type"] == "integer"
    assert inspect_properties["limit"]["default"] == 50
    assert "limit" not in inspect_schema["required"]

    fragment_schema = tools["fragment_add"].inputSchema
    assert fragment_schema["required"] == ["text"]
    fragment_properties = fragment_schema["properties"]
    assert fragment_properties["text"]["type"] == "string"
    assert fragment_properties["compact"]["type"] == "boolean"
    assert fragment_properties["compact"]["default"] is False
    for field_name in ("occurred", "source", "place"):
        schema_types = {
            option.get("type") for option in fragment_properties[field_name].get("anyOf", [])
        }
        assert {"object", "null"} <= schema_types
    for field_name in ("reply_to", "attachments"):
        options = fragment_properties[field_name].get("anyOf", [])
        array_options = [option for option in options if option.get("type") == "array"]
        assert array_options and array_options[0]["items"]["type"] == "object"
    for optional_field in (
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
    ):
        assert optional_field not in fragment_schema["required"]

    brief_capability = CAPABILITY_REGISTRY["brief"]
    brief_schema = tools["brief"].inputSchema
    brief_properties = brief_schema["properties"]
    expected_brief_fields = {field.name: field for field in fields(brief_capability.params_type)}
    assert set(brief_properties) == set(expected_brief_fields) == {"view", "date"}
    for name, definition in expected_brief_fields.items():
        assert brief_properties[name]["description"] == definition.metadata["description"]
    assert brief_properties["view"]["default"] == "session"
    assert brief_properties["date"]["default"] is None
    assert brief_schema.get("required", []) == []


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_wire_tool_names_are_exactly_the_projected_registry_ids() -> None:
    """Wire names are strictly the underscore projections — no dual exposure.

    The dotted canonical ids stay the registry's single source of truth, but the
    MCP surface exposes exactly one tool per capability under its underscore
    wire name; a raw dotted name is never a callable MCP tool.
    """
    from tools.host_agent_channel.registry import CAPABILITY_REGISTRY
    from tools.mcp_projection.server import build_wire_to_canonical, create_mcp_server

    server = create_mcp_server()
    tools = _tool_map(server)

    assert set(tools) == EXPECTED_WIRE_NAMES
    for wire_name in tools:
        assert WIRE_NAME_PATTERN.fullmatch(wire_name), wire_name
        assert "." not in wire_name
    # No dotted tool name is exposed alongside its wire name: the only registry
    # ids that may appear verbatim are those without a dot (health, search, brief).
    dotted_registry_ids = {name for name in CAPABILITY_REGISTRY if "." in name}
    assert dotted_registry_ids == {"journal.get", "attachment.inspect", "fragment.add"}
    assert set(tools).isdisjoint(dotted_registry_ids)

    mapping = build_wire_to_canonical(CAPABILITY_REGISTRY)
    assert mapping == {
        "health": "health",
        "search": "search",
        "journal_get": "journal.get",
        "attachment_inspect": "attachment.inspect",
        "fragment_add": "fragment.add",
        "brief": "brief",
    }
    # The mapping is 1:1 in both directions and derives from the registry ids.
    assert len(mapping) == len(CAPABILITY_REGISTRY)
    assert set(mapping.values()) == set(CAPABILITY_REGISTRY)
    assert set(mapping) == {method_id.replace(".", "_") for method_id in CAPABILITY_REGISTRY}


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_read_tools_never_create_or_append_validation_trace(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.mcp_projection.server import create_mcp_server

    journal_path = _seed_journal(isolated_data_dir)
    before = _snapshot(isolated_data_dir)
    trace_path = tmp_path / "external-trace" / "tool-calls.jsonl"
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    server = create_mcp_server()

    assert asyncio.run(server.call_tool("health", {}))
    assert _snapshot(isolated_data_dir) == before
    assert not trace_path.exists(), "MCP health must not create an external dispatcher trace."

    trace_path.parent.mkdir()
    trace_before = b"pre-existing direct validation evidence\n"
    trace_path.write_bytes(trace_before)

    assert asyncio.run(server.call_tool("journal_get", {"path": journal_path}))
    assert _snapshot(isolated_data_dir) == before
    assert trace_path.read_bytes() == trace_before


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_search_can_refresh_only_index_and_never_validation_trace(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.mcp_projection.server import create_mcp_server

    _seed_journal(isolated_data_dir)
    trace_path = tmp_path / "external-trace" / "tool-calls.jsonl"
    trace_path.parent.mkdir()
    trace_before = b"pre-existing direct validation evidence\n"
    trace_path.write_bytes(trace_before)
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    before = _snapshot(isolated_data_dir)

    server = create_mcp_server()
    assert asyncio.run(server.call_tool("search", {"query": "needle"}))

    after = _snapshot(isolated_data_dir)
    assert _non_index_snapshot(after) == _non_index_snapshot(before)
    changed_paths = {
        path for path in set(before) | set(after) if before.get(path) != after.get(path)
    }
    assert changed_paths
    assert all(path == ".index/" or path.startswith(".index/") for path in changed_paths)
    assert trace_path.read_bytes() == trace_before


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_attachment_inspect_single_and_batch_never_writes(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.mcp_projection.server import create_mcp_server

    photo = _make_probe_photo(tmp_path / "local-photos" / "a.jpg")
    folder = photo.parent
    _make_probe_photo(folder / "b.jpg")
    archived = isolated_data_dir / "attachments" / "2026" / "09" / "archived.jpg"
    archived.parent.mkdir(parents=True)
    archived.write_bytes(photo.read_bytes())
    trace_path = tmp_path / "external-trace" / "tool-calls.jsonl"
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    before = _snapshot(isolated_data_dir)
    server = create_mcp_server()

    single = _call_tool_json(
        server,
        "attachment_inspect",
        {"paths": ["attachments/2026/09/archived.jpg"]},
    )
    assert single["success"] is True
    assert single["schema_version"] == "m18.attachment-inspect.v1"
    assert single["data"]["exif"]["capture_time_iso"] == "2026-09-08T18:45:00"

    batch = _call_tool_json(server, "attachment_inspect", {"paths": [str(folder)]})
    assert batch["success"] is True
    assert batch["schema_version"] == "m18.attachment-inspect-batch.v1"
    assert [Path(item["path"]).name for item in batch["data"]["items"]] == ["a.jpg", "b.jpg"]
    assert _snapshot(isolated_data_dir) == before
    assert not trace_path.exists()


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_fragment_add_compact_commits_verbatim_chinese_with_attachment_exif(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.lib.frontmatter import parse_frontmatter
    from tools.mcp_projection.server import create_mcp_server

    photo = _make_probe_photo(tmp_path / "photos" / "kangding.jpg")
    trace_path = tmp_path / "external-trace" / "tool-calls.jsonl"
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    server = create_mcp_server()
    text = '她说："今天康定下雨了"'

    result = _call_tool_json(
        server,
        "fragment_add",
        {
            "text": text,
            "date": "2026-09-08",
            "expressed_at": "2026-09-08T18:50:00+08:00",
            "attachments": [{"source_path": str(photo)}],
            "compact": True,
        },
    )

    assert result["success"] is True
    assert result["write_outcome"] == "success"
    assert result["deduplicated"] is False
    assert result["date"] == "2026-09-08"
    assert result["stored_text"] == text
    assert len(result["attachments"]) == 1
    assert result["attachment_exif"][0]["exif"]["capture_time"] == "2026-09-08T18:45:00+08:00"
    journal_path = isolated_data_dir / result["rel_path"]
    assert journal_path.is_file()
    metadata, body = parse_frontmatter(journal_path.read_text(encoding="utf-8"))
    assert body == text
    assert metadata["kind"] == "fragment"
    assert metadata["attachments"][0]["exif"]["capture_time"] == "2026-09-08T18:45:00+08:00"
    staged = isolated_data_dir / "attachments" / "2026" / "09" / "kangding.jpg"
    assert staged.is_file()
    assert staged.read_bytes() == photo.read_bytes()
    assert not trace_path.exists()


@pytest.mark.parametrize(
    ("wire_name", "arguments", "expected_fragment"),
    [
        (
            "fragment_add",
            {"text": "should not commit", "content": "extra"},
            "unsupported parameter",
        ),
        (
            "fragment_add",
            {"text": "should not commit", "compact": "false"},
            "compact must be a boolean",
        ),
        (
            "fragment_add",
            {"text": "should not commit", "compact": None},
            "compact must be a boolean",
        ),
        (
            "attachment_inspect",
            {"paths": '["a.jpg"]'},
            "non-empty array of strings",
        ),
        (
            "attachment_inspect",
            {"paths": ["a.jpg"], "limit": True},
            "positive integer",
        ),
    ],
)
@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_strict_validation_rejects_before_coercion_and_writes_nothing(
    isolated_data_dir: Path,
    wire_name: str,
    arguments: dict[str, Any],
    expected_fragment: str,
) -> None:
    from mcp.server.fastmcp.exceptions import ToolError
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(server.call_tool(wire_name, arguments))
    assert expected_fragment in str(exc_info.value)

    roundtrip = _roundtrip_call_tool(server, wire_name, arguments)
    assert roundtrip.isError is True
    assert roundtrip.content
    assert expected_fragment in roundtrip.content[0].text

    assert _fragment_files(isolated_data_dir) == []


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_validation_error_text_is_structured_parseable_json(isolated_data_dir: Path) -> None:
    """A malformed call keeps isError=True and carries a parseable structured refusal.

    The ToolError text is one UTF-8 JSON object, so host agents can read
    ``error.code`` / ``error.method`` / ``error.message`` programmatically while
    the exact original message substring is preserved for humans.
    """
    from mcp.server.fastmcp.exceptions import ToolError
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()
    arguments = {"text": "should not commit", "content": "extra"}

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(server.call_tool("fragment_add", arguments))
    direct = json.loads(str(exc_info.value))
    assert direct["success"] is False
    assert direct["error"]["code"] == "INVALID_PARAMETERS"
    assert direct["error"]["method"] == "fragment.add"
    assert "unsupported parameter" in direct["error"]["message"]

    roundtrip = _roundtrip_call_tool(server, "fragment_add", arguments)
    assert roundtrip.isError is True
    assert roundtrip.content
    structured = json.loads(roundtrip.content[0].text)
    assert structured["success"] is False
    assert structured["error"]["code"] == "INVALID_PARAMETERS"
    assert structured["error"]["method"] == "fragment.add"
    assert structured["error"]["message"] == direct["error"]["message"]

    assert _fragment_files(isolated_data_dir) == []


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_method_not_allowed_error_keeps_structured_code(monkeypatch) -> None:
    """A registry-level method refusal also surfaces as structured JSON."""
    from mcp.server.fastmcp.exceptions import ToolError
    import tools.mcp_projection.server as projection

    def refuse_everything(method_id: str, params: Any) -> Any:
        raise projection.MethodNotAllowed(f"Method not allowed: {method_id}")

    monkeypatch.setattr(projection, "validate_params", refuse_everything)
    server = projection.create_mcp_server()

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(server.call_tool("health", {}))
    structured = json.loads(str(exc_info.value))
    assert structured["success"] is False
    assert structured["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert structured["error"]["method"] == "health"
    assert "Method not allowed" in structured["error"]["message"]


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_fragment_add_preserves_json_looking_strings_verbatim(
    isolated_data_dir: Path,
) -> None:
    from tools.lib.frontmatter import parse_frontmatter
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()
    base_payload = {
        "date": "2026-05-15",
        "expressed_at": "2026-05-15T09:30:00+08:00",
        "location": "{}",
        "weather": '["sunny"]',
    }
    direct = _call_tool_json(
        server,
        "fragment_add",
        {
            **base_payload,
            "text": "direct literal strings",
            "source": {"channel": "mcp", "message_id": "literal-1"},
        },
    )
    roundtrip = _call_tool_result_json(
        _roundtrip_call_tool(
            server,
            "fragment_add",
            {
                **base_payload,
                "text": "roundtrip literal strings",
                "source": {"channel": "mcp", "message_id": "literal-2"},
            },
        )
    )
    for result in (direct, roundtrip):
        assert result["success"] is True
        metadata, _body = parse_frontmatter(
            (isolated_data_dir / result["rel_path"]).read_text(encoding="utf-8")
        )
        assert metadata["location"] == "{}"
        assert metadata["weather"] == '["sunny"]'


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_attachment_inspect_enforces_validation_mode_data_dir_on_absolute_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.mcp_projection.server import create_mcp_server

    photo = _make_probe_photo(tmp_path / "absolute-photo.jpg")
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.delenv("LIFE_INDEX_DATA_DIR", raising=False)
    server = create_mcp_server()

    direct = _call_tool_json(server, "attachment_inspect", {"paths": [str(photo)]})
    assert direct["success"] is False
    assert direct["error"]["code"] == "ATTACHMENT_DATA_DIR_INVALID"

    roundtrip = _call_tool_result_json(
        _roundtrip_call_tool(server, "attachment_inspect", {"paths": [str(photo)]})
    )
    assert roundtrip["success"] is False
    assert roundtrip["error"]["code"] == "ATTACHMENT_DATA_DIR_INVALID"


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_projection_has_no_resources_or_prompts() -> None:
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()

    assert asyncio.run(server.list_resources()) == []
    assert asyncio.run(server.list_prompts()) == []


@pytest.mark.parametrize(
    ("wire_name", "canonical_method", "arguments"),
    [
        ("journal_get", "journal.get", {"id": "Journals/2026/05/x.md"}),
        ("attachment_inspect", "attachment.inspect", {"paths": ["a.jpg"]}),
        ("fragment_add", "fragment.add", {"text": "hello"}),
        ("search", "search", {"query": "needle"}),
        ("brief", "brief", {"view": "day", "date": "2026-05-28"}),
    ],
)
@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_tool_calls_map_to_the_transport_neutral_dispatcher(
    monkeypatch,
    wire_name: str,
    canonical_method: str,
    arguments: dict[str, Any],
) -> None:
    import tools.mcp_projection.server as projection

    calls: list[tuple[str, dict[str, Any], bool]] = []

    def fake_dispatch(
        method_id: str,
        params: dict[str, Any],
        *,
        emit_validation_trace: bool = True,
    ) -> dict[str, Any]:
        calls.append((method_id, params, emit_validation_trace))
        return {"success": True, "method": method_id, "params": params}

    monkeypatch.setattr(projection, "dispatch", fake_dispatch)
    server = projection.create_mcp_server()

    result = asyncio.run(server.call_tool(wire_name, arguments))

    assert calls == [(canonical_method, arguments, False)]
    assert result


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_projection_rejects_a_forbidden_tool_before_dispatch(monkeypatch) -> None:
    import tools.mcp_projection.server as projection

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("forbidden MCP tool reached validation or dispatcher")

    monkeypatch.setattr(projection, "dispatch", fail_if_called)
    monkeypatch.setattr(projection, "validate_params", fail_if_called)
    server = projection.create_mcp_server()

    with pytest.raises(Exception, match="Unknown tool"):
        asyncio.run(server.call_tool("write", {"title": "must not run"}))


@pytest.mark.parametrize("dotted_name", ["fragment.add", "attachment.inspect", "journal.get"])
@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_refuses_raw_dotted_canonical_names_as_unknown_tools(
    monkeypatch,
    dotted_name: str,
) -> None:
    """Only underscore wire names are callable; raw dotted ids are unknown.

    A host agent that guesses the registry's dotted id as an MCP tool name must
    get the plain unknown-tool refusal — never a fabricated mapping or dispatch.
    """
    import tools.mcp_projection.server as projection

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("a raw dotted name reached validation or dispatcher")

    monkeypatch.setattr(projection, "dispatch", fail_if_called)
    monkeypatch.setattr(projection, "validate_params", fail_if_called)
    server = projection.create_mcp_server()

    with pytest.raises(Exception, match=f"Unknown tool: {dotted_name}"):
        asyncio.run(server.call_tool(dotted_name, {}))


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_tool_execution_error_carries_the_canonical_method(monkeypatch) -> None:
    """A Core failure surfaces structured JSON with the canonical dotted id."""
    import tools.mcp_projection.server as projection

    def failing_dispatch(method_id: str, params: Any, *, emit_validation_trace: bool = True):
        raise RuntimeError("core exploded")

    monkeypatch.setattr(projection, "dispatch", failing_dispatch)
    server = projection.create_mcp_server()

    with pytest.raises(Exception) as exc_info:
        asyncio.run(server.call_tool("fragment_add", {"text": "boom"}))
    structured = json.loads(str(exc_info.value))
    assert structured["success"] is False
    assert structured["error"]["code"] == "TOOL_EXECUTION_ERROR"
    assert structured["error"]["method"] == "fragment.add"
    assert "core exploded" in structured["error"]["message"]


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_response_text_blocks_are_single_line_compact_json(monkeypatch) -> None:
    """Every tool response is one compact JSON line with identical parsed fields.

    The SDK's default conversion pretty-prints the payload with indent=2
    whitespace; the projection builds the text block directly so the exact
    result dict survives one compact single-line UTF-8 JSON round trip.
    """
    import tools.mcp_projection.server as projection

    canonical_result = {
        "success": True,
        "schema_version": "probe.v1",
        "items": [{"rel_path": "Journals/2026/05/entry.md", "title": "标题", "nested": {"a": 1}}],
    }

    def fake_dispatch(method_id: str, params: dict[str, Any], *, emit_validation_trace: bool):
        return deepcopy(canonical_result)

    monkeypatch.setattr(projection, "dispatch", fake_dispatch)
    server = projection.create_mcp_server()

    result = asyncio.run(server.call_tool("search", {"query": "needle"}))
    assert isinstance(result, list) and result
    text = result[0].text
    assert isinstance(text, str)
    assert "\n" not in text, "response text must be a single compact JSON line"
    assert "\n  " not in text
    assert json.loads(text) == canonical_result

    # The compact wire form is byte-cheaper than the SDK's indent=2 form for
    # the exact same payload.
    assert len(text) < len(json.dumps(canonical_result, ensure_ascii=False, indent=2))


def test_registry_and_generated_text_no_longer_say_the_id_is_a_path() -> None:
    """The `id` parameter text must teach the durable id, not the path."""
    from tools.host_agent_channel.registry import CAPABILITY_REGISTRY

    capability = CAPABILITY_REGISTRY["journal.get"]
    id_description = {
        field.name: field.metadata["description"] for field in fields(capability.params_type)
    }["id"]

    assert "equal to the relative path" not in id_description
    assert "Current v0" not in id_description
    assert "equal to the relative path" not in capability.description
    assert "Durable entry id" in id_description
    assert "`id` field of journal get/list output" in id_description


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_projection_id_description_speaks_the_durable_id() -> None:
    from tools.host_agent_channel.registry import CAPABILITY_REGISTRY
    from tools.mcp_projection.server import create_mcp_server

    capability = CAPABILITY_REGISTRY["journal.get"]
    tools = _tool_map(create_mcp_server())
    tool = tools["journal_get"]

    assert tool.description == capability.description
    assert "durable entry id" in tool.description
    id_property = tool.inputSchema["properties"]["id"]
    assert (
        id_property["description"]
        == {field.name: field.metadata["description"] for field in fields(capability.params_type)}[
            "id"
        ]
    )
    assert "equal to the relative path" not in id_property["description"]


def test_projection_source_has_no_broad_discovery_or_d5_transport() -> None:
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(PROJECTION_ROOT.rglob("*.py"))
    )

    for forbidden in (
        "mcp_discovery",
        "capabilities.json",
        "list_capabilities",
        "jsonrpc",
        "stdin.readline",
        "subprocess",
        "shell",
        "provider",
        "LLM",
        "Codex",
    ):
        assert forbidden not in source
    assert 'transport="stdio"' in source


def test_projection_does_not_import_mcp_until_a_projection_entrypoint_runs() -> None:
    source = (PROJECTION_ROOT / "server.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(PROJECTION_ROOT / "server.py"))

    top_level_imports = [
        node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
    ]

    assert all(
        not (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.module.startswith("mcp")
        )
        for node in top_level_imports
    )
