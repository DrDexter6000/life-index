#!/usr/bin/env python3
"""
Contract tests: ``write --compact`` response projection (pre-v1.7.0).

Contract under test (mirrors ``fragment add --compact``):
1. ``--compact`` is opt-in: the default ``--json`` envelope is unchanged.
2. A healthy committed write collapses to the exact slim confirmation field
   set — much smaller than the full envelope, with no diagnostics.
3. ``success_pending_confirmation`` (``needs_confirmation: true``) STAYS
   compact: the follow-up ask travels in the slim ``confirmation`` field
   set plus slim ``related_candidates`` and ``confirmation_message``.
4. ``--dry-run --compact`` keeps ``dry_run: true``, ``id: null``,
   ``confirmation.persisted: false`` and only the ``write_preview`` side
   effect (no fabricated ``journal_commit``).
5. The projection auto-expands to the full envelope whenever the write
   failed, degraded, an attachment failed, or auto-index degraded — the
   lean form never hides a problem.
"""

import contextlib
import itertools
import json
import sys
from unittest.mock import patch

import pytest

from tools.write_journal.__main__ import _project_compact_write_result, main

# The exact slim field sets a compact envelope may carry.
SLIM_CONFIRMATION_KEYS = {
    "persisted",
    "location",
    "weather",
    "auto_filled_fields",
    "pending_approval_candidates",
    "supports_related_entry_approval",
}
SLIM_ATTACHMENT_KEYS = {"filename", "rel_path", "auto_detected"}
SLIM_CANDIDATE_KEYS = {
    "candidate_id",
    "rel_path",
    "title",
    "display_label",
    "date",
    "match_reason",
}

HEALTHY_COMPACT_KEYS = {
    "success",
    "write_outcome",
    "journal_path",
    "index_status",
    "side_effects_status",
    "needs_confirmation",
    "location_used",
    "location_auto_filled",
    "weather_used",
    "weather_auto_filled",
    "attachments_detected_count",
    "attachments_processed_count",
    "attachments_failed_count",
    "id",
    "attachments_processed",
    "confirmation",
    "side_effects",
}

CANDIDATE = {
    "candidate_id": 7,
    "rel_path": "Journals/2026/03/old.md",
    "title": "Old Entry",
    "date": "2026-03-13",
    "abstract": "verbose",
    "score": 3.2,
    "score_breakdown": [{"factor": "topic"}],
    "reasons": ["same topic"],
    "match_reason": "same topic",
}


@pytest.fixture
def write_env(tmp_path, monkeypatch):
    """Per-test Life Index data directory: every write lands inside tmp_path."""
    data_dir = tmp_path / "Life-Index"
    journals_dir = data_dir / "Journals"
    cache_dir = data_dir / ".cache"
    index_dir = data_dir / ".index"
    attachments_dir = data_dir / "attachments"
    for directory in (journals_dir, cache_dir, index_dir, attachments_dir):
        directory.mkdir(parents=True)
    lock_path = cache_dir / "journals.lock"
    lock_path.touch()
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    return {
        "data_dir": data_dir,
        "journals_dir": journals_dir,
        "attachments_dir": attachments_dir,
        "lock_path": lock_path,
    }


def _run_cli_write(
    monkeypatch,
    capsys,
    write_env: dict,
    payload: dict,
    extra_args: tuple[str, ...] = (),
    *,
    sequence=1,
    related_candidates: list | None = None,
    default_location: str | None = None,
    index_b_error: str | None = None,
    auto_index_error: str | None = None,
) -> tuple[int, str]:
    """Run `life-index write` under the hermetic patch stack; return (exit code, stdout)."""
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "tools.write_journal",
            "write",
            "--data",
            json.dumps(payload, ensure_ascii=False),
            *extra_args,
        ],
    )
    sequence_patch = (
        patch("tools.write_journal.core.get_next_sequence", side_effect=sequence)
        if callable(sequence)
        else patch("tools.write_journal.core.get_next_sequence", return_value=sequence)
    )
    patches = [
        patch(
            "tools.write_journal.core.get_journals_dir",
            return_value=write_env["journals_dir"],
        ),
        patch(
            "tools.write_journal.core.get_journals_lock_path",
            return_value=write_env["lock_path"],
        ),
        patch("tools.write_journal.core.get_year_month", return_value=(2026, 3)),
        sequence_patch,
        patch(
            "tools.write_journal.core.query_weather_for_location",
            return_value="Sunny 25°C",
        ),
        patch("tools.write_journal.core.update_topic_index", return_value=[]),
        patch("tools.write_journal.core.update_project_index", return_value=None),
        patch("tools.write_journal.core.update_tag_indices", return_value=[]),
        patch("tools.write_journal.core.update_monthly_abstract", return_value="a.md"),
        patch("tools.write_journal.core.mark_pending"),
        patch(
            "tools.write_journal.core.refresh_index_b",
            return_value={"success": True},
            side_effect=RuntimeError(index_b_error) if index_b_error else None,
        ),
        patch(
            "tools.write_journal.core.suggest_related_entries",
            return_value=[] if related_candidates is None else related_candidates,
        ),
    ]
    if default_location is not None:
        patches.append(
            patch(
                "tools.write_journal.core.get_default_location",
                return_value=default_location,
            )
        )
    if auto_index_error is not None:
        patches.append(
            patch(
                "tools.build_index.build_all",
                return_value={"success": False, "error": auto_index_error},
            )
        )

    code = 0
    with contextlib.ExitStack() as stack:
        for active_patch in patches:
            stack.enter_context(active_patch)
        try:
            main()
        except SystemExit as exc:
            code = int(exc.code) if exc.code else 0
    return code, capsys.readouterr().out


def _healthy_payload() -> dict:
    """Explicit location + weather + no candidates: the plain success write."""
    return {
        "date": "2026-03-14",
        "title": "Compact Contract",
        "content": "Body content.",
        "topic": ["work"],
        "abstract": "Compact contract.",
        "location": "Beijing, China",
        "weather": "Sunny 25°C",
        "mood": [],
        "tags": [],
    }


def _assert_no_diagnostics(compact: dict) -> None:
    """The lean confirmation never carries the bulky diagnostic fields."""
    for dropped in (
        "prepared_metadata",
        "updated_indices",
        "index_b_updated",
        "monthly_abstract_updated",
        "index_result",
        "entity_candidates",
        "entity_candidate_pool",
        "metrics",
        "events",
        "_trace",
        "new_entities_detected",
        "error",
    ):
        assert dropped not in compact, f"compact must omit {dropped}"


class TestCompactHealthyWrite:
    def test_healthy_committed_compact_has_exact_field_set(self, write_env, monkeypatch, capsys):
        code, output = _run_cli_write(
            monkeypatch, capsys, write_env, _healthy_payload(), ("--compact",)
        )
        assert code == 0
        compact = json.loads(output)

        assert set(compact.keys()) == HEALTHY_COMPACT_KEYS
        _assert_no_diagnostics(compact)
        assert compact["success"] is True
        assert compact["write_outcome"] == "success"
        assert compact["needs_confirmation"] is False
        assert isinstance(compact["id"], str) and compact["id"]
        assert compact["journal_path"]
        assert compact["attachments_processed"] == []
        assert set(compact["confirmation"].keys()) == SLIM_CONFIRMATION_KEYS
        assert compact["confirmation"]["persisted"] is True
        assert [record["name"] for record in compact["side_effects"]] == ["journal_commit"]
        # The journal really was committed: the slim envelope points at it.
        month_dir = write_env["journals_dir"] / "2026" / "03"
        assert any(month_dir.glob("life-index_2026-03-14_*.md"))

    def test_compact_is_much_smaller_than_full_envelope(self, write_env, monkeypatch, capsys):
        """Same payload, both projections: the lean form is at most half the size."""
        code_full, full_output = _run_cli_write(monkeypatch, capsys, write_env, _healthy_payload())
        assert code_full == 0

        # Second write in the same tree: allocate fresh sequence numbers.
        counter = itertools.count(2)

        def next_sequence(date_str):
            return next(counter)

        code_compact, compact_output = _run_cli_write(
            monkeypatch,
            capsys,
            write_env,
            _healthy_payload(),
            ("--compact",),
            sequence=next_sequence,
        )
        assert code_compact == 0

        compact = json.loads(compact_output)
        assert set(compact.keys()) == HEALTHY_COMPACT_KEYS
        assert len(compact_output) * 2 < len(full_output)

    def test_projection_is_pure_and_expand_returns_original(self):
        """The projection never mutates its input; expansion keeps the payload."""
        result = {
            "success": True,
            "write_outcome": "success",
            "side_effects": [
                {"name": "journal_commit", "status": "complete"},
                {"name": "fts_row", "status": "complete"},
            ],
            "metrics": {"total_ms": 5},
            "prepared_metadata": {"keep": True},
        }
        snapshot = json.dumps(result, ensure_ascii=False)
        projected = _project_compact_write_result(result, dry_run=False)
        assert json.dumps(result, ensure_ascii=False) == snapshot
        assert projected is not result
        assert result["metrics"] == {"total_ms": 5}

        failed = {**result, "success": False}
        expanded = _project_compact_write_result(failed, dry_run=False)
        assert expanded is failed


class TestCompactExpansionTriggers:
    """Every expansion trigger of the contract, in isolation (pure function)."""

    @staticmethod
    def _healthy_result() -> dict:
        return {
            "success": True,
            "write_outcome": "success",
            "journal_path": "Journals/2026/03/life-index_2026-03-14_001.md",
            "index_status": "complete",
            "side_effects_status": "complete",
            "side_effects": [{"name": "journal_commit", "status": "complete"}],
            "attachments_processed": [],
            "attachments_failed_count": 0,
            "needs_confirmation": False,
            "confirmation": {"persisted": True},
        }

    def test_every_expansion_trigger_expands(self):
        base = self._healthy_result()
        assert _project_compact_write_result(base, dry_run=False) is not base

        triggers = [
            ("success false", {"success": False}),
            ("outcome failed", {"write_outcome": "failed"}),
            ("outcome degraded", {"write_outcome": "success_degraded"}),
            ("index degraded", {"index_status": "degraded"}),
            ("index failed", {"index_status": "failed"}),
            ("side effects degraded", {"side_effects_status": "degraded"}),
            ("side effects failed", {"side_effects_status": "failed"}),
            ("side effect queued", {"side_effects": [{"name": "fts_row", "status": "queued"}]}),
            (
                "side effect compensated",
                {"side_effects": [{"name": "attachments", "status": "compensated"}]},
            ),
            ("attachment count", {"attachments_failed_count": 1}),
            (
                "attachment item error",
                {"attachments_processed": [{"filename": "x", "error": "boom"}]},
            ),
        ]
        for label, mutation in triggers:
            result = dict(base)
            result.update(mutation)
            expanded = _project_compact_write_result(result, dry_run=False)
            assert expanded is result, f"trigger did not auto-expand: {label}"

    def test_pending_confirmation_alone_stays_compact(self):
        result = self._healthy_result()
        result["write_outcome"] = "success_pending_confirmation"
        result["needs_confirmation"] = True
        projected = _project_compact_write_result(result, dry_run=False)
        assert projected is not result
        assert projected["write_outcome"] == "success_pending_confirmation"
        assert projected["needs_confirmation"] is True


class TestCompactPendingConfirmation:
    def test_pending_confirmation_stays_compact_with_slim_fields(
        self, write_env, monkeypatch, capsys
    ):
        """needs_confirmation: true is health, not degradation: no auto-expand."""
        code, output = _run_cli_write(
            monkeypatch,
            capsys,
            write_env,
            {
                "date": "2026-03-14",
                "title": "Pending Compact",
                "content": "Body.",
                "topic": ["work"],
                "abstract": "Pending.",
                # No location/weather: both auto-filled → follow-up ask.
            },
            ("--compact",),
            default_location="Chongqing, China",
            related_candidates=[dict(CANDIDATE)],
        )
        assert code == 0
        compact = json.loads(output)

        assert compact["success"] is True
        assert compact["write_outcome"] == "success_pending_confirmation"
        assert compact["needs_confirmation"] is True
        _assert_no_diagnostics(compact)
        assert set(compact.keys()) == HEALTHY_COMPACT_KEYS | {
            "confirmation_message",
            "related_candidates",
        }

        confirmation = compact["confirmation"]
        assert set(confirmation.keys()) <= SLIM_CONFIRMATION_KEYS
        assert confirmation["persisted"] is True
        assert confirmation["auto_filled_fields"] == ["location", "weather"]
        assert confirmation["pending_approval_candidates"] is True
        assert "snapshots" not in confirmation

        assert compact["confirmation_message"]
        candidates = compact["related_candidates"]
        assert len(candidates) == 1
        assert set(candidates[0].keys()) <= SLIM_CANDIDATE_KEYS
        assert candidates[0]["candidate_id"] == 7
        assert candidates[0]["rel_path"] == "Journals/2026/03/old.md"
        for dropped in ("abstract", "score", "score_breakdown", "reasons"):
            assert dropped not in candidates[0]


class TestCompactDryRun:
    def test_dry_run_compact_projection(self, write_env, monkeypatch, capsys, tmp_path):
        explicit = tmp_path / "explicit.png"
        explicit.write_bytes(b"png")
        auto = tmp_path / "auto.png"
        auto.write_bytes(b"png")
        payload = _healthy_payload()
        payload["attachments"] = [{"source_path": str(explicit)}]
        payload["content"] = f"内容引用 {auto}"

        code, output = _run_cli_write(
            monkeypatch, capsys, write_env, payload, ("--dry-run", "--compact")
        )
        assert code == 0
        compact = json.loads(output)

        assert compact["dry_run"] is True
        assert compact["id"] is None
        assert compact["confirmation"]["persisted"] is False
        assert compact["success"] is True
        assert compact["write_outcome"] == "success"
        assert "content_preview" in compact
        assert [record["name"] for record in compact["side_effects"]] == ["write_preview"]
        assert set(compact.keys()) == HEALTHY_COMPACT_KEYS | {"dry_run", "content_preview"}
        _assert_no_diagnostics(compact)
        # Slim attachments: only the confirmation-relevant keys survive.
        assert compact["attachments_detected_count"] == 1
        assert len(compact["attachments_processed"]) == 2
        for entry in compact["attachments_processed"]:
            assert set(entry.keys()) == SLIM_ATTACHMENT_KEYS
        assert compact["attachments_failed_count"] == 0
        # A preview commits nothing: the journals tree stays empty.
        assert not any(write_env["journals_dir"].rglob("*.md"))


class TestCompactAutoExpansion:
    """Any problem auto-expands to the full envelope: compact never hides it."""

    @staticmethod
    def _assert_full_envelope(result: dict) -> None:
        assert "metrics" in result
        assert "prepared_metadata" in result
        assert "_trace" in result

    def test_failed_write_expands(self, write_env, monkeypatch, capsys):
        payload = _healthy_payload()
        payload["id"] = "forged-id"  # reserved key → E0001 refusal
        code, output = _run_cli_write(monkeypatch, capsys, write_env, payload, ("--compact",))
        assert code == 1
        result = json.loads(output)
        assert result["success"] is False
        assert result["error"]["code"] == "E0001"
        # The refusal envelope came back exactly as the CLI always emitted it
        # (success/error plus the CLI's own _trace): no compact reshape.
        assert set(result.keys()) == {"success", "error", "_trace"}

    def test_success_degraded_expands(self, write_env, monkeypatch, capsys):
        code, output = _run_cli_write(
            monkeypatch,
            capsys,
            write_env,
            _healthy_payload(),
            ("--compact",),
            index_b_error="Index B boom",
        )
        assert code == 0
        result = json.loads(output)
        assert result["success"] is True
        assert result["write_outcome"] == "success_degraded"
        self._assert_full_envelope(result)
        assert any(
            record["name"] == "index_b" and record["status"] == "failed"
            for record in result["side_effects"]
        )

    def test_attachment_error_expands(self, write_env, monkeypatch, capsys):
        payload = _healthy_payload()
        payload["attachments"] = [{"source_path": "Z:/definitely/missing.txt"}]
        code, output = _run_cli_write(monkeypatch, capsys, write_env, payload, ("--compact",))
        assert code == 0
        result = json.loads(output)
        assert result["success"] is True
        assert result["attachments_failed_count"] == 1
        self._assert_full_envelope(result)
        assert any(
            record["name"] == "attachments" and record["status"] == "failed"
            for record in result["side_effects"]
        )
        # Save-First: the per-item attachment failure still committed the journal.
        month_dir = write_env["journals_dir"] / "2026" / "03"
        assert any(month_dir.glob("life-index_2026-03-14_*.md"))

    def test_auto_index_degraded_expands(self, write_env, monkeypatch, capsys):
        code, output = _run_cli_write(
            monkeypatch,
            capsys,
            write_env,
            _healthy_payload(),
            ("--compact", "--auto-index"),
            auto_index_error="index rebuild boom",
        )
        assert code == 0
        result = json.loads(output)
        assert result["success"] is True
        assert result["write_outcome"] == "success_degraded"
        assert result["index_status"] == "degraded"
        self._assert_full_envelope(result)
        assert result["index_result"] == {"success": False, "error": "index rebuild boom"}
        assert any(
            record["name"] == "auto_index" and record["status"] == "failed"
            for record in result["side_effects"]
        )


class TestDefaultEnvelopeUnchanged:
    def test_default_json_without_compact_unchanged(self, write_env, monkeypatch, capsys):
        code, output = _run_cli_write(monkeypatch, capsys, write_env, _healthy_payload())
        assert code == 0
        result = json.loads(output)

        assert result["success"] is True
        assert result["write_outcome"] == "success"
        for documented in (
            "id",
            "journal_path",
            "updated_indices",
            "index_status",
            "side_effects_status",
            "side_effects",
            "attachments_processed",
            "attachments_detected_count",
            "attachments_processed_count",
            "attachments_failed_count",
            "location_used",
            "location_auto_filled",
            "weather_used",
            "weather_auto_filled",
            "needs_confirmation",
            "confirmation_message",
            "confirmation",
            "related_candidates",
            "new_entities_detected",
            "metrics",
            "prepared_metadata",
            "entity_candidates",
            "_trace",
        ):
            assert documented in result, f"missing documented field: {documented}"
        # The full envelope keeps the piggyback events and every side effect.
        assert "events" in result
        assert len(result["side_effects"]) > 2
        assert "related_candidates" in result["confirmation"]
