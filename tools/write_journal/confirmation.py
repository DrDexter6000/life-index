#!/usr/bin/env python3
"""
Life Index - Write Journal Tool - Post-Write Confirmation
写入后确认与候选快照子系统

Self-contained post-write confirmation and candidate-snapshot subsystem
extracted from ``core.py``. Library seams (metadata cache, path fields,
entity graph, journals dir) are injected per call so callers such as
``core.py`` keep their own module-level bindings — and the tests that patch
those bindings — working without fragile global coupling.
"""

import json
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Sequence

from ..lib.config import resolve_user_data_dir
from ..lib.entity_graph import load_entity_graph, resolve_entity
from ..lib.entity_schema import EntityGraphValidationError
from ..lib.errors import ErrorCode, create_error_response
from ..lib.metadata_cache import get_backlinked_by, init_metadata_cache
from ..lib.path_contract import build_journal_path_fields
from ..lib.paths import get_journals_dir
from ..lib.workflow_signals import ConfirmStatus
from ..lib.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Candidate snapshot persistence (write-time evidence for confirm)
# ---------------------------------------------------------------------------

_CONFIRMATION_CANDIDATE_SNAPSHOT_FILE = "confirmation_candidates.json"


def _confirmation_snapshot_key(journal_path: Path) -> str:
    """Return the canonical key used for a journal confirmation snapshot."""
    return str(journal_path.resolve())


def _confirmation_snapshot_path(journal_path: Path) -> Path:
    """Store confirmation snapshots next to index state for this data tree."""
    resolved = journal_path.resolve()
    parts = list(resolved.parts)
    if "Journals" in parts:
        journals_index = parts.index("Journals")
        if journals_index > 0:
            data_dir = Path(*parts[:journals_index])
            return data_dir / ".index" / _CONFIRMATION_CANDIDATE_SNAPSHOT_FILE
    return resolved.parent / _CONFIRMATION_CANDIDATE_SNAPSHOT_FILE


def _candidate_snapshot(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only stable, public candidate fields needed by confirm.

    ``entry_kind`` (journal vs digest) is preserved when the candidate carries
    it — every Slice 2 candidate does. Older snapshots and legacy contexts
    without the key keep their exact old shape instead of gaining a
    fabricated default.
    """
    snapshot: list[dict[str, Any]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue  # type: ignore[unreachable]
        rel_path = str(candidate.get("rel_path") or "").strip()
        if not rel_path:
            continue
        candidate_id = candidate.get("candidate_id")
        row: dict[str, Any] = {
            "candidate_id": candidate_id if isinstance(candidate_id, int) else None,
            "rel_path": rel_path,
            "title": str(candidate.get("title") or ""),
        }
        entry_kind = str(candidate.get("entry_kind") or "").strip()
        if entry_kind:
            row["entry_kind"] = entry_kind
        snapshot.append(row)
    return snapshot


def _write_confirmation_candidate_snapshot(
    journal_path: Path,
    candidates: list[dict[str, Any]],
) -> None:
    """Persist the write-time candidate_id -> rel_path snapshot for confirm."""
    snapshot = _candidate_snapshot(candidates)
    if not snapshot:
        return

    snapshot_path = _confirmation_snapshot_path(journal_path)
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    key = _confirmation_snapshot_key(journal_path)
    payload: dict[str, Any] = {"snapshots": {}}
    if snapshot_path.exists():
        try:
            existing = json.loads(snapshot_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("snapshots"), dict):
                payload = existing
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            payload = {"snapshots": {}}

    payload["snapshots"][key] = {
        "journal_path": key,
        "related_candidates": snapshot,
    }
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(snapshot_path.parent),
        prefix=f"{_CONFIRMATION_CANDIDATE_SNAPSHOT_FILE}.tmp",
    )
    try:
        with open(fd, "w", encoding="utf-8") as f:
            f.write(rendered)
        Path(tmp_path).replace(snapshot_path)
    except Exception:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_confirmation_candidate_snapshot(
    journal_path: Path,
) -> list[dict[str, Any]] | None:
    """Load the write-time confirmation candidate snapshot, if present."""
    snapshot_path = _confirmation_snapshot_path(journal_path)
    if not snapshot_path.exists():
        return None
    try:
        payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("snapshots"), dict):
        return None
    snapshot = payload["snapshots"].get(_confirmation_snapshot_key(journal_path))
    if not isinstance(snapshot, dict):
        return None
    candidates = snapshot.get("related_candidates")
    if not isinstance(candidates, list):
        return None
    return _candidate_snapshot(candidates)


# ---------------------------------------------------------------------------
# Candidate reference resolution
# ---------------------------------------------------------------------------


def _has_candidate_id_refs(
    refs: Sequence[str | int] | None,
    candidate_ids: Sequence[int] | None,
) -> bool:
    """Return True when a confirm request uses unstable numeric references."""
    if candidate_ids:
        return True
    if not refs:
        return False
    for ref in refs:
        if isinstance(ref, int):
            return True
        if isinstance(ref, str) and ref.strip().isdigit():
            return True
    return False


def _confirmation_candidate_context(
    journal_path: Path,
    *,
    candidate_context: list[dict[str, Any]] | None,
    approved_related_entries: Sequence[str | int] | None,
    approved_related_candidate_ids: Sequence[int] | None,
    rejected_related_entries: Sequence[str | int] | None,
    rejected_related_candidate_ids: Sequence[int] | None,
) -> list[dict[str, Any]] | None:
    """Prefer write-time snapshot when confirm uses numeric candidate refs."""
    uses_candidate_ids = _has_candidate_id_refs(
        approved_related_entries,
        approved_related_candidate_ids,
    ) or _has_candidate_id_refs(
        rejected_related_entries,
        rejected_related_candidate_ids,
    )
    if not uses_candidate_ids:
        return candidate_context
    snapshot = _read_confirmation_candidate_snapshot(journal_path)
    return snapshot if snapshot is not None else candidate_context


def _normalize_candidate_context(
    candidates: list[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Build lookup dicts for candidate resolution by id and rel_path."""
    by_id: dict[int, dict[str, Any]] = {}
    by_rel_path: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue  # type: ignore[unreachable]
        rel_path = str(candidate.get("rel_path") or "").strip()
        if not rel_path:
            continue
        candidate_id = candidate.get("candidate_id")
        normalized_candidate: dict[str, Any] = {
            "candidate_id": candidate_id,
            "rel_path": rel_path,
            "title": str(candidate.get("title") or ""),
        }
        entry_kind = str(candidate.get("entry_kind") or "").strip()
        if entry_kind:
            normalized_candidate["entry_kind"] = entry_kind
        if isinstance(candidate_id, int):
            by_id[candidate_id] = normalized_candidate
        by_rel_path[rel_path] = normalized_candidate
    return by_id, by_rel_path


def _resolve_candidate_refs(
    refs: Sequence[str | int] | None,
    *,
    candidate_ids: Sequence[int] | None = None,
    candidate_context: list[dict[str, Any]] | None = None,
) -> tuple[list[str], list[dict[str, Any]], list[int], dict[str, Any] | None]:
    """Resolve candidate references to rel_paths, candidates, and ids."""
    candidate_context = candidate_context or []
    by_id, by_rel_path = _normalize_candidate_context(candidate_context)
    resolved_rel_paths: list[str] = []
    resolved_candidates: list[dict[str, Any]] = []
    resolved_candidate_ids: list[int] = []
    seen_rel_paths: set[str] = set()

    combined_refs: list[str | int] = []
    if refs:
        combined_refs.extend(refs)
    if candidate_ids:
        combined_refs.extend(candidate_ids)

    for ref in combined_refs:
        candidate: dict[str, Any] | None = None
        if isinstance(ref, int):
            candidate = by_id.get(ref)
        elif isinstance(ref, str):
            normalized_ref = ref.strip()
            if not normalized_ref:
                continue
            if normalized_ref.isdigit():
                candidate = by_id.get(int(normalized_ref))
            else:
                candidate = by_rel_path.get(normalized_ref)
                if candidate is None:
                    candidate = {
                        "candidate_id": None,
                        "rel_path": normalized_ref,
                        "title": "",
                    }
        if candidate is None:
            return (
                [],
                [],
                [],
                create_error_response(
                    ErrorCode.INVALID_INPUT,
                    f"未知候选引用：{ref}",
                    {"candidate_reference": ref},
                    "请传入有效的 candidate_id 或 rel_path，并确保 candidate_context 与确认载荷一致",
                ),
            )

        rel_path = candidate["rel_path"]
        if rel_path in seen_rel_paths:
            continue
        seen_rel_paths.add(rel_path)
        resolved_rel_paths.append(rel_path)
        resolved_candidates.append(candidate)
        candidate_id = candidate.get("candidate_id")
        if isinstance(candidate_id, int):
            resolved_candidate_ids.append(candidate_id)

    return resolved_rel_paths, resolved_candidates, resolved_candidate_ids, None


# ---------------------------------------------------------------------------
# Confirmation result shaping
# ---------------------------------------------------------------------------


def _build_approval_summary(
    *,
    approved_candidates: list[dict[str, Any]],
    rejected_candidates: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Build approval summary with candidate_id, rel_path, title (and entry_kind).

    ``entry_kind`` is carried when the resolved candidate has it (every Slice
    2 candidate does); a legacy candidate context without the key keeps the
    summary's exact historical shape.
    """

    def _summary_rows(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for candidate in candidates:
            row: dict[str, Any] = {
                "candidate_id": candidate.get("candidate_id"),
                "rel_path": candidate["rel_path"],
                "title": candidate.get("title") or "",
            }
            entry_kind = str(candidate.get("entry_kind") or "").strip()
            if entry_kind:
                row["entry_kind"] = entry_kind
            rows.append(row)
        return rows

    return {
        "approved": _summary_rows(approved_candidates),
        "rejected": _summary_rows(rejected_candidates),
    }


def _build_relation_summary(
    *,
    source_path: Path,
    approved_entries: list[str],
    applied_fields: list[str],
    init_metadata_cache_fn: Callable[[], Any] | None = None,
    build_journal_path_fields_fn: Callable[..., Dict[str, str]] | None = None,
    get_journals_dir_fn: Callable[[], Path] | None = None,
    resolve_user_data_dir_fn: Callable[[], Path] | None = None,
    get_backlinked_by_fn: Callable[[Any, str], list[str]] | None = None,
) -> dict[str, Any] | None:
    """Build relation summary with backlink info if related_entries was applied.

    The metadata-cache and path seams are injected (defaulting to the standard
    ``tools.lib`` functions) so callers keep their own module bindings — and
    the tests that patch those bindings — authoritative.
    """
    if "related_entries" not in applied_fields:
        return None

    open_cache = init_metadata_cache_fn or init_metadata_cache
    build_path_fields = build_journal_path_fields_fn or build_journal_path_fields
    backlinked_by = get_backlinked_by_fn or get_backlinked_by

    metadata_conn = open_cache()
    try:
        source_fields = build_path_fields(
            source_path,
            journals_dir=(get_journals_dir_fn or get_journals_dir)(),
            user_data_dir=(resolve_user_data_dir_fn or resolve_user_data_dir)(),
        )
        source_rel_path = source_fields["rel_path"]
        source_backlinks = backlinked_by(metadata_conn, source_rel_path)
        approved_context = [
            {
                "rel_path": rel_path,
                "backlinked_by": backlinked_by(metadata_conn, rel_path),
            }
            for rel_path in approved_entries
        ]
        return {
            "source_entry": {
                "rel_path": source_rel_path,
                "related_entries": approved_entries,
                "backlinked_by": source_backlinks,
            },
            "approved_related_context": approved_context,
        }
    finally:
        metadata_conn.close()


def _derive_confirm_status(
    *, success: bool, requested_fields: list[str], applied_fields: list[str]
) -> str:
    """Derive confirm_status from success flag and field application results."""
    if not success:
        return ConfirmStatus.FAILED
    if not requested_fields or not applied_fields:
        return ConfirmStatus.NOOP
    if len(applied_fields) == len(requested_fields):
        return ConfirmStatus.COMPLETE
    return ConfirmStatus.PARTIAL


def _build_confirm_failure_envelope(
    *,
    journal_path_obj: Path,
    approved_related_entries: list[str] | None,
) -> dict[str, Any]:
    """Build the common error envelope for confirmation failures."""
    return {
        "journal_path": str(journal_path_obj),
        "confirm_status": ConfirmStatus.FAILED,
        "applied_fields": [],
        "ignored_fields": [],
        "approved_related_entries": [],
        "requested_related_entries": approved_related_entries or [],
        "approved_candidate_ids": [],
        "rejected_related_entries": [],
        "rejected_candidate_ids": [],
        "approval_summary": {"approved": [], "rejected": []},
        "relation_summary": None,
    }


def _field_was_applied(changes: dict[str, Any], field: str) -> bool:
    """Check if a field was actually changed in the edit result."""
    if field not in changes:
        return False
    change = changes.get(field)
    if not isinstance(change, dict):
        return True
    return change.get("old") != change.get("new")


def _enrich_confirm_result(
    *,
    result: Dict[str, Any],
    journal_path_obj: Path,
    resolved_approved_entries: list[str],
    resolved_rejected_entries: list[str],
    approved_candidates: list[dict[str, Any]],
    approved_candidate_ids: list[int],
    rejected_candidates: list[dict[str, Any]],
    rejected_candidate_ids: list[int],
    requested_fields: list[str],
    init_metadata_cache_fn: Callable[[], Any] | None = None,
    build_journal_path_fields_fn: Callable[..., Dict[str, str]] | None = None,
    get_journals_dir_fn: Callable[[], Path] | None = None,
    resolve_user_data_dir_fn: Callable[[], Path] | None = None,
    get_backlinked_by_fn: Callable[[Any, str], list[str]] | None = None,
) -> None:
    """Enrich the edit_journal result with confirmation metadata."""
    changes = result.get("changes", {}) if isinstance(result, dict) else {}
    applied_fields = [f for f in requested_fields if _field_was_applied(changes, f)]
    ignored_fields = [f for f in requested_fields if not _field_was_applied(changes, f)]

    if isinstance(result, dict):
        result["applied_fields"] = applied_fields
        result["ignored_fields"] = ignored_fields
        result["approved_related_entries"] = (
            resolved_approved_entries if "related_entries" in applied_fields else []
        )
        result["requested_related_entries"] = resolved_approved_entries
        approved_entries = result["approved_related_entries"]
        result["approved_candidate_ids"] = approved_candidate_ids
        result["rejected_related_entries"] = resolved_rejected_entries
        result["rejected_candidate_ids"] = rejected_candidate_ids
        result["approval_summary"] = _build_approval_summary(
            approved_candidates=approved_candidates,
            rejected_candidates=rejected_candidates,
        )
        result["confirm_status"] = _derive_confirm_status(
            success=bool(result.get("success")),
            requested_fields=requested_fields,
            applied_fields=applied_fields,
        )
        result["relation_summary"] = _build_relation_summary(
            source_path=journal_path_obj,
            approved_entries=approved_entries,
            applied_fields=applied_fields,
            init_metadata_cache_fn=init_metadata_cache_fn,
            build_journal_path_fields_fn=build_journal_path_fields_fn,
            get_journals_dir_fn=get_journals_dir_fn,
            resolve_user_data_dir_fn=resolve_user_data_dir_fn,
            get_backlinked_by_fn=get_backlinked_by_fn,
        )


def _build_frontmatter_updates(
    *,
    location: str | None,
    weather: str | None,
    resolved_approved_entries: list[str],
) -> tuple[Dict[str, Any], list[str]]:
    """Build frontmatter updates dict and track requested field names."""
    frontmatter_updates: Dict[str, Any] = {}
    requested_fields: list[str] = []
    if location is not None:
        frontmatter_updates["location"] = location
        requested_fields.append("location")
    if weather is not None:
        frontmatter_updates["weather"] = weather
        requested_fields.append("weather")
    if resolved_approved_entries:
        frontmatter_updates["add_related_entries"] = resolved_approved_entries
        requested_fields.append("related_entries")
    return frontmatter_updates, requested_fields


# ---------------------------------------------------------------------------
# Write-path confirmation payload
# ---------------------------------------------------------------------------


def _confirmation_auto_filled_fields(result: Dict[str, Any]) -> list[str]:
    """The location/weather fields this write recorded without the user supplying them."""
    auto_filled_fields: list[str] = []
    if result.get("location_auto_filled") is True:
        auto_filled_fields.append("location")
    if result.get("weather_auto_filled") is True:
        auto_filled_fields.append("weather")
    return auto_filled_fields


def _resolve_post_write_needs_confirmation(
    *,
    location: str,
    weather: str,
    auto_filled_fields: Sequence[str],
    has_related_candidates: bool,
) -> bool:
    """Save-First rule: only a fully explicit write needs no confirmation reply.

    A committed journal is already durably saved, so the confirmation ask is
    decoupled from the save itself. Only a write whose location and weather
    were both explicitly supplied (non-empty, neither auto-filled) and which
    carries no candidate links is complete on its own; everything else keeps
    the follow-up ask (auto-filled defaults, a missing location or weather, or
    candidate links that require explicit opt-in).
    """
    fully_explicit = (
        bool(location)
        and bool(weather)
        and "location" not in auto_filled_fields
        and "weather" not in auto_filled_fields
    )
    return not (fully_explicit and not has_related_candidates)


def _build_save_first_confirmation_message(
    *,
    journal_path: Path | str,
    location: str,
    weather: str,
    auto_filled_fields: Sequence[str],
    has_related_candidates: bool,
    related_candidates: Sequence[Dict[str, Any]],
) -> str:
    """Build the Save-First confirmation message.

    The message always leads with the durable-save reassurance, then separates
    the two decoupled follow-up facts: defaults/auto-fills never need a
    confirmation reply, and candidate links apply only after explicit approval.
    """
    lines = [
        f"日志已正式落盘保存至：{journal_path}",
        "",
        f"本次记录地点：{location}",
        f"- 天气：{weather if weather else '（未获取）'}",
    ]
    notes: list[str] = []
    if "location" in auto_filled_fields:
        notes.append("地点为默认地点自动记录")
    elif not location:
        notes.append("地点未记录（未配置默认地点）")
    if "weather" in auto_filled_fields:
        notes.append("天气为自动查询记录")
    elif not weather and not location:
        notes.append("天气未获取")
    if notes:
        lines.append("")
        lines.append("；".join(notes) + "，无需专门回复确认，如有出入随时告诉我原地修改。")
    elif not weather:
        lines.append("")
        lines.append("天气未获取，如需补充随时告诉我，我会原地补记。")
    elif not has_related_candidates:
        lines.append("")
        lines.append("地点与天气均按你提供的内容记录，无需回复确认。")
    if has_related_candidates:
        lines.append("")
        lines.append("以下可能相关的旧日志需你明确同意后才会关联，不回复则默认不关联：")
        for index, candidate in enumerate(related_candidates, start=1):
            lines.append(
                f"{index}. {candidate['rel_path']} | " f"{candidate['date']} | {candidate['title']}"
            )
    return "\n".join(lines)


def _build_post_write_confirmation(
    result: Dict[str, Any],
    journal_path: Path,
    location: str,
    weather: str,
    write_confirmation_candidate_snapshot_fn: Callable[..., None] | None = None,
) -> str | None:
    """Build the final confirmation message and payload after successful write.

    The snapshot writer is injected (defaulting to this module's own
    ``_write_confirmation_candidate_snapshot``) so the caller's binding — and
    the fault-injection tests that patch it — stays authoritative.
    """
    write_snapshot = write_confirmation_candidate_snapshot_fn or (
        _write_confirmation_candidate_snapshot
    )
    auto_filled_fields = _confirmation_auto_filled_fields(result)
    has_related_candidates = bool(result.get("related_candidates"))
    result["needs_confirmation"] = _resolve_post_write_needs_confirmation(
        location=location,
        weather=weather,
        auto_filled_fields=auto_filled_fields,
        has_related_candidates=has_related_candidates,
    )

    result["confirmation"] = _build_confirmation_payload(
        journal_path=str(journal_path),
        location=location,
        weather=weather,
        related_candidates=result["related_candidates"],
        auto_filled_fields=auto_filled_fields,
        pending_approval_candidates=has_related_candidates,
        persisted=True,
    )
    snapshot_error = None
    try:
        write_snapshot(journal_path, result["related_candidates"])
    except Exception as e:
        snapshot_error = str(e)
        logger.warning(f"保存确认候选快照失败（不影响日志写入）：{e}")

    result["confirmation_message"] = _build_save_first_confirmation_message(
        journal_path=journal_path,
        location=location,
        weather=weather,
        auto_filled_fields=auto_filled_fields,
        has_related_candidates=has_related_candidates,
        related_candidates=result["related_candidates"],
    )
    return snapshot_error


def _set_committed_confirmation_fallback(
    result: Dict[str, Any],
    journal_path: Path,
    location: str,
    weather: str,
) -> None:
    """Keep a committed write actionable when confirmation assembly degrades."""
    auto_filled_fields = _confirmation_auto_filled_fields(result)
    has_related_candidates = bool(result.get("related_candidates", []))
    result["journal_path"] = str(journal_path)
    result["needs_confirmation"] = True
    result["confirmation"] = {
        "location": location,
        "weather": weather,
        "related_candidates": result.get("related_candidates", []),
        "journal_path": str(journal_path),
        "supports_related_entry_approval": True,
        "persisted": True,
        "auto_filled_fields": auto_filled_fields,
        "pending_approval_candidates": has_related_candidates,
    }
    result["confirmation_message"] = (
        f"日志已正式落盘保存至：{journal_path}\n\n" "请确认地点和天气；确认详情生成失败。"
    )


def _detect_new_entities(
    data: Dict[str, Any],
    *,
    load_entity_graph_fn: Callable[..., list[dict[str, Any]]] | None = None,
) -> list[str]:
    """Detect entities absent from the configured entity graph.

    The graph loader is injected (defaulting to the standard ``tools.lib``
    loader) so callers keep their own module binding authoritative.
    """
    load_graph = load_entity_graph_fn or load_entity_graph
    graph_path = resolve_user_data_dir() / "entity_graph.yaml"
    try:
        graph = load_graph(graph_path)
    except EntityGraphValidationError as exc:
        logger.warning("Skipping entity detection due to invalid graph: %s", exc)
        return []
    if not graph:
        return []

    candidates: list[str] = []
    for key in ("people", "location", "project"):
        value = data.get(key)
        if isinstance(value, list):
            candidates.extend(str(item).strip() for item in value if str(item).strip())
        elif isinstance(value, str) and value.strip():
            candidates.append(value.strip())

    new_entities: list[str] = []
    for candidate in candidates:
        if resolve_entity(candidate, graph) is None and candidate not in new_entities:
            new_entities.append(candidate)
    return new_entities


def _build_confirmation_payload(
    *,
    journal_path: str | None,
    location: str,
    weather: str,
    related_candidates: list[dict[str, Any]],
    auto_filled_fields: Sequence[str] | None = None,
    pending_approval_candidates: bool = False,
    persisted: bool = False,
) -> dict[str, Any]:
    return {
        "location": location,
        "weather": weather,
        "related_candidates": related_candidates,
        "journal_path": journal_path,
        "supports_related_entry_approval": True,
        "persisted": persisted,
        "auto_filled_fields": list(auto_filled_fields) if auto_filled_fields else [],
        "pending_approval_candidates": pending_approval_candidates,
    }


# ---------------------------------------------------------------------------
# Confirm entry point
# ---------------------------------------------------------------------------


def _resolve_candidates_or_fail(
    *,
    journal_path_obj: Path,
    refs: Sequence[str | int] | None,
    candidate_ids: Sequence[int] | None,
    candidate_context: list[dict[str, Any]] | None,
    approved_related_entries: list[str] | None,
) -> tuple[list[str], list[dict[str, Any]], list[int], dict[str, Any] | None]:
    """Resolve candidate refs and return error envelope on failure."""
    resolved, candidates, ids, error = _resolve_candidate_refs(
        refs, candidate_ids=candidate_ids, candidate_context=candidate_context
    )
    if error is not None:
        error.update(
            _build_confirm_failure_envelope(
                journal_path_obj=journal_path_obj,
                approved_related_entries=approved_related_entries,
            )
        )
    return resolved, candidates, ids, error


def _missing_journal_error(
    journal_path_obj: Path,
    approved_related_entries: list[str] | None,
) -> Dict[str, Any]:
    """Build the confirmation error returned when the journal file is missing."""
    error_result = create_error_response(
        ErrorCode.JOURNAL_NOT_FOUND,
        f"日志文件不存在：{journal_path_obj}",
        {"journal_path": str(journal_path_obj)},
        "请检查日志路径是否正确后重试",
    )
    error_result.update(
        _build_confirm_failure_envelope(
            journal_path_obj=journal_path_obj,
            approved_related_entries=approved_related_entries,
        )
    )
    return error_result


def apply_confirmation_updates(
    *,
    journal_path: str | Any,
    location: str | None = None,
    weather: str | None = None,
    approved_related_entries: list[str] | None = None,
    approved_related_candidate_ids: list[int] | None = None,
    rejected_related_entries: list[str | int] | None = None,
    rejected_related_candidate_ids: list[int] | None = None,
    candidate_context: list[dict[str, Any]] | None = None,
    init_metadata_cache_fn: Callable[[], Any] | None = None,
    build_journal_path_fields_fn: Callable[..., Dict[str, str]] | None = None,
    get_journals_dir_fn: Callable[[], Path] | None = None,
    resolve_user_data_dir_fn: Callable[[], Path] | None = None,
    get_backlinked_by_fn: Callable[[Any, str], list[str]] | None = None,
) -> Dict[str, Any]:
    """Apply post-write confirmation decisions via edit_journal.

    The metadata-cache and path seams are injected (defaulting to the standard
    ``tools.lib`` functions) so callers such as ``tools.write_journal.core``
    pass their own module-level bindings and keep patched seams effective.
    """
    from ..edit_journal import edit_journal

    journal_path_obj = Path(journal_path)
    if not journal_path_obj.exists():
        return _missing_journal_error(journal_path_obj, approved_related_entries)

    effective_candidate_context = _confirmation_candidate_context(
        journal_path_obj,
        candidate_context=candidate_context,
        approved_related_entries=approved_related_entries,
        approved_related_candidate_ids=approved_related_candidate_ids,
        rejected_related_entries=rejected_related_entries,
        rejected_related_candidate_ids=rejected_related_candidate_ids,
    )

    (
        resolved_approved_entries,
        approved_candidates,
        approved_candidate_ids,
        approval_error,
    ) = _resolve_candidates_or_fail(
        journal_path_obj=journal_path_obj,
        refs=approved_related_entries,
        candidate_ids=approved_related_candidate_ids,
        candidate_context=effective_candidate_context,
        approved_related_entries=approved_related_entries,
    )
    if approval_error is not None:
        return approval_error

    (
        resolved_rejected_entries,
        rejected_candidates,
        rejected_candidate_ids,
        rejection_error,
    ) = _resolve_candidates_or_fail(
        journal_path_obj=journal_path_obj,
        refs=rejected_related_entries,
        candidate_ids=rejected_related_candidate_ids,
        candidate_context=effective_candidate_context,
        approved_related_entries=approved_related_entries,
    )
    if rejection_error is not None:
        return rejection_error

    frontmatter_updates, requested_fields = _build_frontmatter_updates(
        location=location,
        weather=weather,
        resolved_approved_entries=resolved_approved_entries,
    )

    result = edit_journal(
        journal_path=journal_path_obj,
        frontmatter_updates=frontmatter_updates,
    )
    _enrich_confirm_result(
        result=result,
        journal_path_obj=journal_path_obj,
        resolved_approved_entries=resolved_approved_entries,
        resolved_rejected_entries=resolved_rejected_entries,
        approved_candidates=approved_candidates,
        approved_candidate_ids=approved_candidate_ids,
        rejected_candidates=rejected_candidates,
        rejected_candidate_ids=rejected_candidate_ids,
        requested_fields=requested_fields,
        init_metadata_cache_fn=init_metadata_cache_fn,
        build_journal_path_fields_fn=build_journal_path_fields_fn,
        get_journals_dir_fn=get_journals_dir_fn,
        resolve_user_data_dir_fn=resolve_user_data_dir_fn,
        get_backlinked_by_fn=get_backlinked_by_fn,
    )

    return result
