"""Contract: the eight ``fragment`` / ``digest`` / ``steward`` subcommand helps.

``--help`` travels with the program, so for the host agent it is the only
always-current command documentation. Each of the eight subcommand helps must:

- exit 0 and show at least one example line starting with the bare ``life-index``;
- for the four payload commands, render the field table the validator owns:
  every top-level key the validator accepts is a row of the table in the help
  output, and every row the table lists is a key the validator accepts (both
  directions taken from the code, never re-written here).

For ``fragment add`` / ``digest pending`` / ``steward show`` the help's own
example (shared as a constant with the help text) must really run against a
temporary data directory. The other commands' examples need fragments or a
digest to exist first and are exercised manually, not here.

All invocations use subprocesses so the real CLI surface is what is checked.
No user data is read or written: every run points ``LIFE_INDEX_DATA_DIR`` at a
temporary directory.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest

from tools.digest.write import (
    _ALLOWED_TOP_LEVEL as DIGEST_WRITE_ALLOWED,
    _SNAPSHOT_EXISTING_FIELDS,
    _SNAPSHOT_EXISTING_KEYS,
    _SNAPSHOT_FIELDS,
    _SNAPSHOT_INPUT_FIELDS,
    _SNAPSHOT_INPUT_KEYS,
    _SNAPSHOT_KEYS,
    _WRITTEN_BY_FIELDS,
    _WRITTEN_BY_KEYS,
    DIGEST_WRITE_FIELDS,
)
from tools.fragment.core import (
    _ALLOWED_TOP_LEVEL as FRAGMENT_ADD_ALLOWED,
    _ATTACHMENT_FIELDS,
    _ATTACHMENT_KEYS,
    _OCCURRED_FIELDS,
    _OCCURRED_KEYS,
    _PLACE_FIELDS,
    _PLACE_KEYS,
    _REPLY_TO_FIELDS,
    _REPLY_TO_KEYS,
    _SOURCE_FIELDS,
    _SOURCE_KEYS,
    FRAGMENT_ADD_FIELDS,
)
from tools.fragment.note import (
    _ALLOWED_TOP_LEVEL as FRAGMENT_NOTE_ALLOWED,
    _BASIS_FIELDS,
    _BASIS_KEYS,
    FRAGMENT_NOTE_FIELDS,
)
from tools.lib.help_fields import FieldHelp, render_field_help
from tools.lib.topics import VALID_TOPICS
from tools.steward.write import (
    _ALLOWED_TOP_LEVEL as STEWARD_WRITE_ALLOWED,
    STEWARD_WRITE_FIELDS,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# The eight helps this package owns.
EIGHT_SUBCOMMANDS = [
    ("fragment", "add"),
    ("fragment", "note"),
    ("digest", "pending"),
    ("digest", "prepare"),
    ("digest", "write"),
    ("digest", "show"),
    ("steward", "show"),
    ("steward", "write"),
]

# command path -> (top-level table, validator's accepted top-level keys,
# (owner field name, nested table, validator's accepted nested keys) triples)
PAYLOAD_BINDING: Dict[Tuple[str, str], Tuple[Any, Any, Any]] = {
    ("fragment", "add"): (
        FRAGMENT_ADD_FIELDS,
        FRAGMENT_ADD_ALLOWED,
        (
            ("occurred", _OCCURRED_FIELDS, _OCCURRED_KEYS),
            ("source", _SOURCE_FIELDS, _SOURCE_KEYS),
            ("place", _PLACE_FIELDS, _PLACE_KEYS),
            ("reply_to", _REPLY_TO_FIELDS, _REPLY_TO_KEYS),
            ("attachments", _ATTACHMENT_FIELDS, _ATTACHMENT_KEYS),
        ),
    ),
    ("fragment", "note"): (
        FRAGMENT_NOTE_FIELDS,
        FRAGMENT_NOTE_ALLOWED,
        (("based_on", _BASIS_FIELDS, _BASIS_KEYS),),
    ),
    ("digest", "write"): (
        DIGEST_WRITE_FIELDS,
        DIGEST_WRITE_ALLOWED,
        (
            ("snapshot", _SNAPSHOT_FIELDS, _SNAPSHOT_KEYS),
            ("inputs", _SNAPSHOT_INPUT_FIELDS, _SNAPSHOT_INPUT_KEYS),
            ("existing", _SNAPSHOT_EXISTING_FIELDS, _SNAPSHOT_EXISTING_KEYS),
            ("written_by", _WRITTEN_BY_FIELDS, _WRITTEN_BY_KEYS),
        ),
    ),
    ("steward", "write"): (STEWARD_WRITE_FIELDS, STEWARD_WRITE_ALLOWED, ()),
}


def _run_cli(*args: str, data_dir: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if data_dir is not None:
        env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(
        [sys.executable, "-m", "tools", *args],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        env=env,
    )


def _nested_table(table: Tuple[FieldHelp, ...], name: str) -> Tuple[FieldHelp, ...]:
    """The nested rows of one named field, found anywhere in the table tree."""
    for field in table:
        if field.name == name:
            return field.fields
        nested = _nested_table(field.fields, name)
        if nested:
            return nested
    return ()


def _assert_help_bound(out: str, table: Any, allowed: Any, nested_pairs: Any) -> None:
    rendered = render_field_help(table)
    # The help output carries exactly the table the validator owns.
    assert rendered in out
    # Forward: the validator's key set and the table's top-level rows are the
    # same set (both read from the code, so a hand-edited allowed set that
    # drifts from the table fails here).
    assert sorted(field.name for field in table) == sorted(allowed)
    for name in allowed:
        # Every accepted key is visible as a field row in the printed help.
        assert re.search(rf"^\s*{re.escape(name)} \(", out, re.M), f"missing row: {name}"
    # Reverse: every top-level row the table lists is a key the validator accepts.
    for match in re.finditer(r"^    (\S+) \(", rendered, re.M):
        assert match.group(1) in allowed, f"row is not an accepted key: {match.group(1)}"
    # Nested tables: the rows shown under one field are the same table the
    # nested validator derives its accepted key set from (no second copy).
    for owner_name, nested_fields, nested_allowed in nested_pairs:
        assert sorted(field.name for field in nested_fields) == sorted(nested_allowed)
        assert _nested_table(table, owner_name) == nested_fields


class TestHelpSurface:
    @pytest.mark.parametrize("group,sub", EIGHT_SUBCOMMANDS)
    def test_help_exits_0_with_life_index_example(self, group: str, sub: str) -> None:
        result = _run_cli(group, sub, "--help")
        assert (
            result.returncode == 0
        ), f"{group} {sub} --help exited {result.returncode}\nstderr: {result.stderr}"
        assert any(line.strip().startswith("life-index ") for line in result.stdout.splitlines())
        # The same rule the delivered files follow: commands appear only as the
        # bare `life-index …` form, never as a dev-mode module invocation.
        assert "python -m tools" not in result.stdout

    def test_fragment_add_example_line_is_the_shared_constant(self) -> None:
        from tools.fragment.__main__ import ADD_EXAMPLE

        result = _run_cli("fragment", "add", "--help")
        assert ADD_EXAMPLE in result.stdout

    def test_digest_pending_example_line_is_the_shared_constant(self) -> None:
        from tools.digest.__main__ import PENDING_EXAMPLE

        result = _run_cli("digest", "pending", "--help")
        assert any(line.strip() == PENDING_EXAMPLE for line in result.stdout.splitlines())

    def test_steward_show_example_line_is_the_shared_constant(self) -> None:
        from tools.steward.__main__ import SHOW_EXAMPLE

        result = _run_cli("steward", "show", "--help")
        assert any(line.strip() == SHOW_EXAMPLE for line in result.stdout.splitlines())


class TestPayloadFieldTablesBoundToValidators:
    @pytest.mark.parametrize("group,sub", sorted(PAYLOAD_BINDING))
    def test_field_table_bound_both_ways(self, group: str, sub: str) -> None:
        table, allowed, nested_pairs = PAYLOAD_BINDING[(group, sub)]
        result = _run_cli(group, sub, "--help")
        assert result.returncode == 0, result.stderr
        _assert_help_bound(result.stdout, table, allowed, nested_pairs)


class TestHelpExamplesRun:
    def test_fragment_add_example(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from tools.fragment.__main__ import ADD_EXAMPLE_PAYLOAD

        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path / "data"))
        assert ADD_EXAMPLE_PAYLOAD.startswith('{"text":')
        result = _run_cli("fragment", "add", "--data", ADD_EXAMPLE_PAYLOAD)
        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        assert envelope["id"]

    def test_digest_pending_example(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path / "data"))
        result = _run_cli("digest", "pending")
        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        assert envelope["pending_count"] == 0

    def test_steward_show_example(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path / "data"))
        result = _run_cli("steward", "show")
        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        assert envelope["exists"] is False

    def test_entity_build_help_embeds_the_shared_example_batch(self) -> None:
        from tools.entity.__main__ import BUILD_BATCH_EXAMPLE_YAML

        result = _run_cli("entity", "build", "--help")
        assert result.returncode == 0, result.stderr
        # The help shows the exact batch the contract test executes below.
        assert BUILD_BATCH_EXAMPLE_YAML in result.stdout

    def test_entity_build_example_batch_runs_as_documented(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.entity.__main__ import BUILD_BATCH_EXAMPLE_YAML

        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path / "data"))
        batch_file = tmp_path / "batch.yaml"
        batch_file.write_text(BUILD_BATCH_EXAMPLE_YAML, encoding="utf-8")
        result = _run_cli("entity", "build", "--from-batch", str(batch_file), "--preview", "--json")
        assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
        envelope = json.loads(result.stdout)
        assert envelope["success"] is True
        assert envelope["data"]["new_entities"] == 2
        assert envelope["data"]["new_relationships"] == 1
        assert envelope["data"]["conflicts"] == 0


# The public subcommand helps whose --help is itself the host agent's
# documentation: each must exit 0, show at least one bare `life-index`
# example line, and never show a dev-mode module invocation.
PUBLIC_HELPS = [
    ("write",),
    ("confirm",),
    ("edit",),
    ("backup",),
    ("attachment",),
    ("attachment", "media"),
    ("entity",),
    ("entity", "build"),
    ("entity", "profile"),
    ("import",),
    ("import", "confirm"),
    ("search",),
    ("weather",),
    ("index",),
    ("generate-index",),
    ("maintenance",),
]


def _paragraph_blocks(text: str) -> list[list[str]]:
    """Consecutive non-empty lines, split on blank lines (help example blocks)."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.strip():
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


class TestPublicCommandHelpSurface:
    @pytest.mark.parametrize("args", PUBLIC_HELPS, ids=[" ".join(a) for a in PUBLIC_HELPS])
    def test_help_exits_0_with_life_index_example_and_no_dev_module(
        self, args: tuple[str, ...]
    ) -> None:
        result = _run_cli(*args, "--help")
        joined = " ".join(args)
        assert (
            result.returncode == 0
        ), f"{joined} --help exited {result.returncode}\nstderr: {result.stderr}"
        assert any(
            line.strip().startswith("life-index ") for line in result.stdout.splitlines()
        ), f"{joined} --help shows no bare `life-index` example line"
        assert "python -m tools" not in result.stdout


class TestHelpContractMarkers:
    def test_write_help_documents_payload_and_side_effect_contract(self) -> None:
        result = _run_cli("write", "--help")
        assert result.returncode == 0, result.stderr
        for marker in ("write_outcome", "recovery_strategy", "notes_boundary", "E0001"):
            assert marker in result.stdout, f"write --help missing marker: {marker}"
        # The topic rows must carry the SSOT's valid values, not a hand copy.
        for topic in sorted(VALID_TOPICS):
            assert topic in result.stdout, f"write --help missing topic value: {topic}"

    def test_edit_help_documents_rewrite_boundary_and_fragment_immutability(self) -> None:
        result = _run_cli("edit", "--help")
        assert result.returncode == 0, result.stderr
        for marker in (
            "E0202",
            "unreadable",
            "not_round_trippable",
            "content_key_in_frontmatter",
            "no_frontmatter_block",
            "E0505",
            "life-index weather",
        ):
            assert marker in result.stdout, f"edit --help missing marker: {marker}"

    def test_edit_help_pairs_set_location_with_set_weather_in_every_example_block(
        self,
    ) -> None:
        result = _run_cli("edit", "--help")
        assert result.returncode == 0, result.stderr
        for block in _paragraph_blocks(result.stdout):
            if not any("--set-location" in line for line in block):
                continue
            assert any(
                "--set-weather" in line for line in block
            ), "edit --help shows --set-location without --set-weather in block: {}".format(
                " / ".join(block[:2])
            )

    def test_backup_help_documents_backup_and_restore_contract(self) -> None:
        result = _run_cli("backup", "--help")
        assert result.returncode == 0, result.stderr
        for marker in (
            "recovery_manifest_path",
            "files_excluded",
            "manifest_verified",
            "recovery_manifest_verified",
            "legacy_unverified",
            "alfred.md",
            ".revisions/",
        ):
            assert marker in result.stdout, f"backup --help missing marker: {marker}"

    def test_attachment_help_routes_to_media_subcommand(self) -> None:
        result = _run_cli("attachment", "--help")
        assert result.returncode == 0, result.stderr
        assert "attachment media" in result.stdout
        assert "--variant" in result.stdout

    def test_entity_help_documents_add_and_propose_payloads(self) -> None:
        result = _run_cli("entity", "--help")
        assert result.returncode == 0, result.stderr
        for marker in ("--add", "primary_name", "--propose", "reason"):
            assert marker in result.stdout, f"entity --help missing marker: {marker}"

    def test_entity_build_help_documents_from_batch_schema(self) -> None:
        result = _run_cli("entity", "build", "--help")
        assert result.returncode == 0, result.stderr
        for marker in ("--from-batch", "entities", "relationships"):
            assert marker in result.stdout, f"entity build --help missing marker: {marker}"

    def test_entity_profile_help_documents_name_selector(self) -> None:
        result = _run_cli("entity", "profile", "--help")
        assert result.returncode == 0, result.stderr
        assert "--name" in result.stdout

    def test_import_confirm_help_documents_edit_payload_schema(self) -> None:
        result = _run_cli("import", "confirm", "--help")
        assert result.returncode == 0, result.stderr
        for marker in (
            "import_review_edit.v1",
            "selected_attachment_ids",
            "IMPORT_REVIEW_REVISION_CONFLICT",
            "IMPORT_BATCH_ALREADY_ACTIVE",
        ):
            assert marker in result.stdout, f"import confirm --help missing marker: {marker}"

    def test_write_help_documents_abstract_absolute_path_and_status_fields(self) -> None:
        result = _run_cli("write", "--help")
        assert result.returncode == 0, result.stderr
        for marker in (
            "abstract",
            "index_status",
            "side_effects_status",
            "attachments_detected_count",
            "attachments_processed_count",
            "attachments_failed_count",
        ):
            assert marker in result.stdout, f"write --help missing marker: {marker}"
        # journal_path is resolved under LIFE_INDEX_DATA_DIR (absolute by
        # default, or relative when LIFE_INDEX_DATA_DIR is relative), not a
        # bare canonical rel_path.
        assert "LIFE_INDEX_DATA_DIR" in result.stdout
        assert "excludes explicit" in result.stdout
        assert "simulated under --dry-run" in result.stdout
        assert "canonical rel_path" not in result.stdout

    def test_import_confirm_help_documents_actual_edit_response_fields(self) -> None:
        result = _run_cli("import", "confirm", "--help")
        assert result.returncode == 0, result.stderr
        for marker in (
            "IMPORT_REVIEW_PROPOSAL_FROZEN",
            "queue_counts",
            "reason_code",
            "IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED",
            "IMPORT_REVIEW_DATE_REQUIRED",
        ):
            assert marker in result.stdout, f"import confirm --help missing marker: {marker}"
        # Batch history belongs to `import status`; the confirm response does
        # not carry batches[] or recovery_required.
        assert "batches[]" not in result.stdout
        assert "recovery_required" not in result.stdout

    def test_import_status_help_documents_recovery_and_child_batches(self) -> None:
        result = _run_cli("import", "status", "--help")
        assert result.returncode == 0, result.stderr
        # recovery_required covers plan/ledger disagreement, corrupt stored
        # child batch authority, AND unsettled child recovery (interrupted
        # rollback with rollback_available=true).
        assert "invalid_child_authority" in result.stdout
        assert "rollback_available=true" in result.stdout
        assert "batches[]" in result.stdout
        assert "active_child_id" in result.stdout
        assert "queue_counts" in result.stdout

    def test_digest_write_help_describes_unchecked_markers_as_prose_references(self) -> None:
        result = _run_cli("digest", "write", "--help")
        assert result.returncode == 0, result.stderr
        assert "prose lines outside" in result.stdout
        assert "quote claims" in result.stdout
        assert "could not be verified" not in result.stdout


class TestHelpRegressions:
    def test_fragment_add_help_avoids_broken_powershell_stdin_redirection(self) -> None:
        result = _run_cli("fragment", "add", "--help")
        assert result.returncode == 0, result.stderr
        assert "< fragment.json" not in result.stdout
        assert "--data-file fragment.json" in result.stdout

    def test_fragment_note_help_quotes_the_basis_not_the_target(self) -> None:
        result = _run_cli("fragment", "note", "--help")
        assert result.returncode == 0, result.stderr
        assert '"the words being corrected"' not in result.stdout
        assert "<target_rel_path>" in result.stdout
        assert "<basis_rel_path>" in result.stdout
        assert "correction (basis) fragment" in result.stdout

    def test_steward_show_help_names_the_write_payload_key(self) -> None:
        result = _run_cli("steward", "show", "--help")
        assert result.returncode == 0, result.stderr
        assert "expected_sha256" in result.stdout
        assert "never send file_sha256 as a payload key" in result.stdout

    def test_digest_write_help_lists_key_response_fields(self) -> None:
        result = _run_cli("digest", "write", "--help")
        assert result.returncode == 0, result.stderr
        assert "deduplicated" in result.stdout
        assert "unchecked_blockquotes" in result.stdout

    def test_steward_write_help_lists_key_response_fields(self) -> None:
        result = _run_cli("steward", "write", "--help")
        assert result.returncode == 0, result.stderr
        assert "deduplicated" in result.stdout
        assert "bare_lines_dropped" in result.stdout
