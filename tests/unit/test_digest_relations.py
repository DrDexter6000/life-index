"""Day-digest logical bidirectional links (Slice 1).

Covers, against sandbox data directories only:

- the schema rule: ``related_entries`` is a structural digest field (never one
  of the nine descriptive fields, never requiring ``written_by``) whose items
  must be canonical live targets (:func:`tools.lib.schema.validate_canonical_relation_target`);
- ``digest write``'s three-state payload field (omit preserves, list replaces,
  ``[]`` clears), its replay semantics, and the covered-fragment refusal;
- the new ``digest link`` command: add/remove with idempotent no-ops,
  optimistic-concurrency preconditions, legacy/stale digest compatibility,
  byte-exact body preservation, revision archiving and the three post-commit
  refreshes;
- strictly read-only backlink reads (``digest show``, ``journal get`` /
  ``batch-get``) that never create the index;
- the relation index itself: single-transaction replaces and rebuilds with
  digest extras (including the no-wipe rule on an incomplete digest scan);
- read parity for the uncached search fallback, and entity-candidate
  isolation (journal→digest links never become entity edges).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from tests.unit.digest_test_support import (
    DEFAULT_WRITTEN_BY,
    FRAGMENT_A_ID,
    FRAGMENT_B_ID,
    fragment_content,
    marker,
    rel_path,
    write_fragment,
    write_payload,
)
from tools.digest.files import (
    digest_metadata,
    digest_path,
    read_digest_file,
    render_digest,
)
from tools.digest.link import link_digest
from tools.digest.prepare import prepare_day
from tools.digest.show import show_digest
from tools.digest.write import write_digest
from tools.lib.journal_rewrite import split_journal_bytes
from tools.lib.metadata_cache import (
    add_entry_relations,
    get_backlinked_by,
    get_metadata_db_path,
    init_metadata_cache,
    parse_and_cache_journal,
    query_backlinked_by_readonly,
    rebuild_entry_relations,
    replace_entry_relations,
)
from tools.lib.revisions import digest_revision_path, read_digest_revisions
from tools.lib.schema import (
    DIGEST_DESCRIPTIVE_FIELDS,
    DIGEST_FIELDS,
    SCHEMA_VERSION,
    validate_canonical_relation_target,
    validate_digest_metadata,
    validate_metadata,
)

DAY = "2026-03-07"
OTHER_DAY = "2026-03-01"
OTHER_FRAGMENT_REL = f"Journals/2026/03/life-index_{OTHER_DAY}_001.md"
SOURCE_LINK_REL = f"Journals/2026/03/life-index_{OTHER_DAY}_002.md"
TARGET_REL = f"Journals/2026/03/life-index_{OTHER_DAY}_009.md"
DIGEST_REL = f"Journals/2026/03/digest_{DAY}.md"

BODY = (
    "## The day in short\n"
    "\n"
    "One planned thing happened.\n"
    "\n"
    "> The meeting moved to Tuesday. "
    f"{marker(FRAGMENT_A_ID)}\n"
)


def _fragment(data_dir: Path, *, seq: int = 1, fragment_id: str = FRAGMENT_A_ID) -> Path:
    return write_fragment(
        data_dir,
        wall_day=DAY,
        seq=seq,
        content=fragment_content(
            fragment_id=fragment_id, wall=f"{DAY}T09:15:00", text="The meeting moved to Tuesday."
        ),
    )


def _other_day_fragment(data_dir: Path) -> Path:
    """A real fragment of another day, usable as a link target."""
    return write_fragment(
        data_dir,
        wall_day=OTHER_DAY,
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_B_ID, wall=f"{OTHER_DAY}T10:00:00", text="Earlier note."
        ),
    )


def _write_digest(data_dir: Path, payload: dict) -> dict:
    result = write_digest(payload)
    assert result["success"] is True, result
    return result


def _prepare_and_write(
    data_dir: Path,
    *,
    body: str = BODY,
    written_by: dict[str, str] | None = DEFAULT_WRITTEN_BY,
    related_entries: list[str] | None = None,
) -> dict:
    prepared = prepare_day(DAY)
    payload = write_payload(prepared, body, written_by=written_by)
    if related_entries is not None:
        payload["related_entries"] = related_entries
    return _write_digest(data_dir, payload)


def _stored_triples(
    data_dir: Path, fragments: list[tuple[str, Path]]
) -> list[dict[str, str]]:
    return [
        {
            "id": fragment_id,
            "path": rel_path(data_dir, fragment),
            "sha256": hashlib.sha256(fragment.read_bytes()).hexdigest(),
        }
        for fragment_id, fragment in fragments
    ]


def _plant_digest(
    data_dir: Path,
    *,
    day: str = DAY,
    inputs: list[dict[str, str]],
    body: str = BODY,
    extra_metadata: dict | None = None,
    drop_metadata: tuple[str, ...] = (),
) -> Path:
    """Hand-plant a problem-free digest built by the real serializer."""
    metadata = digest_metadata(
        day=day,
        digest_id=FRAGMENT_B_ID,
        revision=1,
        day_boundary="00:00",
        inputs=inputs,
        written_by=None,
        written_at="2026-03-08T10:00:00+08:00",
    )
    if extra_metadata:
        metadata.update(extra_metadata)
    for key in drop_metadata:
        metadata.pop(key, None)
    target = digest_path(day)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(render_digest(metadata, body))
    return target


# ---------------------------------------------------------------------------
# Schema: the structural field, not a descriptive one
# ---------------------------------------------------------------------------


class TestSchemaRelatedEntries:
    def test_related_entries_is_a_digest_field_but_not_descriptive(self):
        assert "related_entries" in DIGEST_FIELDS
        assert "related_entries" not in DIGEST_DESCRIPTIVE_FIELDS
        # The nine subjective descriptive fields keep their exact membership.
        assert len(DIGEST_DESCRIPTIVE_FIELDS) == 9

    def _metadata_with_related(self, items: object) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "date": DAY,
            "kind": "digest",
            "level": "day",
            "id": FRAGMENT_B_ID,
            "revision": 1,
            "day_boundary": "00:00",
            "inputs": [
                {
                    "id": FRAGMENT_A_ID,
                    "path": OTHER_FRAGMENT_REL,
                    "sha256": "a" * 64,
                }
            ],
            "written_at": "2026-03-08T10:00:00+08:00",
            "related_entries": items,
        }

    def test_valid_journal_and_digest_targets_need_no_written_by(self):
        metadata = self._metadata_with_related(
            [OTHER_FRAGMENT_REL, f"Journals/2026/03/digest_{OTHER_DAY}.md"]
        )
        assert "written_by" not in metadata
        assert validate_digest_metadata(metadata, filename_date=DAY) == []

    def test_carrying_related_entries_does_not_require_written_by(self):
        # A legacy 10-field digest plus relations stays valid: no
        # missing_fields issue for written_by may ever appear.
        metadata = self._metadata_with_related([OTHER_FRAGMENT_REL])
        assert validate_digest_metadata(metadata, filename_date=DAY) == []

    def test_empty_list_and_non_list_are_rejected(self):
        for value in ([], "Journals/2026/03/x.md", 3, None):
            issues = validate_digest_metadata(
                self._metadata_with_related(value), filename_date=DAY
            )
            assert issues, f"value {value!r} must be rejected"
            assert all(issue["kind"] == "bad_field" for issue in issues)
            assert all(issue["field"] == "related_entries" for issue in issues)

    def test_duplicates_and_more_than_ten_are_rejected(self):
        duplicate = [OTHER_FRAGMENT_REL, OTHER_FRAGMENT_REL]
        issues = validate_digest_metadata(
            self._metadata_with_related(duplicate), filename_date=DAY
        )
        assert any("duplicate" in issue["message"] for issue in issues)

        eleven = [f"Journals/2026/03/life-index_2026-03-0{day}_1.md" for day in range(1, 9)]
        eleven += [f"Journals/2026/02/life-index_2026-02-0{day}_1.md" for day in range(1, 4)]
        assert len(eleven) == 11
        issues = validate_digest_metadata(self._metadata_with_related(eleven), filename_date=DAY)
        assert any("at most 10" in issue["message"] for issue in issues)

    def test_bad_dates_folder_mismatch_and_shapes_are_rejected(self):
        bad_items = [
            "Journals/2026/02/life-index_2026-02-30_001.md",  # impossible date
            "Journals/2026/02/life-index_2026-03-05_001.md",  # folder mismatch
            "Journals/2026/03/.revisions/digest_2026-03-01.md",  # revision copy
            "Journals/2026/03/index_2026-03.md",  # derived index
            "Journals\\2026\\03\\life-index_2026-03-01_001.md",  # backslashes
            "Journals/2026/03/../03/life-index_2026-03-01_001.md",  # traversal
            "Journals/notes.md",  # legacy free-form path
            "",  # empty
            7,  # not a string
        ]
        for item in bad_items:
            issues = validate_digest_metadata(
                self._metadata_with_related([item]), filename_date=DAY
            )
            assert issues, f"item {item!r} must be rejected"
            assert all(issue["field"] == "related_entries" for issue in issues)

    def test_self_link_names_the_canonical_day_path(self):
        issues = validate_digest_metadata(
            self._metadata_with_related([DIGEST_REL]), filename_date=DAY
        )
        assert any("itself" in issue["message"] for issue in issues)

    def test_descriptive_fields_still_require_written_by(self):
        metadata = self._metadata_with_related([OTHER_FRAGMENT_REL])
        metadata["title"] = "A digest with descriptive fields"
        issues = validate_digest_metadata(metadata, filename_date=DAY)
        assert any(
            issue["field"] == "written_by" and issue["kind"] == "missing_fields"
            for issue in issues
        )


class TestCanonicalRelationTarget:
    @pytest.mark.parametrize(
        "path",
        [
            "Journals/2026/03/life-index_2026-03-01_001.md",
            "Journals/2026/12/life-index_2026-12-31_042.md",
            "Journals/2026/03/digest_2026-03-01.md",
        ],
    )
    def test_canonical_live_paths_pass(self, path: str):
        assert validate_canonical_relation_target(path) is None

    @pytest.mark.parametrize(
        "path",
        [
            "",
            "Journals/2026/02/life-index_2026-02-30_001.md",  # impossible day
            "Journals/2026/02/life-index_2026-03-05_001.md",  # folder mismatch
            "Journals/2026/02/digest_2026-03-01.md",  # folder mismatch
            "Journals/2026/03/digest_2026-02-30.md",  # impossible day
            "Journals/2026/03/.revisions/digest_2026-03-01.md",
            "Journals/2026/03/index_2026-03.md",
            "Journals/2026/03/monthly_2026-03.md",
            "Journals/2026/03/notes.md",
            "Journals/2026/03/life-index_2026-03-01_001.md.bak",
            "2026/03/life-index_2026-03-01_001.md",  # no Journals/ root
            "Journals\\2026\\03\\life-index_2026-03-01_001.md",
            "Journals/2026/03/../03/life-index_2026-03-01_001.md",
        ],
    )
    def test_everything_else_is_a_reason(self, path: str):
        reason = validate_canonical_relation_target(path)
        assert isinstance(reason, str) and reason


class TestLegacyJournalRegexUntouched:
    def test_journal_related_entries_keeps_the_legacy_shape_rule(self):
        """Historical journals keep the loose ``^Journals/.+\\.md$`` rule."""
        metadata = {"date": "2026-03-13", "related_entries": ["Journals/notes.md"]}
        issues = [
            issue for issue in validate_metadata(metadata) if issue["field"] == "related_entries"
        ]
        assert issues == []


# ---------------------------------------------------------------------------
# digest write: the three-state payload field
# ---------------------------------------------------------------------------


class TestWriteThreeState:
    def test_first_write_stores_an_explicit_list_and_needs_no_written_by(
        self, isolated_data_dir: Path
    ):
        _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        result = _prepare_and_write(
            isolated_data_dir, written_by=None, related_entries=[OTHER_FRAGMENT_REL]
        )
        assert result["related_entries"] == [OTHER_FRAGMENT_REL]
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == (OTHER_FRAGMENT_REL,)
        assert stored.written_by is None

    def test_first_write_without_the_key_omits_it(self, isolated_data_dir: Path):
        _fragment(isolated_data_dir)
        result = _prepare_and_write(isolated_data_dir)
        assert result["related_entries"] == []
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == ()
        assert "related_entries" not in stored.metadata
        assert b"related_entries" not in digest_path(DAY).read_bytes()

    def test_omitted_key_preserves_stored_links_on_rewrite(self, isolated_data_dir: Path):
        _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        _prepare_and_write(isolated_data_dir, related_entries=[OTHER_FRAGMENT_REL])

        reprepared = prepare_day(DAY)
        rewrite = _write_digest(isolated_data_dir, write_payload(reprepared, BODY))
        assert rewrite["revision"] == 2
        assert rewrite["related_entries"] == [OTHER_FRAGMENT_REL]
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == (OTHER_FRAGMENT_REL,)

    def test_explicit_list_replaces_stored_links(self, isolated_data_dir: Path):
        _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        second_rel = f"Journals/2026/03/life-index_{OTHER_DAY}_002.md"
        write_fragment(
            isolated_data_dir,
            wall_day=OTHER_DAY,
            seq=2,
            content=fragment_content(
                fragment_id="ab" * 16, wall=f"{OTHER_DAY}T11:00:00", text="Another note."
            ),
        )
        _prepare_and_write(isolated_data_dir, related_entries=[OTHER_FRAGMENT_REL])

        reprepared = prepare_day(DAY)
        payload = write_payload(reprepared, BODY)
        payload["related_entries"] = [second_rel]
        rewrite = _write_digest(isolated_data_dir, payload)
        assert rewrite["related_entries"] == [second_rel]
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == (second_rel,)

    def test_empty_list_clears_and_omits_the_key(self, isolated_data_dir: Path):
        _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        _prepare_and_write(isolated_data_dir, related_entries=[OTHER_FRAGMENT_REL])

        reprepared = prepare_day(DAY)
        payload = write_payload(reprepared, BODY)
        payload["related_entries"] = []
        rewrite = _write_digest(isolated_data_dir, payload)
        assert rewrite["revision"] == 2
        assert rewrite["related_entries"] == []
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == ()
        assert b"related_entries" not in digest_path(DAY).read_bytes()

    def test_relation_only_change_is_a_new_revision_and_retry_is_a_replay(
        self, isolated_data_dir: Path
    ):
        _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        prepared = prepare_day(DAY)
        payload = write_payload(prepared, BODY)
        _write_digest(isolated_data_dir, payload)

        # The identical retry is a replay.
        retry = write_digest(payload)
        assert retry["success"] is True
        assert retry["deduplicated"] is True

        # Changing only related_entries (against the same fresh snapshot
        # shape) is a new revision, never swallowed as a replay.
        reprepared = prepare_day(DAY)
        changed = write_payload(reprepared, BODY)
        changed["related_entries"] = [OTHER_FRAGMENT_REL]
        rewrite = _write_digest(isolated_data_dir, changed)
        assert rewrite["deduplicated"] is False
        assert rewrite["revision"] == 2

        # The verbatim retry of that request is a replay of revision 2.
        replay = write_digest(changed)
        assert replay["success"] is True
        assert replay["deduplicated"] is True

    def test_same_day_raw_fragment_is_refused_but_structured_journal_allowed(
        self, isolated_data_dir: Path
    ):
        fragment = _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        prepared = prepare_day(DAY)
        payload = write_payload(prepared, BODY)
        payload["related_entries"] = [rel_path(isolated_data_dir, fragment)]
        refusal = write_digest(payload)
        assert refusal["success"] is False
        assert refusal["error"]["code"] == "E0001"
        assert refusal["error"]["details"]["reason"] == "covered_fragment"
        assert not digest_path(DAY).exists()

        # A same-day structured journal (fragment-named file without the
        # new-form fragment frontmatter) is a separate entry and linkable.
        journal_rel = "Journals/2026/03/life-index_2026-03-07_002.md"
        journal_path = (
            isolated_data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-07_002.md"
        )
        journal_path.write_text(
            "---\n"
            'kind: "journal"\n'
            f'id: "{FRAGMENT_B_ID}"\n'
            f"date: {DAY}\n"
            'title: "Structured entry"\n'
            "---\n\n"
            "Structured entry body.\n",
            encoding="utf-8",
        )
        reprepared = prepare_day(DAY)
        assert reprepared["success"] is True, reprepared
        allowed = write_payload(reprepared, BODY)
        allowed["related_entries"] = [journal_rel]
        result = _write_digest(isolated_data_dir, allowed)
        assert result["related_entries"] == [journal_rel]

    def test_self_link_and_non_canonical_targets_are_refused(self, isolated_data_dir: Path):
        _fragment(isolated_data_dir)
        prepared = prepare_day(DAY)
        payload = write_payload(prepared, BODY)
        payload["related_entries"] = [DIGEST_REL]
        refusal = write_digest(payload)
        assert refusal["success"] is False
        assert refusal["error"]["code"] == "E0001"
        assert "itself" in refusal["error"]["message"]

        payload["related_entries"] = ["Journals/2026/03/notes.md"]
        refusal = write_digest(payload)
        assert refusal["success"] is False
        assert refusal["error"]["code"] == "E0001"


# ---------------------------------------------------------------------------
# digest link
# ---------------------------------------------------------------------------


class TestDigestLink:
    def _written_digest(self, isolated_data_dir: Path) -> dict:
        _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        return _prepare_and_write(isolated_data_dir, related_entries=[OTHER_FRAGMENT_REL])

    def test_add_creates_a_relation_only_revision(self, isolated_data_dir: Path):
        self._written_digest(isolated_data_dir)
        target_rel = f"Journals/2026/03/digest_{OTHER_DAY}.md"
        _plant_digest(isolated_data_dir, day=OTHER_DAY, inputs=[])

        result = link_digest(date_text=DAY, add=[target_rel])
        assert result["success"] is True, result
        assert result["deduplicated"] is False
        assert result["revision_change_kind"] == "relation_only"
        assert result["revision"] == 2
        assert result["previous_revision"] == 1
        assert result["added"] == [target_rel]
        assert result["removed"] == []
        assert result["related_entries"] == [OTHER_FRAGMENT_REL, target_rel]
        assert result["revision_rel_path"] == rel_path(
            isolated_data_dir, digest_revision_path(digest_path(DAY), 1)
        )
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == (OTHER_FRAGMENT_REL, target_rel)
        # Body bytes are preserved exactly: the suffix after the block.
        old = read_digest_revisions(digest_path(DAY))[0].raw
        assert (
            split_journal_bytes(old).suffix
            == split_journal_bytes(digest_path(DAY).read_bytes()).suffix
        )
        names = [item["name"] for item in result["side_effects"]]
        assert names == [
            "revision_publish",
            "journal_commit",
            "search_index",
            "legacy_indices",
            "index_b",
            "metadata_relations",
        ]
        assert result["write_outcome"] == "success"
        assert result["index_status"] == "complete"
        assert result["side_effects_status"] == "complete"
        assert "metrics" in result

    def test_remove_and_remove_last_omits_the_key(self, isolated_data_dir: Path):
        self._written_digest(isolated_data_dir)

        removed = link_digest(date_text=DAY, remove=[OTHER_FRAGMENT_REL])
        assert removed["success"] is True, removed
        assert removed["revision"] == 2
        assert removed["revision_change_kind"] == "relation_only"
        assert removed["removed"] == [OTHER_FRAGMENT_REL]
        assert removed["added"] == []
        assert removed["related_entries"] == []
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == ()
        assert "related_entries" not in stored.metadata
        assert b"related_entries" not in digest_path(DAY).read_bytes()

    def test_idempotent_noop_does_not_touch_the_file_but_heals_relations(
        self, isolated_data_dir: Path
    ):
        self._written_digest(isolated_data_dir)
        before = digest_path(DAY).read_bytes()

        result = link_digest(date_text=DAY, add=[OTHER_FRAGMENT_REL])
        assert result["success"] is True, result
        assert result["deduplicated"] is True
        assert result["revision_change_kind"] == "none"
        assert result["revision"] == 1
        assert result["added"] == []
        assert result["removed"] == []
        assert digest_path(DAY).read_bytes() == before

        names = [item["name"] for item in result["side_effects"]]
        assert names == ["revision_publish", "journal_commit", "metadata_relations"]
        sync = result["side_effects"][-1]
        assert sync["phase"] == "post_commit"
        assert sync["status"] == "complete"
        # The heal really projected the stored links.
        backlinks, status = query_backlinked_by_readonly([OTHER_FRAGMENT_REL])
        assert status == "ok"
        assert backlinks == {OTHER_FRAGMENT_REL: [DIGEST_REL]}

    def test_expected_revision_and_sha256_preconditions(self, isolated_data_dir: Path):
        first = self._written_digest(isolated_data_dir)

        stale_revision = link_digest(
            date_text=DAY, add=[f"Journals/2026/03/digest_{OTHER_DAY}.md"], expected_revision=99
        )
        assert stale_revision["success"] is False
        assert stale_revision["error"]["code"] == "E0903"
        assert stale_revision["error"]["details"]["reason"] == "revision_mismatch"

        stale_sha = link_digest(
            date_text=DAY, remove=[OTHER_FRAGMENT_REL], expected_file_sha256="f" * 64
        )
        assert stale_sha["success"] is False
        assert stale_sha["error"]["code"] == "E0903"
        assert stale_sha["error"]["details"]["reason"] == "file_changed"

        ok = link_digest(
            date_text=DAY,
            remove=[OTHER_FRAGMENT_REL],
            expected_revision=int(first["revision"]),
            expected_file_sha256=str(first["file_sha256"]),
        )
        assert ok["success"] is True, ok

    def test_stale_legacy_boundary_and_legacy_ten_field_digests_are_linkable(
        self, isolated_data_dir: Path
    ):
        fragment = _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        triples = _stored_triples(isolated_data_dir, [(FRAGMENT_A_ID, fragment)])
        # Legacy 04:00 boundary digest without written_by or relations.
        _plant_digest(isolated_data_dir, inputs=triples, extra_metadata={"day_boundary": "04:00"})
        # Make the day stale: a second fragment appears after the digest.
        write_fragment(
            isolated_data_dir,
            wall_day=DAY,
            seq=2,
            content=fragment_content(
                fragment_id="cd" * 16, wall=f"{DAY}T18:00:00", text="Evening note."
            ),
        )

        result = link_digest(date_text=DAY, add=[OTHER_FRAGMENT_REL])
        assert result["success"] is True, result
        stored = read_digest_file(digest_path(DAY))
        # The stored boundary, inputs and schema_version are never migrated.
        assert stored.day_boundary == "04:00"
        assert stored.metadata["schema_version"] == SCHEMA_VERSION
        assert len(stored.inputs) == 1
        assert stored.written_by is None
        assert stored.descriptive == {}
        assert stored.related_entries == (OTHER_FRAGMENT_REL,)

    def test_add_remove_conflict_and_no_ops_are_refused(self, isolated_data_dir: Path):
        self._written_digest(isolated_data_dir)
        conflict = link_digest(date_text=DAY, add=[OTHER_FRAGMENT_REL], remove=[OTHER_FRAGMENT_REL])
        assert conflict["success"] is False
        assert conflict["error"]["code"] == "E0001"
        assert conflict["error"]["details"]["reason"] == "add_remove_conflict"

        empty = link_digest(date_text=DAY)
        assert empty["success"] is False
        assert empty["error"]["code"] == "E0001"

    def test_more_than_ten_entries_is_refused_without_truncation(
        self, isolated_data_dir: Path
    ):
        self._written_digest(isolated_data_dir)
        ten_links = [
            f"Journals/2026/03/digest_2026-03-{day:02d}.md"
            for day in range(1, 12)
            if day != 7
        ]
        assert len(ten_links) == 10
        for target in ten_links:
            target_day = target[len("Journals/2026/03/digest_") : -len(".md")]
            _plant_digest(isolated_data_dir, day=target_day, inputs=[])
        before = digest_path(DAY).read_bytes()
        result = link_digest(date_text=DAY, add=ten_links)
        assert result["success"] is False
        assert result["error"]["code"] == "E0001"
        assert result["error"]["details"]["reason"] == "too_many"
        # The stored list is untouched: never silently truncated.
        assert digest_path(DAY).read_bytes() == before
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == (OTHER_FRAGMENT_REL,)

    def test_removing_a_broken_or_absent_link_is_allowed(self, isolated_data_dir: Path):
        fragment = _fragment(isolated_data_dir)
        _other_day_fragment(isolated_data_dir)
        dead_rel = "Journals/2026/02/life-index_2026-02-01_001.md"
        triples = _stored_triples(isolated_data_dir, [(FRAGMENT_A_ID, fragment)])
        _plant_digest(
            isolated_data_dir,
            inputs=triples,
            extra_metadata={"related_entries": [dead_rel, OTHER_FRAGMENT_REL]},
        )

        result = link_digest(date_text=DAY, remove=[dead_rel])
        assert result["success"] is True, result
        assert result["removed"] == [dead_rel]
        stored = read_digest_file(digest_path(DAY))
        assert stored.related_entries == (OTHER_FRAGMENT_REL,)

        # A remove path that is not stored at all is an idempotent no-op.
        noop = link_digest(date_text=DAY, remove=["Journals/2026/02/never_linked.md"])
        assert noop["success"] is True
        assert noop["deduplicated"] is True
        assert noop["removed"] == []

    def test_missing_digest_and_bad_add_targets_are_refused(self, isolated_data_dir: Path):
        missing = link_digest(date_text=DAY, add=[OTHER_FRAGMENT_REL])
        assert missing["success"] is False
        assert missing["error"]["code"] == "E0906"

        self._written_digest(isolated_data_dir)
        # A self-link is refused.
        self_refusal = link_digest(date_text=DAY, add=[DIGEST_REL])
        assert self_refusal["success"] is False
        assert self_refusal["error"]["code"] == "E0001"
        assert self_refusal["error"]["details"]["reason"] == "self_link"

        # A canonical target that does not exist on disk is refused.
        missing_target = link_digest(
            date_text=DAY, add=["Journals/2026/03/life-index_2026-03-09_001.md"]
        )
        assert missing_target["success"] is False
        assert missing_target["error"]["code"] == "E0001"
        assert missing_target["error"]["details"]["reason"] == "target_missing"

        # A covered raw fragment of the digest's own day is refused.
        fragment_rel = "Journals/2026/03/life-index_2026-03-07_001.md"
        covered = link_digest(date_text=DAY, add=[fragment_rel])
        assert covered["success"] is False
        assert covered["error"]["code"] == "E0001"
        assert covered["error"]["details"]["reason"] == "covered_fragment"

    def test_archived_revision_holds_the_exact_previous_bytes(
        self, isolated_data_dir: Path
    ):
        self._written_digest(isolated_data_dir)
        before = digest_path(DAY).read_bytes()

        result = link_digest(date_text=DAY, remove=[OTHER_FRAGMENT_REL])
        assert result["success"] is True, result
        stored = read_digest_revisions(digest_path(DAY))
        assert [item.revision for item in stored] == [1]
        assert stored[0].raw == before
        assert stored[0].path == digest_revision_path(digest_path(DAY), 1)


def test_digest_link_help_contract(tmp_path: Path):
    """`digest link --help` follows the delivered-files help rules."""
    env = dict(os.environ)
    env["LIFE_INDEX_DATA_DIR"] = str(tmp_path / "data")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    project_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "tools", "digest", "link", "--help"],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert any(
        line.strip().startswith("life-index digest link") for line in result.stdout.splitlines()
    )
    assert "python -m tools" not in result.stdout


# ---------------------------------------------------------------------------
# digest show: strictly read-only backlinks
# ---------------------------------------------------------------------------


class TestDigestShowRelations:
    def _plant_linked_digest(self, isolated_data_dir: Path) -> Path:
        fragment = _fragment(isolated_data_dir)
        other = _other_day_fragment(isolated_data_dir)
        return _plant_digest(
            isolated_data_dir,
            inputs=_stored_triples(
                isolated_data_dir, [(FRAGMENT_A_ID, fragment), (FRAGMENT_B_ID, other)]
            ),
            extra_metadata={"related_entries": [OTHER_FRAGMENT_REL]},
        )

    def test_show_without_index_is_readonly_and_reports_missing(
        self, isolated_data_dir: Path
    ):
        self._plant_linked_digest(isolated_data_dir)
        cache_dir = isolated_data_dir / ".cache"
        shutil.rmtree(cache_dir, ignore_errors=True)

        shown = show_digest(date_text=DAY)
        assert shown["success"] is True, shown
        assert shown["digest"]["related_entries"] == [OTHER_FRAGMENT_REL]
        assert shown["backlinked_by"] is None
        assert shown["backlinked_by_scope"] == "current_live_sources"
        assert shown["relation_index_status"] == "missing"
        # Strictly read-only: no cache directory or database was created.
        assert not cache_dir.exists()
        assert not get_metadata_db_path().exists()

    def test_show_returns_backlinks_from_the_index(self, isolated_data_dir: Path):
        self._plant_linked_digest(isolated_data_dir)
        # A journal that links the digest, cached like the build path does.
        journal = write_fragment(
            isolated_data_dir,
            wall_day=OTHER_DAY,
            seq=3,
            content=(
                "---\n"
                'title: "Pointer"\n'
                f"date: {OTHER_DAY}\n"
                f'related_entries: ["{DIGEST_REL}"]\n'
                "---\n\n"
                "Body\n"
            ),
        )
        conn = init_metadata_cache()
        try:
            parse_and_cache_journal(conn, journal)
            rebuild_entry_relations(
                conn,
                extra_relations=[(DIGEST_REL, [OTHER_FRAGMENT_REL])],
            )
        finally:
            conn.close()

        shown = show_digest(date_text=DAY)
        assert shown["success"] is True, shown
        assert shown["relation_index_status"] == "ok"
        assert shown["backlinked_by_scope"] == "current_live_sources"
        # Only sources that point AT the digest appear.
        assert shown["backlinked_by"] == [rel_path(isolated_data_dir, journal)]

    def test_show_reports_unavailable_for_a_corrupt_index(self, isolated_data_dir: Path):
        self._plant_linked_digest(isolated_data_dir)
        db_path = get_metadata_db_path()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b"this is not a sqlite database")

        shown = show_digest(date_text=DAY)
        assert shown["success"] is True, shown
        assert shown["backlinked_by"] is None
        assert shown["relation_index_status"] == "unavailable"


# ---------------------------------------------------------------------------
# journal get / batch-get: read parity, strictly read-only
# ---------------------------------------------------------------------------


def _seed_journal_pair(isolated_data_dir: Path) -> tuple[Path, Path]:
    source = write_fragment(
        isolated_data_dir,
        wall_day=OTHER_DAY,
        seq=1,
        content=(
            "---\n"
            'title: "Source"\n'
            f"date: {OTHER_DAY}\n"
            f'related_entries: ["{SOURCE_LINK_REL}"]\n'
            "---\n\n"
            "Source body\n"
        ),
    )
    target = write_fragment(
        isolated_data_dir,
        wall_day=OTHER_DAY,
        seq=2,
        content=(
            "---\n"
            'title: "Target"\n'
            f"date: {OTHER_DAY}\n"
            "---\n\n"
            "Target body\n"
        ),
    )
    return source, target


class TestJournalGetRelations:
    def test_get_reports_relations_and_stored_metadata_untouched(
        self, isolated_data_dir: Path
    ):
        source, _target = _seed_journal_pair(isolated_data_dir)
        from tools.journal.__main__ import run_journal_get

        result = run_journal_get(path=rel_path(isolated_data_dir, source))
        assert result["success"] is True, result
        item = result["data"]
        assert item["related_entries"] == [SOURCE_LINK_REL]
        # `metadata` stays the stored front-matter facts.
        assert item["metadata"]["related_entries"] == [SOURCE_LINK_REL]
        # No index built yet: strictly read-only answers.
        assert item["backlinked_by"] is None
        assert item["relation_index_status"] == "missing"

    def test_get_backlinks_include_digest_sources(self, isolated_data_dir: Path):
        _source, target = _seed_journal_pair(isolated_data_dir)
        fragment = _fragment(isolated_data_dir)
        _plant_digest(
            isolated_data_dir,
            inputs=_stored_triples(isolated_data_dir, [(FRAGMENT_A_ID, fragment)]),
            extra_metadata={"related_entries": [rel_path(isolated_data_dir, target)]},
        )
        from tools.journal.__main__ import run_journal_get

        conn = init_metadata_cache()
        try:
            rebuild_entry_relations(
                conn,
                extra_relations=[(DIGEST_REL, [rel_path(isolated_data_dir, target)])],
            )
        finally:
            conn.close()

        result = run_journal_get(path=rel_path(isolated_data_dir, target))
        assert result["success"] is True, result
        assert result["data"]["backlinked_by"] == [DIGEST_REL]
        assert result["data"]["relation_index_status"] == "ok"
        assert result["data"]["related_entries"] == []

    def test_batch_get_reports_backlinks_and_refuses_digests(
        self, isolated_data_dir: Path
    ):
        source, target = _seed_journal_pair(isolated_data_dir)
        conn = init_metadata_cache()
        try:
            parse_and_cache_journal(conn, source)
            rebuild_entry_relations(
                conn,
                extra_relations=[(DIGEST_REL, [rel_path(isolated_data_dir, target)])],
            )
        finally:
            conn.close()

        from tools.journal import __main__ as journal_main

        payload = journal_main._handle_batch_get(
            SimpleNamespace(
                command="batch-get",
                path=[rel_path(isolated_data_dir, source), rel_path(isolated_data_dir, target)],
                id=[],
                json=True,
            )
        )
        assert payload["success"] is True, payload
        items = payload["data"]["items"]
        assert [item["rel_path"] for item in items] == [
            rel_path(isolated_data_dir, source),
            rel_path(isolated_data_dir, target),
        ]
        assert items[0]["backlinked_by"] == []
        assert items[1]["backlinked_by"] == sorted(
            [DIGEST_REL, rel_path(isolated_data_dir, source)]
        )
        assert all(item["relation_index_status"] == "ok" for item in items)

        # A digest-named path is still refused as a journal target.
        from tools.journal.__main__ import run_journal_get

        refused = run_journal_get(path=DIGEST_REL)
        assert refused["success"] is False
        assert refused["error"]["code"] == "JOURNAL_PATH_INVALID"

    def test_batch_get_without_index_is_readonly(self, isolated_data_dir: Path):
        source, target = _seed_journal_pair(isolated_data_dir)
        cache_dir = isolated_data_dir / ".cache"
        shutil.rmtree(cache_dir, ignore_errors=True)

        from tools.journal import __main__ as journal_main

        payload = journal_main._handle_batch_get(
            SimpleNamespace(
                command="batch-get",
                path=[rel_path(isolated_data_dir, source), rel_path(isolated_data_dir, target)],
                id=[],
                json=True,
            )
        )
        assert payload["success"] is True, payload
        for item in payload["data"]["items"]:
            assert item["backlinked_by"] is None
            assert item["relation_index_status"] == "missing"
        assert not cache_dir.exists()


# ---------------------------------------------------------------------------
# The relation index: atomic writes, digest-aware rebuilds
# ---------------------------------------------------------------------------


class _FailingCommitConnection:
    """A conn stand-in whose commit always fails (cursor calls pass through)."""

    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return self._conn.cursor()

    def commit(self):
        raise RuntimeError("boom")


class TestRelationIndexWrites:
    def test_replace_entry_relations_is_one_transaction(self, tmp_path: Path):
        """A failed commit keeps the previous rows: the DELETE and the INSERTs
        commit together, never with an intermediate commit between them."""
        import tools.lib.metadata_cache as mc

        db_path = tmp_path / ".cache" / "metadata_cache.db"
        with (
            mock.patch.object(mc, "get_user_data_dir", lambda: tmp_path),
            mock.patch.object(mc, "get_journals_dir", lambda: tmp_path / "Journals"),
            mock.patch.object(mc, "get_cache_dir", lambda: tmp_path / ".cache"),
            mock.patch.object(mc, "get_metadata_db_path", lambda: db_path),
        ):
            conn = init_metadata_cache()
            try:
                add_entry_relations(conn, "Journals/2026/03/src.md", ["Journals/2026/03/old.md"])
                with pytest.raises(RuntimeError):
                    replace_entry_relations(
                        _FailingCommitConnection(conn),
                        "Journals/2026/03/src.md",
                        ["Journals/2026/03/new.md"],
                    )
            finally:
                conn.close()

            reader = init_metadata_cache()
            try:
                # The old rows survived the failed transaction — proof the
                # DELETE was never committed apart from the INSERTs.
                assert get_backlinked_by(reader, "Journals/2026/03/old.md") == [
                    "Journals/2026/03/src.md"
                ]
                assert get_backlinked_by(reader, "Journals/2026/03/new.md") == []
            finally:
                reader.close()


class TestBuildIndexRelations:
    SOURCE_REL = f"Journals/2026/03/life-index_{OTHER_DAY}_008.md"

    def _seed(self, isolated_data_dir: Path) -> None:
        write_fragment(
            isolated_data_dir,
            wall_day=OTHER_DAY,
            seq=8,
            content=(
                "---\n"
                'title: "Source"\n'
                f"date: {OTHER_DAY}\n"
                f'related_entries: ["{TARGET_REL}"]\n'
                "---\n\n"
                "Body\n"
            ),
        )
        fragment = _fragment(isolated_data_dir)
        _plant_digest(
            isolated_data_dir,
            inputs=_stored_triples(isolated_data_dir, [(FRAGMENT_A_ID, fragment)]),
            extra_metadata={"related_entries": [TARGET_REL]},
        )

    @pytest.mark.parametrize("incremental", [False, True])
    def test_full_and_incremental_project_journal_and_digest_relations(
        self, isolated_data_dir: Path, incremental: bool
    ):
        self._seed(isolated_data_dir)
        from tools.build_index import build_all

        with mock.patch(
            "tools.build_index.update_fts_index",
            return_value={"success": True, "added": 0, "updated": 0, "removed": 0},
        ):
            result = build_all(incremental=incremental)
        assert result["success"] is True, result
        assert result["warnings"] == []

        backlinks, status = query_backlinked_by_readonly([TARGET_REL])
        assert status == "ok"
        assert backlinks == {TARGET_REL: sorted([DIGEST_REL, self.SOURCE_REL])}

    def test_incomplete_digest_scan_never_wipes_stored_relations(
        self, isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        self._seed(isolated_data_dir)
        # A stored relation from a previous projection.
        conn = init_metadata_cache()
        try:
            replace_entry_relations(
                conn, "Journals/2026/01/kept.md", ["Journals/2026/01/kept-target.md"]
            )
        finally:
            conn.close()

        import tools.digest.admission as admission_module

        incomplete = SimpleNamespace(
            complete=False,
            unreadable_paths=("Journals/2026/03/locked",),
            admitted=(),
        )
        monkeypatch.setattr(
            admission_module, "scan_digest_admission", lambda *_a, **_k: incomplete
        )

        from tools.build_index import build_all

        with mock.patch(
            "tools.build_index.update_fts_index",
            return_value={"success": True, "added": 0, "updated": 0, "removed": 0},
        ):
            result = build_all(incremental=True)

        assert any(
            "digest_admission_scan_incomplete" in warning for warning in result["warnings"]
        ), result["warnings"]
        backlinks, status = query_backlinked_by_readonly(["Journals/2026/01/kept-target.md"])
        assert status == "ok"
        assert backlinks == {"Journals/2026/01/kept-target.md": ["Journals/2026/01/kept.md"]}


# ---------------------------------------------------------------------------
# Search fallback and entity isolation
# ---------------------------------------------------------------------------


class TestSearchFallbackIncludesDigests:
    def test_source_backlinks_see_journals_and_admitted_digests(
        self, isolated_data_dir: Path
    ):
        from tools.search_journals.ranking import _build_source_backlinks

        journal = write_fragment(
            isolated_data_dir,
            wall_day=OTHER_DAY,
            seq=1,
            content=(
                "---\n"
                'title: "Source"\n'
                f"date: {OTHER_DAY}\n"
                f'related_entries: ["{TARGET_REL}"]\n'
                "---\n\n"
                "Body\n"
            ),
        )
        fragment = _fragment(isolated_data_dir)
        _plant_digest(
            isolated_data_dir,
            inputs=_stored_triples(isolated_data_dir, [(FRAGMENT_A_ID, fragment)]),
            extra_metadata={"related_entries": [TARGET_REL]},
        )

        backlinks = _build_source_backlinks()
        assert backlinks[TARGET_REL] == sorted([DIGEST_REL, rel_path(isolated_data_dir, journal)])


class TestEntityCandidatesSkipDigestTargets:
    def test_digest_targets_never_become_candidate_edges(self, isolated_data_dir: Path):
        from tools.entity.candidate_edges import extract_candidates_from_related_entries
        from tools.lib.paths import get_journals_dir

        source = write_fragment(
            isolated_data_dir,
            wall_day=OTHER_DAY,
            seq=1,
            content=(
                "---\n"
                'title: "Source"\n'
                f"date: {OTHER_DAY}\n"
                f'related_entries: ["{DIGEST_REL}", "{TARGET_REL}"]\n'
                "---\n\n"
                "Body\n"
            ),
        )
        journals = [
            {
                "_file": str(source),
                "title": "Source",
                "related_entries": [DIGEST_REL, TARGET_REL],
            }
        ]
        candidates = extract_candidates_from_related_entries(journals, get_journals_dir())
        assert [candidate["target"] for candidate in candidates] == [TARGET_REL]
