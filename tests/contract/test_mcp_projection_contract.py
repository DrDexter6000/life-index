"""Contract tests for the removable generic MCP projection."""

from __future__ import annotations

import ast
import asyncio
import json
from dataclasses import fields
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECTION_ROOT = REPO_ROOT / "tools" / "mcp_projection"
MCP_SDK_VERSION = "1.27.2"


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
    from tools.host_agent_channel.registry import CAPABILITY_REGISTRY, projection_annotations
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()
    tools = _tool_map(server)

    expected_annotations = {
        "health": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["health"].idempotent,
            "openWorldHint": False,
        },
        "journal.get": {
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
        "attachment.inspect": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["attachment.inspect"].idempotent,
            "openWorldHint": False,
        },
        "fragment.add": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": CAPABILITY_REGISTRY["fragment.add"].idempotent,
            "openWorldHint": False,
        },
    }

    assert set(tools) == {
        "health",
        "journal.get",
        "search",
        "attachment.inspect",
        "fragment.add",
    }
    for method_id, capability in CAPABILITY_REGISTRY.items():
        tool = tools[method_id]
        assert tool.description == capability.description
        assert tool.annotations is not None
        assert tool.annotations.model_dump(exclude_none=True) == expected_annotations[method_id]
        assert projection_annotations(capability) == expected_annotations[method_id]
        properties = tool.inputSchema.get("properties", {})
        expected_fields = {field.name: field for field in fields(capability.params_type)}
        assert set(properties) == set(expected_fields)
        for name, definition in expected_fields.items():
            assert properties[name]["description"] == definition.metadata["description"]

    search = CAPABILITY_REGISTRY["search"]
    assert tools["search"].description == search.description
    assert "may refresh only rebuildable `.index` derived state" in search.description

    inspect_schema = tools["attachment.inspect"].inputSchema
    assert inspect_schema["required"] == ["paths"]
    inspect_properties = inspect_schema["properties"]
    assert inspect_properties["paths"]["type"] == "array"
    assert inspect_properties["paths"]["items"]["type"] == "string"
    assert inspect_properties["limit"]["type"] == "integer"
    assert inspect_properties["limit"]["default"] == 50
    assert "limit" not in inspect_schema["required"]

    fragment_schema = tools["fragment.add"].inputSchema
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

    assert asyncio.run(server.call_tool("journal.get", {"path": journal_path}))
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
        "attachment.inspect",
        {"paths": ["attachments/2026/09/archived.jpg"]},
    )
    assert single["success"] is True
    assert single["schema_version"] == "m18.attachment-inspect.v1"
    assert single["data"]["exif"]["capture_time_iso"] == "2026-09-08T18:45:00"

    batch = _call_tool_json(server, "attachment.inspect", {"paths": [str(folder)]})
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
        "fragment.add",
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
    ("method_id", "arguments", "expected_fragment"),
    [
        (
            "fragment.add",
            {"text": "should not commit", "content": "extra"},
            "unsupported parameter",
        ),
        (
            "fragment.add",
            {"text": "should not commit", "compact": "false"},
            "compact must be a boolean",
        ),
        (
            "fragment.add",
            {"text": "should not commit", "compact": None},
            "compact must be a boolean",
        ),
        (
            "attachment.inspect",
            {"paths": '["a.jpg"]'},
            "non-empty array of strings",
        ),
        (
            "attachment.inspect",
            {"paths": ["a.jpg"], "limit": True},
            "positive integer",
        ),
    ],
)
@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_strict_validation_rejects_before_coercion_and_writes_nothing(
    isolated_data_dir: Path,
    method_id: str,
    arguments: dict[str, Any],
    expected_fragment: str,
) -> None:
    from mcp.server.fastmcp.exceptions import ToolError
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(server.call_tool(method_id, arguments))
    assert expected_fragment in str(exc_info.value)

    roundtrip = _roundtrip_call_tool(server, method_id, arguments)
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
        asyncio.run(server.call_tool("fragment.add", arguments))
    direct = json.loads(str(exc_info.value))
    assert direct["success"] is False
    assert direct["error"]["code"] == "INVALID_PARAMETERS"
    assert direct["error"]["method"] == "fragment.add"
    assert "unsupported parameter" in direct["error"]["message"]

    roundtrip = _roundtrip_call_tool(server, "fragment.add", arguments)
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
        "fragment.add",
        {
            **base_payload,
            "text": "direct literal strings",
            "source": {"channel": "mcp", "message_id": "literal-1"},
        },
    )
    roundtrip = _call_tool_result_json(
        _roundtrip_call_tool(
            server,
            "fragment.add",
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

    direct = _call_tool_json(server, "attachment.inspect", {"paths": [str(photo)]})
    assert direct["success"] is False
    assert direct["error"]["code"] == "ATTACHMENT_DATA_DIR_INVALID"

    roundtrip = _call_tool_result_json(
        _roundtrip_call_tool(server, "attachment.inspect", {"paths": [str(photo)]})
    )
    assert roundtrip["success"] is False
    assert roundtrip["error"]["code"] == "ATTACHMENT_DATA_DIR_INVALID"


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_projection_has_no_resources_or_prompts() -> None:
    from tools.mcp_projection.server import create_mcp_server

    server = create_mcp_server()

    assert asyncio.run(server.list_resources()) == []
    assert asyncio.run(server.list_prompts()) == []


@pytest.mark.usefixtures("optional_mcp_sdk")
def test_mcp_tool_calls_map_to_the_transport_neutral_dispatcher(monkeypatch) -> None:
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

    result = asyncio.run(server.call_tool("journal.get", {"id": "Journals/2026/05/x.md"}))

    assert calls == [("journal.get", {"id": "Journals/2026/05/x.md"}, False)]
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
    tool = tools["journal.get"]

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
