"""Public documentation contracts for the optional Host Agent projection."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_public_docs_describe_the_closed_generic_projection() -> None:
    api = (REPO_ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    architecture = (REPO_ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")

    for method_id in (
        "health",
        "journal.get",
        "search",
        "attachment.inspect",
        "fragment.add",
        "brief",
    ):
        assert method_id in api
        assert method_id in architecture
        assert method_id in skill
    assert "CAPABILITY_REGISTRY" in api
    assert "mcp==1.27.2" in api
    assert "python -m tools.mcp_projection" in api
    assert "generic, removable" in api
    assert "only `.index`" in api
    assert "readOnlyHint" in api
    assert "destructiveHint" in api
    assert "openWorldHint" in api
    assert "| `attachment.inspect` | `read` | `true` |" in api
    assert "| `fragment.add` | `write` | `false` |" in api
    assert "| `brief` | `read` | `true` |" in api
    assert "`health` and `journal.get` declare `readOnlyHint=true`" in api
    assert "`attachment.inspect` also declares `readOnlyHint=true`" in api
    assert "`brief` also declares\n`readOnlyHint=true`" in api
    assert "`search` remains a logical `read`, but its MCP `readOnlyHint=false`" in api
    assert "`fragment.add` remains a logical `write` with MCP `readOnlyHint=false`" in api
    assert "only allowed effect is a refresh of rebuildable `.index` derived state" in api
    assert "`attachment.inspect` is physically read-only and performs no derived-state" in api
    assert "`brief` is physically read-only and performs no derived-state write" in api
    assert "`fragment.add` is a canonical create-only fragment commit" in api
    assert "zero parallel write semantics" in api
    assert "Every method declares `destructiveHint=false` and `openWorldHint=false`" in api
    assert "validation-only tool-call trace" in api
    assert "not an MCP capability effect" in api
    assert "MCP projection explicitly disables trace emission" in api
    assert "configured trace target that resolves into or" in api
    assert "overlaps the data directory is rejected before it can create source state" in api
    assert "`brief` is physically read-only deterministic fact serving" in architecture
    assert "## brief" in api
    assert "brief.v1" in api
    assert "E0001" in api.split("## brief", 1)[1].split("## digest", 1)[0]
    assert (
        "should_knock" in api.split("## brief", 1)[1].split("## digest", 1)[0]
    ), "the brief section must name the forbidden policy fields it never outputs"
    assert "silence_cadence" in api.split("## brief", 1)[1].split("## digest", 1)[0]
    assert "Codex is the first consumer" in skill
    assert "not yet implemented" not in skill
    assert (
        "Its closed `CAPABILITY_REGISTRY` exposes `health`, `journal.get`, `search`, "
        "`attachment.inspect`, `fragment.add`, and `brief`" in skill
    )
    assert "`attachment.inspect` and `brief` are physically read-only" in skill
    assert "`fragment.add` passes through the same canonical fragment write path as direct CLI" in (
        skill
    )
    assert (
        "直接调用 MCP `fragment_add`（批量带 `compact: true`）、"
        "`attachment_inspect`、`journal_get`、`brief`（会话/当日只读简报快照）与 `search`" in skill
    )
    for wire_name in ("journal_get", "attachment_inspect", "fragment_add", "brief"):
        assert wire_name in api
        assert wire_name in architecture
        assert wire_name in skill
    assert "零 shell 引号或临时文件" in skill
    assert "本地文件/目录路径请传绝对路径" in skill
    assert "相对本地路径按 MCP 服务工作目录解析" in skill
    assert "归档 `attachments/...` 引用仍按已配置数据目录解析" in skill
    assert "否则用直接 CLI 加 UTF-8 `--data-file`" in skill
    assert "tools.mcp_projection" in architecture
    assert "CAPABILITY_REGISTRY" in architecture
    assert "`attachment.inspect` is physically read-only EXIF/metadata probing" in architecture
    assert "`fragment.add` passes through the canonical fragment write/lock/staging/index path" in (
        architecture
    )
    assert "zero parallel write semantics" in architecture
    assert "No D5 hand-written newline JSON-RPC server" in architecture


def test_architecture_documents_thin_projection_boundary() -> None:
    """ARCHITECTURE.md must retain the constitutional thin MCP projection boundary."""
    text = (REPO_ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")

    for phrase in (
        "2026-07-02",
        "1:1 projection",
        "CLI JSON contract",
        "zero new capability",
        "zero new write path",
        "CLI remains the authority",
    ):
        assert phrase in text
