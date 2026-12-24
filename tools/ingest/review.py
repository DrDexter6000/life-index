"""Review queue & batch import for ``media.photo_timeline`` (additive, M7).

This module is **additive** to the existing import provider
(``tools.ingest.runner``). It implements the recoverable photo review queue:

- ``import confirm`` — atomically persist a review plan and record a parent
  review job, after re-validating immutable source fingerprints and selected
  attachment ids.
- ``import validate`` / ``import rebind`` — source-root identity fingerprint.
- ``import status`` — additive proposal states / queue counts for review jobs.
- ``import rollback`` — refuse to roll back a parent review job.
- ``import preview`` — read-only attachment byte/metadata streaming.
- ``import run --import-id`` — single-active-child batch run with idempotent
  reconciliation.

Legacy ``--plan/--confirm`` (fixture) and child batch jobs keep using
``tools.ingest.runner`` unchanged; this module only adds the review/batch
surface on top of the same ledger / manifest / fingerprint authority.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import posixpath
import re
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator, TypeGuard, cast

from tools.ingest.fingerprint import (
    compute_attachment_fingerprint,
    compute_plan_fingerprint,
    compute_proposal_fingerprint,
    compute_source_fingerprint,
    compute_source_record_fingerprint,
    group_source_fingerprint,
    sha256_hash,
)
from tools.ingest.ids import import_id_invalid, validate_import_id
from tools.ingest.schemas import (
    DEFAULT_NORMALIZED_IMPORT_OPTIONS_HASH,
    DEFAULT_NORMALIZED_WRITE_POLICY_HASH,
    PLAN_SCHEMA_VERSION,
    PREVIEW_SCHEMA_VERSION,
    REVIEW_PLAN_SCHEMA_VERSION,
    REVIEW_SCHEMA_VERSION,
    ROLLBACK_MANIFEST_SCHEMA_VERSION,
    RUN_SCHEMA_VERSION,
)
from tools.lib.deleted_entries import highest_deleted_sequence
from tools.lib.entry_id import new_entry_id
from tools.lib.file_lock import FileLock
from tools.lib.frontmatter import SCHEMA_VERSION, format_journal_content
from tools.lib.photo_exif import canonical_photo_extension
from tools.lib.staging import fsync_directory, replace_with_retry, stage_bytes, unlink_quietly
from tools.lib.topics import VALID_TOPICS
from tools.ingest.runner import _ledger_serialized, _resolve_confined_job_path

# ---------------------------------------------------------------------------
# Review/batch error codes (additive)
# ---------------------------------------------------------------------------

IMPORT_ROLLBACK_PARENT_NOT_ALLOWED = "IMPORT_ROLLBACK_PARENT_NOT_ALLOWED"
IMPORT_BATCH_ALREADY_ACTIVE = "IMPORT_BATCH_ALREADY_ACTIVE"
IMPORT_NO_RUNNABLE_PROPOSALS = "IMPORT_NO_RUNNABLE_PROPOSALS"
IMPORT_SOURCE_ROOT_UNREADABLE = "IMPORT_SOURCE_ROOT_UNREADABLE"
IMPORT_SOURCE_ROOT_IDENTITY_MISMATCH = "IMPORT_SOURCE_ROOT_IDENTITY_MISMATCH"
IMPORT_REVIEW_PLAN_MISSING = "IMPORT_REVIEW_PLAN_MISSING"
IMPORT_PREVIEW_UNAVAILABLE = "IMPORT_PREVIEW_UNAVAILABLE"
IMPORT_RECOVERY_REQUIRED = "IMPORT_RECOVERY_REQUIRED"

# Package-3 additive review-queue error / reason codes.
IMPORT_REVIEW_ALREADY_STAGED = "IMPORT_REVIEW_ALREADY_STAGED"
IMPORT_REVIEW_EDIT_INVALID = "IMPORT_REVIEW_EDIT_INVALID"
IMPORT_REVIEW_PROPOSAL_FROZEN = "IMPORT_REVIEW_PROPOSAL_FROZEN"
IMPORT_REVIEW_REVISION_CONFLICT = "IMPORT_REVIEW_REVISION_CONFLICT"
IMPORT_REVIEW_RECOVERY_REQUIRED = "IMPORT_REVIEW_RECOVERY_REQUIRED"
# Soft reason codes returned on a *successful* edit when the requested decision
# could not fully take effect (state was coerced / left pending). The edit is
# still persisted and the revisions bumped exactly once.
IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED = "IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED"
IMPORT_REVIEW_DATE_REQUIRED = "IMPORT_REVIEW_DATE_REQUIRED"

# Edit-payload sub-object schema (package-3 single-proposal confirm/edit).
IMPORT_REVIEW_EDIT_SCHEMA_VERSION = "import_review_edit.v1"

# Strict whitelist of editable journal fields an edit payload may carry.
_EDITABLE_JOURNAL_FIELDS = ("title", "date", "topic", "tags", "content")
# Strict whitelist of top-level keys an ``import_review_edit.v1`` payload may
# carry. Anything else (notably source/provenance/target/fingerprint fields)
# is rejected with ``IMPORT_REVIEW_EDIT_INVALID`` and zero writes.
_EDIT_PAYLOAD_FIELDS = (
    "schema_version",
    "proposal_id",
    "decision",
    "journal",
    "selected_attachment_ids",
)
_EDIT_DECISIONS = ("pending", "confirmed", "skipped")

# Authority status surfaced when the persisted review plan and the ledger
# disagree with no durable intent to explain it. Reconciliation never silently
# picks one side; it fails closed and leaves repair to the operator (or a fresh
# ``confirm`` that re-derives from an explicit incoming plan).
AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH = "plan_ledger_mismatch"

# Authority status surfaced (projected, never persisted by the read path) when
# the stored ``active_child_id`` is corrupted/hostile: wrong type, empty,
# path-like/lexically invalid, a ``#batch-<seq>`` id claiming a different parent,
# or a child record that denies being this parent's batch. The read/status path
# performs no automatic repair and no persistence in this state; it projects
# ``recovery_required`` and this status and leaves the ledger byte-identical.
# Mutation paths fail closed. Additive enum value (see docs/API.md).
AUTHORITY_STATUS_INVALID_CHILD_AUTHORITY = "invalid_child_authority"

# Proposal states (additive ``state`` field).
STATE_PENDING = "pending"
STATE_CONFIRMED = "confirmed"
STATE_SKIPPED = "skipped"
STATE_STALE = "stale"
STATE_BATCHING = "batching"
STATE_IMPORTED = "imported"

_PHOTO_CAPTURE_CONFLICT_CODES = frozenset(
    {"PHOTO_CAPTURE_TIME_MISSING", "PHOTO_CAPTURE_TIME_AMBIGUOUS"}
)

# Proposal states that are durable / authoritative and must never be silently
# downgraded by a re-confirm: an imported/batching proposal is mid-flight or
# already committed, so a fresh confirm may only preserve it (and its frozen
# contents), never overwrite it with an edited journal.
FROZEN_STATES = frozenset({STATE_BATCHING, STATE_IMPORTED})

# States whose attachment content SHAs the scan must treat as already claimed
# (dedup authority): committed bytes plus any review proposal that is queued,
# mid-flight, or already imported. Rolled-back proposals project back to
# ``confirmed`` and therefore remain excluded.
DEDUP_STATES = frozenset({STATE_CONFIRMED, STATE_BATCHING, STATE_IMPORTED})

# ``date_resolution`` statuses (editable, proposal-level). The EXIF authority
# never supplies a date via filesystem mtime; an unresolved capture-time
# conflict can only be resolved by an explicit ``user_confirmed`` date.
DATE_STATUS_EXIF = "exif_authoritative"
DATE_STATUS_USER = "user_confirmed"
DATE_STATUS_UNRESOLVED = "unresolved"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Result helpers (mirror runner._ok / runner._err shape)
# ---------------------------------------------------------------------------


def _ok(data: dict[str, Any]) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None}


def _err(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    retryable: bool = False,
) -> dict[str, Any]:
    return {
        "success": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "retryable": retryable,
        },
    }


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Canonical journal target allocation (shared with the planner)
# ---------------------------------------------------------------------------

_JOURNAL_SEQ_RE = re.compile(r"^life-index_(\d{4}-\d{2}-\d{2})_(\d+)\.md$")


def next_seq_for_date(date: str, data_dir: Path, used_seqs: dict[str, int]) -> int:
    """Return the next available sequence number for *date*.

    Considers existing and deleted journal files in *data_dir* and sequences
    already allocated in the current pass (tracked via *used_seqs*).
    """
    year, month, _day = date.split("-")
    journal_dir = data_dir / "Journals" / year / month

    max_seq = 0
    if journal_dir.exists():
        for f in journal_dir.iterdir():
            m = _JOURNAL_SEQ_RE.match(f.name)
            if m:
                max_seq = max(max_seq, int(m.group(2)))

    max_seq = max(max_seq, highest_deleted_sequence(date, data_dir))

    if date in used_seqs:
        max_seq = max(max_seq, used_seqs[date])

    next_seq = max_seq + 1
    used_seqs[date] = next_seq
    return next_seq


def _parse_journal_target_seq(target_rel_path: Any) -> tuple[str, int] | None:
    """Extract ``(date, seq)`` from a canonical journal ``target_rel_path``.

    Returns ``None`` for a non-canonical / empty / malformed path. Purely lexical
    (no filesystem access); reuses the canonical journal filename grammar.
    """
    if not isinstance(target_rel_path, str) or not target_rel_path:
        return None
    name = target_rel_path.rsplit("/", 1)[-1]
    m = _JOURNAL_SEQ_RE.match(name)
    if m is None:
        return None
    return m.group(1), int(m.group(2))


def _seed_used_seqs_from_siblings(
    proposals: Any,
    used_seqs: dict[str, int],
    *,
    skip_proposal_id: str | None = None,
) -> None:
    """Pre-seed *used_seqs* with journal seqs already allocated to sibling proposals.

    Canonical journal allocation must never hand two confirmed proposals the same
    target. ``next_seq_for_date`` already excludes on-disk journals and pass-local
    allocations; this adds the third authority — targets already recorded in the
    parent's current plan for OTHER proposals (e.g. a sibling confirmed in a prior
    single-proposal edit whose journal is not yet published on disk). The proposal
    being (re-)derived is excluded via *skip_proposal_id* so it never blocks its
    own re-derivation. Mutates *used_seqs* in place.
    """
    for proposal in proposals or []:
        if not isinstance(proposal, dict):
            continue
        if skip_proposal_id is not None and proposal.get("proposal_id") == skip_proposal_id:
            continue
        target = (proposal.get("journal") or {}).get("target_rel_path", "")
        parsed = _parse_journal_target_seq(target)
        if parsed is None:
            continue
        date, seq = parsed
        if seq > used_seqs.get(date, 0):
            used_seqs[date] = seq


def journal_target_rel_path(date: str, seq: int) -> str:
    """Canonical journal target path for a *date* + sequence."""
    year, month, _day = date.split("-")
    return f"Journals/{year}/{month}/life-index_{date}_{seq:03d}.md"


def attachment_target_rel_path(
    date: str,
    content_sha256: str,
    *,
    media_type: str = "image/jpeg",
    source_rel_path: str = "",
) -> str:
    """Canonical attachment target path derived from a resolved date + content.

    The extension is derived through the shared photo SSOT so HEIC/HEIF sources
    keep their native ``.heic`` / ``.heif`` extension instead of being renamed to
    ``.jpg``.
    """
    year, month = date.split("-")[:2]
    prefix = content_sha256.removeprefix("sha256:")[:12]
    extension = canonical_photo_extension(media_type, source_rel_path)
    return f"attachments/{year}/{month}/import_{prefix}{extension}"


# ---------------------------------------------------------------------------
# Date-resolution helpers
# ---------------------------------------------------------------------------


def is_valid_calendar_date(value: Any) -> bool:
    """True only for a strict ``YYYY-MM-DD`` string that is a real calendar date."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _has_capture_conflict(proposal: dict[str, Any]) -> bool:
    return any(
        c.get("code") in _PHOTO_CAPTURE_CONFLICT_CODES for c in proposal.get("conflicts", [])
    )


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def _review_dir(data_dir: Path, parent_id: str) -> Path:
    return data_dir / ".life-index" / "import-jobs" / parent_id


def _review_plan_rel_path(parent_id: str) -> str:
    return f".life-index/import-jobs/{parent_id}/review-plan.json"


def _review_lock_path(data_dir: Path, parent_id: str) -> Path:
    return _review_dir(data_dir, parent_id) / "review.lock"


# ---------------------------------------------------------------------------
# Ledger access (reuses runner helpers; additive fields only)
# ---------------------------------------------------------------------------


def _read_ledger(data_dir: Path) -> dict[str, Any]:
    from tools.ingest.runner import _read_ledger as _rl

    return _rl(data_dir)


def _write_ledger(data_dir: Path, ledger: dict[str, Any]) -> None:
    from tools.ingest.runner import _write_ledger as _wl

    _wl(data_dir, ledger)


def _get_job(ledger: dict[str, Any], import_id: str) -> dict[str, Any] | None:
    jobs = ledger.get("jobs", {})
    if not isinstance(jobs, dict):
        return None
    job = jobs.get(import_id)
    return job if isinstance(job, dict) else None


def _is_review_job(job: dict[str, Any] | None) -> TypeGuard[dict[str, Any]]:
    return isinstance(job, dict) and job.get("kind") == "review"


# The durable parent-projection fields a review job carries. These are the only
# fields the confirm intent/finalize protocol snapshots, restores, and finalizes
# — everything else on the job is transient or managed elsewhere (e.g. child
# recovery by ``_reconcile_parent``). ``authority_status`` and
# ``pending_review_update`` are deliberately excluded: they are control-plane
# markers, not part of the authoritative projection.
_PROJECTION_FIELDS = (
    "kind",
    "state",
    "source_root_identity",
    "review_plan_rel_path",
    "proposal_states",
    "active_child_id",
    "recovery_required",
    "next_batch_sequence",
    "idempotency_key",
    "plan_fingerprint",
    "plan_revision",
    # Parent-ledger-owned client concurrency token (package-3). The sole token a
    # client uses for optimistic single-proposal edits; bumps exactly once per
    # atomic parent-visible change (see ``_bump_queue``). Distinct from
    # ``plan_revision`` (review-plan content), which state-only run/rollback
    # transitions never change. ``created_at`` / ``updated_at`` are not part of
    # the authoritative projection: they are not snapshotted/restored by the
    # intent protocol and never drive a queue bump on their own.
    "queue_revision",
)

# Visible parent-projection fields whose change warrants exactly one
# ``queue_revision`` bump. ``plan_fingerprint``/``plan_revision`` are plan-
# authority and are bumped explicitly by the finalize path; ``source_root_identity``
# drives the rebind bump; child-state fields drive the reconcile/run/rollback bumps.
_QUEUE_VISIBLE_FIELDS = (
    "proposal_states",
    "active_child_id",
    "recovery_required",
    "source_root_identity",
)


def _bump_queue(job: dict[str, Any]) -> None:
    """Advance the parent queue_revision token by exactly one.

    Centralized so bumps never get scattered as ad hoc ``+1`` writes. The caller
    is responsible for only calling this on a genuine parent-visible change.
    """
    job["queue_revision"] = int(job.get("queue_revision", 1) or 1) + 1


def _queue_revision_of(job: dict[str, Any] | None) -> int:
    return int((job or {}).get("queue_revision", 1) or 1)


def _visible_projection_changed(before: dict[str, Any] | None, after: dict[str, Any]) -> bool:
    """True iff any queue-visible projection field differs between two jobs."""
    before = before or {}
    return any(before.get(f) != after.get(f) for f in _QUEUE_VISIBLE_FIELDS)


# ---------------------------------------------------------------------------
# Source-root identity
# ---------------------------------------------------------------------------


def compute_source_root_identity(source_root: Path) -> str:
    """Deterministic identity fingerprint for a source root directory.

    Based on the canonical resolved path plus stable filesystem identity
    attributes (device / inode). The identity is intentionally **content-stable**:
    it must NOT change when photos are added, deleted, or modified inside the
    directory. For that reason the directory ``ctime`` is excluded — on POSIX it
    is the inode *change* time and bumps on every entry add/remove, which would
    both refuse a legitimate run (identity mismatch) and silently bypass the
    duplicate-stage protection for the same physical root. Device + inode still
    distinguish different physical roots. Fully reproducible from the directory
    alone (no persisted state required).
    """
    resolved = source_root.resolve()
    try:
        st = resolved.stat()
        attrs = [str(st.st_dev), str(st.st_ino)]
    except OSError:
        attrs = []
    parts = [
        "life-index.source-root.v1",
        str(resolved).replace(os.sep, "/"),
        *attrs,
    ]
    return sha256_hash("\0".join(parts))


def validate_source_root(source_root: str | Path) -> dict[str, Any]:
    """``import validate``: return canonical readable dir + root identity."""
    root = Path(source_root)
    try:
        resolved = root.resolve()
    except OSError as exc:
        return _err(
            IMPORT_SOURCE_ROOT_UNREADABLE,
            f"Source root cannot be resolved: {exc}",
            {"source_root": str(root)},
            retryable=True,
        )
    if not resolved.exists() or not resolved.is_dir():
        return _err(
            IMPORT_SOURCE_ROOT_UNREADABLE,
            f"Source root is not a readable directory: {root}",
            {"source_root": str(root)},
            retryable=True,
        )
    identity = compute_source_root_identity(resolved)
    return _ok(
        {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "source_root": str(resolved),
            "source_root_identity": identity,
            "readable": True,
        }
    )


@_ledger_serialized
def rebind_source_root(parent_id: str, source_root: str | Path, data_dir: Path) -> dict[str, Any]:
    """``import rebind``: re-validate that a locator is the same root identity."""
    invalid_reason = validate_import_id(parent_id, allow_child=False)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    ledger = _read_ledger(data_dir)
    job = _get_job(ledger, parent_id)
    if not _is_review_job(job):
        return _err(
            "IMPORT_JOB_NOT_FOUND",
            f"No parent review job found for import-id: {parent_id}",
            {"import_id": parent_id},
            retryable=False,
        )
    stored_identity = job.get("source_root_identity", "")
    validation = validate_source_root(source_root)
    if not validation["success"]:
        return validation
    new_identity = validation["data"]["source_root_identity"]
    if stored_identity and new_identity != stored_identity:
        return _err(
            IMPORT_SOURCE_ROOT_IDENTITY_MISMATCH,
            "Rebound source root identity does not match the parent review job.",
            {
                "import_id": parent_id,
                "expected": stored_identity,
                "actual": new_identity,
            },
            retryable=False,
        )
    # Identity matches (or parent had none yet). The queue token bumps only when
    # an identity/recovery-visible field actually changes — rebinding the very
    # same root is a stable no-write/no-bump read, never an artificial bump.
    if new_identity != stored_identity:
        job["source_root_identity"] = new_identity
        job["updated_at"] = _now_iso()
        _bump_queue(job)
        _write_ledger(data_dir, ledger)
    return _ok(
        {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "import_id": parent_id,
            "source_root": validation["data"]["source_root"],
            "source_root_identity": new_identity,
            "queue_revision": _queue_revision_of(job),
            "rebound": True,
        }
    )


# ---------------------------------------------------------------------------
# Review-plan atomic persistence
# ---------------------------------------------------------------------------


def _write_review_plan_atomic(data_dir: Path, parent_id: str, plan: dict[str, Any]) -> Path:
    """Persist the review plan via staging temp file + fsync + atomic replace.

    The target is resolved and proven confined before any write (a planted link
    at the parent job path must fail closed with no outside write, and no temp
    file is created on a confinement failure); the resolved path is used for
    the unique staging temp, fsync, and atomic replace. The staging temp is
    exclusive and uniquely named (never a fixed ``.json.tmp`` two writers could
    collide on), the bytes are fsynced and read back before publish, the
    replace carries the shared bounded retry for the Windows transient
    share/access errors, the temp is removed on every failure path, and the
    job directory is fsynced where the platform supports it.
    """
    from tools.ingest.runner import ImportLedgerCorruptError, _ledger_path

    target = _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id))
    if target is None:
        raise ImportLedgerCorruptError(_ledger_path(data_dir), "review_plan_path_not_confined")
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(plan, ensure_ascii=False, indent=2)
    tmp = stage_bytes(target.parent, text.encode("utf-8"), prefix=f".{target.name}.tmp-")
    try:
        replace_with_retry(tmp, target)
    except BaseException:
        unlink_quietly(tmp)
        raise
    fsync_directory(target.parent)
    return target


def read_review_plan(data_dir: Path, parent_id: str) -> dict[str, Any] | None:
    """Read the persisted review plan, or None when genuinely absent.

    A path that resolves OUTSIDE the data directory (a planted junction/reparse/
    symlink at the parent job dir) is a containment failure, NOT a missing plan:
    returning None here would be indistinguishable from absence, so callers
    (reconciliation/status/edit/queue/rollback/run) could then abort a pending
    intent or even ``jobs.pop(parent_id)`` — a destructive in-root mutation caused
    by a containment failure (invariant #5). Matching the write side, a
    containment failure RAISES ``ImportLedgerCorruptError`` (surfaced by the CLI
    as ``IMPORT_LEDGER_CORRUPT``) so no caller mistakes it for absence. A plan
    that is confined but not on disk still returns None (genuine absence).
    """
    from tools.ingest.runner import ImportLedgerCorruptError, _ledger_path

    path = _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id))
    if path is None:
        raise ImportLedgerCorruptError(_ledger_path(data_dir), "review_plan_path_not_confined")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return None


# ---------------------------------------------------------------------------
# Confirm: immutability validation + state derivation
# ---------------------------------------------------------------------------


def _recompute_source_record_fingerprint(facts: dict[str, Any]) -> str | None:
    """Recompute a source-record fingerprint from immutable source facts."""
    try:
        return compute_source_record_fingerprint(
            adapter_id=facts["adapter_id"],
            adapter_version=facts["adapter_version"],
            normalized_identity=facts["content_sha256"],
            content_hash=facts["content_sha256"],
            metadata_hash=facts["metadata_hash"],
        )
    except KeyError:
        return None


def _attachment_fingerprint_from(att: dict[str, Any]) -> str:
    return compute_attachment_fingerprint(
        attachment_id=att["attachment_id"],
        source_sha256=att["source_sha256"],
        target_rel_path=att["target_rel_path"],
        media_type=att["media_type"],
        size_bytes=att["size_bytes"],
        copy_mode=att["copy_mode"],
    )


def _is_confined_rel_path(rel_path: Any) -> bool:
    """True for a non-empty relative path with no traversal/absolute escape.

    A purely lexical check (no filesystem access): rejects absolute paths and
    any path containing a ``..`` segment. Full data-dir confinement is enforced
    again at run time via ``_resolve_confined_file_path``.
    """
    if not rel_path or not isinstance(rel_path, str):
        return False
    p = Path(rel_path)
    if p.is_absolute():
        return False
    return all(part != ".." for part in p.parts)


def _validate_proposal_immutability(proposal: dict[str, Any]) -> str | None:
    """Return an error code string when a proposal tampers immutable facts, else None."""
    facts_list = proposal.get("source_facts") or []
    member_fps = proposal.get("source_record_fingerprints") or []

    # Every source fact must re-derive to a known member fingerprint.
    valid_member_fps = set(member_fps)
    if member_fps and valid_member_fps:
        for facts in facts_list:
            recomputed = _recompute_source_record_fingerprint(facts)
            if recomputed is None or recomputed not in valid_member_fps:
                return "IMPORT_PLAN_INVALID"

    # Each selected attachment must be immutably bound to exactly one source
    # fact in THIS proposal: source_sha256 + source_rel_path + source_ref +
    # media_type + size_bytes must all match the bound fact, the attachment_id
    # must be the deterministic derivation of its own source content, and any
    # supplied target must stay confined (no traversal / absolute escape).
    facts_by_sha: dict[str, dict[str, Any]] = {}
    for facts in facts_list:
        if isinstance(facts, dict):
            content_sha = facts.get("content_sha256")
            if isinstance(content_sha, str):
                facts_by_sha[content_sha] = facts

    for att in proposal.get("attachments", []):
        bound = facts_by_sha.get(att.get("source_sha256"))
        if bound is None:
            return "IMPORT_PLAN_INVALID"
        for att_field, fact_field in (
            ("source_sha256", "content_sha256"),
            ("source_rel_path", "source_rel_path"),
            ("source_ref", "source_ref"),
            ("media_type", "media_type"),
            ("size_bytes", "size_bytes"),
        ):
            if att.get(att_field) != bound.get(fact_field):
                return "IMPORT_PLAN_INVALID"
        # attachment_id is deterministic: att_<source content prefix>.
        expected_id = "att_" + str(att.get("source_sha256", "")).removeprefix("sha256:")[:12]
        if att.get("attachment_id") != expected_id:
            return "IMPORT_PLAN_INVALID"
        att_target = att.get("target_rel_path")
        if att_target and not _is_confined_rel_path(att_target):
            return "IMPORT_PLAN_INVALID"

    # Journal target (when supplied) must also stay confined.
    journal_target = (proposal.get("journal") or {}).get("target_rel_path")
    if journal_target and not _is_confined_rel_path(journal_target):
        return "IMPORT_PLAN_INVALID"

    # Group source_record_fingerprint must match the recomputed group fp.
    if member_fps:
        group_fp = group_source_fingerprint(list(member_fps))
        if group_fp != proposal.get("source_record_fingerprint"):
            return "IMPORT_PLAN_INVALID"

    return None


def _resolve_and_derive_proposal(
    proposal: dict[str, Any], data_dir: Path, used_seqs: dict[str, int]
) -> str:
    """Resolve a proposal's date, derive canonical targets, and return its state.

    Date authority (never filesystem mtime):

    - An explicit ``date_resolution`` with ``status='user_confirmed'`` and a
      valid ``YYYY-MM-DD`` is the highest authority — it resolves even an
      immutable EXIF capture-time conflict and overrides an EXIF date.
    - A proposal with no capture conflict is authoritative via its EXIF date
      (offset = recorded local calendar date, no UTC conversion; naive =
      camera-local; a malformed offset is not trusted but the date is still
      used as naive).
    - A proposal with a capture conflict and no valid ``user_confirmed``
      resolution stays ``pending`` (the explicit unresolved area) with empty
      date/target — it is never auto-dated and never runnable.

    Selection: an empty attachments list is ``skipped`` (no empty journal).
    """
    attachments = proposal.get("attachments", []) or []
    if not attachments:
        proposal["state"] = STATE_SKIPPED
        return STATE_SKIPPED

    has_conflict = _has_capture_conflict(proposal)
    dr = proposal.get("date_resolution") or {}
    status = dr.get("status")
    dr_date = dr.get("date", "")
    journal = proposal.setdefault("journal", {})

    effective_date: str | None = None
    if status == DATE_STATUS_USER and is_valid_calendar_date(dr_date):
        effective_date = dr_date
    elif not has_conflict:
        jdate = journal.get("date", "")
        if is_valid_calendar_date(jdate):
            effective_date = jdate

    if effective_date is not None:
        journal["date"] = effective_date
        # Canonical journal target derived from the effective date + sequence,
        # never trusted from incoming GUI edits (a non-frozen proposal's target
        # is always re-derived so it stays within the canonical date path).
        seq = next_seq_for_date(effective_date, data_dir, used_seqs)
        journal["target_rel_path"] = journal_target_rel_path(effective_date, seq)
        # Canonical attachment target derived from the effective date + content.
        for att in attachments:
            att["target_rel_path"] = attachment_target_rel_path(
                effective_date,
                att.get("source_sha256", ""),
                media_type=str(att.get("media_type", "") or ""),
                source_rel_path=str(att.get("source_rel_path", "") or ""),
            )
        proposal["date_resolution"] = {
            "status": DATE_STATUS_USER if status == DATE_STATUS_USER else DATE_STATUS_EXIF,
            "date": effective_date,
        }
        proposal["state"] = STATE_CONFIRMED
        return STATE_CONFIRMED

    # Unresolved: keep date/target empty (non-runnable), record the conflict.
    journal["date"] = ""
    journal["target_rel_path"] = ""
    for att in attachments:
        # Attachments keep a content-derived identity; their target stays empty
        # until the proposal is resolved.
        att["target_rel_path"] = ""
    proposal["date_resolution"] = {"status": DATE_STATUS_UNRESOLVED, "date": ""}
    proposal["state"] = STATE_PENDING
    return STATE_PENDING


def _stage_proposal(proposal: dict[str, Any]) -> str:
    """Stage-time resolution: keep every selected proposal ``pending``.

    Unlike ``_resolve_and_derive_proposal`` (the legacy confirm path), staging
    never promotes a proposal to ``confirmed`` and never derives canonical
    targets — resolved AND unresolved candidates both land in the pending review
    area exactly as the plan recorded them. An empty selection is ``skipped``
    (no empty journal). Date authority and target derivation are deferred to a
    later single-proposal ``edit`` / legacy ``confirm``.
    """
    attachments = proposal.get("attachments", []) or []
    if not attachments:
        proposal["state"] = STATE_SKIPPED
        return STATE_SKIPPED
    proposal["state"] = STATE_PENDING
    return STATE_PENDING


def _blocks_restage(job: dict[str, Any] | None) -> bool:
    """True iff a review job blocks (re-)staging the same source root.

    A job blocks when it has an unsettled active child, or when any of its
    proposals is still actionable (pending/confirmed/batching). A job whose
    proposals are all skipped/imported/stale with no active child is finished
    and does NOT block a fresh stage of the same root.
    """
    if not isinstance(job, dict) or job.get("kind") != "review":
        return False
    if job.get("active_child_id"):
        return True
    states = (job.get("proposal_states") or {}).values()
    return any(s in (STATE_PENDING, STATE_CONFIRMED, STATE_BATCHING) for s in states)


def _find_blocking_stage_job(
    ledger: dict[str, Any], source_root_identity: str, exclude_id: str
) -> str | None:
    """Return the import_id of a review job already claiming *source_root_identity*
    that blocks a fresh stage, or None.

    Scans every persisted review job. The job being staged itself (``exclude_id``)
    is included only via its own blocking state (a re-stage of an active queue is
    blocked by its own pending/batching proposals or active child).
    """
    if not source_root_identity:
        return None
    jobs = ledger.get("jobs", {})
    if not isinstance(jobs, dict):
        return None
    for import_id, job in jobs.items():
        if not isinstance(job, dict) or job.get("kind") != "review":
            continue
        if job.get("source_root_identity") != source_root_identity:
            continue
        if import_id == exclude_id and not _blocks_restage(job):
            # The exact job we are re-staging is finished -> does not block.
            continue
        if _blocks_restage(job):
            return cast(str, import_id)
    return None


# ---------------------------------------------------------------------------
# Single-proposal edit (``import confirm --edit``): strict validation + rebuild
# ---------------------------------------------------------------------------


def _attachment_id_for_fact(fact: dict[str, Any]) -> str:
    """Deterministic attachment_id for an immutable source fact (content prefix)."""
    return "att_" + str(fact.get("content_sha256", "")).removeprefix("sha256:")[:12]


def _validate_edit_payload(
    payload: Any,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate an ``import_review_edit.v1`` payload strictly.

    Returns ``(payload, None)`` on success or ``(None, IMPORT_REVIEW_EDIT_INVALID)``
    for any structural violation: wrong schema version, an unknown top-level key
    (source/provenance/target/fingerprint fields are forbidden), a bad
    proposal_id/decision, a journal with an unknown field or wrong type/value
    (topic must be a valid taxonomy member), or a malformed selection list.
    """
    if not isinstance(payload, dict):
        return None, IMPORT_REVIEW_EDIT_INVALID
    if payload.get("schema_version") != IMPORT_REVIEW_EDIT_SCHEMA_VERSION:
        return None, IMPORT_REVIEW_EDIT_INVALID
    for key in payload:
        if key not in _EDIT_PAYLOAD_FIELDS:
            return None, IMPORT_REVIEW_EDIT_INVALID
    proposal_id = payload.get("proposal_id")
    if not isinstance(proposal_id, str) or not proposal_id:
        return None, IMPORT_REVIEW_EDIT_INVALID
    if payload.get("decision") not in _EDIT_DECISIONS:
        return None, IMPORT_REVIEW_EDIT_INVALID

    journal = payload.get("journal")
    if journal is not None:
        if not isinstance(journal, dict):
            return None, IMPORT_REVIEW_EDIT_INVALID
        for key in journal:
            if key not in _EDITABLE_JOURNAL_FIELDS:
                return None, IMPORT_REVIEW_EDIT_INVALID
        if "title" in journal and not isinstance(journal["title"], str):
            return None, IMPORT_REVIEW_EDIT_INVALID
        if "date" in journal and not isinstance(journal["date"], str):
            return None, IMPORT_REVIEW_EDIT_INVALID
        if "topic" in journal and not isinstance(journal["topic"], str):
            return None, IMPORT_REVIEW_EDIT_INVALID
        if "content" in journal and not isinstance(journal["content"], str):
            return None, IMPORT_REVIEW_EDIT_INVALID
        if "topic" in journal and journal["topic"] not in VALID_TOPICS:
            return None, IMPORT_REVIEW_EDIT_INVALID
        if "tags" in journal and (
            not isinstance(journal["tags"], list)
            or not all(isinstance(t, str) for t in journal["tags"])
        ):
            return None, IMPORT_REVIEW_EDIT_INVALID

    selected = payload.get("selected_attachment_ids")
    if selected is not None and (
        not isinstance(selected, list) or not all(isinstance(s, str) for s in selected)
    ):
        return None, IMPORT_REVIEW_EDIT_INVALID
    # Duplicate selected ids would rebuild (and later publish) the same source
    # bytes twice; reject before any write.
    if selected is not None and len(selected) != len(set(selected)):
        return None, IMPORT_REVIEW_EDIT_INVALID

    return payload, None


def _rebuild_attachments_from_source_facts(
    proposal: dict[str, Any], selected_ids: list[str] | None
) -> list[dict[str, Any]] | None:
    """Rebuild a proposal's selected attachments from its immutable source_facts.

    Returns the rebuilt attachment list, or None when a selected id is unknown to
    this proposal's source_facts (caller raises ``IMPORT_REVIEW_EDIT_INVALID``).
    Every source_fact is preserved (deselected photos stay reselectable); only
    the selection is rebuilt. Targets are left empty and derived on resolve.
    """
    facts = proposal.get("source_facts") or []
    fact_by_id: dict[str, dict[str, Any]] = {}
    for fact in facts:
        if isinstance(fact, dict):
            fact_by_id[_attachment_id_for_fact(fact)] = fact

    if selected_ids is None:
        # preserve the current selection
        ids = [a.get("attachment_id") for a in (proposal.get("attachments") or [])]
    else:
        ids = list(selected_ids)

    rebuilt: list[dict[str, Any]] = []
    for aid in ids:
        fact = fact_by_id.get(aid)
        if fact is None:
            return None
        rebuilt.append(
            {
                "attachment_id": aid,
                "source_ref": fact.get("source_ref", ""),
                "source_sha256": fact.get("content_sha256", ""),
                "source_rel_path": fact.get("source_rel_path", ""),
                "target_rel_path": "",
                "media_type": fact.get("media_type", ""),
                "size_bytes": fact.get("size_bytes", 0),
                "copy_mode": "copy",
            }
        )
    return rebuilt


def _available_attachments(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """Project every source_fact as a selectable attachment with a ``selected`` flag.

    Exposes only stable, non-locator fields (attachment_id / source_ref /
    media_type / size / selected) — never a source filesystem path. Deselected
    attachments remain visible so a client can reselect them by id alone.
    """
    facts = proposal.get("source_facts") or []
    selected_ids = {a.get("attachment_id") for a in (proposal.get("attachments") or [])}
    out: list[dict[str, Any]] = []
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        aid = _attachment_id_for_fact(fact)
        out.append(
            {
                "attachment_id": aid,
                "source_ref": fact.get("source_ref", ""),
                "media_type": fact.get("media_type", ""),
                "size": fact.get("size_bytes", 0),
                "selected": aid in selected_ids,
            }
        )
    return out


def _apply_edit_decision(
    proposal: dict[str, Any],
    data_dir: Path,
    used_seqs: dict[str, int],
    decision: str,
    has_user_date: bool,
) -> tuple[str, str | None]:
    """Apply an edit's decision to a rebuilt proposal; return (state, reason_code).

    ``reason_code`` is None for a fully-applied decision, or a soft reason code
    (``IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED`` / ``IMPORT_REVIEW_DATE_REQUIRED``)
    when the requested decision was coerced (empty selection -> skipped) or could
    not fully take effect (confirmed without a resolvable date -> stays pending).
    The edit is still persisted and the revisions bumped exactly once either way.
    """
    attachments = proposal.get("attachments", []) or []
    journal = proposal.setdefault("journal", {})

    # Empty selection is always skipped; only flag it when the user asked for
    # something stronger (confirmed/pending) and the empty selection coerced it.
    if not attachments:
        proposal["state"] = STATE_SKIPPED
        journal["date"] = ""
        journal["target_rel_path"] = ""
        for att in attachments:
            att["target_rel_path"] = ""
        reason = None if decision == STATE_SKIPPED else IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED
        return STATE_SKIPPED, reason

    if decision == STATE_SKIPPED:
        proposal["state"] = STATE_SKIPPED
        return STATE_SKIPPED, None

    if decision == STATE_PENDING:
        # Save the edits without promoting or deriving targets.
        proposal["state"] = STATE_PENDING
        return STATE_PENDING, None

    # decision == confirmed: a date is required to promote.
    existing_dr = proposal.get("date_resolution") or {}
    existing_dr_status = existing_dr.get("status")
    effective_date: str | None = None
    dr_status = DATE_STATUS_EXIF
    if has_user_date and is_valid_calendar_date(journal.get("date", "")):
        # An explicit date in THIS edit is the highest authority.
        effective_date = journal.get("date", "")
        dr_status = DATE_STATUS_USER
    elif is_valid_calendar_date(journal.get("date", "")):
        # No new date supplied, but a valid date is already present (preserved
        # from a prior resolution). Keep it and preserve its recorded authority
        # rather than clearing the user's date or downgrading a user_confirmed
        # resolution to exif_authoritative.
        effective_date = journal.get("date", "")
        dr_status = DATE_STATUS_USER if existing_dr_status == DATE_STATUS_USER else DATE_STATUS_EXIF

    if effective_date is not None:
        journal["date"] = effective_date
        seq = next_seq_for_date(effective_date, data_dir, used_seqs)
        journal["target_rel_path"] = journal_target_rel_path(effective_date, seq)
        for att in attachments:
            att["target_rel_path"] = attachment_target_rel_path(
                effective_date,
                att.get("source_sha256", ""),
                media_type=str(att.get("media_type", "") or ""),
                source_rel_path=str(att.get("source_rel_path", "") or ""),
            )
        proposal["date_resolution"] = {"status": dr_status, "date": effective_date}
        proposal["state"] = STATE_CONFIRMED
        return STATE_CONFIRMED, None

    # Confirmed but no resolvable date (capture-time conflict + no user date):
    # keep the journal edits, clear date/target, stay pending.
    journal["date"] = ""
    journal["target_rel_path"] = ""
    for att in attachments:
        att["target_rel_path"] = ""
    proposal["date_resolution"] = {"status": DATE_STATUS_UNRESOLVED, "date": ""}
    proposal["state"] = STATE_PENDING
    return STATE_PENDING, IMPORT_REVIEW_DATE_REQUIRED


def _proposal_journal_projection(proposal: dict[str, Any]) -> dict[str, Any]:
    """Project only the editable journal fields of a proposal (no locators)."""
    journal = proposal.get("journal", {}) or {}
    return {
        field: journal.get(field, [] if field == "tags" else "")
        for field in _EDITABLE_JOURNAL_FIELDS
    }


def _public_advisory(entry: Any) -> dict[str, Any]:
    """Project a warning/conflict as stable, locator-free fields only.

    Adapter messages can embed a source relative path; the review projection
    never exposes a filesystem locator, so only the code/severity/runnable flags
    are surfaced (the GUI maps codes to localized messages)."""
    if not isinstance(entry, dict):
        return {"code": "", "severity": ""}
    out: dict[str, Any] = {
        "code": entry.get("code", ""),
        "severity": entry.get("severity", ""),
    }
    if "runnable" in entry:
        out["runnable"] = bool(entry["runnable"])
    return out


# Persisted top-level (scan-level) plan warnings are projected through this
# explicit allowlist only. Adapter ``message`` text embeds a source relative
# path (a locator), so it is never surfaced; arbitrary adapter extras are never
# blindly copied. The GUI maps ``code``/``format`` to localized copy.
def _public_plan_warning(entry: Any) -> dict[str, Any]:
    """Project a persisted top-level plan warning as safe structured fields only.

    Scan-level warnings (e.g. ``PHOTO_UNSUPPORTED_FORMAT`` for HEIC/HEIF, which
    marks the photo unsupported and its preview unavailable) are persisted on the
    review plan. After a GUI/CLI restart ``import review`` reads them back from
    the persisted plan and must still disclose them honestly rather than silently
    omitting the affected photos — but only through an explicit safe allowlist:
    adapter ``message`` text can embed a source relative path (a locator), and
    arbitrary adapter extras are not blindly trusted.
    """
    if not isinstance(entry, dict):
        return {"code": "", "severity": ""}
    out: dict[str, Any] = {
        "code": entry.get("code", ""),
        "severity": entry.get("severity", ""),
    }
    if "runnable" in entry:
        out["runnable"] = bool(entry["runnable"])
    fmt = entry.get("format")
    if isinstance(fmt, str):
        out["format"] = fmt
    if "preview_available" in entry:
        out["preview_available"] = bool(entry["preview_available"])
    return out


def _proposal_review_projection(
    proposal: dict[str, Any], authoritative_state: str
) -> dict[str, Any]:
    """Shared GUI-facing projection of a single review proposal.

    Used by both the ``import review`` page and edit success so the two surfaces
    present one identical, authoritative shape: the ledger-authoritative state
    (never the plan's per-proposal ``state`` field), the editable journal, the
    proposal's date resolution, its adapter conflicts/warnings (codes only), and
    every source_fact projected as a selectable attachment with a selected flag.
    No source filesystem path (relative or absolute) is ever exposed.
    """
    return {
        "proposal_id": proposal.get("proposal_id", ""),
        "state": authoritative_state,
        "journal": _proposal_journal_projection(proposal),
        "date_resolution": proposal.get("date_resolution")
        or {"status": DATE_STATUS_UNRESOLVED, "date": ""},
        "conflicts": [_public_advisory(c) for c in (proposal.get("conflicts") or [])],
        "warnings": [_public_advisory(w) for w in (proposal.get("warnings") or [])],
        "available_attachments": _available_attachments(proposal),
    }


def _recompute_plan_fingerprints(plan: dict[str, Any]) -> dict[str, Any]:
    """Recompute proposal + plan fingerprints in-place from current content.

    Returns the (possibly updated) plan. Source-record fingerprints (immutable)
    are NOT changed; only the editable-journal-derived proposal/plan
    fingerprints are re-derived so the persisted review plan is internally
    consistent with the user's edits.
    """
    source = plan.get("source", {})
    adapter_id = source.get("adapter_id", "")
    adapter_version = source.get("adapter_version", "")
    source_record_fingerprints: list[str] = []

    for proposal in plan.get("proposals", []):
        member_fps = proposal.get("source_record_fingerprints")
        if isinstance(member_fps, list) and member_fps:
            source_record_fingerprints.extend(member_fps)
        else:
            source_record_fingerprints.append(proposal.get("source_record_fingerprint", ""))
        att_fps = [_attachment_fingerprint_from(a) for a in proposal.get("attachments", [])]
        journal = proposal.get("journal", {})
        proposal_fp = compute_proposal_fingerprint(
            source_record_fingerprint=proposal.get("source_record_fingerprint", ""),
            target_rel_path=journal.get("target_rel_path", ""),
            title=journal.get("title", ""),
            date=journal.get("date", ""),
            topic=journal.get("topic", ""),
            tags=journal.get("tags", []),
            content=journal.get("content", ""),
            attachment_fingerprints=att_fps,
        )
        proposal["proposal_fingerprint"] = proposal_fp

    src_fp = compute_source_fingerprint(
        adapter_id=adapter_id,
        adapter_version=adapter_version,
        normalized_import_options_hash=DEFAULT_NORMALIZED_IMPORT_OPTIONS_HASH,
        source_record_fingerprints=source_record_fingerprints,
    )
    proposal_fingerprints = [p.get("proposal_fingerprint", "") for p in plan.get("proposals", [])]
    plan_fp = compute_plan_fingerprint(
        schema_version=PLAN_SCHEMA_VERSION,
        source_fingerprint=src_fp,
        proposal_fingerprints=proposal_fingerprints,
        normalized_write_policy_hash=DEFAULT_NORMALIZED_WRITE_POLICY_HASH,
    )
    source["source_fingerprint"] = src_fp
    plan["source"] = source
    plan["plan_fingerprint"] = plan_fp
    # The idempotency_key is left as supplied by the plan; it is not consumed by
    # the review/batch flow (the child batch derives its own job identity).
    return plan


def _projection_snapshot(job: dict[str, Any] | None) -> dict[str, Any] | None:
    """Snapshot the authoritative projection of a review job, or None.

    Returns None when *job* is not a review job (first confirm). Used to capture
    the pre-update projection so a crashed confirm can restore it verbatim.
    """
    if not isinstance(job, dict) or job.get("kind") != "review":
        return None
    return {field: job.get(field) for field in _PROJECTION_FIELDS}


def _rebuild_review_job_from_plan(
    jobs: dict[str, Any], parent_id: str, plan: dict[str, Any]
) -> None:
    """Rebuild a parent review projection from a surviving persisted plan.

    Used when the ledger lost its parent job but the review plan survived
    (crash after plan replace, before the ledger was ever written on a first
    confirm with no shell, or a manual ledger wipe). The plan's recorded
    per-proposal states are authoritative; durable states are never reset.
    """
    proposal_states = {
        p.get("proposal_id", ""): p.get("state", STATE_PENDING)
        for p in plan.get("proposals", [])
        if isinstance(p, dict)
    }
    jobs[parent_id] = {
        "kind": "review",
        "state": "confirmed",
        "source_root_identity": plan.get("source_root_identity", ""),
        "review_plan_rel_path": _review_plan_rel_path(parent_id),
        "proposal_states": proposal_states,
        "active_child_id": None,
        "recovery_required": False,
        "next_batch_sequence": 1,
        "idempotency_key": plan.get("idempotency_key", ""),
        "plan_fingerprint": plan.get("plan_fingerprint", ""),
        "plan_revision": plan.get("plan_revision", 1) or 1,
        "queue_revision": 1,
        "created_at": plan.get("created_at") or _now_iso(),
        "updated_at": _now_iso(),
    }


def _parent_has_batch_children(jobs: dict[str, Any], parent_id: str) -> bool:
    """True iff the ledger holds any batch child of *parent_id*.

    Used by the review-authority rebuild path (F4): a surviving plan with batch
    children means the parent already imported, so the parent is NOT a clean
    first-confirm crash window and must not be rebuilt.
    """
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        if job.get("kind") == "batch" and job.get("parent_review_job_id") == parent_id:
            return True
    return False


def _apply_intent_finalize(jobs: dict[str, Any], parent_id: str, intent: dict[str, Any]) -> None:
    """Apply a finalized projection from *intent* in place (caller persists).

    Idempotent: replaying a finalize whose projection is already applied yields
    the same authoritative job. Clears the pending intent and any stale fail-
    closed status.
    """
    projection = intent.get("projection") or {}
    job = jobs.get(parent_id)
    if not isinstance(job, dict):
        job = {"kind": "review"}
        jobs[parent_id] = job
    job["kind"] = "review"
    job["state"] = "confirmed"
    job["source_root_identity"] = projection.get("source_root_identity", "")
    job["review_plan_rel_path"] = _review_plan_rel_path(parent_id)
    job["proposal_states"] = projection.get("proposal_states", {})
    job["active_child_id"] = None
    job["recovery_required"] = False
    job["next_batch_sequence"] = projection.get("next_batch_sequence", 1)
    job["idempotency_key"] = projection.get("idempotency_key", "")
    job["plan_fingerprint"] = projection.get("plan_fingerprint", "")
    job["plan_revision"] = intent.get("expected_plan_revision", job.get("plan_revision", 1) or 1)
    # The intent carries the exact target queue_revision computed once at plan
    # time, so replaying a finalize (crash recovery) sets the same value and
    # never double-bumps the concurrency token.
    if projection.get("queue_revision") is not None:
        job["queue_revision"] = projection["queue_revision"]
    job.setdefault("created_at", _now_iso())
    job.pop("pending_review_update", None)
    job.pop("authority_status", None)
    job["updated_at"] = _now_iso()


def _apply_intent_abort(jobs: dict[str, Any], parent_id: str, intent: dict[str, Any]) -> None:
    """Abort a pending intent whose plan replace never happened (caller persists).

    - No prior projection (``intent.prior`` is None) → remove the empty
      first-confirm shell entirely.
    - Prior projection present → restore it verbatim and clear the intent.
    """
    prior = intent.get("prior")
    if not prior:
        jobs.pop(parent_id, None)
        return
    job = jobs.get(parent_id)
    if not isinstance(job, dict):
        job = {"kind": "review"}
        jobs[parent_id] = job
    for field in _PROJECTION_FIELDS:
        if field in prior:
            job[field] = prior[field]
    job.pop("pending_review_update", None)
    job.pop("authority_status", None)
    job["updated_at"] = _now_iso()


def _reconcile_review_authority_locked(
    ledger: dict[str, Any], parent_id: str, data_dir: Path
) -> bool:
    """Converge the parent review authority across the confirm crash windows.

    Mutates *ledger* in place; returns True if it changed. The caller holds the
    per-parent lock and persists.

    Three durable explanations are handled, in order:

    1. A pending ``pending_review_update`` intent is present:
       - persisted plan fingerprint == ``intent.expected_plan_fingerprint``
         → the plan replace succeeded but finalize was interrupted → finalize
         idempotently from the intent (crash after plan, before finalize);
       - otherwise the plan is still old / absent → the replace never happened
         → abort: retain the prior projection, or remove an empty first-confirm
         shell (crash after intent, before plan).
    2. No intent, but the persisted plan fingerprint disagrees with the ledger's
       ``plan_fingerprint`` → fail closed (``recovery_required`` +
       ``authority_status``); never silently choose one.
    3. No intent and consistent → leave the ledger authority intact; rebuild a
       missing parent from a surviving plan, and backfill empty states.

    Repeated reconciliation converges: each branch leaves the job either fully
    finalized, restored, or explicitly fail-closed, so a second pass is a no-op.
    """
    jobs = ledger.setdefault("jobs", {})
    job = jobs.get(parent_id)
    plan = read_review_plan(data_dir, parent_id)
    persisted_fp = plan.get("plan_fingerprint") if isinstance(plan, dict) else None
    intent = job.get("pending_review_update") if isinstance(job, dict) else None

    if isinstance(intent, dict):
        expected_fp = intent.get("expected_plan_fingerprint")
        if persisted_fp is not None and persisted_fp == expected_fp:
            _apply_intent_finalize(jobs, parent_id, intent)
        else:
            _apply_intent_abort(jobs, parent_id, intent)
        return True

    if not isinstance(job, dict) or job.get("kind") != "review":
        if isinstance(plan, dict):
            # F4: a surviving plan WITH batch children means the parent already
            # imported — rebuilding would reset imported proposals back to the
            # plan's ``confirmed`` and ``next_batch_sequence`` back to 1, a second
            # authority that resurrects imported history (re-import risk). Fail
            # closed instead. No children => genuine first-confirm crash window =>
            # the rebuild below is kept (existing tests stay green).
            if _parent_has_batch_children(jobs, parent_id):
                from tools.ingest.runner import ImportLedgerCorruptError, _ledger_path

                raise ImportLedgerCorruptError(
                    _ledger_path(data_dir), "parent_authority_unrecoverable"
                )
            _rebuild_review_job_from_plan(jobs, parent_id, plan)
            return True
        return False

    # Review job present, no intent.
    ledger_fp = job.get("plan_fingerprint")
    if persisted_fp is not None and ledger_fp and persisted_fp != ledger_fp:
        # Unexplained mismatch: plan and ledger disagree with nothing to explain
        # it. Fail closed rather than silently picking an authority. Once
        # already fail-closed for this same mismatch, repeated status is a no-op
        # (convergence) and must not rewrite unchanged state.
        already_closed = (
            job.get("recovery_required") is True
            and job.get("authority_status") == AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH
        )
        job["recovery_required"] = True
        job["authority_status"] = AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH
        if already_closed:
            return False
        # A flip of recovery_required/authority_status is one atomic parent-
        # visible change -> exactly one queue_revision bump. plan_revision (plan
        # content) is untouched: this is a state-only convergence write.
        _bump_queue(job)
        job["updated_at"] = _now_iso()
        return True

    changed = False
    if "authority_status" in job:
        job.pop("authority_status", None)
        changed = True
    states = job.get("proposal_states") or {}
    if not states and isinstance(plan, dict):
        job["proposal_states"] = {
            p.get("proposal_id", ""): p.get("state", STATE_PENDING)
            for p in plan.get("proposals", [])
            if isinstance(p, dict)
        }
        job["updated_at"] = _now_iso()
        changed = True
    # Legacy migration: a review parent predating the package-3 queue_revision
    # field initializes it to 1 exactly once (persisted here); a later read finds
    # the field present and is a stable no-write.
    if "queue_revision" not in job or job.get("queue_revision") is None:
        job["queue_revision"] = 1
        changed = True
    return changed


@_ledger_serialized
def reconcile_review_authority(data_dir: Path, parent_id: str) -> None:
    """Locking entry point: reconcile a parent's plan/ledger authority + child.

    Both the plan/ledger authority and the active child are reconciled under
    the single per-parent lock, so ``status`` (which calls this) surfaces a
    converged, executable recovery state just like ``run``/``rollback``. The
    ledger is written only when something actually changed (convergence).
    """
    # Prove the parent review area resolves inside the data directory BEFORE the
    # per-parent lock is taken (the lock file lives there): a planted link at the
    # parent job path must fail closed with no outside lock or plan read. This is
    # the status read path, so a containment failure raises (matching the plan
    # read/write side) rather than returning an envelope.
    if _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id)) is None:
        from tools.ingest.runner import ImportLedgerCorruptError, _ledger_path

        raise ImportLedgerCorruptError(_ledger_path(data_dir), "review_plan_path_not_confined")
    lock = FileLock(_review_lock_path(data_dir, parent_id), timeout=30.0)
    with lock:
        ledger = _read_ledger(data_dir)
        changed = _reconcile_review_authority_locked(ledger, parent_id, data_dir)
        changed = _reconcile_parent(ledger, parent_id, data_dir) or changed
        if changed:
            _write_ledger(data_dir, ledger)


# ---------------------------------------------------------------------------
# Durable intent/finalize protocol (crash-safe plan↔ledger update)
# ---------------------------------------------------------------------------


def _persist_review_intent(
    data_dir: Path,
    ledger: dict[str, Any],
    parent_id: str,
    intent: dict[str, Any],
) -> None:
    """Durably record a pending review-update intent on the parent job.

    Step I1 of the confirm protocol: write the intent (carrying the expected
    plan fingerprint/revision, the complete finalized projection, and a
    snapshot of the prior projection) to the ledger *before* the review plan is
    replaced. If the process crashes after this and before the plan replace,
    reconciliation aborts the intent and restores the prior projection (or
    removes an empty first-confirm shell). The caller holds the per-parent lock.
    """
    jobs = ledger.setdefault("jobs", {})
    job = jobs.get(parent_id)
    if not isinstance(job, dict):
        projection = intent.get("projection") or {}
        job = {
            "kind": "review",
            "state": "confirming",
            "review_plan_rel_path": _review_plan_rel_path(parent_id),
            "proposal_states": {},
            "active_child_id": None,
            "recovery_required": False,
            "next_batch_sequence": projection.get("next_batch_sequence", 1),
            "idempotency_key": projection.get("idempotency_key", ""),
            "plan_fingerprint": "",
            "plan_revision": 0,
            "queue_revision": 0,
            "created_at": _now_iso(),
        }
        jobs[parent_id] = job
    job["pending_review_update"] = intent
    job["updated_at"] = _now_iso()
    _write_ledger(data_dir, ledger)


def _finalize_review_update(
    data_dir: Path,
    ledger: dict[str, Any],
    parent_id: str,
    intent: dict[str, Any],
) -> None:
    """Apply the finalized projection from *intent* and clear it (step F).

    Idempotent with reconciliation: replaying this against the same intent is a
    no-op. The caller holds the per-parent lock and has just replaced the
    review plan atomically.
    """
    _apply_intent_finalize(ledger.setdefault("jobs", {}), parent_id, intent)
    _write_ledger(data_dir, ledger)


@_ledger_serialized
def confirm_review(  # noqa: C901
    plan_path: str,
    data_dir: Path,
    source_root: str | None = None,
    parent_id_override: str | None = None,
    *,
    stage: bool = False,
) -> dict[str, Any]:
    """``import confirm`` (and ``import stage``): persist a review plan and record
    a parent review job.

    Under the per-parent lock this reconciles the plan/ledger authority, refuses
    to mutate while an active child batch is unsettled, then merges the incoming
    plan onto any existing review state: imported/batching proposals are frozen
    (never downgraded, their contents authoritative and unchanged), while
    pending/confirmed/skipped proposals accept safe edits and (re-)derive their
    date resolution and canonical targets.

    With ``stage=True`` this implements ``import stage``: a fresh pending review
    queue. Every selected proposal is kept ``pending`` (resolved AND unresolved
    candidates alike; date authority + target derivation are deferred to a later
    edit/confirm) and an empty selection is ``skipped``. Staging requires a
    ``--source-root`` (its identity is the duplicate-root guard) and refuses to
    create a second job/plan for a source root that already has an actionable
    review job or an active child (``IMPORT_REVIEW_ALREADY_STAGED``). A root whose
    prior jobs are all finished (skipped/imported/stale, no active child) may be
    staged fresh. Both paths initialise ``queue_revision``/``plan_revision`` to 1
    on first creation and bump exactly once per atomic change thereafter.
    """
    if parent_id_override is not None:
        invalid_reason = validate_import_id(parent_id_override, allow_child=False)
        if invalid_reason is not None:
            return import_id_invalid(invalid_reason)

    plan_file = Path(plan_path)
    if not plan_file.exists():
        return _err(
            "IMPORT_PLAN_INVALID",
            f"Plan file not found: {plan_path}",
            {"plan_path": plan_path},
            retryable=False,
        )
    try:
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return _err(
            "IMPORT_PLAN_INVALID",
            f"Cannot parse plan file: {exc}",
            {"plan_path": plan_path},
            retryable=False,
        )
    if not isinstance(plan, dict):
        return _err(
            "IMPORT_PLAN_INVALID",
            "Plan file is not a JSON object.",
            {"plan_path": plan_path},
            retryable=False,
        )

    plan_import_id = plan.get("import_id", "")
    invalid_reason = validate_import_id(plan_import_id, allow_child=False)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)
    parent_id = parent_id_override if parent_id_override is not None else plan_import_id

    proposals = plan.get("proposals", [])
    if not isinstance(proposals, list):
        return _err(
            "IMPORT_PLAN_INVALID",
            "Plan proposals must be a list.",
            retryable=False,
        )

    # --- Validate immutable source facts & selected attachment ids ---
    for index, proposal in enumerate(proposals):
        code = _validate_proposal_immutability(proposal)
        if code is not None:
            return _err(
                code,
                "Review plan failed immutable-fingerprint / selected-id validation.",
                {"proposal_index": index, "proposal_id": proposal.get("proposal_id")},
                retryable=False,
            )

    # --- Source-root identity (optional for legacy confirm, required for stage) ---
    source_root_identity = ""
    if stage and not source_root:
        return _err(
            IMPORT_SOURCE_ROOT_UNREADABLE,
            "import stage requires a --source-root (its identity is the "
            "duplicate-source-root guard).",
            {"plan_path": plan_path},
            retryable=True,
        )
    if source_root:
        validation = validate_source_root(source_root)
        if not validation["success"]:
            return validation
        source_root_identity = validation["data"]["source_root_identity"]

    # Prove the parent review area resolves inside the data directory BEFORE the
    # per-parent lock is taken (the lock file lives there): a planted link at the
    # parent job path must fail closed with no outside lock or plan write.
    if _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id)) is None:
        return _err(
            "IMPORT_WRITE_FAILURE",
            "Review job path is not confined to the data directory.",
            {"reason": "review_path_not_confined", "import_id": parent_id},
            retryable=False,
        )

    # --- Per-parent single-writer lock: reconcile, merge, persist ---
    lock = FileLock(_review_lock_path(data_dir, parent_id), timeout=30.0)
    with lock:
        ledger = _read_ledger(data_dir)
        # Track whether reconciliation actually converged anything: a blocked
        # stage/active-child refusal is a no-write when nothing converged (a
        # stable duplicate re-stage must not rewrite the ledger/plan), and
        # persists only the required convergence write when it did.
        reconciled = _reconcile_review_authority_locked(ledger, parent_id, data_dir)
        existing_job = _get_job(ledger, parent_id)

        # ``import stage``: refuse to create a second job/plan for a source root
        # that already has an actionable review job (pending/confirmed/batching
        # proposals) or an active child. A root whose prior jobs are all finished
        # (skipped/imported/stale, no active child) may be staged fresh. Zero
        # writes occur on the blocked path when the queue was already converged.
        if stage and source_root_identity:
            blocking = _find_blocking_stage_job(ledger, source_root_identity, parent_id)
            if blocking is not None:
                if reconciled:
                    _write_ledger(data_dir, ledger)  # persist convergence only
                return _err(
                    IMPORT_REVIEW_ALREADY_STAGED,
                    "Source root is already staged as a pending/active review job.",
                    {
                        "import_id": parent_id,
                        "existing_import_id": blocking,
                        "source_root_identity": source_root_identity,
                    },
                    retryable=False,
                )

        # Corrupted stored child authority: fail closed before the active-child
        # check (which would otherwise leak the hostile locator) and before any
        # confirm/merge write. Reconciliation performed no repair for it.
        if (
            isinstance(existing_job, dict)
            and _child_authority_status(ledger.get("jobs", {}), parent_id, existing_job)
            == "invalid"
        ):
            if reconciled:
                _write_ledger(data_dir, ledger)  # persist convergence only
            return _invalid_child_authority_error(parent_id, code=IMPORT_REVIEW_RECOVERY_REQUIRED)

        # Refuse to mutate the queue while a child batch is unsettled.
        if existing_job and existing_job.get("active_child_id"):
            if reconciled:
                _write_ledger(data_dir, ledger)  # persist convergence only
            return _err(
                IMPORT_BATCH_ALREADY_ACTIVE,
                "Cannot edit the review queue while a child batch is active.",
                {
                    "import_id": parent_id,
                    "active_child_id": existing_job.get("active_child_id"),
                },
                retryable=False,
            )

        existing_states = (existing_job or {}).get("proposal_states", {}) or {}
        existing_plan = read_review_plan(data_dir, parent_id)
        existing_by_id: dict[str, dict[str, Any]] = {}
        if isinstance(existing_plan, dict):
            for p in existing_plan.get("proposals", []):
                if isinstance(p, dict) and p.get("proposal_id"):
                    existing_by_id[p["proposal_id"]] = p

        # --- Merge: freeze imported/batching; re-derive the rest ---
        merged: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        used_seqs: dict[str, int] = {}
        # F1(a): exclude journal targets held by proposals whose targets are KEPT
        # verbatim (frozen / already-imported) and therefore not re-derived in the
        # merge below. Non-frozen proposals are re-derived in pass order and the
        # pass-local ``used_seqs`` accumulation (plus this seed) guarantees no two
        # confirmed proposals share a canonical journal target.
        for kept_pid, kept_prop in existing_by_id.items():
            if existing_states.get(kept_pid) in FROZEN_STATES:
                _seed_used_seqs_from_siblings([kept_prop], used_seqs)
        for proposal in proposals:
            pid = proposal.get("proposal_id", "")
            seen_ids.add(pid)
            if existing_states.get(pid) in FROZEN_STATES and pid in existing_by_id:
                # Frozen: authoritative existing contents preserved unchanged.
                # The ledger's proposal_states is the authoritative state and may
                # be ahead of the persisted plan's per-proposal ``state`` field
                # (e.g. imported after a run), so it wins — frozen proposals never
                # downgrade and their contents are never overwritten by the
                # incoming plan.
                frozen = dict(existing_by_id[pid])
                frozen["state"] = existing_states[pid]
                merged.append(frozen)
            elif stage:
                # Staging keeps every selected proposal pending (no date
                # resolution / target derivation); empty selection -> skipped.
                _stage_proposal(proposal)
                merged.append(proposal)
            else:
                _resolve_and_derive_proposal(proposal, data_dir, used_seqs)
                merged.append(proposal)

        # Keep frozen proposals that the incoming plan no longer lists (still
        # committed to the queue truth).
        for pid, p in existing_by_id.items():
            if pid not in seen_ids and existing_states.get(pid) in FROZEN_STATES:
                frozen = dict(p)
                frozen["state"] = existing_states[pid]
                merged.append(frozen)

        plan["proposals"] = merged
        plan = _recompute_plan_fingerprints(plan)

        proposal_states: dict[str, str] = {}
        for p in merged:
            proposal_states[p.get("proposal_id", "")] = p.get("state", STATE_PENDING)

        plan["schema_version"] = REVIEW_PLAN_SCHEMA_VERSION
        plan["parent_id"] = parent_id
        # Prefer a freshly supplied identity, else preserve the recorded one.
        if not source_root_identity:
            source_root_identity = (existing_job or {}).get("source_root_identity", "")
        plan["source_root_identity"] = source_root_identity
        if not plan.get("created_at"):
            plan["created_at"] = (existing_job or {}).get("created_at") or _now_iso()
        plan["confirmed_at"] = _now_iso()

        counts = _queue_counts(proposal_states)

        # --- Durable intent/revision protocol: crash-safe plan↔ledger update.
        # The merged plan + projection are computed first; a pending intent is
        # then atomically persisted on the parent job (I1) BEFORE the review plan
        # is replaced (P), and the parent projection is finalized from that
        # intent afterwards (F). A crash in either window converges via
        # reconciliation; the ledger stays the sole authority (no second store).
        plan_fingerprint = plan.get("plan_fingerprint", "")
        next_batch_sequence = (existing_job or {}).get("next_batch_sequence", 1)
        idempotency_key = plan.get("idempotency_key", "")
        new_revision = (int((existing_job or {}).get("plan_revision", 0)) or 0) + 1
        plan["plan_revision"] = new_revision
        # The confirm/stage/edit finalize bumps BOTH authorities exactly once:
        # plan_revision (review-plan content) and queue_revision (concurrency
        # token). The token target is captured in the intent so a crash-replayed
        # finalize converges on the same value instead of double-bumping. A first
        # creation (no prior review job) initialises the token to 1 — matching
        # ``stage`` — rather than bumping the default-of-1 to 2.
        is_first_creation = existing_job is None
        new_queue_revision = 1 if is_first_creation else _queue_revision_of(existing_job) + 1

        intent = {
            "expected_plan_fingerprint": plan_fingerprint,
            "expected_plan_revision": new_revision,
            "projection": {
                "proposal_states": proposal_states,
                "plan_fingerprint": plan_fingerprint,
                "source_root_identity": source_root_identity,
                "next_batch_sequence": next_batch_sequence,
                "idempotency_key": idempotency_key,
                "queue_revision": new_queue_revision,
            },
            "prior": _projection_snapshot(existing_job),
            "created_at": _now_iso(),
        }

        # I1: durable intent → P: atomic plan replace → F: finalize + clear.
        _persist_review_intent(data_dir, ledger, parent_id, intent)
        _write_review_plan_atomic(data_dir, parent_id, plan)
        _finalize_review_update(data_dir, ledger, parent_id, intent)

    return _ok(
        {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "parent_id": parent_id,
            "source_root_identity": source_root_identity,
            "review_plan_rel_path": _review_plan_rel_path(parent_id),
            "proposal_states": proposal_states,
            "queue_counts": counts,
            "plan_revision": new_revision,
            "queue_revision": new_queue_revision,
            "proposals": [
                {
                    "proposal_id": p.get("proposal_id", ""),
                    "state": p.get("state", STATE_PENDING),
                    "attachment_count": len(p.get("attachments", []) or []),
                }
                for p in merged
            ],
        }
    )


def stage_review(
    plan_path: str,
    data_dir: Path,
    source_root: str,
    parent_id_override: str | None = None,
) -> dict[str, Any]:
    """``import stage``: stage a fresh pending review queue for a plan.

    Thin entry over :func:`confirm_review` with ``stage=True``: every selected
    proposal stays ``pending`` (empty selection -> ``skipped``), no attachment
    bytes are copied, and a duplicate source root with an actionable job or
    active child is rejected with ``IMPORT_REVIEW_ALREADY_STAGED``. Both
    ``queue_revision`` and ``plan_revision`` initialise to 1.
    """
    return confirm_review(
        plan_path=plan_path,
        data_dir=data_dir,
        source_root=source_root,
        parent_id_override=parent_id_override,
        stage=True,
    )


@_ledger_serialized
def edit_review(  # noqa: C901
    edit_path: str,
    parent_id: str,
    expected_queue_revision: int,
    data_dir: Path,
) -> dict[str, Any]:
    """``import confirm --edit``: atomic single-proposal confirm/edit.

    Strictly validates an ``import_review_edit.v1`` payload (rejecting any
    source/provenance/target/fingerprint field with ``IMPORT_REVIEW_EDIT_INVALID``
    and zero writes), checks the client concurrency token
    (``IMPORT_REVIEW_REVISION_CONFLICT``, retryable, zero writes), refuses a
    frozen proposal (``IMPORT_REVIEW_PROPOSAL_FROZEN``), then rebuilds the
    proposal's selection from the persisted immutable source_facts, applies the
    journal edit + decision, and persists the merged review plan + ledger
    projection through the same crash-safe intent protocol as ``confirm``. Both
    ``plan_revision`` and ``queue_revision`` bump exactly once.
    """
    invalid_reason = validate_import_id(parent_id, allow_child=False)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    # --- Parse + strict structural validation (zero writes) ---
    edit_file = Path(edit_path)
    if not edit_file.exists():
        return _err(
            IMPORT_REVIEW_EDIT_INVALID,
            f"Edit file not found: {edit_path}",
            {"edit_path": edit_path},
            retryable=False,
        )
    try:
        payload = json.loads(edit_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return _err(
            IMPORT_REVIEW_EDIT_INVALID,
            f"Cannot parse edit file: {exc}",
            {"edit_path": edit_path},
            retryable=False,
        )
    payload, invalid = _validate_edit_payload(payload)
    if invalid is not None:
        return _err(
            invalid,
            "Edit payload failed schema/field validation.",
            {"import_id": parent_id},
            retryable=False,
        )
    assert payload is not None  # narrowing: validated above
    proposal_id = payload["proposal_id"]
    decision = payload["decision"]
    journal_edit = payload.get("journal") or {}
    selected_ids = payload.get("selected_attachment_ids")

    # Prove the parent review area resolves inside the data directory BEFORE the
    # per-parent lock is taken (the lock file lives there): a planted link at the
    # parent job path must fail closed with no outside lock or intent write.
    if _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id)) is None:
        return _err(
            "IMPORT_WRITE_FAILURE",
            "Review job path is not confined to the data directory.",
            {"reason": "review_path_not_confined", "import_id": parent_id},
            retryable=False,
        )

    # --- Per-parent lock; token check before any reconcile write ---
    lock = FileLock(_review_lock_path(data_dir, parent_id), timeout=30.0)
    with lock:
        raw_ledger = _read_ledger(data_dir)
        raw_job = _get_job(raw_ledger, parent_id)

        # Concurrency token: the client must present the exact current
        # queue_revision. A mismatch is retryable and performs zero writes (the
        # ledger + plan hashes are unchanged). Checked against the raw ledger
        # value before reconciliation so the conflict path never writes.
        if not _is_review_job(raw_job):
            return _err(
                "IMPORT_JOB_NOT_FOUND",
                f"No parent review job found for import-id: {parent_id}",
                {"import_id": parent_id},
                retryable=False,
            )
        current_q = _queue_revision_of(raw_job)
        if int(expected_queue_revision) != current_q:
            return _err(
                IMPORT_REVIEW_REVISION_CONFLICT,
                "Edit token is stale; refetch the queue and retry.",
                {
                    "import_id": parent_id,
                    "expected_queue_revision": int(expected_queue_revision),
                    "current_queue_revision": current_q,
                },
                retryable=True,
            )

        # Token is current against the raw ledger: converge the authority and the
        # active child, persisting ONLY when reconciliation actually changed
        # something (a stable job is a no-write). Then re-read the converged job.
        changed = _reconcile_review_authority_locked(raw_ledger, parent_id, data_dir)
        changed = _reconcile_parent(raw_ledger, parent_id, data_dir) or changed
        if changed:
            _write_ledger(data_dir, raw_ledger)
        ledger = _read_ledger(data_dir)
        job = cast(dict[str, Any], _get_job(ledger, parent_id))

        # Re-check the token against the CONVERGED job. If reconciliation advanced
        # queue_revision (e.g. a pending intent finalized under the lock), the
        # client's token is now stale: return a retryable conflict with the
        # current token and do NOT apply the user edit. The required convergence
        # write above may remain.
        converged_q = _queue_revision_of(job)
        if int(expected_queue_revision) != converged_q:
            return _err(
                IMPORT_REVIEW_REVISION_CONFLICT,
                "Edit token is stale after reconciliation; refetch and retry.",
                {
                    "import_id": parent_id,
                    "expected_queue_revision": int(expected_queue_revision),
                    "current_queue_revision": converged_q,
                },
                retryable=True,
            )

        # Corrupted stored child authority: fail closed before the active-child
        # check (which would otherwise leak the hostile locator) and before any
        # edit write. Reconciliation above performed no repair for it.
        if _child_authority_status(ledger.get("jobs", {}), parent_id, job) == "invalid":
            return _invalid_child_authority_error(parent_id, code=IMPORT_REVIEW_RECOVERY_REQUIRED)

        # An in-flight child batch blocks editing ANY proposal (even an unrelated
        # one) — a settle could still move membership under the edit.
        if job.get("active_child_id"):
            return _err(
                IMPORT_BATCH_ALREADY_ACTIVE,
                "Cannot edit the review queue while a child batch is active.",
                {
                    "import_id": parent_id,
                    "active_child_id": job.get("active_child_id"),
                },
                retryable=False,
            )
        # Authority mismatch / non-child recovery: refuse to act on an untrusted
        # plan and fail closed with recovery advice.
        if job.get("recovery_required") or (
            job.get("authority_status") == AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH
        ):
            return _err(
                IMPORT_REVIEW_RECOVERY_REQUIRED,
                "Review queue requires recovery before it can be edited.",
                {
                    "import_id": parent_id,
                    "recovery_required": True,
                    "authority_status": job.get("authority_status"),
                },
                retryable=False,
            )

        plan = read_review_plan(data_dir, parent_id)
        if not isinstance(plan, dict):
            return _err(
                IMPORT_REVIEW_PLAN_MISSING,
                f"No persisted review plan for parent: {parent_id}",
                {"import_id": parent_id},
                retryable=False,
            )

        # Locate the target proposal in plan order.
        target_index: int | None = None
        for index, prop in enumerate(plan.get("proposals", [])):
            if isinstance(prop, dict) and prop.get("proposal_id") == proposal_id:
                target_index = index
                break
        if target_index is None:
            return _err(
                IMPORT_REVIEW_EDIT_INVALID,
                f"Proposal {proposal_id} is not in the review plan.",
                {"import_id": parent_id, "proposal_id": proposal_id},
                retryable=False,
            )
        proposal = plan["proposals"][target_index]

        # Frozen proposals (batching/imported) are never edited.
        existing_states = job.get("proposal_states", {}) or {}
        if existing_states.get(proposal_id) in FROZEN_STATES:
            return _err(
                IMPORT_REVIEW_PROPOSAL_FROZEN,
                "Proposal is frozen (batching/imported) and cannot be edited.",
                {
                    "import_id": parent_id,
                    "proposal_id": proposal_id,
                    "state": existing_states.get(proposal_id),
                },
                retryable=False,
            )

        # Rebuild the selection from immutable source_facts; unknown ids reject.
        rebuilt = _rebuild_attachments_from_source_facts(proposal, selected_ids)
        if rebuilt is None:
            return _err(
                IMPORT_REVIEW_EDIT_INVALID,
                "Edit selection references an unknown attachment id.",
                {"import_id": parent_id, "proposal_id": proposal_id},
                retryable=False,
            )
        proposal["attachments"] = rebuilt

        # Merge the journal edit onto the existing journal (editable fields only).
        journal = proposal.setdefault("journal", {})
        for field, value in journal_edit.items():
            journal[field] = value
        has_user_date = "date" in journal_edit

        # Apply the decision -> state + optional soft reason code.
        used_seqs: dict[str, int] = {}
        # F1(a): exclude journal targets already allocated to sibling proposals in
        # the current plan, so two confirmed proposals can never share a target
        # (the proposal being re-derived is skipped so it never blocks itself).
        _seed_used_seqs_from_siblings(
            plan.get("proposals", []), used_seqs, skip_proposal_id=proposal_id
        )
        new_state, reason_code = _apply_edit_decision(
            proposal, data_dir, used_seqs, decision, has_user_date
        )
        proposal["state"] = new_state

        # Recompute proposal/plan fingerprints from the edited content (immutable
        # source-record fingerprints are preserved unchanged).
        plan = _recompute_plan_fingerprints(plan)

        # Build the merged proposal_states (preserve every other proposal's
        # authoritative ledger state; only the edited one moves).
        proposal_states: dict[str, str] = {}
        for p in plan.get("proposals", []):
            pid = p.get("proposal_id", "")
            if pid == proposal_id:
                proposal_states[pid] = new_state
            elif pid in existing_states:
                proposal_states[pid] = existing_states[pid]
            else:
                proposal_states[pid] = p.get("state", STATE_PENDING)

        plan["schema_version"] = REVIEW_PLAN_SCHEMA_VERSION
        plan["parent_id"] = parent_id
        plan["source_root_identity"] = job.get("source_root_identity", "")
        if not plan.get("created_at"):
            plan["created_at"] = job.get("created_at") or _now_iso()
        plan["confirmed_at"] = _now_iso()

        # Both authorities bump exactly once; the token target rides the intent so
        # a crash-replayed finalize converges instead of double-bumping.
        new_revision = (int(job.get("plan_revision", 1) or 1)) + 1
        new_queue_revision = _queue_revision_of(job) + 1
        plan["plan_revision"] = new_revision

        plan_fingerprint = plan.get("plan_fingerprint", "")
        intent = {
            "expected_plan_fingerprint": plan_fingerprint,
            "expected_plan_revision": new_revision,
            "projection": {
                "proposal_states": proposal_states,
                "plan_fingerprint": plan_fingerprint,
                "source_root_identity": job.get("source_root_identity", ""),
                "next_batch_sequence": job.get("next_batch_sequence", 1),
                "idempotency_key": plan.get("idempotency_key", ""),
                "queue_revision": new_queue_revision,
            },
            "prior": _projection_snapshot(job),
            "created_at": _now_iso(),
        }
        _persist_review_intent(data_dir, ledger, parent_id, intent)
        _write_review_plan_atomic(data_dir, parent_id, plan)
        _finalize_review_update(data_dir, ledger, parent_id, intent)

    final_proposal = plan["proposals"][target_index]
    final_state = cast(str, final_proposal.get("state", STATE_PENDING))
    return _ok(
        {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "import_id": parent_id,
            "queue_revision": new_queue_revision,
            "plan_revision": new_revision,
            "queue_counts": _queue_counts(proposal_states),
            "reason_code": reason_code,
            "proposal": _proposal_review_projection(final_proposal, final_state),
        }
    )


@_ledger_serialized
def review_queue(
    parent_id: str,
    data_dir: Path,
    *,
    offset: int = 0,
    limit: int = 20,
    states: list[str] | None = None,
) -> dict[str, Any]:
    """``import review``: bounded, paginated read of a review queue.

    The entire snapshot is built under ONE per-parent lock: the ledger read,
    queue-token read, plan/ledger + active-child reconciliation (persisted only
    on convergence), recovery check, persisted-plan read, authoritative state
    overlay, filter, and page capture. Folding it all into the single lock means
    a cooperating writer (``edit``/``run``/``confirm``, same lock) can never
    interleave inside the snapshot window, so a page is never assembled from
    mixed revisions. After convergence a repeated read is a stable no-write.

    Projects the proposals in persisted plan order with the ledger-authoritative
    state overlaid (never the plan's per-proposal ``state`` field). A
    recovery-required or plan/ledger-mismatch state fails closed with
    ``IMPORT_REVIEW_RECOVERY_REQUIRED``. Each proposal and the response carry the
    full shared projection + authority fields; no source filesystem path is ever
    exposed.

    The persisted plan's top-level (scan-level) ``warnings`` — e.g. an HEIC/HEIF
    ``PHOTO_UNSUPPORTED_FORMAT`` warning marking the photo unsupported and its
    preview unavailable — are also projected at the response level via an
    explicit safe allowlist (``code``/``severity``/``runnable``/``format``/
    ``preview_available``). They are read back from the persisted plan on every
    invocation, so the limitation is still honestly disclosed after a GUI/CLI
    restart instead of silently omitted; the locator-bearing adapter ``message``
    text is never projected.
    """
    invalid_reason = validate_import_id(parent_id, allow_child=False)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    # Prove the parent review area resolves inside the data directory BEFORE the
    # per-parent lock is taken (here the lock precedes the ledger read): a planted
    # link at the parent job path must fail closed with no outside lock and no
    # ledger read.
    if _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id)) is None:
        return _err(
            "IMPORT_WRITE_FAILURE",
            "Review job path is not confined to the data directory.",
            {"reason": "review_path_not_confined", "import_id": parent_id},
            retryable=False,
        )

    lock = FileLock(_review_lock_path(data_dir, parent_id), timeout=30.0)
    with lock:
        ledger = _read_ledger(data_dir)
        # Converge plan/ledger authority + active child under this one lock so the
        # whole snapshot is one revision; persist only on actual convergence.
        changed = _reconcile_review_authority_locked(ledger, parent_id, data_dir)
        changed = _reconcile_parent(ledger, parent_id, data_dir) or changed
        if changed:
            _write_ledger(data_dir, ledger)
        job = _get_job(ledger, parent_id)
        if not _is_review_job(job):
            return _err(
                "IMPORT_JOB_NOT_FOUND",
                f"No parent review job found for import-id: {parent_id}",
                {"import_id": parent_id},
                retryable=False,
            )
        # Corrupted stored child authority fails closed too (never leaked, never
        # repaired on this read-of-the-queue path): surface recovery with the
        # additive authority_status value.
        authority_corrupted = (
            _child_authority_status(ledger.get("jobs", {}), parent_id, job) == "invalid"
        )
        if (
            job.get("recovery_required")
            or authority_corrupted
            or (job.get("authority_status") == AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH)
        ):
            return _err(
                IMPORT_REVIEW_RECOVERY_REQUIRED,
                "Review queue requires recovery before it can be read.",
                {
                    "import_id": parent_id,
                    "recovery_required": True,
                    "authority_status": (
                        AUTHORITY_STATUS_INVALID_CHILD_AUTHORITY
                        if authority_corrupted
                        else job.get("authority_status")
                    ),
                },
                retryable=False,
            )

        plan = read_review_plan(data_dir, parent_id)
        if not isinstance(plan, dict):
            return _err(
                IMPORT_REVIEW_PLAN_MISSING,
                f"No persisted review plan for parent: {parent_id}",
                {"import_id": parent_id},
                retryable=False,
            )

        prop_states = job.get("proposal_states", {}) or {}
        state_filter = set(states) if states else None
        all_proposals = [p for p in (plan.get("proposals", []) or []) if isinstance(p, dict)]
        total_all = len(all_proposals)

        projected: list[dict[str, Any]] = []
        for prop in all_proposals:
            pid = prop.get("proposal_id", "")
            state = cast(
                str,
                prop_states.get(pid, prop.get("state", STATE_PENDING)),
            )
            if state_filter is not None and state not in state_filter:
                continue
            projected.append(_proposal_review_projection(prop, state))

        total_filtered = len(projected)
        clamped_limit = max(1, min(int(limit), 100))
        off = max(0, int(offset))
        page = projected[off : off + clamped_limit]
        has_more = (off + clamped_limit) < total_filtered

        return _ok(
            {
                "schema_version": REVIEW_SCHEMA_VERSION,
                "import_id": parent_id,
                "queue_revision": _queue_revision_of(job),
                "plan_revision": int(job.get("plan_revision", 1) or 1),
                "source_root_identity": job.get("source_root_identity", ""),
                "queue_counts": _queue_counts(prop_states),
                # Restart-safe disclosure of persisted scan-level plan warnings
                # (e.g. HEIC/HEIF PHOTO_UNSUPPORTED_FORMAT). Safe allowlist only;
                # the locator-bearing adapter ``message`` is never projected.
                "warnings": [_public_plan_warning(w) for w in (plan.get("warnings") or [])],
                "total_all": total_all,
                "total_filtered": total_filtered,
                "offset": off,
                "limit": clamped_limit,
                "has_more": has_more,
                "next_offset": (off + clamped_limit) if has_more else None,
                "proposals": page,
            }
        )


@_ledger_serialized
def list_reviews(
    data_dir: Path,
    *,
    after: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """``import reviews``: discover persisted parent review jobs.

    A stable read that performs no reconciliation beyond reading the ledger.
    Lists only parent review jobs (child batch jobs are excluded), sorted by
    ``import_id`` with an exclusive ``--after`` cursor and a bounded limit
    (1..100, default 20). Each entry carries the revisions, queue counts and
    lifecycle timestamps — never a source locator or proposal contents.
    """
    ledger = _read_ledger(data_dir)
    jobs = ledger.get("jobs", {}) or {}
    review_ids = sorted(iid for iid, j in jobs.items() if _is_review_job(j))
    if after is not None:
        review_ids = [iid for iid in review_ids if iid > after]

    clamped_limit = max(1, min(int(limit), 100))
    page_ids = review_ids[:clamped_limit]
    has_more = len(review_ids) > clamped_limit

    out: list[dict[str, Any]] = []
    for iid in page_ids:
        j = jobs[iid]
        prop_states = j.get("proposal_states", {}) or {}
        # A corrupted stored child authority is never surfaced here either: the
        # locator is projected to None and recovery is flagged additively.
        corrupted = _child_authority_status(jobs, iid, j) == "invalid"
        out.append(
            {
                "import_id": iid,
                "state": j.get("state", "confirmed"),
                "queue_counts": _queue_counts(prop_states),
                "active_child_id": None if corrupted else j.get("active_child_id"),
                "recovery_required": True if corrupted else bool(j.get("recovery_required", False)),
                "authority_status": (
                    AUTHORITY_STATUS_INVALID_CHILD_AUTHORITY
                    if corrupted
                    else j.get("authority_status")
                ),
                "plan_revision": j.get("plan_revision", 1) or 1,
                "queue_revision": _queue_revision_of(j),
                "created_at": j.get("created_at"),
                "updated_at": j.get("updated_at"),
            }
        )

    return _ok(
        {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "jobs": out,
            "has_more": has_more,
        }
    )


def _queue_counts(proposal_states: dict[str, str]) -> dict[str, int]:
    counts = {
        STATE_PENDING: 0,
        STATE_CONFIRMED: 0,
        STATE_SKIPPED: 0,
        STATE_STALE: 0,
        STATE_BATCHING: 0,
        STATE_IMPORTED: 0,
    }
    for state in proposal_states.values():
        if state in counts:
            counts[state] += 1
    return counts


# ---------------------------------------------------------------------------
# Additive status
# ---------------------------------------------------------------------------


# Trailing ``#batch-<seq>`` of a durable child batch id. The ``#`` is preserved
# verbatim in every projection (a GUI later sends the id in a JSON rollback
# body, never a URL path).
_BATCH_SEQ_RE = re.compile(r"#batch-(\d+)$")


def _batch_sort_key(child_id: str) -> tuple[tuple[int, int], str]:
    """Stable sort key: oldest/lowest numeric ``#batch-<seq>`` first.

    Well-formed ids sort by their integer sequence ascending; legacy/malformed
    ids that lack a parseable trailing sequence sort after every well-formed one
    (stable fallback) and tiebreak on the raw id, so ordering is always
    deterministic and never depends on dict insertion order.
    """
    m = _BATCH_SEQ_RE.search(child_id)
    if m:
        return ((0, int(m.group(1))), child_id)
    return ((1, 0), child_id)


def _rollback_manifest_structurally_linked(manifest: Any, parent_id: str, child_id: str) -> bool:
    """Whether a rollback manifest has the canonical safe linkage fields."""
    return (
        isinstance(manifest, dict)
        and manifest.get("schema_version") == ROLLBACK_MANIFEST_SCHEMA_VERSION
        and manifest.get("import_id") == child_id
        and manifest.get("parent_review_job_id") == parent_id
        and isinstance(manifest.get("created_files"), list)
    )


def _child_rollback_available(
    data_dir: Path, parent_id: str, child_id: str, child: dict[str, Any]
) -> bool:
    """True only for a safely executable initial rollback or recovery retry.

    Read-only against the existing ledger/manifest authority — never reimplements
    rollback and never hashes / reads user journals or attachment files (it only
    inspects the existing manifest's structural + link fields). A child is
    rollback-available iff ALL of the following hold; any miss fails closed
    (False) so status never advertises safe rollback over a missing, malformed,
    or wrongly-linked manifest:

    - a rollback manifest dict exists with the canonical rollback-manifest
      ``schema_version``;
    - the manifest ``import_id`` is exactly *child_id*;
    - the manifest ``parent_review_job_id`` is exactly *parent_id*;
    - the manifest ``created_files`` is a list.
    - child and manifest states agree on either ``committed`` or an explicit
      retryable ``rollback_in_progress`` / ``rollback_failed`` state.

    ``parent_id`` is threaded in explicitly and matched verbatim — it is never
    inferred from the child id string. A non-retryable rollback failure,
    ``rolled_back``, a missing/malformed/wrongly linked manifest, or any state
    disagreement fails closed.
    """
    from tools.ingest.runner import _read_rollback_manifest

    manifest = _read_rollback_manifest(data_dir, child_id)
    if not _rollback_manifest_structurally_linked(manifest, parent_id, child_id):
        return False
    assert isinstance(manifest, dict)

    child_state = child.get("state")
    manifest_state = manifest.get("state")
    if child_state == manifest_state == "committed":
        return True
    return (
        child_state == manifest_state
        and child_state in ("rollback_in_progress", "rollback_failed")
        and child.get("rollback_retryable") is True
        and manifest.get("rollback_retryable") is True
    )


def _child_batch_projection(
    data_dir: Path, parent_id: str, child_id: str, child: dict[str, Any]
) -> dict[str, Any]:
    """Locator-free projection of a single child batch for parent status.

    Exposes only the safe fields the GUI needs to find a batch and roll it back:
    the verbatim child id (``#`` preserved), ledger state, the opaque
    ``proposal_ids`` membership, ``created_at``/``updated_at``, and
    ``rollback_available``. Never surfaces ``rollback_manifest_rel_path``,
    data-dir / source / journal paths, or manifest contents.
    """
    proposal_ids = list(child.get("proposal_ids") or [])
    created = child.get("created_at")
    if not (isinstance(created, str) and created):
        # Legacy child entries predate the created_at field; fall back to
        # updated_at so the projection stays readable, else null.
        updated = child.get("updated_at")
        created = updated if (isinstance(updated, str) and updated) else None
    return {
        "import_id": child_id,
        "state": child.get("state"),
        "proposal_ids": proposal_ids,
        "proposal_count": len(proposal_ids),
        "created_at": created,
        "updated_at": child.get("updated_at"),
        "rollback_available": _child_rollback_available(data_dir, parent_id, child_id, child),
    }


def _derive_child_batches(
    ledger: dict[str, Any], parent_id: str, data_dir: Path
) -> list[dict[str, Any]]:
    """Derive the durable child batch list for a parent from the ledger.

    Ledger-derived on every read — never cached as a second truth: every job
    whose ``kind == "batch"`` and ``parent_review_job_id == parent_id``. Ordered
    oldest/lowest numeric ``#batch-<seq>`` first with a stable fallback for
    legacy/malformed ids. Strictly read-only: it never mutates the ledger, bumps
    ``queue_revision``, or rewrites files (the parent is already reconciled by
    the existing authority flow before this runs).
    """
    jobs = ledger.get("jobs", {})
    if not isinstance(jobs, dict):
        return []
    child_ids = [
        cid
        for cid, cjob in jobs.items()
        if isinstance(cjob, dict)
        and cjob.get("kind") == "batch"
        and cjob.get("parent_review_job_id") == parent_id
    ]
    child_ids.sort(key=_batch_sort_key)
    return [_child_batch_projection(data_dir, parent_id, cid, jobs[cid]) for cid in child_ids]


def _child_authority_status(
    jobs: dict[str, Any], parent_id: str, job: dict[str, Any] | None
) -> str:
    """Classify a parent review job's stored ``active_child_id``.

    Pure and path-free: the stored authority is validated for type and lexical
    form BEFORE the jobs dict is ever touched, so a hostile value (path-like,
    non-string, unhashable) can neither escape the data directory nor crash the
    reader. Returns one of:

    - ``"settled"``: no active child (``None``/absent) — the normal settled
      state, NOT corruption. Existing convergence is a no-op.
    - ``"valid"``: a batch child that belongs to this parent. A correctly-
      prefixed ``#batch-<seq>`` id whose child record is temporarily absent is
      the genuine reservation-gap crash window (``run_batch`` persists
      ``active_child_id`` before writing the child job entry, so this state
      really occurs after a crash); a present, consistent record affirms it is
      this parent's batch child. A plain/legacy id (or a foreign #batch id) with
      no record is NOT this window and is corrupted authority, not in-flight.
    - ``"invalid"``: corrupted/hostile authority. The read path projects
      recovery without repairing or persisting; mutation paths fail closed.

    A child batch id encodes its parent (``<parent>#batch-<seq>``): an id
    claiming a different parent can never be this parent's in-flight child, so it
    is a foreign locator regardless of whether a record exists.
    """
    if not isinstance(job, dict):
        return "settled"
    child_id = job.get("active_child_id")
    if child_id is None:
        return "settled"
    # Type / empty / whitespace: invalid before any lookup (no unhashable crash).
    if not isinstance(child_id, str) or not child_id.strip():
        return "invalid"
    # Lexical / path form: invalid before the jobs dict or any path is derived.
    if validate_import_id(child_id, allow_child=True) is not None:
        return "invalid"
    is_batch_child = bool(_BATCH_SEQ_RE.search(child_id))
    # A #batch-<seq> id encodes its parent in its prefix; a mismatch is foreign.
    if is_batch_child and child_id.split("#", 1)[0] != parent_id:
        return "invalid"
    child_job = jobs.get(child_id) if isinstance(jobs, dict) else None
    if isinstance(child_job, dict):
        # A present record must affirm it is this parent's batch child.
        if child_job.get("kind") != "batch" or child_job.get("parent_review_job_id") != parent_id:
            return "invalid"
        return "valid"
    # Absent record. A correctly-prefixed ``#batch-<seq>`` id is the genuine
    # reservation-gap crash window: ``run_batch`` persists ``active_child_id``
    # BEFORE the child job entry is written, so this state really occurs after a
    # crash and is convergence, not tampering. Any OTHER absent id (plain/legacy,
    # or a foreign #batch id already rejected above) is corrupted authority: the
    # read path projects recovery without repairing, the mutation paths fail
    # closed. (A path-like/lexical/hostile value was already returned "invalid"
    # before any of this is reached.)
    if is_batch_child:
        return "valid"
    return "invalid"


def _invalid_child_authority_error(parent_id: str, *, code: str) -> dict[str, Any]:
    """Deterministic fail-closed result for a corrupted stored child authority.

    Mutation paths (run/edit/queue/rollback) call this instead of acting on an
    untrusted authority: it never silently repairs tampering, never derives a
    path, never tracebacks, and never echoes the hostile locator. The ``code`` is
    each path's existing recovery code (exit mapping unchanged); only the
    additive ``authority_status`` value is new.
    """
    return _err(
        code,
        "Stored child authority is corrupted; resolve it before proceeding.",
        {
            "import_id": parent_id,
            "recovery_required": True,
            "authority_status": AUTHORITY_STATUS_INVALID_CHILD_AUTHORITY,
        },
        retryable=False,
    )


@_ledger_serialized
def query_review_status(import_id: str, data_dir: Path) -> dict[str, Any]:
    """``import status`` for a parent review job (additive), else delegate."""
    invalid_reason = validate_import_id(import_id, allow_child=True)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    # Reconcile the plan/ledger authority first so a crashed ledger can be
    # restored from the persisted review plan (never a silent reset).
    reconcile_review_authority(data_dir, import_id)
    ledger = _read_ledger(data_dir)
    job = _get_job(ledger, import_id)
    if not isinstance(job, dict) or job.get("kind") != "review":
        # Legacy / child batch job — unchanged status behaviour.
        from tools.ingest.runner import query_status

        return query_status(import_id=import_id, data_dir=data_dir)

    proposal_states = job.get("proposal_states", {}) or {}
    # A corrupted stored child authority is read-only: the reconciliation above
    # performed no repair (and no persistence) for it, so the hostile value is
    # still on disk. Project recovery here WITHOUT surfacing the locator and
    # WITHOUT mutating — repeated status is byte-identical. (A valid authority in
    # a crash window still converges via the reconciliation above; only a
    # corrupted authority is projected, never repaired, on this read path.)
    authority_corrupted = (
        _child_authority_status(ledger.get("jobs", {}), import_id, job) == "invalid"
    )
    return _ok(
        {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "import_id": import_id,
            "kind": "review",
            "state": job.get("state", "confirmed"),
            "source_root_identity": job.get("source_root_identity", ""),
            "proposal_states": proposal_states,
            "queue_counts": _queue_counts(proposal_states),
            "active_child_id": None if authority_corrupted else job.get("active_child_id"),
            "recovery_required": (
                True if authority_corrupted else bool(job.get("recovery_required", False))
            ),
            "authority_status": (
                AUTHORITY_STATUS_INVALID_CHILD_AUTHORITY
                if authority_corrupted
                else job.get("authority_status")
            ),
            "plan_fingerprint": job.get("plan_fingerprint", ""),
            "plan_revision": job.get("plan_revision", 1) or 1,
            "queue_revision": _queue_revision_of(job),
            "review_plan_rel_path": job.get("review_plan_rel_path", ""),
            # Durable child batch history, ledger-derived on every read
            # (restart-safe, locator-free). This is the only GUI source for
            # finding a batch to roll back; the GUI never caches child ids as a
            # second truth. Derived read-only after the authority reconciliation
            # above — it never mutates the ledger or bumps queue_revision.
            "batches": _derive_child_batches(ledger, import_id, data_dir),
        }
    )


# ---------------------------------------------------------------------------
# Rollback: parent review job is not rollable as a whole
# ---------------------------------------------------------------------------


def _project_parent_rollback_pending(
    data_dir: Path,
    parent_id: str,
    child_id: str,
    child_proposal_ids: list[str],
    rollback_started_from: str | None,
) -> bool:
    """Durably mark a child's exact membership as rollback-pending.

    The caller holds the parent's per-parent lock. This projection must precede
    the child's rollback intent/deletes so a restart can distinguish a rollback
    attempt from a settled imported batch. Returns True only when this call
    introduced the parent-visible pending transition.
    """
    ledger = _read_ledger(data_dir)
    parent = _get_job(ledger, parent_id)
    if not isinstance(parent, dict) or parent.get("kind") != "review":
        return False
    before = {field: parent.get(field) for field in _QUEUE_VISIBLE_FIELDS}
    prior_origin = parent.get("rollback_started_from")
    proposal_states = dict(parent.get("proposal_states", {}) or {})
    for proposal_id in child_proposal_ids:
        if proposal_states.get(proposal_id) == STATE_IMPORTED:
            proposal_states[proposal_id] = STATE_BATCHING
    parent["proposal_states"] = proposal_states
    parent["active_child_id"] = child_id
    parent["recovery_required"] = True
    if isinstance(rollback_started_from, str):
        parent["rollback_started_from"] = rollback_started_from
    else:
        parent.pop("rollback_started_from", None)
    after = {field: parent.get(field) for field in _QUEUE_VISIBLE_FIELDS}
    visible_changed = before != after
    origin_changed = prior_origin != parent.get("rollback_started_from")
    if visible_changed:
        _bump_queue(parent)
    if visible_changed or origin_changed:
        parent["updated_at"] = _now_iso()
        _write_ledger(data_dir, ledger)
    return visible_changed


def _restore_parent_after_predelete_rollback_refusal(
    data_dir: Path,
    parent_id: str,
    child_id: str,
    child_proposal_ids: list[str],
) -> None:
    """Undo this call's pending projection after a first-attempt refusal.

    This is only used when the child began ``committed`` and the runner refused
    before durable delete intent. Retry failures that began from rollback
    recovery never use this path and remain fail-closed.
    """
    ledger = _read_ledger(data_dir)
    parent = _get_job(ledger, parent_id)
    if not isinstance(parent, dict) or parent.get("kind") != "review":
        return
    before = {field: parent.get(field) for field in _QUEUE_VISIBLE_FIELDS}
    prior_origin = parent.get("rollback_started_from")
    proposal_states = dict(parent.get("proposal_states", {}) or {})
    for proposal_id in child_proposal_ids:
        if proposal_states.get(proposal_id) == STATE_BATCHING:
            proposal_states[proposal_id] = STATE_IMPORTED
    parent["proposal_states"] = proposal_states
    if parent.get("active_child_id") == child_id:
        parent["active_child_id"] = None
        parent["recovery_required"] = False
        parent.pop("rollback_started_from", None)
    after = {field: parent.get(field) for field in _QUEUE_VISIBLE_FIELDS}
    visible_changed = before != after
    origin_changed = prior_origin != parent.get("rollback_started_from")
    if visible_changed:
        _bump_queue(parent)
    if visible_changed or origin_changed:
        parent["updated_at"] = _now_iso()
        _write_ledger(data_dir, ledger)


def _project_parent_after_child_rollback(
    data_dir: Path, parent_id: str, child_proposal_ids: list[str]
) -> None:
    """Restore a rolled-back child's exact membership to ``confirmed``.

    The caller holds the parent's per-parent lock. The projection is driven by
    the child's own ``proposal_ids`` (what THIS batch touched), never by the
    parent's last selection, and only batching/imported proposals move back to
    confirmed. Clears the active child + recovery flag.
    """
    ledger = _read_ledger(data_dir)
    parent = _get_job(ledger, parent_id)
    if not isinstance(parent, dict) or parent.get("kind") != "review":
        return
    before = {f: parent.get(f) for f in _QUEUE_VISIBLE_FIELDS}
    proposal_states = dict(parent.get("proposal_states", {}) or {})
    for pid in child_proposal_ids:
        if proposal_states.get(pid) in (STATE_BATCHING, STATE_IMPORTED):
            proposal_states[pid] = STATE_CONFIRMED
    parent["proposal_states"] = proposal_states
    parent["active_child_id"] = None
    parent["recovery_required"] = False
    parent.pop("rollback_started_from", None)
    after = {f: parent.get(f) for f in _QUEUE_VISIBLE_FIELDS}
    # Restoring a rolled-back child's membership to confirmed is one atomic
    # parent-visible change -> one token bump, but only when something actually
    # moved (a no-op restore keeps the token stable).
    if before != after:
        _bump_queue(parent)
    parent["updated_at"] = _now_iso()
    _write_ledger(data_dir, ledger)


@_ledger_serialized
def execute_review_rollback(import_id: str, data_dir: Path) -> dict[str, Any]:
    """``import rollback`` dispatch: refuse parent review jobs, else delegate.

    A child batch job is rolled back and re-projected onto its parent **under the
    parent's per-parent lock** — the same lock ``run`` takes — so the parent↔
    child lock order stays consistent and the projection cannot race a concurrent
    confirm/run/status. The rollback's final delete section then takes the shared
    journals lock innermost. The plan/ledger authority is reconciled first, then
    the checksum-guarded child rollback runs, then the exact
    ``child.proposal_ids`` projection restores the touched proposals to
    ``confirmed``. This is what makes "rollback restores confirmed" observable
    via ``import status``.
    """
    invalid_reason = validate_import_id(import_id, allow_child=True)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    ledger = _read_ledger(data_dir)
    job = _get_job(ledger, import_id)
    if _is_review_job(job):
        return _err(
            IMPORT_ROLLBACK_PARENT_NOT_ALLOWED,
            "A parent review job cannot be rolled back as a whole; "
            "roll back its child batch job instead.",
            {"import_id": import_id},
            retryable=False,
        )
    from tools.ingest.runner import execute_rollback

    # The rolled-back job is a child batch; capture its exact membership so the
    # parent projection is driven by what THIS child batch touched, never by the
    # parent's last selection.
    child_proposal_ids = (job.get("proposal_ids") if isinstance(job, dict) else None) or []
    parent_id = job.get("parent_review_job_id") if isinstance(job, dict) else None

    # A child batch job rolls back + re-projects its parent under the parent's
    # per-parent lock (consistent parent→child lock order with run). Reconcile
    # the plan/ledger authority first so the projection starts from truth.
    if parent_id:
        # The parent id is a STORED ledger field (``parent_review_job_id``), not
        # the request id validated above. Lexically validate it, then prove its
        # review area is confined, BEFORE the per-parent lock is taken: a hostile
        # or junctioned stored locator must fail closed with no outside lock
        # write. A lexically invalid stored id surfaces the existing
        # ``IMPORT_ID_INVALID``; a valid-but-escaping one surfaces
        # ``review_path_not_confined``.
        invalid_parent = validate_import_id(parent_id, allow_child=False)
        if invalid_parent is not None:
            return import_id_invalid(invalid_parent)
        if _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id)) is None:
            return _err(
                "IMPORT_WRITE_FAILURE",
                "Review job path is not confined to the data directory.",
                {"reason": "review_path_not_confined", "import_id": parent_id},
                retryable=False,
            )
        lock = FileLock(_review_lock_path(data_dir, parent_id), timeout=30.0)
        with lock:
            pre_ledger = _read_ledger(data_dir)
            if _reconcile_review_authority_locked(pre_ledger, parent_id, data_dir):
                _write_ledger(data_dir, pre_ledger)
            # Corrupted stored PARENT authority: fail closed BEFORE the rollback
            # projection, which would otherwise overwrite (silently repair) the
            # hostile active_child_id with the child being rolled back.
            if (
                _child_authority_status(
                    pre_ledger.get("jobs", {}), parent_id, _get_job(pre_ledger, parent_id)
                )
                == "invalid"
            ):
                return _invalid_child_authority_error(
                    parent_id, code=IMPORT_REVIEW_RECOVERY_REQUIRED
                )
            durable_child = _get_job(pre_ledger, import_id)
            rollback_started_from = (
                durable_child.get("state") if isinstance(durable_child, dict) else None
            )
            pending_introduced = _project_parent_rollback_pending(
                data_dir,
                parent_id,
                import_id,
                child_proposal_ids,
                rollback_started_from,
            )

            # Checksum-guarded child rollback takes the shared journals lock only
            # for its final queue/revalidate/unlink section. The global order is
            # therefore ledger -> parent -> journals.
            result = execute_rollback(import_id=import_id, data_dir=data_dir)

            # Exact child.proposal_ids projection under the same lock.
            if result["success"]:
                _project_parent_after_child_rollback(data_dir, parent_id, child_proposal_ids)
            else:
                durable_after = _get_job(_read_ledger(data_dir), import_id)
                first_attempt_predelete_refusal = (
                    pending_introduced
                    and rollback_started_from == "committed"
                    and isinstance(durable_after, dict)
                    and durable_after.get("state") == "rollback_failed"
                    and durable_after.get("rollback_retryable") is False
                )
                # A caught mid-delete interruption is durable retryable recovery,
                # not a settled imported batch. A non-retryable refusal on the
                # first attempt happened before delete intent, so undo only the
                # pending projection introduced by this call.
                if first_attempt_predelete_refusal:
                    _restore_parent_after_predelete_rollback_refusal(
                        data_dir,
                        parent_id,
                        import_id,
                        child_proposal_ids,
                    )
                else:
                    recovery_ledger = _read_ledger(data_dir)
                    if _reconcile_parent(recovery_ledger, parent_id, data_dir):
                        _write_ledger(data_dir, recovery_ledger)
            return result

    # Legacy / standalone batch job (no parent review job) — unchanged path.
    return execute_rollback(import_id=import_id, data_dir=data_dir)


# ---------------------------------------------------------------------------
# Preview (read-only)
# ---------------------------------------------------------------------------


def _resolve_source_root(
    parent_id: str, source_root: str | None, data_dir: Path
) -> tuple[Path | None, dict[str, Any] | None]:
    """Resolve + identity-check a source root against the parent review job.

    Returns ``(resolved_root, error_result)``. On success ``error_result`` is
    None and ``resolved_root`` is the validated directory. On failure
    ``resolved_root`` is None and ``error_result`` is a review error dict.
    """
    if source_root is None:
        return None, _err(
            IMPORT_SOURCE_ROOT_UNREADABLE,
            "preview/run require a --source-root locator (or a prior `import rebind`).",
            {"import_id": parent_id},
            retryable=True,
        )
    validation = validate_source_root(source_root)
    if not validation["success"]:
        return None, validation
    resolved = Path(validation["data"]["source_root"])
    actual_identity = validation["data"]["source_root_identity"]

    ledger = _read_ledger(data_dir)
    job = _get_job(ledger, parent_id)
    stored_identity = job.get("source_root_identity", "") if job else ""
    if stored_identity and actual_identity != stored_identity:
        return None, _err(
            IMPORT_SOURCE_ROOT_IDENTITY_MISMATCH,
            "Source root identity does not match the parent review job.",
            {"import_id": parent_id, "expected": stored_identity, "actual": actual_identity},
            retryable=False,
        )
    return resolved, None


def _resolve_attachment_for_preview(
    plan: dict[str, Any], proposal_id: str | None, attachment_id: str
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Resolve ``(source_fact, proposal)`` for an attachment pinned to a proposal.

    Lookup is driven by the persisted immutable ``source_facts`` (never the
    client), so a deselected attachment — one no longer in the proposal's
    selected ``attachments`` list — is still resolvable and previewable. When
    ``proposal_id`` is given the attachment must belong to THAT proposal; an
    attachment owned by a different proposal is a mismatch (returns None). With
    no ``proposal_id`` the attachment is searched across every proposal (legacy
    behaviour).
    """
    proposals = plan.get("proposals", []) or []
    for proposal in proposals:
        if not isinstance(proposal, dict):
            continue
        if proposal_id is not None and proposal.get("proposal_id") != proposal_id:
            continue
        for fact in proposal.get("source_facts") or []:
            if isinstance(fact, dict) and _attachment_id_for_fact(fact) == attachment_id:
                return fact, proposal
        # Pinned to this proposal but the attachment id is not owned here.
        if proposal_id is not None:
            return None
    return None


def preview_attachment(  # noqa: C901
    parent_id: str,
    attachment_id: str,
    data_dir: Path,
    source_root: str | None = None,
    output: str | None = None,
    metadata_output: str | None = None,
    proposal_id: str | None = None,
) -> dict[str, Any]:
    """``import preview``: read-only attachment byte/metadata streaming.

    Pinned to ``import_id`` + ``proposal_id`` + ``attachment_id`` and resolved
    from the persisted plan's immutable source_facts, so even a deselected
    attachment is previewable. Reads only the referenced source file after
    re-validating the expected SHA-256 and size. Never modifies the source hash
    or mtime. ``--source-root`` is a transient locator, checked against the
    recorded ``source_root_identity``.
    """
    invalid_reason = validate_import_id(parent_id, allow_child=False)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    plan = read_review_plan(data_dir, parent_id)
    if plan is None:
        return _err(
            IMPORT_REVIEW_PLAN_MISSING,
            f"No persisted review plan for parent: {parent_id}",
            {"import_id": parent_id},
            retryable=False,
        )

    found = _resolve_attachment_for_preview(plan, proposal_id, attachment_id)
    if found is None:
        return _err(
            IMPORT_PREVIEW_UNAVAILABLE,
            f"Attachment {attachment_id} is not referenced by the review plan"
            f" for proposal {proposal_id!r}.",
            {
                "import_id": parent_id,
                "attachment_id": attachment_id,
                "proposal_id": proposal_id,
            },
            retryable=False,
        )
    fact, proposal = found
    # Resolve the read-only fields from the immutable source fact.
    attachment = {
        "source_sha256": fact.get("content_sha256", ""),
        "source_rel_path": fact.get("source_rel_path", ""),
        "media_type": fact.get("media_type", ""),
        "size_bytes": fact.get("size_bytes", 0),
    }

    root, err = _resolve_source_root(parent_id, source_root, data_dir)
    if err is not None:
        return err
    root = cast(Path, root)

    from tools.ingest.runner import _resolve_confined_source_path

    source_rel = attachment.get("source_rel_path", "")
    source_abs = _resolve_confined_source_path(root, source_rel)
    if source_abs is None or not source_abs.exists():
        return _err(
            IMPORT_PREVIEW_UNAVAILABLE,
            f"Attachment source is missing or escaped the source root: {source_rel}",
            {
                "import_id": parent_id,
                "attachment_id": attachment_id,
                "source_rel_path": source_rel,
                "reason": "missing",
            },
            retryable=False,
        )

    # Read-only: validate expected SHA + size before exposing bytes.
    try:
        data_bytes = source_abs.read_bytes()
        st = source_abs.stat()
    except OSError as exc:
        return _err(
            IMPORT_PREVIEW_UNAVAILABLE,
            f"Cannot read attachment source: {exc}",
            {"attachment_id": attachment_id, "source_rel_path": source_rel},
            retryable=True,
        )

    actual_sha = "sha256:" + hashlib.sha256(data_bytes).hexdigest()
    expected_sha = attachment.get("source_sha256", "")
    if expected_sha and actual_sha != expected_sha:
        return _err(
            IMPORT_PREVIEW_UNAVAILABLE,
            "Attachment source content no longer matches the review plan (stale).",
            {
                "import_id": parent_id,
                "attachment_id": attachment_id,
                "source_rel_path": source_rel,
                "expected": expected_sha,
                "actual": actual_sha,
                "reason": "stale",
            },
            retryable=False,
        )
    expected_size = attachment.get("size_bytes")
    if expected_size is not None and st.st_size != expected_size:
        return _err(
            IMPORT_PREVIEW_UNAVAILABLE,
            "Attachment source size no longer matches the review plan (stale).",
            {
                "import_id": parent_id,
                "attachment_id": attachment_id,
                "source_rel_path": source_rel,
                "expected": expected_size,
                "actual": st.st_size,
                "reason": "stale",
            },
            retryable=False,
        )

    metadata = {
        "schema_version": PREVIEW_SCHEMA_VERSION,
        "parent_id": parent_id,
        "attachment_id": attachment_id,
        "proposal_id": proposal.get("proposal_id", ""),
        "source_rel_path": source_rel,
        "source_sha256": actual_sha,
        "size_bytes": st.st_size,
        "media_type": attachment.get("media_type", ""),
        "available": True,
    }
    if metadata_output:
        Path(metadata_output).write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return _ok({"bytes": data_bytes, "metadata": metadata})


# ---------------------------------------------------------------------------
# Batch run: single active child + idempotent reconciliation
# ---------------------------------------------------------------------------


def _child_id_for_seq(parent_id: str, seq: int) -> str:
    """Monotonic child batch id for a parent + durable sequence number."""
    return f"{parent_id}#batch-{seq}"


def _detect_stale(
    proposals: list[dict[str, Any]], root: Path
) -> tuple[list[dict[str, Any]], list[str]]:
    """Re-hash each selected proposal's sources; partition runnable vs stale.

    Read-only. A proposal is stale if any of its attachments is missing or its
    content/size no longer matches the review plan.
    """
    from tools.ingest.runner import _resolve_confined_source_path

    runnable: list[dict[str, Any]] = []
    stale_ids: list[str] = []
    for proposal in proposals:
        is_stale = False
        for att in proposal.get("attachments", []) or []:
            src = _resolve_confined_source_path(root, att.get("source_rel_path", ""))
            if src is None or not src.exists():
                is_stale = True
                break
            try:
                actual_sha = "sha256:" + hashlib.sha256(src.read_bytes()).hexdigest()
                actual_size = src.stat().st_size
            except OSError:
                is_stale = True
                break
            if actual_sha != att.get("source_sha256") or actual_size != att.get("size_bytes"):
                is_stale = True
                break
        if is_stale:
            stale_ids.append(proposal.get("proposal_id", ""))
        else:
            runnable.append(proposal)
    return runnable, stale_ids


def _detect_duplicate_runnable_targets(
    proposals: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return details of the first duplicate journal/attachment target, else None.

    F1(b) run-time defense: even a legacy or crafted plan must never reach the
    create-only publish with two runnable proposals claiming the same canonical
    target. The first collision found is returned as
    ``{"kind": "journal"|"attachment", "proposal_ids": [first, second]}`` so the
    caller fails closed deterministically before any durable write.
    """
    seen_journal: dict[str, str] = {}
    seen_attachment: dict[str, str] = {}
    for proposal in proposals:
        pid = proposal.get("proposal_id", "")
        journal = proposal.get("journal") or {}
        journal_target = journal.get("target_rel_path", "")
        if isinstance(journal_target, str) and journal_target:
            if journal_target in seen_journal:
                return {
                    "kind": "journal",
                    "proposal_ids": [seen_journal[journal_target], pid],
                }
            seen_journal[journal_target] = pid
        for att in proposal.get("attachments", []) or []:
            if not isinstance(att, dict):
                continue
            att_target = att.get("target_rel_path", "")
            if isinstance(att_target, str) and att_target:
                if att_target in seen_attachment:
                    return {
                        "kind": "attachment",
                        "proposal_ids": [seen_attachment[att_target], pid],
                    }
                seen_attachment[att_target] = pid
    return None


def _capture_time_matches(rederived: Any, stored: Any) -> bool:
    """True iff a re-derived capture_time equals the plan's stored capture_time.

    Compares the immutable EXIF authority fields (``value`` / ``source_tag`` /
    ``timezone_authority``) the scan recorded, normalizing ``None`` / missing /
    empty as equivalent (absent on both sides). None of these are filesystem-
    derived, so they are a stable immutability anchor.
    """
    if not isinstance(stored, dict):
        stored = {}
    if not isinstance(rederived, dict):
        rederived = {}

    def _norm(values: dict[str, Any], key: str) -> Any:
        value = values.get(key)
        return value if value not in (None, "") else ""

    return all(
        _norm(rederived, key) == _norm(stored, key)
        for key in ("value", "source_tag", "timezone_authority")
    )


def _detect_source_facts_drift(proposals: list[dict[str, Any]], root: Path) -> list[str]:
    """Re-derive each selected attachment's immutable source facts from disk and
    compare to the plan's stored ``source_facts``.

    Returns the proposal_ids whose recomputed immutable metadata diverges from
    the plan, or whose source cannot be re-parsed. Read-only on the source.

    The persisted plan's source facts are an anchor of immutability, but they
    were originally derived FROM the plan and re-hashed self-referentially at
    confirm time. The run path re-derives them from the actual source bytes
    (reusing the adapter's EXIF/metadata path) so a plan edited after the fact —
    a tampered capture time plus a coherently recomputed ``metadata_hash`` —
    fails closed before any journal/attachment is published.
    """
    from tools.ingest.adapters.photo_timeline import rederive_source_facts
    from tools.ingest.runner import _resolve_confined_source_path

    drifted: list[str] = []
    for proposal in proposals:
        facts_by_sha: dict[str, dict[str, Any]] = {}
        for facts in proposal.get("source_facts") or []:
            if isinstance(facts, dict):
                content_sha = facts.get("content_sha256")
                if isinstance(content_sha, str):
                    facts_by_sha[content_sha] = facts
        is_drift = False
        for att in proposal.get("attachments", []) or []:
            if not isinstance(att, dict):
                continue
            src = _resolve_confined_source_path(root, att.get("source_rel_path", ""))
            if src is None or not src.exists():
                is_drift = True
                break
            rederived = rederive_source_facts(src)
            if rederived is None:
                # Unsupported / unreadable source: fail closed the same way.
                is_drift = True
                break
            content_sha = rederived.get("content_sha256")
            bound = facts_by_sha.get(content_sha) if isinstance(content_sha, str) else None
            if not isinstance(bound, dict):
                is_drift = True
                break
            if rederived.get("metadata_hash") != bound.get("metadata_hash"):
                is_drift = True
                break
            if not _capture_time_matches(rederived.get("capture_time"), bound.get("capture_time")):
                is_drift = True
                break
        if is_drift:
            drifted.append(proposal.get("proposal_id", ""))
    return drifted


# Bounded chunk size for streaming attachment/journal bytes into staging. The
# copy never loads a whole file into memory: bytes flow read->hash->write in
# fixed-size chunks, so even a very large source is published incrementally.
_STREAM_CHUNK_SIZE = 64 * 1024
_PUBLICATION_PROTOCOL = "hardlink_manifest_v1"
_PUBLICATION_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar(
    "life_index_import_publication_context", default=None
)


def _drain_source_to_staging(
    src_fp: Any,
    dst_fp: Any,
    expected_sha: str,
    expected_size: int,
    chunk_size: int = _STREAM_CHUNK_SIZE,
) -> tuple[bool, str]:
    """Stream ``src_fp`` into ``dst_fp`` in bounded chunks while hashing.

    Hashes and counts bytes as they flow, then flushes + fsyncs the staging
    file. Returns ``(ok, actual_sha_or_reason)``. A source whose streamed
    content/size diverges from the expected values (mutation, truncation, or
    deletion during the copy) yields ``(False, reason)`` so the caller publishes
    nothing. Never writes to the source.
    """
    hasher = hashlib.sha256()
    written = 0
    try:
        while True:
            chunk = src_fp.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            written += len(chunk)
            dst_fp.write(chunk)
        dst_fp.flush()
        try:
            os.fsync(dst_fp.fileno())
        except OSError:
            pass
    except OSError as exc:
        return False, f"unreadable:{exc}"
    actual_sha = "sha256:" + hasher.hexdigest()
    if actual_sha != expected_sha:
        return False, "sha_mismatch"
    if written != expected_size:
        return False, "size_mismatch"
    return True, actual_sha


def _stream_to_staging(
    source_abs: Path,
    staging_abs: Path,
    expected_sha: str,
    expected_size: int,
    chunk_size: int = _STREAM_CHUNK_SIZE,
) -> tuple[bool, str]:
    """Open source + staging and stream bounded chunks into ``staging_abs``."""
    try:
        with open(source_abs, "rb") as src, open(staging_abs, "wb") as dst:
            return _drain_source_to_staging(src, dst, expected_sha, expected_size, chunk_size)
    except OSError as exc:
        return False, f"unreadable:{exc}"


def _file_identity(path: Path) -> tuple[int, int]:
    st = path.stat()
    return st.st_dev, st.st_ino


def _publication_staging_rel_path(child_id: str, kind: str, target_rel_path: str) -> str:
    digest = hashlib.sha256(f"{kind}\0{target_rel_path}".encode("utf-8")).hexdigest()[:24]
    return f".life-index/import-jobs/{child_id}/publication-staging/" f"{kind}-{digest}.tmp"


@contextmanager
def _tracked_publication(
    *,
    child_id: str,
    data_dir: Path,
    rollback_abs: Path,
    manifest: dict[str, Any],
    kind: str,
    target_rel_path: str,
) -> Iterator[None]:
    """Provide durable pre-publish evidence to the existing publish helpers."""
    context = {
        "child_id": child_id,
        "data_dir": data_dir,
        "rollback_abs": rollback_abs,
        "manifest": manifest,
        "kind": kind,
        "target_rel_path": target_rel_path,
        "staging_rel_path": _publication_staging_rel_path(child_id, kind, target_rel_path),
    }
    token = _PUBLICATION_CONTEXT.set(context)
    try:
        yield
    finally:
        _PUBLICATION_CONTEXT.reset(token)


def _record_prepared_publication(staging_abs: Path) -> dict[str, Any]:
    """Persist target facts + staged-inode ownership before final publication."""
    from tools.ingest.runner import _file_sha256, _write_manifest

    context = _PUBLICATION_CONTEXT.get()
    if context is None:
        raise RuntimeError("tracked publication context is missing")
    device, inode = _file_identity(staging_abs)
    entry = {
        "kind": context["kind"],
        "rel_path": context["target_rel_path"],
        "sha256_after": "sha256:" + _file_sha256(staging_abs),
        "size_bytes": staging_abs.stat().st_size,
        "created_by_import": True,
        "publication_state": "prepared",
        "ownership_proof": {
            "method": "hardlink_identity",
            "staging_rel_path": context["staging_rel_path"],
            "device": device,
            "inode": inode,
        },
    }
    context["manifest"]["created_files"].append(entry)
    _write_manifest(context["rollback_abs"], context["manifest"])
    return entry


def _record_published_publication(entry: dict[str, Any]) -> None:
    """Durably mark a prepared inode as published before staging is unlinked."""
    from tools.ingest.runner import _write_manifest

    context = _PUBLICATION_CONTEXT.get()
    if context is None:
        raise RuntimeError("tracked publication context is missing")
    entry["publication_state"] = "published"
    _write_manifest(context["rollback_abs"], context["manifest"])


def _publish_create_only(staging_abs: Path, target_abs: Path) -> None:
    """Atomically publish a staged file via a create-only hard link.

    The hard link fails (``FileExistsError``) if the final path already exists,
    so a transaction never overwrites an existing target. The staged bytes and
    the final path share one inode on the same filesystem; the caller unlinks
    the staging name afterwards. Any other ``OSError`` is raised so the caller
    can compensate and fail closed rather than fall back to a clobbering
    rename/replace. Works on POSIX and Windows.
    """
    target_abs.parent.mkdir(parents=True, exist_ok=True)
    staged_identity = _file_identity(staging_abs)
    os.link(staging_abs, target_abs)
    if _file_identity(target_abs) != staged_identity:
        # Another writer raced the publication; do not trust the link.
        raise OSError(f"publication identity changed: {target_abs}")


def _unique_staging(target_abs: Path) -> Path:
    """Allocate a unique same-filesystem staging path beside ``target_abs``."""
    fd, staging_str = tempfile.mkstemp(
        dir=str(target_abs.parent),
        prefix=f".{target_abs.name}.staging-",
        suffix=".tmp",
    )
    os.close(fd)
    return Path(staging_str)


def _stream_copy(
    source_abs: Path,
    target_abs: Path,
    expected_sha: str,
    expected_size: int,
    chunk_size: int = _STREAM_CHUNK_SIZE,
) -> tuple[bool, str]:
    """Read-only stream -> unique same-filesystem staging -> create-only publish.

    Returns ``(ok, actual_sha_or_reason)``. Never writes to the source; the
    final attachment is published (create-only) only when the streamed SHA/size
    match the review plan. Staging is removed on every path (success, mismatch,
    collision, and publish failure), so a mutated/deleted/colliding source
    leaves no final artifact and no staging leftover. Source hash and mtime
    stay unchanged.
    """
    target_abs.parent.mkdir(parents=True, exist_ok=True)
    context = _PUBLICATION_CONTEXT.get()
    staging_abs: Path | None
    if context is None:
        staging_abs = _unique_staging(target_abs)
    else:
        staging_abs = _resolve_confined_job_path(context["data_dir"], context["staging_rel_path"])
        if staging_abs is None:
            return False, "staging_path_not_confined"
        staging_abs.parent.mkdir(parents=True, exist_ok=True)
        if staging_abs.exists():
            return False, "staging_exists"
        staging_abs.touch(exist_ok=False)
    try:
        ok, info = _stream_to_staging(
            source_abs, staging_abs, expected_sha, expected_size, chunk_size
        )
        if not ok:
            return False, info
        entry = _record_prepared_publication(staging_abs) if context else None
        try:
            _publish_create_only(staging_abs, target_abs)
        except FileExistsError:
            return False, "target_exists"
        except OSError as exc:
            return False, f"publish_failed:{exc}"
        if entry is not None:
            _record_published_publication(entry)
        return True, info
    finally:
        if staging_abs.exists():
            try:
                staging_abs.unlink()
            except OSError:
                pass
        if context is not None:
            try:
                staging_abs.parent.rmdir()
            except OSError:
                pass


def _publish_text_create_only(target_abs: Path, text: str) -> tuple[bool, str]:
    """Stage UTF-8 text + fsync, then create-only publish; never overwrite.

    Used for canonical journal publication: the journal bytes are staged on the
    same filesystem, fsynced, then hard-linked into place only when the target
    does not already exist. Staging is removed on every path.
    """
    target_abs.parent.mkdir(parents=True, exist_ok=True)
    context = _PUBLICATION_CONTEXT.get()
    staging_abs: Path | None
    if context is None:
        staging_abs = _unique_staging(target_abs)
    else:
        staging_abs = _resolve_confined_job_path(context["data_dir"], context["staging_rel_path"])
        if staging_abs is None:
            return False, "staging_path_not_confined"
        staging_abs.parent.mkdir(parents=True, exist_ok=True)
        if staging_abs.exists():
            return False, "staging_exists"
        staging_abs.touch(exist_ok=False)
    try:
        with open(staging_abs, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        entry = _record_prepared_publication(staging_abs) if context else None
        try:
            _publish_create_only(staging_abs, target_abs)
        except FileExistsError:
            return False, "target_exists"
        except OSError as exc:
            return False, f"publish_failed:{exc}"
        if entry is not None:
            _record_published_publication(entry)
        return True, ""
    finally:
        if staging_abs.exists():
            try:
                staging_abs.unlink()
            except OSError:
                pass
        if context is not None:
            try:
                staging_abs.parent.rmdir()
            except OSError:
                pass


def _journal_relative_path(journal_rel: str, att_rel: str) -> str:
    """Attachment path relative to the journal file (POSIX, OS-independent).

    Both inputs are data-dir-relative POSIX paths. For the canonical layout a
    journal at ``Journals/YYYY/MM/...`` references an attachment at
    ``attachments/YYYY/MM/...`` as ``../../../attachments/...``.
    """
    return posixpath.relpath(att_rel, start=posixpath.dirname(journal_rel))


def _canonical_attachment_entry(att: dict[str, Any], journal_rel: str) -> dict[str, Any]:
    """Build the canonical stored attachment object for journal frontmatter.

    Matches ``tools/write_journal/attachments.process_attachments`` exactly:
    ``{filename, rel_path, description, original_name, auto_detected,
    content_type, size}`` where ``rel_path`` is journal-relative. Source SHA /
    provenance live only in the import plan / child manifest, never in journal
    frontmatter. The source is never sent through content auto-detection.
    """
    att_rel = att.get("target_rel_path", "")
    return {
        "filename": posixpath.basename(att_rel),
        "rel_path": _journal_relative_path(journal_rel, att_rel),
        "description": "",
        "original_name": posixpath.basename(att.get("source_rel_path", "") or att_rel),
        "auto_detected": False,
        "content_type": att.get("media_type", ""),
        "size": att.get("size_bytes"),
    }


def _validate_committed_manifest(
    data_dir: Path,
    child_id: str,
    parent_id: str,
    manifest: dict[str, Any] | None,
) -> tuple[bool, str]:
    """Validate a committed rollback manifest before trusting it as the commit fact.

    Confines every created-file path under ``data_dir`` and verifies each
    artifact against its recorded hash/size, and checks schema / state /
    import-id / parent linkage. Returns ``(valid, reason)``. A child ledger
    that claims committed but has a missing, invalid, non-committed,
    wrong-parent, or wrong-import manifest fails closed here; it is never used
    to project imported.
    """
    from tools.ingest.runner import _file_sha256, _resolve_confined_file_path

    if not isinstance(manifest, dict):
        return False, "manifest_missing"
    if manifest.get("schema_version") != ROLLBACK_MANIFEST_SCHEMA_VERSION:
        return False, "schema_mismatch"
    if manifest.get("state") != "committed":
        return False, "manifest_not_committed"
    if manifest.get("import_id") != child_id:
        return False, "wrong_import_id"
    if manifest.get("parent_review_job_id") != parent_id:
        return False, "wrong_parent"
    created = manifest.get("created_files")
    if not isinstance(created, list):
        return False, "no_created_files"
    for entry in created:
        if not isinstance(entry, dict) or not entry.get("created_by_import", False):
            continue
        rel = entry.get("rel_path")
        confined = _resolve_confined_file_path(data_dir, cast(str, rel))
        if confined is None:
            return False, f"unconfined:{rel}"
        if not confined.exists():
            return False, f"missing:{rel}"
        if entry.get("sha256_after") != "sha256:" + _file_sha256(confined):
            return False, f"hash_mismatch:{rel}"
        expected_size = entry.get("size_bytes")
        if expected_size is not None and confined.stat().st_size != expected_size:
            return False, f"size_mismatch:{rel}"
        proof = entry.get("ownership_proof")
        if proof is not None:
            if (
                not isinstance(proof, dict)
                or proof.get("method") != "hardlink_identity"
                or not isinstance(proof.get("device"), int)
                or not isinstance(proof.get("inode"), int)
                or _file_identity(confined) != (proof.get("device"), proof.get("inode"))
            ):
                return False, f"ownership_mismatch:{rel}"
    return True, ""


def _validate_rolled_back_manifest(
    data_dir: Path,
    child_id: str,
    parent_id: str,
    manifest: dict[str, Any] | None,
) -> tuple[bool, str]:
    """Validate durable rollback completion before restoring the parent.

    The manifest is the first success authority written after all unlinks. Trust
    it across the following ledger-write crash window only when linkage and
    confinement are valid and every owned target/staging path is absent.
    """
    from tools.ingest.runner import _resolve_confined_file_path

    if not isinstance(manifest, dict):
        return False, "manifest_missing"
    if manifest.get("schema_version") != ROLLBACK_MANIFEST_SCHEMA_VERSION:
        return False, "schema_mismatch"
    if manifest.get("state") != "rolled_back":
        return False, "manifest_not_rolled_back"
    if manifest.get("import_id") != child_id:
        return False, "wrong_import_id"
    if manifest.get("parent_review_job_id") != parent_id:
        return False, "wrong_parent"
    created = manifest.get("created_files")
    if not isinstance(created, list):
        return False, "no_created_files"
    for entry in created:
        if not isinstance(entry, dict) or not entry.get("created_by_import", False):
            continue
        rel = entry.get("rel_path")
        if not isinstance(rel, str):
            return False, "invalid_rel_path"
        target = _resolve_confined_file_path(data_dir, rel)
        if target is None:
            return False, f"unconfined:{rel}"
        try:
            if target.exists():
                return False, f"target_remaining:{rel}"
        except OSError:
            return False, f"target_unreadable:{rel}"
        proof = entry.get("ownership_proof")
        if proof is None:
            continue
        if not isinstance(proof, dict):
            return False, f"invalid_ownership:{rel}"
        staging_rel = proof.get("staging_rel_path")
        if not isinstance(staging_rel, str):
            return False, f"invalid_staging_path:{rel}"
        staging = _resolve_confined_file_path(data_dir, staging_rel)
        if staging is None:
            return False, f"unconfined_staging:{rel}"
        try:
            if staging.exists():
                return False, f"staging_remaining:{rel}"
        except OSError:
            return False, f"staging_unreadable:{rel}"
    return True, ""


def _reload_durable_child(ledger: dict[str, Any], data_dir: Path, child_id: str) -> None:
    """Merge the durable child transition written by ``execute_rollback``.

    ``execute_rollback`` reads and persists its own ledger snapshot, so the
    caller's in-memory *ledger* is left stale for that child once compensation
    runs. Reload the child's durable ``state`` / ``updated_at`` into *ledger*
    so a subsequent ``_write_ledger`` by the caller preserves the durable
    transition (``rolled_back`` / ``rollback_failed``) instead of overwriting
    it with the stale pre-compensation state. The persisted write stays the
    single authority; nothing here is re-derived.
    """
    durable = _get_job(_read_ledger(data_dir), child_id)
    child = ledger.get("jobs", {}).get(child_id)
    if isinstance(durable, dict) and isinstance(child, dict):
        child["state"] = durable.get("state", child.get("state"))
        if "rollback_retryable" in durable:
            child["rollback_retryable"] = durable["rollback_retryable"]
        if "updated_at" in durable:
            child["updated_at"] = durable["updated_at"]


def _reconcile_parent(ledger: dict[str, Any], parent_id: str, data_dir: Path) -> bool:
    """Idempotently reconcile a parent's active child across crash windows.

    Returns True iff the parent projection changed; callers persist only then,
    so repeated status/run/rollback converge without rewriting unchanged state.
    The caller holds the per-parent lock.

    Crash windows handled:

    - No child job and no durable created evidence -> restore the exact child
      ``proposal_ids`` to confirmed and clear the active child.
    - A valid committed rollback manifest is the durable commit fact: if the
      child ledger projection was interrupted, reconcile the child to committed
      and project its proposals to imported.
    - A child ledger that claims committed but has a missing/invalid/
      non-committed/wrong-parent/wrong-import manifest fails closed
      (``recovery_required``); it never projects imported.
    - running / partially_committed / failed with created evidence ->
      checksum-guarded compensation; restore confirmed only on complete
      compensation, else retain batching + ``recovery_required``.
    - running with no evidence is ambiguous (possible live writer) ->
      ``recovery_required``, retain the active child.
    """
    from tools.ingest.runner import _read_rollback_manifest, execute_rollback

    jobs = ledger.get("jobs", {})
    job = jobs.get(parent_id)
    if not isinstance(job, dict) or job.get("kind") != "review":
        return False
    # Discriminate BEFORE any path is derived or the jobs dict is indexed by the
    # stored value: a corrupted/hostile stored ``active_child_id`` must never be
    # silently repaired, never have a locator derived from it, and never crash
    # the reader (an unhashable value reaches ``jobs.get`` below). Return no
    # change so callers persist nothing; the read path projects recovery and the
    # mutation paths fail closed directly from the classifier. Legitimate
    # crash-window convergence for a VALID authority is unchanged below.
    if _child_authority_status(jobs, parent_id, job) == "invalid":
        return False
    child_id = job.get("active_child_id")
    if not child_id:
        # A manual rollback can crash after durable rollback intent but before
        # its parent was projected. Recover the newest explicitly retryable
        # child instead of leaving a partially deleted batch looking imported.
        # Every ``candidate_id`` here is already a closed-lexical import id: a
        # hostile durable key is rejected by the ``_read_ledger`` job-key gate
        # before this scan runs, so it can never be promoted to ``child_id``.
        retryable_rollbacks: list[tuple[str, dict[str, Any]]] = []
        for candidate_id, candidate in jobs.items():
            if (
                not isinstance(candidate_id, str)
                or not isinstance(candidate, dict)
                or candidate.get("kind") != "batch"
                or candidate.get("parent_review_job_id") != parent_id
            ):
                continue
            candidate_state = candidate.get("state")
            ledger_retryable = (
                candidate_state in ("rollback_in_progress", "rollback_failed")
                and candidate.get("rollback_retryable") is True
            )
            candidate_manifest = _read_rollback_manifest(data_dir, candidate_id)
            manifest_first_intent = (
                candidate_state == "committed"
                and isinstance(candidate_manifest, dict)
                and _rollback_manifest_structurally_linked(
                    candidate_manifest, parent_id, candidate_id
                )
                and candidate_manifest.get("state") in ("rollback_in_progress", "rollback_failed")
                and candidate_manifest.get("rollback_retryable") is True
            )
            if ledger_retryable or manifest_first_intent:
                retryable_rollbacks.append((candidate_id, candidate))
        if not retryable_rollbacks:
            # Already settled (no active child): a pure no-op for convergence.
            return False
        child_id, _ = max(
            retryable_rollbacks,
            key=lambda item: (str(item[1].get("updated_at", "")), item[0]),
        )

    proposal_states = dict(job.get("proposal_states", {}) or {})
    child_job = jobs.get(child_id)
    child_manifest = _read_rollback_manifest(data_dir, child_id)
    child_state = child_job.get("state") if isinstance(child_job, dict) else None

    # The exact membership this child batch touched lives on the child job
    # (``proposal_ids``); only fall back to the parent's recorded selection for
    # legacy/seeded children that predate the mapping.
    selected = (
        (child_job.get("proposal_ids") if isinstance(child_job, dict) else None)
        or job.get("selected_proposal_ids")
        or []
    )
    has_evidence = bool(
        isinstance(child_manifest, dict)
        and isinstance(child_manifest.get("created_files"), list)
        and child_manifest["created_files"]
    )

    def restore_confirmed() -> None:
        # Any selected proposal this batch touched (batching or already
        # imported) goes back to confirmed so the user can re-run after a
        # rollback or a crashed/interrupted child.
        for pid in selected:
            if proposal_states.get(pid) in (STATE_BATCHING, STATE_IMPORTED):
                proposal_states[pid] = STATE_CONFIRMED

    def project_imported() -> None:
        for pid in selected:
            proposal_states[pid] = STATE_IMPORTED

    def project_rollback_recovery() -> None:
        for pid in selected:
            if proposal_states.get(pid) == STATE_IMPORTED:
                proposal_states[pid] = STATE_BATCHING

    def apply(
        *,
        active_child_id: str | None,
        recovery_required: bool,
        clear_rollback_origin: bool = False,
    ) -> bool:
        visible_changed = False
        internal_changed = False
        if job.get("proposal_states") != proposal_states:
            job["proposal_states"] = proposal_states
            visible_changed = True
        if job.get("active_child_id") != active_child_id:
            job["active_child_id"] = active_child_id
            visible_changed = True
        if bool(job.get("recovery_required", False)) != recovery_required:
            job["recovery_required"] = recovery_required
            visible_changed = True
        if clear_rollback_origin and "rollback_started_from" in job:
            job.pop("rollback_started_from", None)
            internal_changed = True
        if visible_changed:
            # A child commit/rollback/failure that moves a queue-visible field
            # (proposal states / active child / recovery) is exactly one atomic
            # parent-visible change -> one token bump. ``updated_at`` alone never
            # bumps (it is not in the authoritative projection).
            _bump_queue(job)
        if visible_changed or internal_changed:
            job["updated_at"] = _now_iso()
        return visible_changed or internal_changed

    # -1. Intent is written manifest-first and ledger-second before unlink. A
    #     restart between those durable writes carries the correctly linked
    #     manifest intent into the child ledger; no deletion is inferred here.
    if (
        child_state == "committed"
        and isinstance(child_manifest, dict)
        and _rollback_manifest_structurally_linked(child_manifest, parent_id, child_id)
        and child_manifest.get("state") in ("rollback_in_progress", "rollback_failed")
        and child_manifest.get("rollback_retryable") is True
    ):
        if isinstance(child_job, dict):
            child_job["state"] = child_manifest["state"]
            child_job["rollback_retryable"] = True
            child_job["updated_at"] = _now_iso()
        project_rollback_recovery()
        return apply(active_child_id=child_id, recovery_required=True)

    # 0. The rollback manifest is the first durable success fact after every
    #    unlink. If the process stopped before the child-ledger projection, carry
    #    that validated truth forward and restore the parent exactly once.
    if isinstance(child_manifest, dict) and child_manifest.get("state") == "rolled_back":
        valid, _reason = _validate_rolled_back_manifest(
            data_dir, child_id, parent_id, child_manifest
        )
        if valid:
            if isinstance(child_job, dict):
                child_job["state"] = "rolled_back"
                child_job["rollback_retryable"] = False
                child_job["updated_at"] = _now_iso()
            restore_confirmed()
            return apply(
                active_child_id=None,
                recovery_required=False,
                clear_rollback_origin=True,
            )
        project_rollback_recovery()
        return apply(active_child_id=child_id, recovery_required=True)

    # 1. A valid committed manifest is the durable commit fact. This covers a
    #    child whose ledger projection was interrupted (manifest committed, but
    #    the child/parent ledger writes did not complete): trust the manifest,
    #    reconcile the child to committed, and project imported. A child that
    #    claims committed but has a missing/invalid/non-committed/wrong-linkage
    #    manifest fails closed here and never projects imported.
    if (
        isinstance(child_manifest, dict) and child_manifest.get("state") == "committed"
    ) or child_state == "committed":
        valid, _reason = _validate_committed_manifest(data_dir, child_id, parent_id, child_manifest)
        if valid:
            if isinstance(child_job, dict) and child_state != "committed":
                child_job["state"] = "committed"
                child_job["updated_at"] = _now_iso()
            project_imported()
            return apply(
                active_child_id=None,
                recovery_required=False,
                clear_rollback_origin=True,
            )
        return apply(active_child_id=child_id, recovery_required=True)

    # 2. Child rolled back -> restore confirmed.
    if child_state == "rolled_back":
        restore_confirmed()
        return apply(
            active_child_id=None,
            recovery_required=False,
            clear_rollback_origin=True,
        )

    # 2b. A first-attempt non-retryable refusal happened before delete intent.
    #     The internal parent origin is trustworthy only when the linked child
    #     and manifest durable facts agree on that refusal.
    if (
        child_state == "rollback_failed"
        and isinstance(child_job, dict)
        and child_job.get("rollback_retryable") is False
        and job.get("rollback_started_from") == "committed"
        and isinstance(child_manifest, dict)
        and _rollback_manifest_structurally_linked(child_manifest, parent_id, child_id)
        and child_manifest.get("state") == "rollback_failed"
        and child_manifest.get("rollback_retryable") is False
    ):
        project_imported()
        return apply(
            active_child_id=None,
            recovery_required=False,
            clear_rollback_origin=True,
        )

    # 2c. Rollback intent/failure is durable recovery truth. Keep the exact
    #     membership non-imported, retain the active child, and expose recovery
    #     until an explicit checksum-guarded retry reaches ``rolled_back``.
    if child_state in ("rollback_in_progress", "rollback_failed"):
        project_rollback_recovery()
        return apply(active_child_id=child_id, recovery_required=True)

    # 3. Our write-failure states, or a crashed running child that left created
    #    evidence -> checksum-guarded compensation of only this child's files.
    #    Restore confirmed only on complete compensation; a prior compensation
    #    that already failed (manifest rolled back_failed) stays fail-closed
    #    without re-attempting.
    if child_state in ("partially_committed", "failed") or (
        child_state == "running" and has_evidence
    ):
        if has_evidence:
            manifest_state = (
                child_manifest.get("state") if isinstance(child_manifest, dict) else None
            )
            if manifest_state == "rollback_failed":
                return apply(active_child_id=child_id, recovery_required=True)
            comp = execute_rollback(import_id=child_id, data_dir=data_dir)
            # ``execute_rollback`` persisted the durable child transition
            # (rolled_back / rollback_failed) on its OWN fresh ledger read, so
            # our in-memory *ledger* snapshot is now stale for this child.
            # Reload that durable child state before the caller persists the
            # parent projection -- otherwise the caller's ``_write_ledger``
            # would clobber the durable transition and re-diverge the child
            # job (e.g. stuck at partially_committed) from its separately-
            # written rollback manifest (rolled_back). The durable write stays
            # the single authority; we only carry its truth forward.
            _reload_durable_child(ledger, data_dir, child_id)
            if comp["success"]:
                restore_confirmed()
                return apply(
                    active_child_id=None,
                    recovery_required=False,
                    clear_rollback_origin=True,
                )
            return apply(active_child_id=child_id, recovery_required=True)
        restore_confirmed()
        return apply(
            active_child_id=None,
            recovery_required=False,
            clear_rollback_origin=True,
        )

    # 4. running with no evidence is ambiguous (possible live writer): fail
    #    closed and retain the active child rather than auto-clearing.
    if child_state == "running":
        return apply(active_child_id=child_id, recovery_required=True)

    # 5. No child job / unknown settled state -> restore confirmed + clear.
    restore_confirmed()
    return apply(
        active_child_id=None,
        recovery_required=False,
        clear_rollback_origin=True,
    )


def _execute_child_batch(  # noqa: C901
    child_id: str,
    parent_id: str,
    proposals: list[dict[str, Any]],
    data_dir: Path,
    root: Path,
    ledger: dict[str, Any],
) -> dict[str, Any]:
    """Create the child batch job and durably write canonical journals + bytes.

    Reuses the same ledger / manifest / fingerprint authority as the legacy
    run path. Journals are canonical (``format_journal_content``); attachments
    are TOCTOU-copied via create-only staging + atomic publish.
    """
    from tools.ingest.runner import (
        _resolve_confined_file_path,
        _resolve_confined_job_path,
        _resolve_confined_source_path,
        _write_manifest,
    )

    now = _now_iso()
    rollback_rel = f".life-index/import-jobs/{child_id}/rollback-manifest.json"
    # Prove the child manifest path resolves inside the data directory BEFORE the
    # child ledger reservation, manifest init, or any staging write: a planted
    # link at the minted child path must fail closed with no reservation and no
    # outside write. The resolved path is reused for all manifest I/O below.
    rollback_abs = _resolve_confined_job_path(data_dir, rollback_rel)
    if rollback_abs is None:
        return _err(
            "IMPORT_WRITE_FAILURE",
            "Child batch job path is not confined to the data directory.",
            {"reason": "job_path_not_confined", "child_id": child_id, "parent_id": parent_id},
            retryable=False,
        )
    proposal_ids = [p.get("proposal_id", "") for p in proposals]
    jobs = ledger.setdefault("jobs", {})
    jobs[child_id] = {
        "kind": "batch",
        "parent_review_job_id": parent_id,
        "publication_protocol": _PUBLICATION_PROTOCOL,
        "state": "running",
        "rollback_manifest_rel_path": rollback_rel,
        # Exact batch membership so later rollback/reconciliation projects from
        # what THIS child touched, never the parent's last selection.
        "proposal_ids": proposal_ids,
        # Creation timestamp so parent status can surface durable batch history
        # ordered oldest-first (legacy child entries predate this field and fall
        # back to updated_at in the projection).
        "created_at": now,
        "updated_at": now,
    }
    _write_ledger(data_dir, ledger)

    rollback_abs.parent.mkdir(parents=True, exist_ok=True)
    created_files: list[dict[str, Any]] = []
    manifest: dict[str, Any] = {
        "schema_version": ROLLBACK_MANIFEST_SCHEMA_VERSION,
        "import_id": child_id,
        "parent_review_job_id": parent_id,
        "created_at": now,
        "state": "running",
        "publication_protocol": _PUBLICATION_PROTOCOL,
        "created_files": created_files,
        "preexisting_files": [],
        "errors": [],
    }
    _write_manifest(rollback_abs, manifest)

    write_error: str | None = None
    try:
        for proposal in proposals:
            journal = proposal.get("journal", {})
            journal_rel = journal.get("target_rel_path", "")
            journal_abs = _resolve_confined_file_path(data_dir, journal_rel)
            if journal_abs is None:
                raise RuntimeError(f"Unsafe journal target: {journal_rel}")

            # Publish attachments first via bounded streaming + create-only
            # publish; the journal references FINAL canonical attachment
            # objects. A mutated/deleted/colliding source raises and triggers
            # manifest-guarded compensation so no half-product survives. The
            # copy-time SHA/size verification is the second TOCTOU gate
            # (confirm-time precheck is ``_detect_stale``).
            published: list[dict[str, Any]] = []
            for att in proposal.get("attachments", []) or []:
                att_rel = att["target_rel_path"]
                att_abs = _resolve_confined_file_path(data_dir, att_rel)
                if att_abs is None:
                    raise RuntimeError(f"Unsafe attachment target: {att_rel}")
                src_abs = _resolve_confined_source_path(root, att.get("source_rel_path", ""))
                if src_abs is None or not src_abs.exists():
                    raise RuntimeError(f"Attachment source missing: {att.get('source_rel_path')}")
                with _tracked_publication(
                    child_id=child_id,
                    data_dir=data_dir,
                    rollback_abs=rollback_abs,
                    manifest=manifest,
                    kind="attachment",
                    target_rel_path=att_rel,
                ):
                    ok_copy, info = _stream_copy(
                        src_abs, att_abs, att["source_sha256"], att["size_bytes"]
                    )
                if not ok_copy:
                    raise RuntimeError(f"stream copy failed for {att_rel}: {info}")
                published.append(_canonical_attachment_entry(att, journal_rel))

            # Canonical journal: staged bytes -> create-only publish (never
            # overwrite an existing target). Attachments are the SSOT using the
            # canonical stored schema; no source SHA/provenance in frontmatter.
            # One durable entry id is generated for this journal's publication;
            # a recovery that recognizes an already-published file keeps the id
            # stored in it instead.
            journal_data = {
                "schema_version": SCHEMA_VERSION,
                "id": new_entry_id(),
                "title": journal.get("title", ""),
                "date": journal.get("date", ""),
                # Use the confirmed proposal journal's authoritative topic
                # (adapter default "life" or a VALID_TOPICS value validated on
                # edit) verbatim — never a silent hardcoded fallback.
                "topic": journal["topic"],
                "tags": journal.get("tags", ["imported", "photo"]),
                "attachments": published,
                "content": journal.get("content", ""),
            }
            journal_text = format_journal_content(journal_data)
            with _tracked_publication(
                child_id=child_id,
                data_dir=data_dir,
                rollback_abs=rollback_abs,
                manifest=manifest,
                kind="journal",
                target_rel_path=journal_rel,
            ):
                ok_j, j_info = _publish_text_create_only(journal_abs, journal_text)
            if not ok_j:
                raise RuntimeError(f"journal publish failed for {journal_rel}: {j_info}")
    except (OSError, RuntimeError) as exc:
        write_error = str(exc)

    now = _now_iso()
    journal_count = sum(1 for f in created_files if f["kind"] == "journal")
    attachment_count = sum(1 for f in created_files if f["kind"] == "attachment")

    if write_error is not None:
        if created_files:
            manifest["state"] = "partially_committed"
            manifest["errors"] = [write_error]
            _write_manifest(rollback_abs, manifest)
            jobs[child_id]["state"] = "partially_committed"
            jobs[child_id]["updated_at"] = now
            _write_ledger(data_dir, ledger)
            return _err(
                "IMPORT_WRITE_FAILURE",
                f"Child batch partially committed then failed: {write_error}",
                {
                    "child_id": child_id,
                    "parent_id": parent_id,
                    "created_journal_count": journal_count,
                    "created_attachment_count": attachment_count,
                },
                retryable=True,
            )
        manifest["state"] = "failed"
        manifest["errors"] = [write_error]
        _write_manifest(rollback_abs, manifest)
        jobs[child_id]["state"] = "failed"
        jobs[child_id]["updated_at"] = now
        _write_ledger(data_dir, ledger)
        return _err(
            "IMPORT_WRITE_FAILURE",
            f"Child batch failed before any file was created: {write_error}",
            {"child_id": child_id, "parent_id": parent_id},
            retryable=True,
        )

    manifest["state"] = "committed"
    _write_manifest(rollback_abs, manifest)
    jobs[child_id]["state"] = "committed"
    jobs[child_id]["updated_at"] = now
    _write_ledger(data_dir, ledger)
    return _ok(
        {
            "schema_version": RUN_SCHEMA_VERSION,
            "import_id": child_id,
            "parent_id": parent_id,
            "kind": "batch",
            "state": "committed",
            "created_journal_count": journal_count,
            "created_attachment_count": attachment_count,
            "rollback_manifest_rel_path": rollback_rel,
            "post_run_actions": {"index_rebuild_recommended": True},
        }
    )


@_ledger_serialized
def run_batch(  # noqa: C901
    parent_id: str, data_dir: Path, source_root: str | None = None
) -> dict[str, Any]:
    """``import run --import-id``: single-active-child batch run.

    Per-parent locked. Reconciles any prior active child, enforces a single
    active child, re-hashes sources (stale detection), transitions selected
    ``confirmed`` proposals to ``batching`` (durable), then creates the child
    batch job. Idempotent reconciliation covers the four crash windows.
    """
    invalid_reason = validate_import_id(parent_id, allow_child=False)
    if invalid_reason is not None:
        return import_id_invalid(invalid_reason)

    # Prove the parent review area resolves inside the data directory BEFORE the
    # per-parent lock is taken (the lock file lives there): a planted link at the
    # parent job path must fail closed with no outside lock, reservation, or
    # child batch write.
    if _resolve_confined_job_path(data_dir, _review_plan_rel_path(parent_id)) is None:
        return _err(
            "IMPORT_WRITE_FAILURE",
            "Review job path is not confined to the data directory.",
            {"reason": "review_path_not_confined", "import_id": parent_id},
            retryable=False,
        )

    lock = FileLock(_review_lock_path(data_dir, parent_id), timeout=30.0)
    with lock:
        ledger = _read_ledger(data_dir)
        job = _get_job(ledger, parent_id)
        if not _is_review_job(job):
            return _err(
                "IMPORT_JOB_NOT_FOUND",
                f"No parent review job found for import-id: {parent_id}",
                {"import_id": parent_id},
                retryable=False,
            )

        # Corrupted stored child authority: fail closed BEFORE the reconcile
        # write or the batch reservation (never silently repair the tampered
        # value, never derive a path from it, never leak it).
        if _child_authority_status(ledger.get("jobs", {}), parent_id, job) == "invalid":
            return _invalid_child_authority_error(parent_id, code=IMPORT_RECOVERY_REQUIRED)

        # 1. Reconcile review authority (recover ledger from plan) and any
        #    prior active child (crash recovery).
        _reconcile_review_authority_locked(ledger, parent_id, data_dir)
        _reconcile_parent(ledger, parent_id, data_dir)
        _write_ledger(data_dir, ledger)
        job = cast(dict[str, Any], _get_job(ledger, parent_id))

        # 1b. Fail closed when the persisted plan and ledger disagree with no
        #     durable intent to explain it — running would act on an untrusted
        #     plan. (An unsettled active child keeps its own recovery_required;
        #     this gate fires only on an explicit plan/ledger mismatch.)
        if job.get("authority_status") == AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH:
            return _err(
                IMPORT_RECOVERY_REQUIRED,
                "Review plan and ledger disagree (plan_ledger_mismatch); "
                "resolve the authority before running.",
                {
                    "import_id": parent_id,
                    "authority_status": AUTHORITY_STATUS_PLAN_LEDGER_MISMATCH,
                },
                retryable=False,
            )

        # 2. Single active child.
        if job.get("active_child_id"):
            return _err(
                IMPORT_BATCH_ALREADY_ACTIVE,
                "Parent already has an unsettled active child batch.",
                {"import_id": parent_id, "active_child_id": job["active_child_id"]},
                retryable=False,
            )

        # 3. Persisted review plan.
        plan = read_review_plan(data_dir, parent_id)
        if plan is None:
            return _err(
                IMPORT_REVIEW_PLAN_MISSING,
                f"No persisted review plan for parent: {parent_id}",
                {"import_id": parent_id},
                retryable=False,
            )

        # 4. Source root identity.
        root, err = _resolve_source_root(parent_id, source_root, data_dir)
        if err is not None:
            return err
        root = cast(Path, root)

        # 5. Select confirmed proposals.
        proposal_states = dict(job.get("proposal_states", {}) or {})
        selected = [
            p
            for p in plan.get("proposals", [])
            if proposal_states.get(p.get("proposal_id")) == STATE_CONFIRMED
        ]

        # 6. Stale detection (re-hash sources).
        runnable, stale_ids = _detect_stale(selected, root)
        if stale_ids:
            for pid in stale_ids:
                proposal_states[pid] = STATE_STALE
            job = cast(dict[str, Any], _get_job(ledger, parent_id))
            job["proposal_states"] = proposal_states
            # The stale transition is its own atomic parent write -> exactly one
            # token bump (state-only: plan_revision is never touched by run).
            _bump_queue(job)
            _write_ledger(data_dir, ledger)
        if not runnable:
            return _err(
                IMPORT_NO_RUNNABLE_PROPOSALS,
                "No runnable proposals in this batch (all stale or skipped).",
                {
                    "import_id": parent_id,
                    "stale": stale_ids,
                    "skipped": [pid for pid, st in proposal_states.items() if st == STATE_SKIPPED],
                },
                retryable=False,
            )

        # 6b. F1(b) run-time defense: the runnable set must not contain two
        #     proposals claiming the same canonical journal/attachment target.
        #     Catch it BEFORE the batching transition / first durable write so no
        #     partial publish is possible, even from a legacy or crafted plan.
        duplicate = _detect_duplicate_runnable_targets(runnable)
        if duplicate is not None:
            return _err(
                "IMPORT_PLAN_INVALID",
                "Runnable proposals share a duplicate canonical target; "
                "the review plan is internally inconsistent.",
                {
                    "import_id": parent_id,
                    "reason": "duplicate_runnable_target",
                    "kind": duplicate["kind"],
                    "proposal_ids": duplicate["proposal_ids"],
                },
                retryable=False,
            )

        # 6c. F3: re-derive immutable source facts from the actual source files
        #     and verify they match the plan's stored source_facts. The plan's
        #     fingerprints anchor immutability but were derived from the plan
        #     itself; the run path re-derives from source so a plan edited after
        #     confirm (a tampered capture time + coherently recomputed
        #     metadata_hash) fails closed before any publish.
        drift_ids = _detect_source_facts_drift(runnable, root)
        if drift_ids:
            return _err(
                "IMPORT_PLAN_INVALID",
                "Source facts re-derived from the source files disagree with the "
                "review plan; the plan is stale or was edited after confirm.",
                {
                    "import_id": parent_id,
                    "reason": "source_facts_drift",
                    "proposals": drift_ids,
                },
                retryable=False,
            )

        # 7. Monotonic child id (durable next_batch_sequence) + durable
        #    batching transition. The child job records the exact proposal_ids
        #    of THIS batch so later rollback/reconciliation projects from the
        #    child's own membership, never the parent's last selection.
        #    ``next_batch_sequence`` holds the NEXT available sequence, so it is
        #    always strictly greater than any child seq already assigned.
        seq = int(job.get("next_batch_sequence", 1))
        child_id = _child_id_for_seq(parent_id, seq)
        # F2(b): validate the minted child id BEFORE the batching transition /
        # reservation. A lexically valid parent always mints a lexically valid
        # child (ids.py budgets the child suffix separately), so this only fires
        # for a degenerate state (e.g. a ``next_batch_sequence`` that outgrows the
        # 9-digit suffix) — but it must fail closed with no effect rather than
        # write a child key the R1c ``_read_ledger`` job-key gate would later
        # judge corrupt (self-condemnation after publishing).
        child_invalid = validate_import_id(child_id, allow_child=True)
        if child_invalid is not None:
            return import_id_invalid(child_invalid)
        proposal_ids = [p.get("proposal_id", "") for p in runnable]
        # Prove the minted child job area resolves inside the data directory
        # BEFORE the confirmed->batching transition and active-child reservation:
        # a planted link at the child path must fail closed with no reservation.
        if (
            _resolve_confined_job_path(
                data_dir, f".life-index/import-jobs/{child_id}/rollback-manifest.json"
            )
            is None
        ):
            return _err(
                "IMPORT_WRITE_FAILURE",
                "Child batch job path is not confined to the data directory.",
                {
                    "reason": "job_path_not_confined",
                    "import_id": parent_id,
                    "child_id": child_id,
                },
                retryable=False,
            )
        job = cast(dict[str, Any], _get_job(ledger, parent_id))
        for proposal in runnable:
            proposal_states[proposal.get("proposal_id", "")] = STATE_BATCHING
        job["next_batch_sequence"] = seq + 1
        job["active_child_id"] = child_id
        job["selected_proposal_ids"] = proposal_ids
        job["proposal_states"] = proposal_states
        job["recovery_required"] = False
        # The confirmed->batching transition + active-child reservation is one
        # atomic parent-visible write -> exactly one token bump (state-only).
        _bump_queue(job)
        _write_ledger(data_dir, ledger)

        # 8. Create + execute the child batch job.
        result = _execute_child_batch(child_id, parent_id, runnable, data_dir, root, ledger)

        # 9. Reconcile to project the child outcome onto the parent. On a
        #    mid-batch write failure this performs checksum-guarded compensation
        #    of only the files this child created: full compensation restores
        #    the touched proposals to confirmed (a clean, retryable failure with
        #    no half-product); a compensation that cannot safely remove an
        #    artifact leaves recovery_required and fails closed.
        ledger = _read_ledger(data_dir)
        _reconcile_parent(ledger, parent_id, data_dir)
        _write_ledger(data_dir, ledger)

        if result["success"]:
            data = dict(result["data"])
            data["queue_counts"] = _queue_counts(
                (_get_job(ledger, parent_id) or {}).get("proposal_states", {}) or {}
            )
            return _ok(data)

        parent_after = _get_job(ledger, parent_id) or {}
        if parent_after.get("recovery_required"):
            return _err(
                IMPORT_RECOVERY_REQUIRED,
                "Batch failed and compensation could not fully remove its "
                "artifacts; resolve the recovery state before retrying.",
                {
                    "import_id": parent_id,
                    "child_id": child_id,
                    "original_error": result["error"],
                },
                retryable=False,
            )
        # Compensation succeeded: no half-product remains and the touched
        # proposals are back to confirmed — surface an explicit retryable
        # failure rather than an ambiguous partial success.
        return _err(
            "IMPORT_WRITE_FAILURE",
            "Batch failed mid-write and was fully compensated; re-run to retry.",
            {
                "import_id": parent_id,
                "child_id": child_id,
                "queue_counts": _queue_counts(parent_after.get("proposal_states", {}) or {}),
                "original_error": result["error"],
            },
            retryable=True,
        )
