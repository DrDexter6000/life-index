"""Filesystem authority contracts for the Host Agent channel."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path


def _seed_data(data_dir: Path) -> str:
    journal = data_dir / "Journals" / "2026" / "05" / "life-index_2026-05-28_001.md"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(
        "---\n"
        'title: "bounded channel entry"\n'
        "date: 2026-05-28\n"
        'topic: ["work"]\n'
        "attachments: [attachments/proof.txt]\n"
        "---\n"
        "needle is present in this journal.\n",
        encoding="utf-8",
    )
    attachments = data_dir / "attachments"
    attachments.mkdir()
    (attachments / "proof.txt").write_text("attachment source", encoding="utf-8")
    (data_dir / "entity_graph.yaml").write_text("entities: []\n", encoding="utf-8")
    return journal.relative_to(data_dir).as_posix()


_SEED_ENTRY_ID = "c" * 32


def _seed_entry_id(data_dir: Path) -> str:
    journal = data_dir / "Journals" / "2026" / "05" / "life-index_2026-05-28_001.md"
    text = journal.read_text(encoding="utf-8")
    journal.write_text(
        text.replace("date: 2026-05-28", f"date: 2026-05-28\nid: {_SEED_ENTRY_ID}"),
        encoding="utf-8",
    )
    return _SEED_ENTRY_ID


def _snapshot(root: Path) -> dict[str, str]:
    """Capture both directory topology and exact file content."""
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            snapshot[f"{relative}/"] = "directory"
        else:
            snapshot[relative] = sha256(path.read_bytes()).hexdigest()
    return snapshot


def _non_index_snapshot(snapshot: dict[str, str]) -> dict[str, str]:
    return {
        path: value
        for path, value in snapshot.items()
        if path != ".index/" and not path.startswith(".index/")
    }


def test_health_and_journal_get_are_physically_read_only(isolated_data_dir: Path) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    journal_path = _seed_data(isolated_data_dir)
    before = _snapshot(isolated_data_dir)

    assert dispatch("health", {})["success"] is True
    assert dispatch("journal.get", {"path": journal_path})["success"] is True

    assert _snapshot(isolated_data_dir) == before


def test_journal_get_by_durable_id_is_physically_read_only(isolated_data_dir: Path) -> None:
    """The id lookup scans files only: no cache, no index, no lock, no dirs."""
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_data(isolated_data_dir)
    entry_id = _seed_entry_id(isolated_data_dir)
    before = _snapshot(isolated_data_dir)

    result = dispatch("journal.get", {"id": entry_id})

    assert result["success"] is True
    assert result["schema_version"] == "m16.journal.v1"
    assert result["data"]["id"] == entry_id
    assert result["data"]["rel_path"] == "Journals/2026/05/life-index_2026-05-28_001.md"
    assert "lookup" not in result["data"]
    assert _snapshot(isolated_data_dir) == before


def test_search_can_change_only_the_rebuildable_index_directory(isolated_data_dir: Path) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_data(isolated_data_dir)
    before = _snapshot(isolated_data_dir)

    assert dispatch("search", {"query": "needle"})["success"] is True

    after = _snapshot(isolated_data_dir)
    assert _non_index_snapshot(after) == _non_index_snapshot(before)
    changed_paths = {
        path for path in set(before) | set(after) if before.get(path) != after.get(path)
    }
    assert changed_paths
    assert all(path == ".index/" or path.startswith(".index/") for path in changed_paths)


def test_search_keeps_validation_trace_outside_the_data_boundary(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The opt-in control trace is sanitized and never becomes source-data state."""
    from tools.host_agent_channel.dispatcher import dispatch

    trace_path = tmp_path / "projection-trace" / "tool-calls.jsonl"
    assert not trace_path.is_relative_to(isolated_data_dir)
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))

    _seed_data(isolated_data_dir)
    before = _snapshot(isolated_data_dir)

    assert dispatch("search", {"query": "needle"})["success"] is True

    after = _snapshot(isolated_data_dir)
    assert _non_index_snapshot(after) == _non_index_snapshot(before)
    assert trace_path.is_file()
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["tool"] == "search"
    assert records[0]["success"] is True
    assert records[0]["params"] == {}
    assert set(records[0]["result"]) == {
        "operation_class",
        "derived_state_effect",
        "derived_state_rebuildable",
    }
    serialized = json.dumps(records[0], ensure_ascii=False)
    assert "content" not in serialized
    assert "metadata" not in serialized


def test_search_suppresses_validation_trace_inside_the_data_boundary(
    isolated_data_dir: Path,
    monkeypatch,
) -> None:
    """A caller cannot redirect source-safe trace evidence into user data."""
    from tools.host_agent_channel.dispatcher import dispatch

    trace_path = isolated_data_dir / "projection-trace" / "tool-calls.jsonl"
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))

    _seed_data(isolated_data_dir)
    before = _snapshot(isolated_data_dir)

    assert dispatch("search", {"query": "needle"})["success"] is True

    after = _snapshot(isolated_data_dir)
    assert _non_index_snapshot(after) == _non_index_snapshot(before)
    assert not trace_path.exists()


def _probe_jpeg_bytes() -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_attachment_inspect_is_physically_read_only(
    isolated_data_dir: Path,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_data(isolated_data_dir)
    photo = isolated_data_dir / "attachments" / "2026" / "09" / "photo.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(_probe_jpeg_bytes())
    before = _snapshot(isolated_data_dir)

    single = dispatch("attachment.inspect", {"paths": ["attachments/2026/09/photo.jpg"]})
    assert single["success"] is True
    assert single["schema_version"] == "m18.attachment-inspect.v1"

    batch = dispatch("attachment.inspect", {"paths": ["attachments/2026/09"]})
    assert batch["success"] is True
    assert batch["schema_version"] == "m18.attachment-inspect-batch.v1"

    assert _snapshot(isolated_data_dir) == before


def test_brief_is_physically_read_only(isolated_data_dir: Path) -> None:
    """brief serves pure facts with zero writes, zero dirs, zero derived state."""
    from tools.host_agent_channel.dispatcher import dispatch

    _seed_data(isolated_data_dir)
    before = _snapshot(isolated_data_dir)

    session = dispatch("brief", {"view": "session"})
    day = dispatch("brief", {"view": "day", "date": "2026-05-28"})

    assert session["success"] is True
    assert session["schema_version"] == "brief.v1"
    assert day["success"] is True
    assert day["date"] == "2026-05-28"
    assert day["recent_7_days"]["scan_complete"] is True

    assert _snapshot(isolated_data_dir) == before


def test_brief_on_a_nonexistent_data_dir_creates_nothing(tmp_path: Path, monkeypatch) -> None:
    """The strict read-only boundary holds on a missing data directory."""
    from tools.host_agent_channel.dispatcher import dispatch

    data_dir = tmp_path / "brief-absent-data"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))

    result = dispatch("brief", {"view": "day", "date": "2026-05-28"})

    assert result["success"] is True
    assert result["steward"]["exists"] is False
    assert result["recent_7_days"]["counts"]["total"] == 0
    assert not data_dir.exists()


def test_fragment_add_writes_only_canonical_fragment_attachment_and_derived_state(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.lib.frontmatter import parse_frontmatter

    journal_path = _seed_data(isolated_data_dir)
    # Pre-create the canonical directories ensure_dirs() maintains so the
    # change set is only new canonical content and derived state.
    (isolated_data_dir / "by-topic").mkdir()
    (isolated_data_dir / ".life-index").mkdir()
    photo = tmp_path / "photos" / "fragment-photo.jpg"
    photo.parent.mkdir()
    photo.write_bytes(_probe_jpeg_bytes())
    trace_path = tmp_path / "projection-trace" / "tool-calls.jsonl"
    trace_path.parent.mkdir()
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    before = _snapshot(isolated_data_dir)
    original_journal = (isolated_data_dir / journal_path).read_bytes()
    text = '她说："今天康定下雨了"'

    result = dispatch(
        "fragment.add",
        {
            "text": text,
            "date": "2026-05-20",
            "expressed_at": "2026-05-20T10:00:00+08:00",
            "attachments": [{"source_path": str(photo)}],
        },
    )

    assert result["success"] is True
    assert result["date"] == "2026-05-20"
    after = _snapshot(isolated_data_dir)
    for path, digest in before.items():
        assert after.get(path) == digest, f"pre-existing path changed: {path}"
    changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path)}
    new_fragments = [
        path
        for path in changed
        if path.startswith("Journals/2026/05/life-index_") and path.endswith(".md")
    ]
    assert new_fragments == [result["rel_path"]]
    new_attachments = [
        path
        for path in changed
        if path.startswith("attachments/2026/05/") and not path.endswith("/")
    ]
    assert len(new_attachments) == 1
    # Phase 2B-2: fragment.add's derived-state write-through also refreshes
    # the Index B navigation tree (``.life-index/index-b/``), matching
    # ``CAPABILITY_REGISTRY["fragment.add"].derived_state_paths``.
    index_b_changes = [path for path in changed if path.startswith(".life-index/index-b/")]
    assert any("manifest.json" in path for path in index_b_changes)
    for path in changed:
        assert (
            path == result["rel_path"]
            or path.startswith("attachments/")
            or path.startswith(".index/")
            or path.startswith(".cache/")
            or path.startswith(".life-index/index-b/")
        ), f"unexpected path changed: {path}"
    assert (isolated_data_dir / journal_path).read_bytes() == original_journal
    metadata, body = parse_frontmatter(
        (isolated_data_dir / result["rel_path"]).read_text(encoding="utf-8")
    )
    assert body == text
    assert metadata["kind"] == "fragment"
    assert metadata["attachments"][0]["rel_path"]

    assert trace_path.is_file()
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert records == [
        {
            "params": {},
            "result": {
                "derived_state_effect": "index_refresh",
                "derived_state_rebuildable": True,
                "operation_class": "write",
            },
            "success": True,
            "tool": "fragment.add",
            "ts": records[0]["ts"],
        }
    ]
    serialized = json.dumps(records, ensure_ascii=False)
    assert text not in serialized
    assert str(photo) not in serialized
    assert result["rel_path"] not in serialized
    assert not any(path.startswith("projection-trace") for path in changed)


def test_fragment_add_suppresses_validation_trace_inside_the_data_boundary(
    isolated_data_dir: Path,
    monkeypatch,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    trace_path = isolated_data_dir / "projection-trace" / "tool-calls.jsonl"
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    _seed_data(isolated_data_dir)

    result = dispatch(
        "fragment.add",
        {"text": "边界内的 trace 不得写入", "date": "2026-05-20"},
    )

    assert result["success"] is True
    assert not trace_path.exists()
    assert not trace_path.parent.exists()
