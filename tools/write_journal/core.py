#!/usr/bin/env python3
"""
Life Index - Write Journal Tool - Core
核心协调模块
"""

import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Dict

from ..lib.config import (
    FILE_LOCK_TIMEOUT_DEFAULT,
    get_default_location,
    resolve_user_data_dir,
)
from ..lib.paths import get_journals_dir
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from ..lib.errors import ErrorCode, create_error_response
from ..lib.workflow_signals import (
    WriteOutcome,
    IndexStatus,
    SideEffectExecutionStatus,
    SideEffectsStatus,
    derive_write_statuses,
    record_side_effect,
    update_side_effect_record,
)
from ..lib.entity_graph import load_entity_graph
from ..lib.entity_schema import EntityGraphValidationError
from ..lib.entity_candidates import extract_entity_candidates
from ..lib.entry_id import new_entry_id
from ..lib.metadata_cache import (
    get_all_cached_metadata,
    get_backlinked_by,
    init_metadata_cache,
    replace_entry_relations,
    upsert_journal_cache_row,
)
from ..lib.search_index import upsert_fts_row
from ..lib.path_contract import build_journal_path_fields
from ..lib.related_candidates import suggest_related_entries
from ..lib import content_analysis
from ..lib.timing import Timer
from ..lib.logger import get_logger
from .utils import (
    current_local_date_iso,
    generate_filename,
    get_next_sequence,
    get_year_month,
)
from ..lib.frontmatter import format_frontmatter, parse_frontmatter, unwritable_frontmatter_key
from ..lib.frontmatter import format_journal_content as format_content
from ..lib.journal_rewrite import normalize_lf
from .attachments import (
    AttachmentStaging,
    compensate_published_attachments,
    discard_attachment_staging,
    extract_file_paths_from_content,
    process_attachments,
    publish_staged_attachments,
    stage_attachments,
)
from .weather import query_weather_for_location, normalize_location
from .index_updater import (
    update_topic_index,
    update_project_index,
    update_tag_indices,
    update_monthly_abstract,
    refresh_index_b,
)
from ..lib.pending_writes import mark_pending
from ..entity.candidate_pool import capture_write_time_candidates
from ..digest.candidates import build_related_candidate_pool
from .confirmation import (
    _build_confirmation_payload,
    _build_post_write_confirmation,
    _confirmation_auto_filled_fields,
    _detect_new_entities,
    _set_committed_confirmation_fallback,
    _write_confirmation_candidate_snapshot,
)
from . import confirmation as _confirmation

# 初始化日志器
logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Module-level private helpers (extracted from write_journal)
# ---------------------------------------------------------------------------

_MAX_PUBLISH_ATTEMPTS = 8
_MAX_TEMP_NAME_ATTEMPTS = 8
_HARD_LINK_PUBLISH_MESSAGE = (
    "the journal could not be published because the data directory's filesystem "
    "refused a hard link; write needs a hard link to publish without overwriting, "
    "and no journal was committed"
)


class _PublishCollision(RuntimeError):
    """Create-only publish collided on every allocated sequence number."""

    def __init__(self, last_path: Path):
        super().__init__(str(last_path))
        self.last_path = last_path
        self.leftover_attachments: list[str] = []


class _JournalPublishFailed(RuntimeError):
    """The data directory's filesystem refused the journal hard link."""

    def __init__(self, os_error: str):
        super().__init__(_HARD_LINK_PUBLISH_MESSAGE)
        self.os_error = os_error
        self.leftover_attachments: list[str] = []


# The frontmatter keys a caller may never supply: ``notes_boundary`` belongs
# to the fragment notes mechanism, ``id`` is assigned by ``write`` itself
# (one ``new_entry_id()`` per call, reused across that call's retries), and
# ``kind`` is the file-kind declaration: a ``write`` journal is never a
# ``kind: fragment`` raw fragment or a ``kind: digest`` day digest.
_RESERVED_WRITE_KEYS = ("notes_boundary", "id", "kind")


def _payload_spells_reserved_key(data: Dict[str, Any]) -> str | None:
    """The reserved frontmatter key this payload spells, if any.

    Keys are written into the frontmatter verbatim, so a padded, multi-line or
    quoted key can spell a reserved key without being equal to it. The check
    therefore renders the payload's frontmatter and reads it back with the
    public reader, instead of comparing key strings. ``notes_boundary`` is an
    internal key of the fragment notes mechanism; ``id`` is assigned by
    ``write`` itself when the entry is created; ``kind`` is written by the
    tools that own a file kind, never by ``write``.
    """
    for key in _RESERVED_WRITE_KEYS:
        if key in data:
            return key
    try:
        metadata, _body = parse_frontmatter(format_frontmatter(data) + "\n")
    except Exception:  # noqa: BLE001 - the real render below reports its own failure
        return None
    for key in _RESERVED_WRITE_KEYS:
        if key in metadata:
            return key
    return None


def _init_write_result() -> Dict[str, Any]:
    """Initialize the default result dict for write_journal."""
    return {
        "success": False,
        "write_outcome": WriteOutcome.FAILED,
        "id": None,
        "journal_path": None,
        "updated_indices": [],
        "index_status": IndexStatus.NOT_STARTED,
        "side_effects_status": SideEffectsStatus.NOT_STARTED,
        "side_effects": [],
        "attachments_processed": [],
        "attachments_detected_count": 0,
        "attachments_processed_count": 0,
        "attachments_failed_count": 0,
        "location_used": "",
        "location_auto_filled": False,
        "weather_used": "",
        "weather_auto_filled": False,
        "needs_confirmation": False,
        "confirmation_message": "",
        "confirmation": {},
        "related_candidates": [],
        "new_entities_detected": [],
        "entity_candidates": [],
        "entity_candidate_pool": {},
        "error": None,
        "metrics": {},
    }


# Side-effect record helpers live in ``tools/lib/workflow_signals.py`` so the
# sibling write tools (fragment, edit) can use them without importing a
# private ``write_journal`` name. The underscore aliases keep this module's
# established names — and the fault-injection tests that patch these
# attributes on this module — unchanged.
_record_side_effect = record_side_effect
_update_side_effect_record = update_side_effect_record


def _log_committed_recovery(
    level: str,
    message: str,
    *args: Any,
    exc_info: bool = False,
) -> None:
    """Emit a best-effort diagnostic without changing committed write truth."""
    try:
        if level == "warning":
            logger.warning(message, *args, exc_info=exc_info)
        else:
            logger.error(message, *args, exc_info=exc_info)
    except Exception:
        pass


def _journal_was_committed(result: Dict[str, Any]) -> bool:
    """Return whether the execution facts prove the primary journal is durable."""
    return any(
        record.get("name") == "journal_commit" and record.get("status") == "complete"
        for record in result["side_effects"]
    )


def _resolve_location_and_weather(
    data: Dict[str, Any],
    result: Dict[str, Any],
    timer: Timer,
) -> tuple[str, str]:
    """Resolve authoritative structured fields, then deterministic fallbacks.

    Mutates result dict with location_used/location_auto_filled/weather_used/
    weather_auto_filled.  Returns (location, weather).
    """
    raw_sources = data.get("field_sources")
    incoming_sources: Dict[str, Any] = raw_sources if isinstance(raw_sources, dict) else {}
    location = str(data.get("location") or "").strip()
    if not location:
        location = str(get_default_location() or "").strip()
        # Only a actually-applied non-empty default counts as auto-filled:
        # an unconfigured default leaves location empty, skips the weather
        # lookup, and must not claim an auto-fill that never happened.
        if location:
            result["location_auto_filled"] = True
    elif incoming_sources.get("location") == "auto":
        # Preserve upstream auto provenance (e.g. prepare_journal_metadata -> write).
        result["location_auto_filled"] = True
    result["location_used"] = location
    data["location"] = location
    if not location:
        # An empty final location has no origin: a stale `field_sources`
        # entry (e.g. from a `location: null` payload) is dropped on a copy,
        # so the caller's own dict is never mutated.
        sources = data.get("field_sources")
        if isinstance(sources, dict) and "location" in sources:
            copied_sources = dict(sources)
            copied_sources.pop("location", None)
            data["field_sources"] = copied_sources

    weather = str(data.get("weather") or "").strip()
    if not weather and location:
        location_for_weather = normalize_location(location)
        logger.debug(f"查询天气：location={location_for_weather}")
        with timer.measure("weather_query"):
            queried_weather = query_weather_for_location(location_for_weather, data.get("date", ""))
        if queried_weather:
            weather = queried_weather
            result["weather_used"] = weather
            result["weather_auto_filled"] = True
            logger.info(f"天气查询成功：{weather}")
        else:
            weather = ""
            result["weather_used"] = ""
            logger.warning("天气查询失败，使用空值")
    elif weather:
        result["weather_used"] = weather
        if incoming_sources.get("weather") == "auto":
            result["weather_auto_filled"] = True
        logger.debug(f"使用用户提供的天气：{weather}")

    data["weather"] = weather
    return location, weather


def _enrich_entities(
    data: Dict[str, Any],
    result: Dict[str, Any],
) -> None:
    """Enrich entity data and detect new entities."""
    try:
        entity_graph = load_entity_graph(resolve_user_data_dir() / "entity_graph.yaml")
    except EntityGraphValidationError as exc:
        logger.warning("Skipping entity graph enrichment due to invalid graph: %s", exc)
        entity_graph = []
    data["entities"] = content_analysis.match_entities(
        data.get("people"),
        data.get("location"),
        data.get("project"),
        entity_graph,
    )
    result["new_entities_detected"] = _detect_new_entities(
        data, load_entity_graph_fn=load_entity_graph
    )
    result["entity_candidates"] = extract_entity_candidates(
        metadata=data,
        content=str(data.get("content", "")),
        graph=entity_graph,
    )


def _resolve_related_candidates(
    data: Dict[str, Any],
    result: Dict[str, Any],
    location: str,
    weather: str,
) -> None:
    """Find related entries and build initial confirmation payload.

    Related-entry candidates are advisory: when the metadata cache still
    cannot be opened after its bounded wait (another process holds it mid-
    initialization or write), the write proceeds without candidates and
    records the degraded step instead of failing the journal.

    The candidate pool is the unified cross-kind pool (Slice 2, CHARTER
    v1.21.0): historical journals AND historical admitted digests, with raw
    fragments a live digest strictly covers folded out. It is read-only; a
    pool-assembly failure degrades to the metadata-cache rows alone (also
    non-blocking — the journal write never depends on candidates).
    """
    candidate_entries: list[dict[str, Any]] = []
    try:
        metadata_conn = init_metadata_cache()
        try:
            candidate_entries = get_all_cached_metadata(metadata_conn)
        finally:
            metadata_conn.close()
    except sqlite3.Error as exc:
        _record_side_effect(
            result,
            name="related_candidates",
            phase="pre_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy=(
                "no action needed for this write: the journal is committed and "
                "related candidates are advisory, the cache was only busy; run "
                "life-index index --rebuild only if this record keeps appearing"
            ),
        )
    try:
        candidate_entries, _pool_diagnostics = build_related_candidate_pool(
            metadata_entries=candidate_entries
        )
    except Exception as exc:  # noqa: BLE001 - advisory step, never fails the write
        logger.warning("统一候选池装配失败，降级为元数据缓存行：%s", exc)
        _record_side_effect(
            result,
            name="related_candidate_pool",
            phase="pre_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy=(
                "no action needed for this write: related candidates are "
                "advisory and the cache rows above were still used; run "
                "life-index index --rebuild only if this record keeps appearing"
            ),
        )
    current_entry = {
        "date": data.get("date"),
        "title": data.get("title", ""),
        "abstract": data.get("abstract", ""),
        "topic": data.get("topic"),
        "people": data.get("people"),
        "project": data.get("project"),
        "tags": data.get("tags"),
        "related_entries": data.get("related_entries", []),
        "entry_kind": "journal",
    }
    result["related_candidates"] = suggest_related_entries(current_entry, candidate_entries)
    result["confirmation"] = _build_confirmation_payload(
        journal_path=None,
        location=location,
        weather=weather,
        related_candidates=result["related_candidates"],
        auto_filled_fields=_confirmation_auto_filled_fields(result),
        pending_approval_candidates=bool(result["related_candidates"]),
    )
    result["prepared_metadata"] = dict(data)


def generate_journal_path(
    date_str: str,
    timer: Timer,
) -> tuple[Path, Path, int, int]:
    """Generate the journal file path under lock with retry.

    Returns (journal_path, month_dir, year, month).
    """
    max_retries = 3
    journal_path = None
    month_dir = None
    year = 0
    month = 0

    with timer.measure("sequence_gen"):
        for retry in range(max_retries):
            year, month = get_year_month(date_str)
            sequence = get_next_sequence(date_str)

            month_dir = get_journals_dir() / str(year) / f"{month:02d}"
            filename = generate_filename(date_str, sequence)
            journal_path = month_dir / filename

            logger.debug(f"尝试生成文件名：{filename}, retry={retry}")

            if journal_path.exists() and retry < max_retries - 1:
                logger.debug(f"文件已存在，准备重试：{journal_path}")
                continue
            break

    assert journal_path is not None
    assert month_dir is not None
    return journal_path, month_dir, year, month


# The internal call sites (and the fault-injection tests that patch this
# attribute on this module) keep using the historical underscore name.
_generate_journal_path = generate_journal_path


def _process_attachments(
    data: Dict[str, Any],
    result: Dict[str, Any],
    date_str: str,
    dry_run: bool,
    timer: Timer,
) -> AttachmentStaging | None:
    """Detect and process attachments from content and explicit data."""
    content = data.get("content", "")
    auto_detected_paths = extract_file_paths_from_content(content)
    result["attachments_detected_count"] = len(auto_detected_paths)
    logger.debug(f"从内容中检测到 {len(auto_detected_paths)} 个附件路径")

    attachments = data.get("attachments", [])
    try:
        with timer.measure("attachments"):
            if dry_run:
                # A preview must not leave downloaded bytes behind in the
                # real archive: --dry-run routes attachment URL downloads
                # into a transient directory removed with the preview. The
                # predicted target filename still resolves against the real
                # archive (collision_dir), so preview and write agree.
                with tempfile.TemporaryDirectory(
                    prefix="write-preview-download-"
                ) as preview_download_dir:
                    processed_attachments = process_attachments(
                        attachments,
                        date_str,
                        True,
                        auto_detected_paths,
                        _download_dir=Path(preview_download_dir),
                    )
                staging = None
            else:
                staging = stage_attachments(attachments, date_str, auto_detected_paths)
                processed_attachments = staging.processed
    except (OSError, IOError, RuntimeError) as exc:
        leftover_paths = list(getattr(exc, "leftover_paths", []))
        _record_side_effect(
            result,
            name="attachments",
            phase="pre_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=True,
            error=str(exc),
            recovery_strategy=(
                f"remove the transaction staging path(s) {', '.join(leftover_paths)}, "
                "then fix the attachment source and retry the write"
                if leftover_paths
                else "fix the attachment source and retry the write"
            ),
        )
        raise
    result["attachments_processed"] = processed_attachments
    stored_attachments = [
        att for att in processed_attachments if not att.get("error") and att.get("rel_path")
    ]
    result["attachments_processed_count"] = len(stored_attachments)
    result["attachments_failed_count"] = (
        len(processed_attachments) - result["attachments_processed_count"]
    )
    if processed_attachments:
        logger.info(f"处理了 {len(processed_attachments)} 个附件")

    data["attachments"] = stored_attachments
    if not processed_attachments:
        attachment_status = SideEffectExecutionStatus.SKIPPED
    elif result["attachments_failed_count"]:
        attachment_status = SideEffectExecutionStatus.FAILED
    else:
        attachment_status = SideEffectExecutionStatus.COMPLETE
    _record_side_effect(
        result,
        name="attachments",
        phase="pre_commit",
        status=attachment_status,
        blocking=not bool(result["attachments_failed_count"]),
        error=(
            f"{result['attachments_failed_count']} attachment(s) failed"
            if result["attachments_failed_count"]
            else None
        ),
        recovery_strategy=(
            "fix attachment inputs and write a new journal only if no journal_path was returned"
            if result["attachments_failed_count"]
            else None
        ),
    )
    return staging


class PartialIndexUpdateError(RuntimeError):
    """A later legacy index failed after earlier artifacts were updated."""

    def __init__(self, message: str, updated_indices: list[str]):
        super().__init__(message)
        self.updated_indices = updated_indices


def _update_indices(
    *,
    topic: str | None,
    project: str | None,
    tags: list[str],
    journal_path: Path,
    data: Dict[str, Any],
    timer: Timer,
) -> list[str]:
    """Update topic, project, and tag indices. Raises on failure."""
    updated_indices: list[str] = []
    with timer.measure("index_update"):
        try:
            if topic:
                indices = update_topic_index(topic, journal_path, data)
                updated_indices.extend([str(i) for i in indices])

            if project:
                idx = update_project_index(project, journal_path, data)
                if idx:
                    updated_indices.append(str(idx))

            if tags:
                indices = update_tag_indices(tags, journal_path, data)
                updated_indices.extend([str(i) for i in indices])

        except (OSError, IOError, RuntimeError) as e:
            logger.error(f"索引更新失败：{e}")
            raise PartialIndexUpdateError(f"索引更新失败：{e}", list(updated_indices)) from e
    return updated_indices


def _update_metadata_relations(
    source_rel_path: str,
    data: Dict[str, Any],
) -> None:
    """Update metadata cache relations for a committed journal."""
    metadata_conn = init_metadata_cache()
    try:
        replace_entry_relations(
            metadata_conn,
            source_rel_path,
            data.get("related_entries", []),
        )
    finally:
        metadata_conn.close()


def _journal_rel_path(journal_path: Path) -> str:
    """Return the canonical relative path used by metadata and pending views."""
    return build_journal_path_fields(
        journal_path,
        journals_dir=get_journals_dir(),
        user_data_dir=resolve_user_data_dir(),
    )["rel_path"]


def _commit_primary_journal_and_attachments(
    *,
    result: Dict[str, Any],
    journal_path: Path,
    month_dir: Path,
    date_str: str,
    full_content: str,
    entry_id: str,
    timer: Timer,
    attachment_staging: AttachmentStaging | None,
) -> Path:
    """Publish the journal create-only and return the path actually created."""
    temp_path: Path | None = None
    try:
        logger.info(f"写入日志文件：{journal_path}")
        try:
            with timer.measure("file_write"):
                month_dir.mkdir(parents=True, exist_ok=True)
                for _ in range(_MAX_TEMP_NAME_ATTEMPTS):
                    temp_path = month_dir / f".write-{os.urandom(8).hex()}.tmp"
                    try:
                        fd = os.open(
                            temp_path,
                            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                            0o666,
                        )
                    except FileExistsError:
                        continue
                    break
                else:
                    raise FileExistsError("could not allocate a unique temporary journal path")
                os.close(fd)
                # Binary mode: the LF-normalized content is written as UTF-8
                # bytes, so no platform newline translation can reintroduce CR.
                with open(temp_path, "wb") as f:
                    f.write(full_content.encode("utf-8"))
                    f.flush()
                    os.fsync(f.fileno())
        except (OSError, IOError, RuntimeError) as exc:
            _record_side_effect(
                result,
                name="journal_stage",
                phase="pre_commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=True,
                error=str(exc),
                recovery_strategy="resolve the filesystem error, then retry the write",
            )
            raise
        _record_side_effect(
            result,
            name="journal_stage",
            phase="pre_commit",
            status=SideEffectExecutionStatus.COMPLETE,
            blocking=True,
        )

        if attachment_staging:
            publish_staged_attachments(attachment_staging)

        published_path: Path | None = None
        for attempt in range(_MAX_PUBLISH_ATTEMPTS):
            if attempt:
                sequence = get_next_sequence(date_str)
                journal_path = month_dir / generate_filename(date_str, sequence)
            try:
                os.link(temp_path, journal_path)
            except FileExistsError:
                logger.debug(f"publish collision, allocating next sequence: {journal_path}")
                continue
            except (OSError, IOError) as exc:
                _record_side_effect(
                    result,
                    name="journal_commit",
                    phase="commit",
                    status=SideEffectExecutionStatus.FAILED,
                    blocking=True,
                    error=f"{_HARD_LINK_PUBLISH_MESSAGE}: {exc}",
                    recovery_strategy=(
                        "use a data directory on a filesystem that supports hard links, "
                        "then retry the write; no journal was committed"
                    ),
                )
                raise _JournalPublishFailed(str(exc)) from exc
            result["side_effects"].append(
                {
                    "name": "journal_commit",
                    "phase": "commit",
                    "status": SideEffectExecutionStatus.COMPLETE,
                    "blocking": True,
                }
            )
            # The journal file is committed at this point: every outcome from
            # here on — including degraded post-commit envelopes — returns the
            # id stored in it.
            result["id"] = entry_id
            result["journal_path"] = str(journal_path)
            published_path = journal_path
            break
        if published_path is None:
            _record_side_effect(
                result,
                name="journal_commit",
                phase="commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=True,
                error=(
                    f"journal publish collided {_MAX_PUBLISH_ATTEMPTS} times "
                    f"under {journal_path.parent}"
                ),
                recovery_strategy="retry the write; existing files were not modified",
            )
            raise _PublishCollision(journal_path)
    except (OSError, IOError, RuntimeError) as exc:
        temp_cleanup_errors: list[str] = []
        if temp_path is not None:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError as cleanup_exc:
                temp_cleanup_errors.append(f"{temp_path}: {cleanup_exc}")
        journal_committed = _journal_was_committed(result)
        if temp_cleanup_errors:
            journal_failure = next(
                (
                    record
                    for record in reversed(result["side_effects"])
                    if record["name"] in {"journal_commit", "journal_stage"}
                    and record["status"] == "failed"
                ),
                None,
            )
            if journal_failure is not None:
                temp_details = "; ".join(temp_cleanup_errors)
                original_error = journal_failure.get("error", str(exc))
                journal_failure["error"] = (
                    f"{original_error}; temp journal cleanup failed: {temp_details}"
                )
                journal_failure["recovery_strategy"] = (
                    "remove the uncommitted temp journal path: "
                    f"{temp_details}; then retry the write"
                )
        if (
            not journal_committed
            and attachment_staging
            and attachment_staging.stage_root is not None
        ):
            compensation_errors = compensate_published_attachments(attachment_staging)
            failure_details = [str(exc)]
            failure_details.extend(
                f"temp journal cleanup failed: {item}" for item in temp_cleanup_errors
            )
            if compensation_errors:
                if isinstance(exc, (_PublishCollision, _JournalPublishFailed)):
                    exc.leftover_attachments.extend(compensation_errors)
                failure_details.append(f"compensation failed: {'; '.join(compensation_errors)}")
                _update_side_effect_record(
                    result,
                    name="attachments",
                    status=SideEffectExecutionStatus.FAILED,
                    error="; ".join(failure_details),
                    recovery_strategy=(
                        "inspect and remove only the transaction-owned orphan attachment "
                        "path(s): "
                        f"{'; '.join(compensation_errors)}; then retry the write"
                    ),
                )
            elif isinstance(exc, FileExistsError):
                _update_side_effect_record(
                    result,
                    name="attachments",
                    status=SideEffectExecutionStatus.FAILED,
                    error="; ".join(failure_details),
                    recovery_strategy=("retry the write; the existing attachment was not modified"),
                )
            else:
                recovery_strategy = "retry the write; no journal was committed"
                if temp_cleanup_errors:
                    recovery_strategy = (
                        "remove the uncommitted temp journal path: "
                        f"{'; '.join(temp_cleanup_errors)}; then retry the write"
                    )
                _update_side_effect_record(
                    result,
                    name="attachments",
                    status=SideEffectExecutionStatus.COMPENSATED,
                    error="; ".join(failure_details),
                    recovery_strategy=recovery_strategy,
                )
        else:
            cleanup_errors = discard_attachment_staging(attachment_staging)
            if cleanup_errors:
                _log_committed_recovery(
                    "warning", "attachment staging cleanup failed: %s", cleanup_errors
                )
        raise

    assert temp_path is not None
    assert published_path is not None
    try:
        temp_path.unlink()
    except OSError as exc:
        _record_side_effect(
            result,
            name="journal_cleanup",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=f"{temp_path}: {exc}",
            recovery_strategy=f"remove the leftover temporary file {temp_path}",
        )
    staging_cleanup_errors = discard_attachment_staging(attachment_staging)
    if staging_cleanup_errors:
        leftover_paths = "; ".join(staging_cleanup_errors)
        _update_side_effect_record(
            result,
            name="attachments",
            status=SideEffectExecutionStatus.FAILED,
            phase="post_commit",
            blocking=False,
            error=f"attachment staging cleanup failed: {leftover_paths}",
            recovery_strategy=f"remove the transaction staging path: {leftover_paths}",
        )
    logger.info(f"日志文件写入成功：{published_path}")
    return published_path


def _update_postcommit_derived_projections(
    *,
    data: Dict[str, Any],
    result: Dict[str, Any],
    journal_path: Path,
    year: int,
    month: int,
    timer: Timer,
) -> None:
    """Refresh derived views only after the durable journal commit."""
    with timer.measure("abstract_update"):
        abstract_result = None
        abstract_error = None
        abstract_success = False
        try:
            abstract_result = update_monthly_abstract(year, month, False)
            if isinstance(abstract_result, dict) and abstract_result.get("success") is False:
                abstract_error = str(
                    abstract_result.get("error") or "monthly abstract refresh failed"
                )
            else:
                abstract_success = True
        except Exception as exc:
            abstract_error = str(exc)
    _record_side_effect(
        result,
        name="monthly_abstract",
        phase="post_commit",
        status=(
            SideEffectExecutionStatus.COMPLETE
            if abstract_success
            else SideEffectExecutionStatus.FAILED
        ),
        blocking=False,
        error=abstract_error,
        recovery_strategy=(
            f"life-index generate-index --month {year:04d}-{month:02d}" if abstract_error else None
        ),
    )

    try:
        updated_indices = _update_indices(
            topic=data.get("topic"),
            project=data.get("project"),
            tags=data.get("tags", []),
            journal_path=journal_path,
            data=data,
            timer=timer,
        )
    except Exception as exc:
        updated_indices = list(getattr(exc, "updated_indices", []))
        _record_side_effect(
            result,
            name="legacy_indices",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy="life-index generate-index",
        )
    else:
        _record_side_effect(
            result,
            name="legacy_indices",
            phase="post_commit",
            status=SideEffectExecutionStatus.COMPLETE,
            blocking=False,
        )

    try:
        source_rel_path = _journal_rel_path(journal_path)
    except Exception as exc:
        source_rel_path = None
        _record_side_effect(
            result,
            name="metadata_relations",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy="life-index index --rebuild",
        )
    # Metadata relations and pending freshness are independent post-commit facts.
    if source_rel_path is not None:
        try:
            _update_metadata_relations(source_rel_path, data)
        except Exception as exc:
            _record_side_effect(
                result,
                name="metadata_relations",
                phase="post_commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=False,
                error=str(exc),
                recovery_strategy="life-index index --rebuild",
            )
        else:
            _record_side_effect(
                result,
                name="metadata_relations",
                phase="post_commit",
                status=SideEffectExecutionStatus.COMPLETE,
                blocking=False,
            )

    # Keep the metadata cache current at write time so the next search does not
    # re-read the archive (non-blocking; recovery is index --rebuild or the
    # next search's reconcile pass).
    try:
        upserted_row = upsert_journal_cache_row(journal_path, get_journals_dir())
        if upserted_row is None:
            raise RuntimeError("metadata cache row upsert produced no row")
    except Exception as exc:
        _record_side_effect(
            result,
            name="metadata_cache_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy="life-index index --rebuild",
        )
    else:
        _record_side_effect(
            result,
            name="metadata_cache_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.COMPLETE,
            blocking=False,
        )

    # Write the journal's FTS row through from the committed file so the next
    # search sees it without an archive-wide incremental scan. The row is
    # built by the same parse path a full rebuild uses (non-blocking; on
    # failure the pending queue plus the next search preflight repair it).
    fts_row_failed = False
    try:
        fts_row_doc = upsert_fts_row(journal_path, get_journals_dir())
        if fts_row_doc is None:
            raise RuntimeError("FTS row write-through produced no row")
    except Exception as exc:
        fts_row_failed = True
        _record_side_effect(
            result,
            name="fts_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.FAILED,
            blocking=False,
            error=str(exc),
            recovery_strategy="life-index index",
        )
    else:
        _record_side_effect(
            result,
            name="fts_row",
            phase="post_commit",
            status=SideEffectExecutionStatus.COMPLETE,
            blocking=False,
        )

    if not fts_row_failed:
        # The FTS row is already current: nothing is left pending.
        _record_side_effect(
            result,
            name="mark_pending",
            phase="post_commit",
            status=SideEffectExecutionStatus.SKIPPED,
            blocking=False,
        )
    else:
        try:
            if source_rel_path is None:
                raise RuntimeError("canonical journal rel_path is unavailable")
            mark_pending(source_rel_path)
        except Exception as exc:
            _record_side_effect(
                result,
                name="mark_pending",
                phase="post_commit",
                status=SideEffectExecutionStatus.FAILED,
                blocking=False,
                error=str(exc),
                recovery_strategy="life-index index --rebuild",
            )
        else:
            logger.info(f"已标记待索引更新: {source_rel_path}")
            _record_side_effect(
                result,
                name="mark_pending",
                phase="post_commit",
                status=SideEffectExecutionStatus.QUEUED,
                blocking=False,
            )

    try:
        with timer.measure("index_b_update"):
            index_b_result = refresh_index_b(False)
        index_b_success = bool(index_b_result.get("success"))
        index_b_error = (
            str(index_b_result.get("error") or "Index B refresh failed")
            if not index_b_success
            else None
        )
    except Exception as exc:
        index_b_result = {"success": False, "error": str(exc)}
        index_b_success = False
        index_b_error = str(exc)
    _record_side_effect(
        result,
        name="index_b",
        phase="post_commit",
        status=(
            SideEffectExecutionStatus.COMPLETE
            if index_b_success
            else SideEffectExecutionStatus.FAILED
        ),
        blocking=False,
        error=index_b_error,
        recovery_strategy=("life-index index-tree ensure --json" if not index_b_success else None),
    )

    result["monthly_abstract_updated"] = abstract_result
    result["index_b_updated"] = index_b_result
    if abstract_error:
        result["monthly_abstract_error"] = abstract_error
    result["updated_indices"] = updated_indices


def _commit_journal_to_disk(
    *,
    data: Dict[str, Any],
    result: Dict[str, Any],
    journal_path: Path,
    month_dir: Path,
    date_str: str,
    year: int,
    month: int,
    full_content: str,
    entry_id: str,
    timer: Timer,
    attachment_staging: AttachmentStaging | None,
) -> Path:
    """Commit primary bytes, then refresh projections for the created path."""
    journal_path = _commit_primary_journal_and_attachments(
        result=result,
        journal_path=journal_path,
        month_dir=month_dir,
        date_str=date_str,
        full_content=full_content,
        entry_id=entry_id,
        timer=timer,
        attachment_staging=attachment_staging,
    )
    _update_postcommit_derived_projections(
        data=data,
        result=result,
        journal_path=journal_path,
        year=year,
        month=month,
        timer=timer,
    )
    return journal_path


def _degrade_committed_envelope(
    result: Dict[str, Any],
    exc: Exception,
    *,
    confirmation_context: tuple[Path, str, str] | None = None,
    log_recovery: bool = False,
) -> None:
    """Record one committed-envelope failure without changing durable truth."""
    if confirmation_context is not None:
        journal_path, location, weather = confirmation_context
        _set_committed_confirmation_fallback(result, journal_path, location, weather)
    result["error"] = None
    if log_recovery:
        _log_committed_recovery(
            "error", "post-commit envelope assembly failed: %s", exc, exc_info=True
        )
    _record_side_effect(
        result,
        name="postcommit_envelope",
        phase="post_commit",
        status=SideEffectExecutionStatus.FAILED,
        blocking=False,
        error=str(exc),
        recovery_strategy="inspect this committed journal by journal_path",
    )
    result.update(
        {
            "success": True,
            "write_outcome": WriteOutcome.SUCCESS_DEGRADED,
            "index_status": IndexStatus.DEGRADED,
            "side_effects_status": SideEffectsStatus.DEGRADED,
        }
    )


# ---------------------------------------------------------------------------
# Post-write confirmation: extracted to tools/write_journal/confirmation.py.
# The thin wrappers below pass this module's bindings so the seams that
# fault-injection and contract tests patch on ``tools.write_journal.core``
# stay authoritative.
# ---------------------------------------------------------------------------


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
) -> Dict[str, Any]:
    """Apply post-write confirmation decisions via edit_journal."""
    return _confirmation.apply_confirmation_updates(
        journal_path=journal_path,
        location=location,
        weather=weather,
        approved_related_entries=approved_related_entries,
        approved_related_candidate_ids=approved_related_candidate_ids,
        rejected_related_entries=rejected_related_entries,
        rejected_related_candidate_ids=rejected_related_candidate_ids,
        candidate_context=candidate_context,
        init_metadata_cache_fn=init_metadata_cache,
        build_journal_path_fields_fn=build_journal_path_fields,
        get_journals_dir_fn=get_journals_dir,
        resolve_user_data_dir_fn=resolve_user_data_dir,
        get_backlinked_by_fn=get_backlinked_by,
    )


def _handle_dry_run(
    result: Dict[str, Any],
    journal_path: Path,
    location: str,
    weather: str,
    full_content: str,
    timer: Timer,
) -> Dict[str, Any]:
    """Handle dry_run early return: set path, preview, and metrics."""
    _record_side_effect(
        result,
        name="write_preview",
        phase="preview",
        status=SideEffectExecutionStatus.COMPLETE,
        blocking=False,
    )
    result.update(
        derive_write_statuses(
            result["side_effects"],
            needs_confirmation=result["needs_confirmation"],
            preview=True,
        )
    )
    result["journal_path"] = str(journal_path)
    result["confirmation"] = _build_confirmation_payload(
        journal_path=str(journal_path),
        location=location,
        weather=weather,
        related_candidates=result["related_candidates"],
        auto_filled_fields=_confirmation_auto_filled_fields(result),
        pending_approval_candidates=bool(result["related_candidates"]),
        # A preview commits nothing, so its payload must not claim persistence.
        persisted=False,
    )
    result["content_preview"] = full_content[:500]
    timer.stop()
    result["metrics"] = timer.to_dict()
    return result


def _unwritable_payload_key(data: Dict[str, Any]) -> Any | None:
    """The first payload key that would be written as a frontmatter key but may not be.

    Keys reach the serializer for every payload key except ``content`` (the
    body) and ``_``-prefixed keys (the serializer skips those), so exactly
    those keys follow the one shared key rule
    (:func:`frontmatter.unwritable_frontmatter_key`) — the same rule
    ``edit`` applies to its update keys.
    """
    for key in data:
        if key == "content" or (isinstance(key, str) and key.startswith("_")):
            continue
        if unwritable_frontmatter_key(key):
            return key
    return None


def _reserved_key_refusal(reserved_key: str) -> Dict[str, Any]:
    """Return the E0001 refusal envelope for a reserved payload key."""
    if reserved_key == "id":
        logger.warning("write 拒绝保留键 id")
        return create_error_response(
            ErrorCode.INVALID_INPUT,
            "id is assigned by write itself when the entry is created;"
            " a caller cannot supply it",
            {"field": "id"},
            "Remove id from the payload and retry; nothing was written",
        )
    if reserved_key == "kind":
        logger.warning("write 拒绝保留键 kind")
        return create_error_response(
            ErrorCode.INVALID_INPUT,
            "kind is the file-kind declaration owned by the tool that writes"
            " the file; a journal written by write never carries a kind field",
            {"field": "kind"},
            "Remove kind from the payload and retry; nothing was written",
        )
    # A note is only worth something because `fragment note` checked
    # its basis; a caller-planted boundary would forge that guarantee.
    logger.warning("write 拒绝保留键 notes_boundary")
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        "notes_boundary is an internal key of the fragment notes"
        " mechanism; only `fragment note` writes it",
        {"field": "notes_boundary"},
        "Remove notes_boundary from the payload and retry; nothing was written",
    )


def _attachments_refusal(
    message: str,
    field: str,
    extra_details: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Build the E0001 refusal envelope for one malformed attachments input."""
    details: Dict[str, Any] = {"field": field}
    if extra_details:
        details.update(extra_details)
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        message,
        details,
        "Fix the attachments field and retry; nothing was written",
    )


def _validate_attachment_item(item: Any, index: int) -> Dict[str, Any] | None:
    """Validate one ``attachments[i]`` item; return the E0001 refusal or None.

    A string item must name a non-blank existing-file path (never a
    directory). A dict item must provide exactly one usable ``source_path``
    (local file) or ``source_url`` (download) plus optional typed metadata
    (``description``/``content_type`` strings, ``size`` int). Everything else
    is rejected here so the save-first pipeline never stages bytes for a
    malformed item.
    """
    field = f"attachments[{index}]"

    if isinstance(item, str):
        stripped = item.strip()
        if not stripped:
            return _attachments_refusal(
                f"{field} is a blank string; a string attachment must be a" " non-empty file path",
                field,
            )
        if os.path.isdir(stripped):
            return _attachments_refusal(f"{field} is a directory, not a file", field)
        return None

    if not isinstance(item, dict):
        return _attachments_refusal(
            f"{field} must be a file path string or an attachment object"
            ' with "source_path" or "source_url"',
            field,
        )

    source_path = item.get("source_path")
    source_url = item.get("source_url")
    for key, value in (("source_path", source_path), ("source_url", source_url)):
        if key in item and (not isinstance(value, str) or not value.strip()):
            return _attachments_refusal(
                f"{field}.{key} must be a non-blank string when present",
                f"{field}.{key}",
            )

    path_present = isinstance(source_path, str) and bool(source_path.strip())
    url_present = isinstance(source_url, str) and bool(source_url.strip())

    if not path_present and not url_present:
        extra: Dict[str, Any] | None = None
        message = (
            f'{field} requires "source_path" (local file) or "source_url"'
            " (download); one and only one of them"
        )
        if "path" in item:
            extra = {"offending_key": "path"}
            message += '; "path" is not supported; use "source_path"'
        return _attachments_refusal(message, f"{field}.source_path", extra)

    if path_present and url_present:
        return _attachments_refusal(
            f"{field} is ambiguous: provide either source_path or source_url," " not both",
            field,
        )

    if path_present and os.path.isdir(str(source_path)):
        return _attachments_refusal(
            f"{field}.source_path is a directory, not a file",
            f"{field}.source_path",
        )

    description = item.get("description")
    if "description" in item and not isinstance(description, str):
        return _attachments_refusal(
            f"{field}.description must be a string when present",
            f"{field}.description",
        )
    content_type = item.get("content_type")
    if "content_type" in item and not isinstance(content_type, str):
        return _attachments_refusal(
            f"{field}.content_type must be a string when present",
            f"{field}.content_type",
        )
    size = item.get("size")
    if "size" in item and (isinstance(size, bool) or not isinstance(size, int)):
        return _attachments_refusal(
            f"{field}.size must be an integer when present",
            f"{field}.size",
        )
    return None


def _validate_attachments_input(data: Dict[str, Any]) -> Dict[str, Any] | None:
    """Fail-closed shape check for ``data["attachments"]``.

    Returns the E0001 refusal envelope, or None when the input is absent or
    well-formed. Runs at the write input boundary — before weather lookup,
    enrichment, locking, URL downloads, or attachment staging — so a
    malformed batch leaves zero journal or attachment side effects, on both
    the real write and ``--dry-run``. Per-item failures that are NOT shape
    errors (a valid ``source_path`` that does not exist on disk, a valid
    ``source_url`` whose download fails) stay downstream save-first facts.
    """
    attachments = data.get("attachments")
    if attachments is None:
        return None
    if not isinstance(attachments, list):
        return _attachments_refusal(
            "attachments must be a list of file path strings or attachment" " objects",
            "attachments",
        )
    for index, item in enumerate(attachments):
        error = _validate_attachment_item(item, index)
        if error is not None:
            return error
    return None


def _resolve_date(data: Dict[str, Any]) -> str:
    """Resolve the entry date, shallow-copying field_sources when auto-filled."""
    date_str = str(data.get("date") or "").strip()
    if date_str:
        return date_str
    date_str = current_local_date_iso()
    data["date"] = date_str
    # Shallow-copy the caller's `field_sources` before adding the auto
    # date: the caller's own dict never gains a key from a write call
    # (the same rule `_resolve_location_and_weather` applies when it
    # drops a stale location source).
    existing_sources = data.get("field_sources")
    copied_sources = dict(existing_sources) if isinstance(existing_sources, dict) else {}
    copied_sources["date"] = "auto"
    data["field_sources"] = copied_sources
    return date_str


def write_journal(data: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
    """Write a journal entry and return the agent-facing result envelope."""
    timer = Timer().start()
    result = _init_write_result()

    try:
        bad_key = _unwritable_payload_key(data)
        if bad_key is not None:
            logger.warning("write 拒绝不可写入的 payload 键：%r", bad_key)
            return create_error_response(
                ErrorCode.INVALID_INPUT,
                "payload keys that become frontmatter keys must be non-empty"
                " stripped strings without line breaks or ':'",
                {"field": bad_key if isinstance(bad_key, str) else repr(bad_key)},
                "Fix the field name and retry; nothing was written",
            )
        reserved_key = _payload_spells_reserved_key(data)
        if reserved_key is not None:
            return _reserved_key_refusal(reserved_key)

        # Fail-closed attachments shape check: before weather, enrichment,
        # locking, downloads, or staging, so a malformed batch can never
        # leave a partial journal or attachment side effect.
        attachments_error = _validate_attachments_input(data)
        if attachments_error is not None:
            logger.warning("write 拒绝非法 attachments 输入")
            return attachments_error

        # The entry's durable id: generated once per call, stored in the
        # committed journal, and returned as `id` from the moment the journal
        # file is committed. The rendered content carries it, so a publish
        # retry inside this call reuses the same id. The caller's dictionary
        # never gains the key; only the render payload carries it.
        entry_id = new_entry_id()
        date_str = _resolve_date(data)

        logger.info(f"开始写入日志：date={date_str}, title={data.get('title', 'N/A')}")

        location, weather = _resolve_location_and_weather(data, result, timer)
        _enrich_entities(data, result)
        _resolve_related_candidates(data, result, location, weather)

        logger.debug("获取文件锁...")
        with timer.measure("lock_acquire"):
            lock = FileLock(get_journals_lock_path(), timeout=FILE_LOCK_TIMEOUT_DEFAULT)

        try:
            with lock:
                journal_path, month_dir, year, month = _generate_journal_path(date_str, timer)
                attachment_staging = _process_attachments(data, result, date_str, dry_run, timer)
                try:
                    # write 产物在所有平台上都是 LF：正文里携带的 CRLF 或
                    # 孤立 CR 统一归一为 LF，新日志不含任何 CR。既有文件
                    # 不做迁移。渲染载荷是调用方字典的浅拷贝加生成的 id：
                    # 调用方字典本身不获得 id。
                    full_content = normalize_lf(format_content({**data, "id": entry_id}))
                except (ValueError, OSError, IOError, RuntimeError) as exc:
                    if attachment_staging is not None and attachment_staging.stage_root is not None:
                        cleanup_errors = discard_attachment_staging(attachment_staging)
                        if cleanup_errors:
                            leftover_paths = "; ".join(cleanup_errors)
                            _update_side_effect_record(
                                result,
                                name="attachments",
                                status=SideEffectExecutionStatus.FAILED,
                                error=f"{exc}; staging cleanup failed: {leftover_paths}",
                                recovery_strategy=(
                                    f"remove the transaction staging path: {leftover_paths}; "
                                    "then fix the journal payload and retry the write"
                                ),
                            )
                        else:
                            _update_side_effect_record(
                                result,
                                name="attachments",
                                status=SideEffectExecutionStatus.COMPENSATED,
                                error=str(exc),
                                recovery_strategy=(
                                    "fix the journal payload, then retry the write; "
                                    "no journal was committed"
                                ),
                            )
                    raise

                # Read the final rendered journal back with the public reader:
                # the stored id must be the generated id, and the rendered
                # frontmatter must carry no kind, or the payload forged a file
                # shape the key rules did not catch. Nothing is written.
                stored_metadata, _stored_body = parse_frontmatter(full_content)
                if stored_metadata.get("id") != entry_id:
                    logger.warning("write 渲染读回的存储 id 与生成 id 不一致")
                    if attachment_staging is not None and attachment_staging.stage_root is not None:
                        staging_cleanup = discard_attachment_staging(attachment_staging)
                        if staging_cleanup:
                            _update_side_effect_record(
                                result,
                                name="attachments",
                                status=SideEffectExecutionStatus.FAILED,
                                error=(
                                    "rendered journal does not read back with the generated id;"
                                    " staging cleanup failed"
                                ),
                                recovery_strategy=(
                                    "remove the transaction staging path: "
                                    f"{'; '.join(staging_cleanup)}; then fix the journal payload"
                                ),
                            )
                    return create_error_response(
                        ErrorCode.INVALID_INPUT,
                        "the rendered journal does not read back with the generated"
                        " entry id; the payload must not forge the file shape",
                        {"field": "id"},
                        "Remove payload keys that break the frontmatter block and"
                        " retry; nothing was written",
                    )
                if "kind" in stored_metadata:
                    logger.warning("write 渲染读回的 frontmatter 带有 kind，判定为伪造")
                    if attachment_staging is not None and attachment_staging.stage_root is not None:
                        staging_cleanup = discard_attachment_staging(attachment_staging)
                        if staging_cleanup:
                            _update_side_effect_record(
                                result,
                                name="attachments",
                                status=SideEffectExecutionStatus.FAILED,
                                error=(
                                    "rendered journal does not read back without a kind field;"
                                    " staging cleanup failed"
                                ),
                                recovery_strategy=(
                                    "remove the transaction staging path: "
                                    f"{'; '.join(staging_cleanup)}; then fix the journal payload"
                                ),
                            )
                    return create_error_response(
                        ErrorCode.INVALID_INPUT,
                        "the rendered journal must not carry a kind field;"
                        " write journals are never kind-marked fragments or digests",
                        {"field": "kind"},
                        "Remove payload keys that break the frontmatter block and"
                        " retry; nothing was written",
                    )

                if dry_run:
                    return _handle_dry_run(
                        result, journal_path, location, weather, full_content, timer
                    )

                journal_path = _commit_journal_to_disk(
                    data=data,
                    result=result,
                    journal_path=journal_path,
                    month_dir=month_dir,
                    date_str=date_str,
                    year=year,
                    month=month,
                    full_content=full_content,
                    entry_id=entry_id,
                    timer=timer,
                    attachment_staging=attachment_staging,
                )
                try:
                    result["entity_candidate_pool"] = capture_write_time_candidates(
                        metadata=data,
                        candidates=result.get("entity_candidates", []),
                        journal_path=journal_path,
                    )
                except Exception as exc:
                    _record_side_effect(
                        result,
                        name="entity_candidates",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.FAILED,
                        blocking=False,
                        error=str(exc),
                        recovery_strategy=(
                            "inspect the committed journal, then propose any missing "
                            "entity candidates with life-index entity --propose"
                        ),
                    )
                else:
                    _record_side_effect(
                        result,
                        name="entity_candidates",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.COMPLETE,
                        blocking=False,
                    )

        except LockTimeoutError as e:
            logger.error(f"文件锁超时：{e}")
            return create_error_response(
                ErrorCode.LOCK_TIMEOUT,
                f"无法获取写入锁，请稍后重试：{e}",
                {
                    "lock_path": str(get_journals_lock_path()),
                    "timeout": FILE_LOCK_TIMEOUT_DEFAULT,
                },
                "等待几秒后重试，或检查是否有其他进程正在写入",
            )

        try:
            confirmation_snapshot_error = _build_post_write_confirmation(
                result,
                journal_path,
                location,
                weather,
                _write_confirmation_candidate_snapshot,
            )
        except Exception as exc:
            confirmation_snapshot_error = str(exc)
            _set_committed_confirmation_fallback(result, journal_path, location, weather)
            _log_committed_recovery("warning", "post-commit confirmation assembly failed: %s", exc)
        _record_side_effect(
            result,
            name="confirmation_snapshot",
            phase="post_commit",
            status=(
                SideEffectExecutionStatus.FAILED
                if confirmation_snapshot_error
                else SideEffectExecutionStatus.COMPLETE
            ),
            blocking=False,
            error=confirmation_snapshot_error,
            recovery_strategy=(
                "confirm this committed journal by journal_path"
                if confirmation_snapshot_error
                else None
            ),
        )

    except _PublishCollision as exc:
        message = (
            f"journal publish collided {_MAX_PUBLISH_ATTEMPTS} times near {exc.last_path}; "
            "existing files were not modified"
        )
        collision_details: Dict[str, Any] = {"last_allocated_path": str(exc.last_path)}
        suggestion = "retry the write; existing files were not modified"
        if exc.leftover_attachments:
            message += "; attachment compensation failed"
            collision_details["leftover_attachments"] = list(exc.leftover_attachments)
            suggestion += "; inspect details.leftover_attachments before retrying"
        error = create_error_response(
            ErrorCode.PUBLISH_COLLISION,
            message,
            collision_details,
            suggestion,
        )
        error["side_effects"] = result["side_effects"]
        return error
    except _JournalPublishFailed as exc:
        message = str(exc)
        publish_details: Dict[str, Any] = {"os_error": exc.os_error}
        suggestion = (
            "use a data directory on a filesystem that supports hard links, "
            "then retry the write; no journal was committed"
        )
        if exc.leftover_attachments:
            message += "; attachment compensation failed"
            publish_details["leftover_attachments"] = list(exc.leftover_attachments)
            suggestion += "; inspect details.leftover_attachments before retrying"
        error = create_error_response(
            ErrorCode.WRITE_FAILED,
            message,
            publish_details,
            suggestion,
        )
        error["side_effects"] = result["side_effects"]
        return error
    except (ValueError, IOError, RuntimeError, OSError) as e:
        if _journal_was_committed(result):
            _degrade_committed_envelope(
                result,
                e,
                confirmation_context=(
                    Path(result["journal_path"] or journal_path),
                    location,
                    weather,
                ),
                log_recovery=True,
            )
        else:
            logger.error(f"写入日志失败：{e}", exc_info=True)
            result["error"] = str(e)

    except Exception as exc:
        if not _journal_was_committed(result):
            raise
        _degrade_committed_envelope(
            result,
            exc,
            confirmation_context=(Path(result["journal_path"] or journal_path), location, weather),
            log_recovery=True,
        )

    try:
        timer.stop()
        result["metrics"] = timer.to_dict()
    except Exception as exc:
        if not _journal_was_committed(result):
            raise
        _degrade_committed_envelope(result, exc)

    try:
        result.update(
            derive_write_statuses(
                result["side_effects"],
                needs_confirmation=result["needs_confirmation"],
            )
        )
    except Exception as exc:
        if not _journal_was_committed(result):
            raise
        _degrade_committed_envelope(result, exc)

    if result["success"]:
        try:
            logger.info(f"写入完成，总耗时：{result['metrics'].get('total_ms', 0):.2f}ms")
        except Exception as exc:
            _degrade_committed_envelope(result, exc)

    return result
