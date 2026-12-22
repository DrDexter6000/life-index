"""Behavior contracts for the transport-neutral Host Agent dispatcher."""

from __future__ import annotations

from copy import deepcopy
import json
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest


def _seed_journal(data_dir: Path, *, date: str, seq: str, body: str) -> str:
    year, month, _day = date.split("-")
    journal_path = data_dir / "Journals" / year / month / f"life-index_{date}_{seq}.md"
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    journal_path.write_text(
        f'---\ntitle: "{seq}"\ndate: {date}\ntopic: ["work"]\n---\n{body}\n',
        encoding="utf-8",
    )
    return journal_path.relative_to(data_dir).as_posix()


def _stable_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove observability values that are intentionally per invocation."""
    stable = deepcopy(payload)
    stable.pop("events", None)
    stable.pop("_trace", None)
    stable.pop("provenance", None)
    performance = stable.get("performance")
    if isinstance(performance, dict):
        performance.clear()
    return stable


def _search_kwargs(params: object) -> dict[str, Any]:
    return {field.name: getattr(params, field.name) for field in fields(params)}


def test_health_dispatch_matches_the_direct_canonical_application(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    import tools.health as health_module
    from tools.health import build_health_payload
    from tools.host_agent_channel.dispatcher import dispatch

    real_run_git = health_module._run_git_local

    def offline_run_git(checkout: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        if args and args[0] == "ls-remote":
            # The only network-bound git probe in the health payload: a
            # timeout on one of the two calls would flip that call's
            # freshness to "unknown" and fail the equality for a reason
            # unrelated to what this test proves. Return one fixed,
            # well-formed result instead of running git.
            return subprocess.CompletedProcess(
                args=["git", *args],
                returncode=0,
                stdout="0000000000000000000000000000000000000000\trefs/heads/main\n",
                stderr="",
            )
        return real_run_git(checkout, args)

    monkeypatch.setattr(health_module, "_run_git_local", offline_run_git)

    direct = build_health_payload()
    via_dispatcher = dispatch("health", {})

    assert _stable_payload(via_dispatcher) == _stable_payload(direct)


@pytest.mark.parametrize(
    ("selector", "expected_success", "expected_code"),
    [
        ({"path": "Journals/2026/05/life-index_2026-05-28_001.md"}, True, None),
        ({"id": "Journals/2026/05/life-index_2026-05-28_001.md"}, True, None),
        ({"path": "Journals/2026/05/life-index_2026-05-29_001.md"}, False, "JOURNAL_NOT_FOUND"),
        ({"path": "../outside.md"}, False, "JOURNAL_PATH_INVALID"),
    ],
)
def test_journal_get_dispatch_matches_direct_canonical_application(
    isolated_data_dir: Path,
    selector: dict[str, str],
    expected_success: bool,
    expected_code: str | None,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.journal.__main__ import run_journal_get

    rel_path = _seed_journal(
        isolated_data_dir,
        date="2026-05-28",
        seq="001",
        body="Canonical journal channel entry.",
    )
    resolved_selector = {
        key: (rel_path if value == "Journals/2026/05/life-index_2026-05-28_001.md" else value)
        for key, value in selector.items()
    }

    direct = run_journal_get(**resolved_selector)
    via_dispatcher = dispatch("journal.get", resolved_selector)

    assert via_dispatcher == direct
    assert via_dispatcher["success"] is expected_success
    if expected_code is not None:
        assert via_dispatcher["error"]["code"] == expected_code


def test_dispatch_validation_trace_contains_only_registry_effect_facts(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    rel_path = _seed_journal(
        isolated_data_dir,
        date="2026-05-28",
        seq="001",
        body="Private journal content must never enter the projection trace.",
    )
    trace_path = tmp_path / "trace" / "projection-trace.jsonl"
    trace_path.parent.mkdir()
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))

    result = dispatch("journal.get", {"path": rel_path})

    assert result["success"] is True
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert records == [
        {
            "params": {},
            "result": {
                "derived_state_effect": "none",
                "derived_state_rebuildable": False,
                "operation_class": "read",
            },
            "success": True,
            "tool": "journal.get",
            "ts": records[0]["ts"],
        }
    ]
    serialized = json.dumps(records, ensure_ascii=False)
    assert rel_path not in serialized
    assert "Private journal content" not in serialized


@pytest.mark.parametrize("selector", [{}, {"path": "one", "id": "two"}])
def test_journal_get_requires_exactly_one_selector_before_core_execution(
    monkeypatch,
    selector: dict[str, str],
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid journal selectors reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.InvalidParameters, match="exactly one"):
        dispatcher.dispatch("journal.get", selector)


@pytest.mark.parametrize(
    "params",
    [
        {"query": "needle"},
        {"query": "needle", "limit": 0},
        {"query": "needle", "limit": 1, "offset": 1},
        {"query": "not-present"},
    ],
)
def test_search_dispatch_matches_direct_canonical_application(
    isolated_data_dir: Path,
    params: dict[str, Any],
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.host_agent_channel.registry import SearchParams
    from tools.search_journals.__main__ import run_search

    _seed_journal(
        isolated_data_dir,
        date="2026-05-27",
        seq="001",
        body="needle appears in the first canonical entry.",
    )
    _seed_journal(
        isolated_data_dir,
        date="2026-05-28",
        seq="001",
        body="needle appears in the second canonical entry.",
    )
    typed = SearchParams(**params)

    # Warm the one permitted derived-state refresh, then compare equal inputs.
    run_search(**_search_kwargs(typed))
    direct = run_search(**_search_kwargs(typed))
    via_dispatcher = dispatch("search", params)

    assert _stable_payload(via_dispatcher) == _stable_payload(direct)
    if typed.query == "not-present":
        assert via_dispatcher["success"] is True
        assert via_dispatcher["total_matches"] == 0


@pytest.mark.parametrize(
    "params",
    [
        {"query": "needle", "level": 4},
        {"query": "needle", "level": True},
        {"query": "needle", "year": "2026"},
        {"query": "needle", "month": True},
        {"query": "needle", "limit": -1},
        {"query": "needle", "limit": True},
        {"query": "needle", "offset": -1},
        {"query": "needle", "use_index": "yes"},
        {"query": "needle", "semantic_weight": "1.0"},
    ],
)
def test_search_rejects_invalid_channel_parameters_before_core_execution(
    monkeypatch,
    params: dict[str, Any],
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid search parameters reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.InvalidParameters):
        dispatcher.dispatch("search", params)


def test_source_safe_search_preserves_metadata_filters_and_relation_context(
    isolated_data_dir: Path,
) -> None:
    """The read channel derives relation evidence from journals, not cache writes."""
    from tools.build_index import build_all
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.search_journals.__main__ import run_search

    target_path = _seed_journal(
        isolated_data_dir,
        date="2026-05-27",
        seq="001",
        body="needle appears in the related target journal.",
    )
    target_file = isolated_data_dir / target_path
    target_file.write_text(
        "---\n"
        'title: "needle target"\n'
        "date: 2026-05-27\n"
        'topic: ["work"]\n'
        "---\n"
        "needle appears in the related target journal.\n",
        encoding="utf-8",
    )
    source_path = isolated_data_dir / "Journals" / "2026" / "05" / "life-index_2026-05-28_001.md"
    source_path.write_text(
        "---\n"
        'title: "needle relation source"\n'
        "date: 2026-05-28\n"
        'topic: ["work"]\n'
        f"related_entries: [{target_path}]\n"
        "---\n"
        "needle appears in the relation source journal.\n",
        encoding="utf-8",
    )
    build_all(incremental=False)

    params = {"query": "needle", "topic": "work"}
    direct = run_search(**params)
    via_dispatcher = dispatch("search", params)

    assert [item["rel_path"] for item in via_dispatcher["l2_results"]] == [
        item["rel_path"] for item in direct["l2_results"]
    ]
    source_rel_path = source_path.relative_to(isolated_data_dir).as_posix()
    direct_l2_source = next(
        item for item in direct["l2_results"] if item["rel_path"] == source_rel_path
    )
    dispatched_l2_source = next(
        item for item in via_dispatcher["l2_results"] if item["rel_path"] == source_rel_path
    )
    direct_target = next(
        item for item in direct["merged_results"] if item["rel_path"] == target_path
    )
    dispatched_target = next(
        item for item in via_dispatcher["merged_results"] if item["rel_path"] == target_path
    )
    direct_source = next(
        item for item in direct["merged_results"] if item["rel_path"] == source_rel_path
    )
    dispatched_source = next(
        item for item in via_dispatcher["merged_results"] if item["rel_path"] == source_rel_path
    )
    assert dispatched_target["topic"] == direct_target["topic"]
    assert dispatched_target["backlinked_by"] == direct_target["backlinked_by"]
    assert dispatched_l2_source["metadata"]["related_entries"] == [target_path]
    assert dispatched_l2_source["metadata"] == direct_l2_source["metadata"]
    assert dispatched_source["related_entries"] == direct_source["related_entries"]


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


def _fresh_data_dir(tmp_path: Path, name: str, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / name
    (data_dir / "Journals").mkdir(parents=True, exist_ok=True)
    (data_dir / ".index").mkdir(parents=True, exist_ok=True)
    (data_dir / ".cache").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    return data_dir


def _stable_fragment_payload(payload: dict[str, Any]) -> dict[str, Any]:
    stable = deepcopy(payload)
    for key in (
        "id",
        "ingested_at",
        "journal_path",
        "metrics",
        "performance",
        "events",
        "_trace",
        "provenance",
    ):
        stable.pop(key, None)
    index_b_updated = stable.get("index_b_updated")
    if isinstance(index_b_updated, dict):
        ib_payload = index_b_updated.get("payload")
        if isinstance(ib_payload, dict):
            ib_payload.pop("generated_at", None)
    return stable


def test_attachment_inspect_dispatch_matches_direct_canonical_application(
    isolated_data_dir: Path,
    tmp_path: Path,
) -> None:
    from tools.attachment.__main__ import run_attachment_inspect
    from tools.host_agent_channel.dispatcher import dispatch

    photo = _make_probe_photo(tmp_path / "photos" / "single.jpg")
    folder = photo.parent
    _make_probe_photo(folder / "second.jpg")

    direct_single = run_attachment_inspect([str(photo)])
    via_single = dispatch("attachment.inspect", {"paths": [str(photo)]})
    assert via_single == direct_single
    assert via_single["success"] is True
    assert via_single["schema_version"] == "m18.attachment-inspect.v1"
    assert via_single["data"]["exif"]["capture_time_iso"] == "2026-09-08T18:45:00"

    direct_batch = run_attachment_inspect([str(folder)])
    via_batch = dispatch("attachment.inspect", {"paths": [str(folder)]})
    assert via_batch == direct_batch
    assert via_batch["success"] is True
    assert via_batch["schema_version"] == "m18.attachment-inspect-batch.v1"
    assert [Path(item["path"]).name for item in via_batch["data"]["items"]] == [
        "second.jpg",
        "single.jpg",
    ]

    via_tuple = dispatch("attachment.inspect", {"paths": (str(folder),)})
    assert via_tuple == run_attachment_inspect((str(folder),))

    direct_limited = run_attachment_inspect([str(folder)], limit=1)
    via_limited = dispatch("attachment.inspect", {"paths": [str(folder)], "limit": 1})
    assert via_limited == direct_limited
    assert via_limited["data"]["limit"] == 1
    assert via_limited["data"]["truncated"] is True

    missing = str(tmp_path / "missing.jpg")
    direct_missing = run_attachment_inspect([missing])
    via_missing = dispatch("attachment.inspect", {"paths": [missing]})
    assert via_missing == direct_missing
    assert via_missing["success"] is False
    assert via_missing["error"]["code"] == "ATTACHMENT_NOT_FOUND"

    # Domain path validation stays in the canonical application so the
    # envelope matches the direct CLI 1:1.
    direct_empty = run_attachment_inspect([""])
    via_empty = dispatch("attachment.inspect", {"paths": [""]})
    assert via_empty == direct_empty
    assert via_empty["error"]["code"] == "ATTACHMENT_PATH_INVALID"

    non_string_item = run_attachment_inspect([123])
    assert non_string_item["success"] is False
    assert non_string_item["error"]["code"] == "ATTACHMENT_PATH_INVALID"


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"paths": []},
        {"paths": "one.jpg"},
        {"paths": [123]},
        {"paths": ("one.jpg", 123)},
        {"paths": ["one.jpg"], "limit": 0},
        {"paths": ["one.jpg"], "limit": -1},
        {"paths": ["one.jpg"], "limit": True},
        {"paths": ["one.jpg"], "limit": "5"},
        {"paths": ["one.jpg"], "unknown": 1},
    ],
)
def test_attachment_inspect_rejects_invalid_channel_parameters_before_core_execution(
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, Any],
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid attachment.inspect parameters reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.InvalidParameters):
        dispatcher.dispatch("attachment.inspect", params)


def test_validate_params_is_a_public_pre_core_validation_gate() -> None:
    from tools.host_agent_channel.dispatcher import (
        InvalidParameters,
        MethodNotAllowed,
        validate_params,
    )
    from tools.host_agent_channel.registry import AttachmentInspectParams

    with pytest.raises(MethodNotAllowed):
        validate_params("write", {})

    typed = validate_params("attachment.inspect", {"paths": ["a.jpg"]})
    assert isinstance(typed, AttachmentInspectParams)
    assert typed.paths == ("a.jpg",)
    assert typed.limit == 50

    with pytest.raises(InvalidParameters):
        validate_params("attachment.inspect", {"paths": [123]})
    with pytest.raises(InvalidParameters):
        validate_params("fragment.add", {1: "bad"})


def test_attachment_inspect_enforces_validation_mode_data_dir_on_absolute_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.attachment.__main__ import run_attachment_inspect
    from tools.host_agent_channel.dispatcher import dispatch

    photo = _make_probe_photo(tmp_path / "guard" / "photo.jpg")
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.delenv("LIFE_INDEX_DATA_DIR", raising=False)

    direct = run_attachment_inspect([str(photo)])
    assert direct["success"] is False
    assert direct["error"]["code"] == "ATTACHMENT_DATA_DIR_INVALID"

    via_dispatch = dispatch("attachment.inspect", {"paths": [str(photo)]})
    assert via_dispatch == direct
    assert via_dispatch["success"] is False
    assert via_dispatch["error"]["code"] == "ATTACHMENT_DATA_DIR_INVALID"


def test_fragment_add_dispatch_matches_direct_canonical_application(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.fragment.__main__ import run_fragment_add
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.lib.frontmatter import parse_frontmatter

    payload = {
        "text": '她说："今天康定下雨了"，顺便记下！',
        "expressed_at": "2026-05-15T09:30:00+08:00",
        "date": "2026-05-15",
        "source": {"channel": "wechat", "message_id": "parity-1"},
    }
    direct_dir = _fresh_data_dir(tmp_path, "direct-full", monkeypatch)
    direct = run_fragment_add(payload)
    via_dir = _fresh_data_dir(tmp_path, "dispatch-full", monkeypatch)
    via = dispatch("fragment.add", payload)

    assert _stable_fragment_payload(via) == _stable_fragment_payload(direct)
    assert via["success"] is True
    assert via["deduplicated"] is False
    assert via["date"] == "2026-05-15"
    assert via["expressed_at"] == "2026-05-15T09:30:00+08:00"
    assert via["rel_path"] == "Journals/2026/05/life-index_2026-05-15_001.md"
    assert (direct_dir / direct["rel_path"]).is_file()
    stored = (via_dir / via["rel_path"]).read_text(encoding="utf-8")
    metadata, body = parse_frontmatter(stored)
    assert body == payload["text"]
    assert metadata["source"] == {"channel": "wechat", "message_id": "parity-1"}


def test_fragment_add_dispatch_compact_matches_direct_with_attachment_exif(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.fragment.__main__ import run_fragment_add
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.lib.frontmatter import parse_frontmatter

    photo = _make_probe_photo(tmp_path / "photos" / "rainy-kangding.jpg")
    payload = {
        "text": '她说："今天康定下雨了"',
        "expressed_at": "2026-09-08T18:50:00+08:00",
        "date": "2026-09-08",
        "attachments": [{"source_path": str(photo), "description": "雨中的康定"}],
    }
    _fresh_data_dir(tmp_path, "direct-compact", monkeypatch)
    direct = run_fragment_add(payload, compact=True)
    via_dir = _fresh_data_dir(tmp_path, "dispatch-compact", monkeypatch)
    via = dispatch("fragment.add", {**payload, "compact": True})

    assert _stable_fragment_payload(via) == _stable_fragment_payload(direct)
    assert set(via) == {
        "success",
        "id",
        "rel_path",
        "date",
        "expressed_at",
        "ingested_at",
        "deduplicated",
        "write_outcome",
        "index_status",
        "stored_text",
        "attachments",
        "attachment_exif",
    }
    assert via["success"] is True
    assert via["stored_text"] == payload["text"]
    assert via["date"] == "2026-09-08"
    assert len(via["attachments"]) == 1
    assert len(via["attachment_exif"]) == 1
    exif_entry = via["attachment_exif"][0]["exif"]
    assert exif_entry["capture_time"] == "2026-09-08T18:45:00+08:00"
    assert exif_entry["gps"]["lat"] == pytest.approx(29.5625, abs=1e-6)
    assert exif_entry["camera"] == "iPhone 15 Pro"
    staged = via_dir / "attachments" / "2026" / "09" / "rainy-kangding.jpg"
    assert staged.is_file()
    assert staged.read_bytes() == photo.read_bytes()
    metadata, body = parse_frontmatter((via_dir / via["rel_path"]).read_text(encoding="utf-8"))
    assert body == payload["text"]
    assert metadata["kind"] == "fragment"
    assert metadata["attachments"][0]["exif"]["capture_time"] == "2026-09-08T18:45:00+08:00"


def test_fragment_add_dispatch_source_dedupe_and_empty_text_match_direct_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.fragment.__main__ import run_fragment_add
    from tools.host_agent_channel.dispatcher import dispatch

    payload = {
        "text": "重发同一句话，保持原样。",
        "expressed_at": "2026-05-15T09:30:00+08:00",
        "date": "2026-05-15",
        "source": {"channel": "wechat", "message_id": "dedupe-1"},
    }
    direct_dir = _fresh_data_dir(tmp_path, "direct-dedupe", monkeypatch)
    run_fragment_add(payload)
    direct_replay = run_fragment_add(payload)
    via_dir = _fresh_data_dir(tmp_path, "dispatch-dedupe", monkeypatch)
    dispatch("fragment.add", payload)
    via_replay = dispatch("fragment.add", payload)

    assert _stable_fragment_payload(via_replay) == _stable_fragment_payload(direct_replay)
    assert via_replay["success"] is True
    assert via_replay["deduplicated"] is True
    assert via_replay["rel_path"] == direct_replay["rel_path"]
    for data_dir in (direct_dir, via_dir):
        files = list((data_dir / "Journals").rglob("life-index_*.md"))
        assert len(files) == 1

    conflict = dispatch(
        "fragment.add",
        {**payload, "text": "同键但不同的话"},
    )
    assert conflict["success"] is False
    assert conflict["error"]["code"] == "E0206"

    direct_empty = run_fragment_add({"text": "  \n  "})
    via_empty = dispatch("fragment.add", {"text": "  \n  "})
    assert via_empty == direct_empty
    assert via_empty["success"] is False
    assert via_empty["error"]["code"] == "E0001"
    assert via_empty["error"]["details"]["field"] == "text"


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"text": 123},
        {"text": "hi", "compact": "yes"},
        {"text": "hi", "attachments": ["bad"]},
        {"text": "hi", "attachments": [{"source_path": "x"}, "bad"]},
        {"text": "hi", "attachments": [{1: "bad"}]},
        {"text": "hi", "reply_to": ["bad"]},
        {"text": "hi", "reply_to": [{1: "bad"}]},
        {"text": "hi", "occurred": []},
        {"text": "hi", "occurred": {1: "x"}},
        {"text": "hi", "source": "x"},
        {"text": "hi", "place": ["x"]},
        {"text": "hi", "expressed_at": 123},
        {"text": "hi", "date": 20260515},
        {"text": "hi", "location": 123},
        {"text": "hi", "weather": ["sunny"]},
        {"text": "hi", "unknown": True},
    ],
)
def test_fragment_add_rejects_invalid_channel_parameters_before_core_execution(
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, Any],
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid fragment.add parameters reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.InvalidParameters):
        dispatcher.dispatch("fragment.add", params)


def test_fragment_add_rejects_non_string_top_level_parameter_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("non-string parameter names reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.InvalidParameters, match="parameter names must be strings"):
        dispatcher.dispatch("fragment.add", {1: "bad"})  # type: ignore[dict-item]


def test_brief_dispatch_matches_direct_canonical_application(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import datetime, timedelta, timezone

    from tools.brief import core as brief_core
    from tools.brief.core import run_brief
    from tools.host_agent_channel.dispatcher import dispatch
    from tools.steward import show as steward_show

    fixed_now = datetime(2026, 5, 28, 12, 0, 0, tzinfo=timezone(timedelta(hours=1)))
    monkeypatch.setattr(brief_core, "_now", lambda: fixed_now)
    monkeypatch.setattr(
        steward_show, "_current_time", lambda: fixed_now.isoformat(timespec="seconds")
    )

    _seed_journal(
        isolated_data_dir,
        date="2026-05-27",
        seq="001",
        body="brief channel snapshot source.",
    )

    direct = run_brief(view="day", date_str="2026-05-28")
    via_dispatcher = dispatch("brief", {"view": "day", "date": "2026-05-28"})

    assert via_dispatcher == direct
    assert via_dispatcher["success"] is True
    assert via_dispatcher["command"] == "brief"
    assert via_dispatcher["schema_version"] == "brief.v1"
    assert via_dispatcher["view"] == "day"
    assert via_dispatcher["date"] == "2026-05-28"
    assert "as_of" in via_dispatcher

    session_direct = run_brief(view="session", date_str="2026-05-28")
    session_via = dispatch("brief", {"view": "session", "date": "2026-05-28"})
    assert session_via == session_direct

    default_via = dispatch("brief", {})
    assert default_via == run_brief(view="session", date_str=None)


def test_brief_is_physically_read_only_through_the_channel(isolated_data_dir: Path) -> None:
    """brief serves facts without touching the data directory at all."""
    from hashlib import sha256

    from tools.host_agent_channel.dispatcher import dispatch

    _seed_journal(isolated_data_dir, date="2026-05-28", seq="001", body="brief read-only probe.")

    def snapshot(root: Path) -> dict[str, str]:
        state: dict[str, str] = {}
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root).as_posix()
            state[f"{relative}/" if path.is_dir() else relative] = (
                "directory" if path.is_dir() else sha256(path.read_bytes()).hexdigest()
            )
        return state

    before = snapshot(isolated_data_dir)
    assert dispatch("brief", {"view": "day", "date": "2026-05-28"})["success"] is True
    assert snapshot(isolated_data_dir) == before


@pytest.mark.parametrize(
    "params",
    [
        {"view": "full"},
        {"view": "SESSION"},
        {"view": 123},
        {"view": None},
        {"view": "day", "date": 20260528},
        {"view": "day", "date": ["2026-05-28"]},
        {"view": "day", "unknown": True},
    ],
)
def test_brief_rejects_invalid_channel_parameters_before_core_execution(
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, Any],
) -> None:
    import tools.host_agent_channel.dispatcher as dispatcher

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid brief parameters reached Core")

    monkeypatch.setattr(dispatcher, "_dispatch_registered", fail_if_called)

    with pytest.raises(dispatcher.InvalidParameters):
        dispatcher.dispatch("brief", params)


def test_brief_dispatch_surfaces_an_invalid_anchor_date_envelope(
    isolated_data_dir: Path,
) -> None:
    """A malformed date passes channel type checks and is refused by Core as E0001."""
    from tools.brief.core import run_brief
    from tools.host_agent_channel.dispatcher import dispatch

    direct = run_brief(view="session", date_str="2026-02-30")
    via_dispatcher = dispatch("brief", {"view": "session", "date": "2026-02-30"})

    assert via_dispatcher == direct
    assert via_dispatcher["success"] is False
    assert via_dispatcher["error"]["code"] == "E0001"


def test_run_fragment_add_wraps_ensure_dirs_oserror_as_clean_error_envelope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.fragment.__main__ as fragment_main

    def fail_ensure_dirs() -> None:
        raise OSError("disk unavailable")

    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path / "Life-Index"))
    monkeypatch.setattr(fragment_main, "ensure_dirs", fail_ensure_dirs)

    result = fragment_main.run_fragment_add({"text": "不会落盘"})

    assert result["success"] is False
    assert result["error"]["code"] == "E0200"
    assert "disk unavailable" in result["error"]["message"]


def test_attachment_inspect_validation_trace_never_leaks_paths(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    photo = _make_probe_photo(tmp_path / "private-folder" / "secret-name.jpg")
    trace_path = tmp_path / "projection-trace" / "inspect-trace.jsonl"
    trace_path.parent.mkdir()
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))

    result = dispatch("attachment.inspect", {"paths": [str(photo)]})

    assert result["success"] is True
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert records == [
        {
            "params": {},
            "result": {
                "derived_state_effect": "none",
                "derived_state_rebuildable": False,
                "operation_class": "read",
            },
            "success": True,
            "tool": "attachment.inspect",
            "ts": records[0]["ts"],
        }
    ]
    serialized = json.dumps(records, ensure_ascii=False)
    assert str(photo) not in serialized
    assert "secret-name.jpg" not in serialized
    assert "private-folder" not in serialized


def test_fragment_add_validation_trace_never_leaks_text_or_paths(
    isolated_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.host_agent_channel.dispatcher import dispatch

    trace_path = tmp_path / "projection-trace" / "fragment-trace.jsonl"
    trace_path.parent.mkdir()
    monkeypatch.setenv("LIFE_INDEX_VALIDATION_MODE", "1")
    monkeypatch.setenv("LIFE_INDEX_TOOL_CALL_LOG", str(trace_path))
    secret_text = '绝密原话：她说："今天康定下雨了"'

    result = dispatch(
        "fragment.add",
        {"text": secret_text, "date": "2026-05-15", "expressed_at": "2026-05-15T09:30:00+08:00"},
    )

    assert result["success"] is True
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
    assert secret_text not in serialized
    assert "康定" not in serialized
    assert result["rel_path"] not in serialized
    assert "Journals" not in serialized
