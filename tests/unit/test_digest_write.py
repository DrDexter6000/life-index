"""``digest write`` transaction rules.

Rows 46-52 of the digest test matrix: replay, changed retry, concurrency, lock
timeout, payload keys, an existing digest that must not be rewritten.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import pytest

from tests.unit.digest_test_support import (
    DEFAULT_WRITTEN_BY,
    FRAGMENT_A_ID,
    FRAGMENT_C_ID,
    fragment_content,
    marker,
    rel_path,
    snapshot_payload,
    write_fragment,
    write_payload,
)
from tools.digest.files import digest_metadata, digest_path, read_digest_file, render_digest
from tools.digest.prepare import prepare_day
from tools.digest.show import show_digest
from tools.digest.write import write_digest
from tools.lib.file_lock import LockTimeoutError

DAY = "2026-03-07"


def _one_fragment(data_dir: Path, *, text: str = "The meeting moved to Tuesday.") -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=1,
        content=fragment_content(fragment_id=FRAGMENT_A_ID, wall=f"{DAY}T09:15:00", text=text),
    )


def _first_body() -> str:
    return f"## The day in short\n\nThe meeting moved to Tuesday. {marker(FRAGMENT_A_ID)}\n"


def test_replay_returns_the_stored_result(isolated_data_dir: Path):
    """An identical request after a lost receipt writes nothing and says so."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, _first_body())

    first = write_digest(payload)
    assert first["success"] is True, first
    before = digest_path(DAY).read_bytes()

    replay = write_digest(payload)
    assert replay["success"] is True, replay
    assert replay["deduplicated"] is True
    assert replay["id"] == first["id"]
    assert replay["revision"] == first["revision"] == 1
    assert replay["file_sha256"] == first["file_sha256"]
    assert digest_path(DAY).read_bytes() == before
    revisions = (
        sorted((digest_path(DAY).parent / ".revisions").glob("*"))
        if (digest_path(DAY).parent / ".revisions").exists()
        else []
    )
    assert revisions == []
    statuses = {item["name"]: item["status"] for item in replay["side_effects"]}
    assert statuses == {
        "revision_publish": "skipped",
        "journal_commit": "skipped",
        "search_index": "skipped",
    }


def test_changed_retry_is_not_a_replay(isolated_data_dir: Path):
    """A retry with a different body is not a replay; it reports the stale revision."""
    _one_fragment(isolated_data_dir)
    first_payload = write_payload(prepare_day(DAY), _first_body())
    assert write_digest(first_payload)["success"] is True

    # A prepare that saw revision 1; the digest then moves to revision 2, so a
    # retry carrying that snapshot can never be a replay.
    prepared = prepare_day(DAY)
    assert prepared["existing"]["revision"] == 1
    rewrite = write_payload(prepared, _first_body() + "\nA second paragraph.\n")
    assert write_digest(rewrite)["success"] is True
    retry = write_payload(prepared, _first_body() + "\nSomething else entirely.\n")
    result = write_digest(retry)
    assert result["success"] is False
    assert result["error"]["code"] == "E0903"
    assert result["error"]["details"]["reason"] == "revision_mismatch"
    assert result["error"]["details"]["expected"] == {"revision": 1}
    assert result["error"]["details"]["actual"] == {"revision": 2}


# ---------------------------------------------------------------------------
# M3 Slice B (D4): non-blocking post-commit refresh of the derived projections
# ---------------------------------------------------------------------------

MONTH_INDEX = "Journals/2026/03/index_2026-03.md"
YEAR_INDEX = "Journals/2026/index_2026.md"
INDEX_B_MANIFEST = ".life-index/index-b/manifest.json"


def _side_effects_by_name(result: dict) -> dict:
    return {item["name"]: item for item in result["side_effects"]}


def test_committed_write_refreshes_indexes_and_index_b(isolated_data_dir: Path):
    """A real first write refreshes monthly/yearly/root indexes plus Index B."""
    _one_fragment(isolated_data_dir)
    result = write_digest(write_payload(prepare_day(DAY), _first_body()))

    assert result["success"] is True
    assert result["deduplicated"] is False
    assert result["write_outcome"] == "success"
    assert result["index_status"] == "complete"
    assert result["side_effects_status"] == "complete"
    effects = _side_effects_by_name(result)
    assert effects["legacy_indices"]["status"] == "complete"
    assert effects["legacy_indices"]["phase"] == "post_commit"
    assert effects["legacy_indices"]["blocking"] is False
    assert effects["index_b"]["status"] == "complete"
    assert effects["index_b"]["blocking"] is False
    # The refreshed artifacts actually exist.
    assert (isolated_data_dir / MONTH_INDEX).exists()
    assert (isolated_data_dir / YEAR_INDEX).exists()
    assert (isolated_data_dir / INDEX_B_MANIFEST).exists()


def test_refresh_failure_degrades_without_failing_the_write(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """An injected refresh failure yields success_degraded with a recovery hint."""
    import tools.write_journal.index_updater as index_updater

    _one_fragment(isolated_data_dir)

    def failing_update_index(year: int, month: int, dry_run: bool = False) -> dict:
        return {"success": False, "error": {"message": "injected index failure"}}

    monkeypatch.setattr(index_updater, "update_index", failing_update_index)

    result = write_digest(write_payload(prepare_day(DAY), _first_body()))

    assert result["success"] is True, "the committed digest write must still succeed"
    assert result["write_outcome"] == "success_degraded"
    assert result["side_effects_status"] == "degraded"
    effects = _side_effects_by_name(result)
    assert effects["legacy_indices"]["status"] == "failed"
    assert effects["legacy_indices"]["blocking"] is False
    assert effects["legacy_indices"]["recovery_strategy"] == ("life-index generate-index --rebuild")
    assert effects["index_b"]["status"] == "complete"


def test_index_b_refresh_failure_carries_ensure_recovery(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    import tools.write_journal.index_updater as index_updater

    _one_fragment(isolated_data_dir)

    def failing_refresh_index_b(dry_run: bool = False) -> dict:
        return {"success": False, "error": {"message": "injected index-b failure"}}

    monkeypatch.setattr(index_updater, "refresh_index_b", failing_refresh_index_b)

    result = write_digest(write_payload(prepare_day(DAY), _first_body()))

    assert result["success"] is True
    assert result["write_outcome"] == "success_degraded"
    assert result["index_status"] == "degraded"
    effects = _side_effects_by_name(result)
    assert effects["index_b"]["status"] == "failed"
    assert effects["index_b"]["recovery_strategy"] == "life-index index-tree ensure --json"


def test_replay_skips_the_refresh_and_writes_nothing(isolated_data_dir: Path):
    """A deduplicated replay runs zero refreshes and touches zero index files."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body())
    assert write_digest(payload)["success"] is True

    month_index = isolated_data_dir / MONTH_INDEX
    manifest = isolated_data_dir / INDEX_B_MANIFEST
    month_before = month_index.read_bytes()
    manifest_before = manifest.read_bytes()

    replay = write_digest(payload)

    assert replay["success"] is True
    assert replay["deduplicated"] is True
    assert replay["write_outcome"] == "success"
    assert replay["index_status"] == "not_started"
    assert replay["side_effects_status"] == "complete"
    # No post_commit refresh records at all, and zero bytes touched.
    assert "legacy_indices" not in _side_effects_by_name(replay)
    assert "index_b" not in _side_effects_by_name(replay)
    assert month_index.read_bytes() == month_before
    assert manifest.read_bytes() == manifest_before


def test_post_commit_refresh_preserves_month_and_year_review_bodies(
    isolated_data_dir: Path,
):
    """Fix 1: the digest refresh never wipes a hand-written review narrative."""
    _one_fragment(isolated_data_dir)
    month_dir = isolated_data_dir / "Journals" / "2026" / "03"
    month_dir.mkdir(parents=True, exist_ok=True)
    (month_dir / "index_2026-03.md").write_text(
        "---\n"
        "year: 2026\n"
        "month: 3\n"
        "entries: 1\n"
        "digests: 0\n"
        "---\n"
        "\n"
        "# 2026-03 月度索引\n"
        "\n"
        "## 月度回顾\n"
        "\n"
        "这个月我换了工作。\n"
        "\n"
        "---\n",
        encoding="utf-8",
    )
    year_dir = isolated_data_dir / "Journals" / "2026"
    (year_dir / "index_2026.md").write_text(
        "---\n"
        "year: 2026\n"
        "entries: 1\n"
        "digests: 0\n"
        "---\n"
        "\n"
        "# 2026 年度索引\n"
        "\n"
        "## 年度回顾\n"
        "\n"
        "- 上半年：北京\n"
        "- 下半年：Paris, France\n"
        "\n"
        "---\n",
        encoding="utf-8",
    )

    result = write_digest(write_payload(prepare_day(DAY), _first_body()))

    assert result["success"] is True
    month_text = (isolated_data_dir / MONTH_INDEX).read_text(encoding="utf-8")
    year_text = (isolated_data_dir / YEAR_INDEX).read_text(encoding="utf-8")
    assert "这个月我换了工作。" in month_text
    assert "- 上半年：北京" in year_text
    assert "- 下半年：Paris, France" in year_text
    health_placeholders = ("由月度报告填写", "由年度报告填写")
    assert not any(token in month_text for token in health_placeholders)
    assert not any(token in year_text for token in health_placeholders)
    # The derived sections were refreshed: the digest day is now projected.
    assert "digests: 1" in month_text
    assert "[整理稿]" in month_text
    assert "digests: 1" in year_text


def test_two_concurrent_writers_one_digest(isolated_data_dir: Path):
    """Two writers on one day: one creates, the other replays or refuses."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body())
    results: list[dict] = []
    lock = threading.Lock()

    def _attempt() -> None:
        outcome = write_digest(payload)
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=_attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 2
    created = [result for result in results if result["success"] and not result["deduplicated"]]
    assert len(created) == 1
    assert created[0]["revision"] == 1
    for result in results:
        if result is created[0]:
            continue
        if result["success"]:
            assert result["deduplicated"] is True
            assert result["revision"] == 1
        else:
            assert result["error"]["code"] in {"E0902", "E0903"}
    digest_files = list((isolated_data_dir / "Journals").rglob("digest_*.md"))
    assert len(digest_files) == 1


def test_lock_timeout_envelope(isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch):
    """A lock timeout returns the shared E0005 envelope with path and timeout."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body())

    class _BusyLock:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            raise LockTimeoutError("journals.lock", 30.0)

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr("tools.digest.write.FileLock", _BusyLock)
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0005"
    assert result["error"]["recovery_strategy"] == "retry"
    details = result["error"]["details"]
    assert Path(details["lock_path"]).parts[-2:] == (".cache", "journals.lock")
    assert details["timeout"] == 30
    assert not digest_path(DAY).exists()


@pytest.mark.parametrize(
    "field, reason",
    [("id", "reserved"), ("revision", "reserved"), ("written_at", "reserved")],
)
def test_reserved_payload_keys(isolated_data_dir: Path, field: str, reason: str):
    """Top-level keys the tool writes are refused by name."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body())
    payload[field] = "x"
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"] == {"field": field, "reason": reason}


def test_unknown_payload_keys(isolated_data_dir: Path):
    """An unknown top-level key is refused and named."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body())
    payload["body_extra"] = "x"
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["unknown_keys"] == ["body_extra"]
    assert result["error"]["details"]["field"] == "body_extra"


def test_written_by_note_is_reserved(isolated_data_dir: Path):
    """``written_by.note`` is the tool's own field, never the caller's."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(
        prepare_day(DAY), _first_body(), written_by={"persona": "host-agent", "note": "x"}
    )
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["details"] == {"field": "written_by.note", "reason": "reserved"}


def test_existing_digest_with_extra_key_refused(isolated_data_dir: Path):
    """A human-added front-matter key refuses the rewrite and keeps the file."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    assert write_digest(write_payload(prepared, _first_body()))["success"] is True

    target = digest_path(DAY)
    text = target.read_text(encoding="utf-8")
    target.write_text(
        text.replace("written_at:", 'zebra_field: "nope"\nwritten_at:'), encoding="utf-8"
    )

    stale = prepare_day(DAY)
    assert stale["existing"]["problems"] == [
        {"kind": "unexpected_fields", "fields": ["zebra_field"]}
    ]
    before = target.read_bytes()
    result = write_digest(write_payload(stale, _first_body() + "\nAnother line.\n"))
    assert result["success"] is False
    assert result["error"]["code"] == "E0905"
    assert result["error"]["details"]["problems"] == [
        {"kind": "unexpected_fields", "fields": ["zebra_field"]}
    ]
    assert target.read_bytes() == before


def test_existing_digest_with_malformed_descriptive_key_refused(isolated_data_dir: Path):
    """A recognized descriptive key with a broken shape refuses the rewrite too."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    assert write_digest(write_payload(prepared, _first_body()))["success"] is True

    target = digest_path(DAY)
    text = target.read_text(encoding="utf-8")
    # ``mood`` is a known key now, but a bare string is not its stored shape.
    target.write_text(text.replace("written_at:", 'mood: "happy"\nwritten_at:'), encoding="utf-8")

    stale = prepare_day(DAY)
    assert stale["existing"]["problems"] == [{"kind": "bad_field", "fields": ["mood"]}]
    before = target.read_bytes()
    result = write_digest(write_payload(stale, _first_body() + "\nAnother line.\n"))
    assert result["success"] is False
    assert result["error"]["code"] == "E0905"
    assert result["error"]["details"]["problems"] == [{"kind": "bad_field", "fields": ["mood"]}]
    assert target.read_bytes() == before


def test_existing_digest_with_unreadable_block_refused(isolated_data_dir: Path):
    """A digest whose front-matter root is a list is refused, never rewritten.

    The draft contract expected ``E0202 unreadable`` here; the LEAD ruling puts
    the existing-file read (and therefore ``E0905``) first, so that is the
    refusal an unreadable block reaches.
    """
    fragment = _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    target = digest_path(DAY)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("---\n- one\n- two\n---\n\nnot a digest\n", encoding="utf-8")

    unreadable = prepare_day(DAY)
    assert unreadable["existing"]["problems"] == [{"kind": "unreadable_frontmatter"}]

    payload = write_payload(
        prepared,
        _first_body(),
        snapshot={
            "complete": True,
            "day_boundary": prepared["day_boundary"],
            "inputs": [
                {
                    "id": FRAGMENT_A_ID,
                    "path": rel_path(isolated_data_dir, fragment),
                    "sha256": prepared["fragments"][0]["sha256"],
                }
            ],
            "existing": None,
        },
    )
    before = target.read_bytes()
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0905"
    assert result["error"]["details"]["problems"] == [{"kind": "unreadable_frontmatter"}]
    assert target.read_bytes() == before


def test_not_a_replay_when_the_body_differs(isolated_data_dir: Path):
    """A first-write retry with a different body is refused, not deduplicated."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    assert write_digest(write_payload(prepared, _first_body()))["success"] is True
    result = write_digest(write_payload(prepared, _first_body() + "\nExtra.\n"))
    assert result["success"] is False
    assert result["error"]["code"] == "E0902"
    assert result["error"]["details"]["reason"] == "digest_already_exists"
    assert result["error"]["details"]["current_revision"] == 1


def test_written_by_is_optional_and_absent_when_omitted(isolated_data_dir: Path):
    """Omitting ``written_by`` writes no field at all."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, _first_body(), written_by=None)
    result = write_digest(payload)
    assert result["success"] is True, result
    assert result["written_by"] is None
    text = digest_path(DAY).read_text(encoding="utf-8")
    assert "written_by:" not in text
    assert write_digest(payload)["deduplicated"] is True


def test_written_by_rejects_a_multiline_value(isolated_data_dir: Path):
    """Every ``written_by`` value is one non-blank line."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body(), written_by={"persona": "two\nlines"})
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["details"]["field"] == "written_by.persona"


def test_default_written_by_is_accepted_verbatim(isolated_data_dir: Path):
    """The self-reported attribution is stored exactly as sent."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    result = write_digest(write_payload(prepared, _first_body()))
    assert result["success"] is True
    assert result["written_by"] == DEFAULT_WRITTEN_BY
    assert snapshot_payload(prepared)["existing"] is None


# ---------------------------------------------------------------------------
# M3 Slice A: optional day-level descriptive metadata (flat payload keys)
# ---------------------------------------------------------------------------

FULL_DESCRIPTIVE: dict = {
    "title": "Monday reset",
    "abstract": "One meeting moved; the rest held.",
    "location": "home office",
    "weather": "小雨",
    "project": "life-index",
    "topic": ["work", "learn"],
    "mood": ["calm", "focused"],
    "tags": ["meeting"],
    "people": ["李雷"],
}


def _descriptive_payload(isolated_data_dir: Path, descriptive: dict, **payload_kwargs) -> dict:
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, _first_body(), **payload_kwargs)
    payload.update(descriptive)
    return payload


@pytest.mark.parametrize(
    "field, value, detail_field",
    [
        ("location", ["home", "office"], "location"),
        ("title", 7, "title"),
        ("title", "", "title"),
        ("title", "   ", "title"),
        ("title", "two\nlines", "title"),
        ("abstract", None, "abstract"),
        ("mood", "happy", "mood"),
        ("tags", "meeting", "tags"),
        ("people", "李雷", "people"),
        ("mood", [], "mood"),
        ("mood", [""], "mood[0]"),
        ("mood", ["   "], "mood[0]"),
        ("mood", ["two\nlines"], "mood[0]"),
        ("mood", [7], "mood[0]"),
        ("mood", [True], "mood[0]"),
        ("tags", ["ok", None], "tags[1]"),
    ],
)
def test_bad_descriptive_values_are_refused_without_writing(
    isolated_data_dir: Path, field: str, value, detail_field: str
):
    """One broken descriptive field refuses the whole payload with E0001."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(isolated_data_dir, {field: value})
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == detail_field
    assert not digest_path(DAY).exists()


@pytest.mark.parametrize(
    "topic, detail_field",
    [("astronomy", "topic[0]"), (["work", "astronomy"], "topic[1]"), ([], "topic"), (7, "topic")],
)
def test_invalid_topic_is_refused_without_writing(
    isolated_data_dir: Path, topic, detail_field: str
):
    """Every ``topic`` item must belong to VALID_TOPICS."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(isolated_data_dir, {"topic": topic})
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == detail_field
    assert not digest_path(DAY).exists()


def test_descriptive_fields_without_written_by_are_refused(isolated_data_dir: Path):
    """Any descriptive field requires the written_by attribution."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(isolated_data_dir, {"mood": ["calm"]}, written_by=None)
    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    details = result["error"]["details"]
    assert details["field"] == "written_by"
    assert details["reason"] == "descriptive_fields_require_written_by"
    assert details["descriptive_fields"] == ["mood"]
    assert not digest_path(DAY).exists()


def test_written_by_alone_without_descriptive_fields_stays_optional(isolated_data_dir: Path):
    """The legacy 10-field shape keeps its optional written_by."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body(), written_by=None)
    result = write_digest(payload)
    assert result["success"] is True, result
    stored = read_digest_file(digest_path(DAY))
    assert stored.descriptive == {}
    assert stored.written_by is None


def test_topic_string_is_normalized_to_a_list(isolated_data_dir: Path):
    """A valid topic string stores, replays and reads back as ``list[str]``."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(isolated_data_dir, {"topic": "work"})
    result = write_digest(payload)
    assert result["success"] is True, result
    stored = read_digest_file(digest_path(DAY))
    assert stored.descriptive == {"topic": ["work"]}
    assert isinstance(stored.descriptive["topic"], list)
    # The normalized shape is what makes the retry an idempotent replay.
    assert write_digest(payload)["deduplicated"] is True


def test_write_with_all_nine_descriptive_fields_round_trips(isolated_data_dir: Path):
    """The full flat payload stores verbatim and reads back through show."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(isolated_data_dir, dict(FULL_DESCRIPTIVE))
    result = write_digest(payload)
    assert result["success"] is True, result

    stored = read_digest_file(digest_path(DAY))
    assert stored.problems == ()
    assert stored.descriptive == FULL_DESCRIPTIVE
    text = digest_path(DAY).read_text(encoding="utf-8")
    assert 'title: "Monday reset"' in text
    assert 'mood: ["calm", "focused"]' in text

    shown = show_digest(date_text=DAY)
    assert shown["success"] is True, shown
    assert shown["digest"]["descriptive"] == FULL_DESCRIPTIVE
    assert write_digest(payload)["deduplicated"] is True


def test_identical_descriptive_fields_replay_idempotently(isolated_data_dir: Path):
    """Replaying the exact request (descriptive fields included) writes nothing."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(
        isolated_data_dir, {"title": "t", "tags": ["a"], "topic": ["life"]}
    )
    first = write_digest(payload)
    assert first["success"] is True, first
    before = digest_path(DAY).read_bytes()

    replay = write_digest(payload)
    assert replay["success"] is True
    assert replay["deduplicated"] is True
    assert replay["revision"] == 1
    assert digest_path(DAY).read_bytes() == before


def test_descriptive_scalars_are_trimmed_before_storage(isolated_data_dir: Path):
    """Surrounding whitespace is trimmed; a retry with the raw value replays."""
    _one_fragment(isolated_data_dir)
    payload = _descriptive_payload(
        isolated_data_dir, {"title": "  Monday reset\t", "weather": "rain\n"}
    )
    result = write_digest(payload)
    assert result["success"] is True, result
    stored = read_digest_file(digest_path(DAY))
    assert stored.descriptive == {"title": "Monday reset", "weather": "rain"}
    assert write_digest(payload)["deduplicated"] is True


def test_pure_metadata_edit_is_a_new_revision_not_a_replay(isolated_data_dir: Path):
    """Changing only ``mood`` creates revision 2; revision 1 keeps the old mood."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    first_payload = write_payload(prepared, _first_body())
    first_payload.update({"mood": ["calm"], "title": "Same title"})
    first = write_digest(first_payload)
    assert first["success"] is True, first
    assert first["revision"] == 1

    # A prepare that saw revision 1, then only the metadata changes.
    reprepared = prepare_day(DAY)
    assert reprepared["existing"]["revision"] == 1
    second_payload = write_payload(reprepared, _first_body())
    second_payload.update({"mood": ["focused"], "title": "Same title"})
    second = write_digest(second_payload)
    assert second["success"] is True, second
    assert second["revision"] == 2
    assert second["deduplicated"] is False

    shown_current = show_digest(date_text=DAY)
    assert shown_current["digest"]["descriptive"]["mood"] == ["focused"]
    shown_old = show_digest(date_text=DAY, revision_text=1)
    assert shown_old["success"] is True, shown_old
    assert shown_old["digest"]["descriptive"]["mood"] == ["calm"]
    assert shown_old["digest"]["descriptive"]["title"] == "Same title"


def test_stale_snapshot_pure_metadata_edit_refuses(isolated_data_dir: Path):
    """A metadata-only edit against a stale snapshot hits the normal refusals.

    A snapshot taken before the first write means ``digest_already_exists``
    (E0902); a snapshot that saw revision 1 while the file moved to 2 means
    ``revision_mismatch`` (E0903). Either way the metadata change is a new
    request, never swallowed as a replay.
    """
    _one_fragment(isolated_data_dir)
    prepared0 = prepare_day(DAY)
    first_payload = write_payload(prepared0, _first_body())
    first_payload.update({"mood": ["calm"]})
    assert write_digest(first_payload)["success"] is True

    # The pre-first-write snapshot still claims a free day: E0902, not a replay.
    rewrite = write_payload(prepared0, _first_body())
    rewrite.update({"mood": ["focused"]})
    result = write_digest(rewrite)
    assert result["success"] is False
    assert result["error"]["code"] == "E0902"
    assert result["error"]["details"]["reason"] == "digest_already_exists"

    # A prepare that saw revision 1; the digest then moves to revision 2.
    prepared = prepare_day(DAY)
    assert prepared["existing"]["revision"] == 1
    rewriter = write_payload(prepared, _first_body())
    rewriter.update({"mood": ["focused"]})
    assert write_digest(rewriter)["success"] is True

    retry = write_payload(prepared, _first_body())
    retry.update({"mood": ["tired"]})
    result = write_digest(retry)
    assert result["success"] is False
    assert result["error"]["code"] == "E0903"
    assert result["error"]["details"]["reason"] == "revision_mismatch"


def test_rewrite_omitting_descriptive_fields_removes_them(isolated_data_dir: Path):
    """Full replacement: omitted descriptive keys leave the new revision."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    first_payload = write_payload(prepared, _first_body())
    first_payload.update({"title": "t", "mood": ["calm"], "people": ["李雷"]})
    assert write_digest(first_payload)["success"] is True

    reprepared = prepare_day(DAY)
    second_payload = write_payload(reprepared, _first_body() + "\nMore.\n")
    assert "title" not in second_payload and "mood" not in second_payload
    second = write_digest(second_payload)
    assert second["success"] is True, second
    assert second["revision"] == 2

    stored = read_digest_file(digest_path(DAY))
    assert stored.descriptive == {}
    text = digest_path(DAY).read_text(encoding="utf-8")
    assert "title:" not in text
    assert "mood:" not in text
    assert "people:" not in text
    # The dropped metadata stays readable in the stored previous revision.
    old = show_digest(date_text=DAY, revision_text=1)
    assert old["digest"]["descriptive"] == {"title": "t", "mood": ["calm"], "people": ["李雷"]}


def test_rewrite_can_replace_descriptive_values(isolated_data_dir: Path):
    """Supplying new values replaces them; other keys survive untouched."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    first_payload = write_payload(prepared, _first_body())
    first_payload.update({"title": "t", "mood": ["calm"], "tags": ["a"]})
    assert write_digest(first_payload)["success"] is True

    reprepared = prepare_day(DAY)
    second_payload = write_payload(reprepared, _first_body())
    second_payload.update({"title": "t", "mood": ["focused"], "tags": ["a"]})
    second = write_digest(second_payload)
    assert second["success"] is True, second
    assert second["revision"] == 2
    stored = read_digest_file(digest_path(DAY))
    assert stored.descriptive == {"title": "t", "mood": ["focused"], "tags": ["a"]}


# ---------------------------------------------------------------------------
# M1A State 2: a rewrite of a legacy digest runs under its stored boundary
# ---------------------------------------------------------------------------


LEGACY_DAY = "2026-03-31"
LEGACY_DIGEST_ID = "4444555566667777888899aaaabbbbcc"


def _legacy_archive(isolated_data_dir: Path) -> tuple[Path, dict[str, str]]:
    """A ``04:00`` digest for 2026-03-31 covering a 02:00 fragment of 04-01."""
    fragment = write_fragment(
        isolated_data_dir,
        wall_day="2026-04-01",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_C_ID, wall="2026-04-01T02:00:00", text="the late words"
        ),
    )
    inputs = [
        {
            "id": FRAGMENT_C_ID,
            "path": rel_path(isolated_data_dir, fragment),
            "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
        }
    ]
    target = digest_path(LEGACY_DAY)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(
        render_digest(
            digest_metadata(
                day=LEGACY_DAY,
                digest_id=LEGACY_DIGEST_ID,
                revision=1,
                day_boundary="04:00",
                inputs=inputs,
                written_by=dict(DEFAULT_WRITTEN_BY),
                written_at="2026-04-01T10:00:00+08:00",
            ),
            f"Night notes. > the late words {marker(FRAGMENT_C_ID)}\n",
        )
    )
    return fragment, inputs[0]


def test_prepare_of_a_legacy_digest_scans_under_its_own_boundary(
    isolated_data_dir: Path,
):
    """The snapshot a legacy digest needs carries its stored ``04:00``."""
    fragment, _stored = _legacy_archive(isolated_data_dir)

    prepared = prepare_day(LEGACY_DAY)
    assert prepared["success"] is True, prepared
    assert prepared["day_boundary"] == "04:00"
    assert prepared["snapshot"]["day_boundary"] == "04:00"
    assert prepared["snapshot"]["existing"] == {
        "id": LEGACY_DIGEST_ID,
        "revision": 1,
        "file_sha256": read_digest_file(digest_path(LEGACY_DAY)).file_sha256,
    }
    assert [item["path"] for item in prepared["fragments"]] == [
        rel_path(isolated_data_dir, fragment)
    ]
    assert prepared["inputs_total"] == 1


def test_rewrite_of_a_legacy_digest_keeps_its_stored_boundary(isolated_data_dir: Path):
    """A legacy ``04:00`` digest rewrites (and replays) under ``04:00``.

    No false staleness, no ``day_boundary_changed``, and the rewritten
    revision records the same stored boundary so the replay stays idempotent.
    """
    _fragment, stored_input = _legacy_archive(isolated_data_dir)
    prepared = prepare_day(LEGACY_DAY)

    new_body = "Rewritten night notes.\n"
    payload = write_payload(prepared, new_body)
    assert payload["snapshot"]["day_boundary"] == "04:00"
    result = write_digest(payload)
    assert result["success"] is True, result
    assert result["revision"] == 2
    assert result["day_boundary"] == "04:00"

    stored = read_digest_file(digest_path(LEGACY_DAY))
    assert stored.day_boundary == "04:00"
    assert [item["path"] for item in stored.inputs] == [stored_input["path"]]

    replay = write_digest(payload)
    assert replay["success"] is True, replay
    assert replay["deduplicated"] is True


def test_rewrite_with_a_natural_day_snapshot_is_refused(isolated_data_dir: Path):
    """A ``00:00`` snapshot against a legacy ``04:00`` digest is ``E0901``."""
    _fragment, _stored = _legacy_archive(isolated_data_dir)
    prepared = prepare_day(LEGACY_DAY)
    payload = write_payload(prepared, "Rewritten night notes.\n")
    payload["snapshot"]["day_boundary"] = "00:00"

    result = write_digest(payload)
    assert result["success"] is False
    assert result["error"]["code"] == "E0901"
    assert result["error"]["details"]["differences"] == [
        {"kind": "day_boundary_changed", "expected": "00:00", "actual": "04:00"}
    ]


# ---------------------------------------------------------------------------
# sol audit 5: placement / duplicate digest conflicts guard prepare and write
# ---------------------------------------------------------------------------


def _place_digest(data_dir: Path, *, day: str, folder_month: str) -> Path:
    """A syntactically valid day-digest file dropped in a given month folder."""
    target = data_dir / "Journals" / folder_month / f"digest_{day}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "---\n"
        "schema_version: 3\n"
        f"date: {day}\n"
        'kind: "digest"\n'
        'level: "day"\n'
        f'id: "{FRAGMENT_C_ID}"\n'
        "revision: 1\n"
        'day_boundary: "00:00"\n'
        "inputs: []\n"
        f'written_at: "{day}T10:00:00+08:00"\n'
        "---\n\n"
        "body\n",
        encoding="utf-8",
        newline="",
    )
    return target


def test_prepare_surfaces_a_misplaced_digest_never_null_existing(
    isolated_data_dir: Path,
):
    """A misplaced digest for the day means `existing` is not `null`."""
    _one_fragment(isolated_data_dir)
    misplaced = _place_digest(isolated_data_dir, day=DAY, folder_month="2026/04")

    prepared = prepare_day(DAY)
    existing = prepared["existing"]
    assert existing is not None
    assert existing["problems"] == [
        {
            "kind": "misplaced_digest",
            "paths": [misplaced.relative_to(isolated_data_dir).as_posix()],
            "expected": f"Journals/{DAY[:4]}/{DAY[5:7]}/digest_{DAY}.md",
        }
    ]
    # The conflict is a day problem at the top level too: the day is not
    # reported as cleanly writable while its digest files conflict.
    assert prepared["problems"] == existing["problems"]
    # A conflicted digest state cannot be a write precondition.
    assert prepared["snapshot"]["existing"] is None

    refused = write_digest(write_payload(prepared, _first_body()))
    assert refused["success"] is False
    assert refused["error"]["code"] == "E0905"
    assert refused["error"]["details"]["problems"] == existing["problems"]


def test_write_refuses_a_duplicate_day_digest_even_for_a_replay(
    isolated_data_dir: Path,
):
    """A duplicate digest file makes the day undecidable; no second write."""
    _one_fragment(isolated_data_dir)
    prepared = prepare_day(DAY)
    first = write_digest(write_payload(prepared, _first_body()))
    assert first["success"] is True, first

    duplicate = _place_digest(isolated_data_dir, day=DAY, folder_month="2026/04")

    # prepare names both problems, carrying the canonical file's identity.
    reprepared = prepare_day(DAY)
    kinds = {problem["kind"] for problem in reprepared["existing"]["problems"]}
    assert kinds == {"misplaced_digest", "duplicate_day_digest"}
    assert duplicate.relative_to(isolated_data_dir).as_posix() in str(
        reprepared["existing"]["problems"]
    )
    assert reprepared["existing"]["id"] == first["id"]

    # Even the byte-identical replay request is refused before the replay
    # check: the day state is undecidable, nothing is written.
    before = digest_path(DAY).read_bytes()
    replay = write_digest(write_payload(prepared, _first_body()))
    assert replay["success"] is False
    assert replay["error"]["code"] == "E0905"
    problem_kinds = {problem["kind"] for problem in replay["error"]["details"]["problems"]}
    assert problem_kinds == {"misplaced_digest", "duplicate_day_digest"}
    assert digest_path(DAY).read_bytes() == before


# ---------------------------------------------------------------------------
# M1-fix2: a digest conflict scan that cannot list the whole archive fails
# closed — a fresh write and an idempotent replay are both refused (E0900)
# ---------------------------------------------------------------------------


def _patch_digest_walk_to_fail(monkeypatch: pytest.MonkeyPatch, locked_dir: Path) -> None:
    """Every digest-kind walk reports ``locked_dir`` unreadable and sees nothing."""
    import tools.digest.prepare as prepare_module

    real_iter = prepare_module.iter_journal_files_of_kind

    def flaky(journals_dir, kinds=(prepare_module.JournalFileKind.FRAGMENT,), unreadable=None):
        if prepare_module.JournalFileKind.DIGEST in frozenset(kinds):
            if unreadable is not None:
                unreadable.append(locked_dir)
            return iter(())
        return real_iter(journals_dir, kinds, unreadable)

    monkeypatch.setattr(prepare_module, "iter_journal_files_of_kind", flaky)


def test_fresh_write_refused_when_conflict_scan_is_incomplete(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """A misplaced digest may hide behind an unlistable directory: refuse."""
    _one_fragment(isolated_data_dir)
    locked_dir = isolated_data_dir / "Journals" / "locked"
    _patch_digest_walk_to_fail(monkeypatch, locked_dir)

    payload = write_payload(prepare_day(DAY), _first_body())
    result = write_digest(payload)

    assert result["success"] is False
    assert result["error"]["code"] == "E0900"
    assert result["error"]["details"]["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals/locked"]}
    ]
    assert result["error"]["details"]["unreadable_paths"] == ["Journals/locked"]
    # Zero files were written anywhere in the journals tree.
    assert list((isolated_data_dir / "Journals").rglob("digest_*.md")) == []


def test_replay_refused_too_when_conflict_scan_is_incomplete(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    """Even a byte-identical replay is refused from a partial archive view."""
    _one_fragment(isolated_data_dir)
    payload = write_payload(prepare_day(DAY), _first_body())
    first = write_digest(payload)
    assert first["success"] is True, first
    before = digest_path(DAY).read_bytes()

    locked_dir = isolated_data_dir / "Journals" / "locked"
    _patch_digest_walk_to_fail(monkeypatch, locked_dir)
    replay = write_digest(payload)

    assert replay["success"] is False
    assert replay["error"]["code"] == "E0900"
    assert replay["error"]["details"]["problems"] == [
        {"kind": "conflict_scan_incomplete", "unreadable_paths": ["Journals/locked"]}
    ]
    # The stored digest is byte-for-byte untouched.
    assert digest_path(DAY).read_bytes() == before
