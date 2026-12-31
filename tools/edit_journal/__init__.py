#!/usr/bin/env python3
"""
Life Index - Edit Journal Tool
编辑已存在的日志文件，支持 frontmatter 字段修改和正文编辑

Usage:
    python -m tools.edit_journal --journal "Journals/2026/03/life-index_2026-03-05_001.md" \\
        --set-location "Beijing, China" --set-weather "多云"

Public API:
    from tools.edit_journal import edit_journal
    result = edit_journal(journal_path=path, frontmatter_updates={"weather": "晴天"})
"""

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

# 导入配置 (relative imports from parent tools package)
from ..lib.paths import get_journals_dir, get_by_topic_dir, get_user_data_dir, resolve_user_data_dir
from ..lib.fragment_notes import (
    boundary_of,
    region_append_separator,
    split_fragment_notes,
    split_suffix_region,
)
from ..lib.frontmatter import (
    empty_indexable_metadata,
    format_frontmatter,
    frontmatter_rewrite_blocker,
    normalize_indexable_metadata,
    parse_frontmatter,
    parse_journal_file,
    same_value,
    unwritable_frontmatter_key,
)
from ..lib.journal_files import (
    JournalFileKind,
    classify_journal_path,
    display_label,
    is_live_fragment_path,
    is_new_form_fragment,
)
from ..lib.file_lock import FileLock, LockTimeoutError, get_journals_lock_path
from ..lib.errors import ErrorCode, create_error_response
from ..lib.journal_rewrite import (
    OutgoingJournalRefused,
    ensure_replaceable_journal,
    normalize_lf,
    render_frontmatter_block,
    replace_journal_bytes,
    split_journal_bytes,
    verify_outgoing_journal,
)
from ..lib.logger import get_logger
from ..lib.metadata_cache import (
    init_metadata_cache,
    replace_entry_relations,
    upsert_journal_cache_row,
)
from ..lib.search_index import upsert_fts_row
from ..lib.workflow_signals import (
    SideEffectExecutionStatus,
    derive_write_statuses,
    record_side_effect as _record_side_effect,
)
from ..lib.revisions import save_revision_bytes
from ..lib.pending_writes import mark_pending
from ..lib.photo_exif import compact_attachment_exif, inspect_image_file
from ..lib.schema import fragment_date_problem
from ..lib.text_normalize import normalize_text_list
from ..lib.topics import topic_warnings
from ..write_journal.attachments import (
    AttachmentStaging,
    compensate_published_attachments,
    discard_attachment_staging,
    process_attachments,
    publish_staged_attachments,
    stage_attachments,
)
from ..write_journal.index_updater import (
    build_index_filename,
    refresh_index_b,
    remove_index_entry,
    update_project_index,
    update_tag_indices,
    update_topic_index,
)
from ..write_journal.utils import convert_path_for_platform

logger = get_logger(__name__)


def parse_journal(file_path: Path) -> Tuple[Dict[str, Any], str]:
    """
    解析日志文件，返回 (frontmatter_dict, content_body)
    使用 lib/frontmatter 模块实现
    """
    metadata = parse_journal_file(file_path)
    return metadata, metadata.get("_body", "")


# format_frontmatter 已移至 lib/frontmatter 模块


def remove_from_index(index_file: Path, journal_filename: str) -> bool:
    """从索引文件中移除指定日志条目"""
    removed = remove_index_entry(index_file, journal_filename)
    if removed:
        logger.debug(f"从索引移除：{journal_filename}")
        logger.info(f"已更新索引文件：{index_file.name}")
    return removed


def add_to_index(
    index_file: Path, journal_path: Path, data: Dict[str, Any], body: str = ""
) -> None:
    """添加日志条目到索引文件

    The bracket text is the one display label (title, else first body line,
    else file name); a title is never invented here.
    """
    date_str = data.get("date", "")[:10] if data.get("date") else ""
    indexable = normalize_indexable_metadata(data) or empty_indexable_metadata()
    title = display_label(indexable["title"], body, journal_path)
    try:
        rel_path = os.path.relpath(journal_path, get_journals_dir().parent).replace("\\", "/")
    except ValueError:
        # Cross-drive on Windows: fallback to absolute path
        rel_path = str(journal_path).replace("\\", "/")

    entry = f"- [{date_str}] [{title}]({rel_path})"

    get_by_topic_dir().mkdir(parents=True, exist_ok=True)

    if index_file.exists():
        content = index_file.read_text(encoding="utf-8")
        if entry not in content:
            with open(index_file, "a", encoding="utf-8") as f:
                f.write(entry + "\n")
            logger.debug(f"添加条目到索引：{index_file.name}")
    else:
        # 确定索引类型和名称
        name = index_file.stem.replace("主题_", "").replace("项目_", "").replace("标签_", "")
        if index_file.stem.startswith("主题_"):
            header = f"# 主题：{name}\n\n"
        elif index_file.stem.startswith("项目_"):
            header = f"# 项目：{name}\n\n"
        elif index_file.stem.startswith("标签_"):
            header = f"# 标签：{name}\n\n"
        else:
            header = f"# {name}\n\n"

        with open(index_file, "w", encoding="utf-8") as f:
            f.write(header + entry + "\n")
        logger.info(f"创建索引文件：{index_file.name}")


def update_indices_for_change(
    journal_path: Path, old_data: Dict[str, Any], new_data: Dict[str, Any], body: str = ""
) -> List[str]:
    """
    根据数据变更更新索引
    返回更新的索引文件列表

    Index filenames come from the one shared ``build_index_filename`` rule
    (configurable prefixes + sanitized names), and additions are written by
    the one shared index updater ``write`` uses, so a tag containing ``/``
    and a custom configured prefix land in exactly the same index file for
    ``write`` and ``edit``.
    """
    updated_indices = []
    journal_filename = journal_path.name
    # The index updater builds its entry from the same fields write does:
    # display_label and get_summary need the body as ``content``.
    index_data = {**new_data, "content": body}

    # 检查 topic 变更（按规范化值和目标索引路径比较，避免原始写法与规范路径漂移）
    old_topics = normalize_text_list(old_data.get("topic"))
    new_topics = normalize_text_list(new_data.get("topic"))
    old_topic_files = {
        get_by_topic_dir() / build_index_filename("topic", t) for t in old_topics if t
    }
    new_topic_files = {
        get_by_topic_dir() / build_index_filename("topic", t) for t in new_topics if t
    }

    # 移除旧 topic 索引（仅移除不再属于新目标路径的文件）
    for idx_file in sorted(old_topic_files - new_topic_files):
        logger.info(f"检测到 topic 变更：移除 {idx_file.name}")
        if remove_from_index(idx_file, journal_filename):
            updated_indices.append(str(idx_file))

    # 添加/原地刷新新 topic 索引（按 journal 链接去重，不产生重复行）
    if new_topics:
        for idx_file in update_topic_index(new_topics, journal_path, index_data):
            if str(idx_file) not in updated_indices:
                updated_indices.append(str(idx_file))

    # 检查 project 变更
    old_project = str(old_data.get("project") or "").strip()
    new_project = str(new_data.get("project") or "").strip()
    old_project_file = (
        get_by_topic_dir() / build_index_filename("project", old_project) if old_project else None
    )
    new_project_file = (
        get_by_topic_dir() / build_index_filename("project", new_project) if new_project else None
    )

    if old_project != new_project:
        logger.info(f"检测到 project 变更：{old_project} -> {new_project}")
        # 移除旧 project 索引（仅当目标文件路径变化时）
        if old_project_file is not None and old_project_file != new_project_file:
            if remove_from_index(old_project_file, journal_filename):
                if str(old_project_file) not in updated_indices:
                    updated_indices.append(str(old_project_file))

        # 添加/原地刷新新 project 索引
        if new_project:
            added_file = update_project_index(new_project, journal_path, index_data)
            if added_file is not None and str(added_file) not in updated_indices:
                updated_indices.append(str(added_file))

    # 检查 tags 变更（与 index_updater 共用 normalize_text_list 和目标索引路径去重）
    old_tags = normalize_text_list(old_data.get("tags"))
    new_tags = normalize_text_list(new_data.get("tags"))
    old_tag_files = {get_by_topic_dir() / build_index_filename("tag", t) for t in old_tags if t}
    new_tag_files = {get_by_topic_dir() / build_index_filename("tag", t) for t in new_tags if t}

    # 移除旧 tag 索引（仅移除不再被任何保留标签命中的文件）
    for idx_file in sorted(old_tag_files - new_tag_files):
        logger.debug(f"检测到 tag 移除：{idx_file.name}")
        if remove_from_index(idx_file, journal_filename):
            if str(idx_file) not in updated_indices:
                updated_indices.append(str(idx_file))

    # 添加新 tag 索引（仅对新增目标路径写入，原地按链接去重）
    tags_to_add = [
        t
        for t in new_tags
        if t and (get_by_topic_dir() / build_index_filename("tag", t)) not in old_tag_files
    ]
    if tags_to_add:
        for idx_file in update_tag_indices(tags_to_add, journal_path, index_data):
            if str(idx_file) not in updated_indices:
                updated_indices.append(str(idx_file))

    return updated_indices


def _normalize_to_list(value: Any) -> List[str]:
    """将值规范化为字符串列表"""
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v]
    if isinstance(value, str):
        return [value]
    return []


def _is_private_key(key: Any) -> bool:
    """Whether a metadata key is an internal ``_``-prefixed string key.

    ``parse_journal_file`` adds such keys itself. A non-string key is never
    private, and this predicate must not raise on one: the rewrite guard runs
    first, but the filter may not depend on that.
    """
    return isinstance(key, str) and key.startswith("_")


def _rewrite_refusal(journal_path: Path, content: str) -> Optional[Dict[str, Any]]:
    """The E0202 envelope when ``content``'s frontmatter cannot be written back."""
    blocker = frontmatter_rewrite_blocker(content)
    if blocker is None:
        return None
    logger.warning(f"frontmatter 无法安全重写（{blocker}）：{journal_path}")
    return create_error_response(
        ErrorCode.FRONTMATTER_INVALID,
        f"Frontmatter cannot be rewritten without loss: {blocker}",
        {"path": str(journal_path), "reason": blocker},
        "Leave the file unchanged and report the file and reason to the user;"
        " do not retry or repair it automatically",
    )


def _no_block_refusal(journal_path: Path) -> Dict[str, Any]:
    """The E0202 envelope when the file has no byte-level frontmatter block."""
    logger.warning(f"文件没有可解析的 frontmatter 区块，拒绝重写：{journal_path}")
    return create_error_response(
        ErrorCode.FRONTMATTER_INVALID,
        "Frontmatter cannot be rewritten without loss: the file has no frontmatter block",
        {"path": str(journal_path), "reason": "no_frontmatter_block"},
        "Leave the file unchanged and report the file and reason to the user;"
        " do not retry or repair it automatically",
    )


def _not_round_trippable_refusal(journal_path: Path) -> Dict[str, Any]:
    """The E0202 envelope when the outgoing file fails its read-back check."""
    logger.warning(f"重写结果无法无损读回（not_round_trippable），拒绝提交：{journal_path}")
    return create_error_response(
        ErrorCode.FRONTMATTER_INVALID,
        "Frontmatter cannot be rewritten without loss: not_round_trippable",
        {"path": str(journal_path), "reason": "not_round_trippable"},
        "Leave the file unchanged and report the file and reason to the user;"
        " do not retry or repair it automatically",
    )


def _strip_cjk_spaces(path_str: str) -> str:
    """Remove accidental spaces between ASCII and CJK inside a file name."""
    dir_part = os.path.dirname(path_str)
    filename = os.path.basename(path_str)
    if not filename:
        return path_str
    filename = re.sub(r"([\x00-\x7F])\s+([\u4e00-\u9fff])", r"\1\2", filename)
    filename = re.sub(r"([\u4e00-\u9fff])\s+([\x00-\x7F])", r"\1\2", filename)
    if dir_part:
        return os.path.join(dir_part, filename)
    return filename


def _resolve_add_attachment_source(source_path: str, converted_path: str) -> Optional[str]:
    """Resolve one attachment source like ``write_journal.attachments``.

    The same resolution ladder as the shared attachment processor: exact
    path, cross-platform converted path, then the CJK-space tolerant forms.
    """
    if os.path.exists(source_path):
        return source_path
    if converted_path != source_path and os.path.exists(converted_path):
        return converted_path
    stripped_source = _strip_cjk_spaces(source_path)
    if stripped_source != source_path and os.path.exists(stripped_source):
        return stripped_source
    if converted_path != source_path:
        stripped_converted = _strip_cjk_spaces(converted_path)
        if stripped_converted != converted_path and os.path.exists(stripped_converted):
            return stripped_converted
    return None


def _normalize_existing_attachments(value: Any) -> List[Any]:
    """Existing locked attachments preserved verbatim as a list.

    ``None`` becomes ``[]``; a single string/dict becomes ``[value]``; a list
    becomes a shallow copy of itself, keeping entry order and shapes.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def _remove_attachment_input_refusal(
    journal_path: Path, message: str, details: Dict[str, Any], suggestion: str
) -> Dict[str, Any]:
    """The E0001 envelope for an invalid ``remove_attachments`` request."""
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        message,
        {"path": str(journal_path), "field": "remove_attachments", **details},
        suggestion,
    )


def _normalize_attachment_reference_path(raw_path: str) -> str:
    """Canonical comparison form for one attachment reference path.

    Backslashes and redundant ``.``/``..`` segments are normalized, and every
    form that reaches the archive (``../../../attachments/...``,
    ``attachments/...``, or an absolute path through it) compares as the same
    ``attachments/...`` key so legacy strings and stored dict paths match.
    """
    text = raw_path.strip().replace("\\", "/")
    if not text:
        return ""
    parts: List[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            else:
                parts.append(part)
            continue
        parts.append(part)
    for index, part in enumerate(parts):
        if part == "attachments":
            return "/".join(parts[index:])
    return "/".join(parts)


def _attachment_entry_keys(entry: Any) -> Tuple[set[str], set[str]]:
    """The (normalized path keys, exact filename keys) of one stored entry."""
    path_keys: set[str] = set()
    filenames: set[str] = set()
    if isinstance(entry, str):
        normalized = _normalize_attachment_reference_path(entry)
        if normalized:
            path_keys.add(normalized)
        name = entry.strip().replace("\\", "/").rsplit("/", 1)[-1]
        if name:
            filenames.add(name)
    elif isinstance(entry, dict):
        raw_paths: List[str] = []
        for key in ("rel_path", "path"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                raw_paths.append(value)
        for raw in raw_paths:
            normalized = _normalize_attachment_reference_path(raw)
            if normalized:
                path_keys.add(normalized)
        filename = entry.get("filename")
        if isinstance(filename, str) and filename.strip():
            filenames.add(filename.strip())
        elif raw_paths:
            name = raw_paths[0].strip().replace("\\", "/").rsplit("/", 1)[-1]
            if name:
                filenames.add(name)
    return path_keys, filenames


def _attachment_entry_identity(entry: Any, path_keys: set[str], filenames: set[str]) -> str:
    """Stable identity used to tell "same attachment twice" from ambiguity."""
    if isinstance(entry, dict):
        for key in ("rel_path", "path"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                return _normalize_attachment_reference_path(value)
    if path_keys:
        return sorted(path_keys)[0]
    if filenames:
        return "filename:" + sorted(filenames)[0]
    return repr(entry)


def _attachment_entry_display_path(entry: Any) -> str:
    """The stored path string reported for a removed attachment entry."""
    if isinstance(entry, dict):
        for key in ("rel_path", "path", "filename"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                return value
        return str(entry)
    return str(entry)


def _attachment_target_matches(target: str, path_keys: set[str], filenames: set[str]) -> bool:
    stripped = target.strip()
    normalized = _normalize_attachment_reference_path(stripped)
    if normalized:
        if normalized in path_keys:
            return True
        if not normalized.startswith("attachments/") and f"attachments/{normalized}" in path_keys:
            return True
    return stripped in filenames


def _plan_remove_attachments(
    journal_path: Path,
    remove_attachments: Any,
    current_attachments: Any,
) -> Tuple[Optional[Dict[str, Any]], List[int], List[str]]:
    """Validate and match ``remove_attachments`` inside the lock.

    The request must be a non-empty list of non-empty single-line strings. Each
    target is matched against the current locked ``attachments`` entries
    (legacy strings by normalized path/basename, dict entries by normalized
    ``rel_path``/``path`` or exact ``filename``). A target matching zero entries
    or matching more than one distinct stored path refuses the entire request
    with ``E0001`` before any side effect.
    """
    if not isinstance(remove_attachments, list) or not remove_attachments:
        return (
            _remove_attachment_input_refusal(
                journal_path,
                "remove_attachments must be a non-empty list of attachment paths",
                {},
                "Pass at least one existing attachment path with --remove-attachment;"
                " the journal was not changed",
            ),
            [],
            [],
        )

    targets: List[str] = []
    for raw_item in remove_attachments:
        if (
            not isinstance(raw_item, str)
            or not raw_item.strip()
            or "\n" in raw_item
            or "\r" in raw_item
        ):
            return (
                _remove_attachment_input_refusal(
                    journal_path,
                    "each remove_attachments entry must be a non-empty single-line string",
                    {"value": raw_item if isinstance(raw_item, str) else repr(raw_item)},
                    "Pass one attachment path or filename per --remove-attachment;"
                    " the journal was not changed",
                ),
                [],
                [],
            )
        targets.append(raw_item.strip())

    existing_entries = _normalize_existing_attachments(current_attachments)
    entry_keys = [_attachment_entry_keys(entry) for entry in existing_entries]
    matched_indices: set[int] = set()
    missing_targets: List[str] = []
    ambiguous: List[Tuple[str, List[str]]] = []
    for target in targets:
        matches = [
            index
            for index, (path_keys, filenames) in enumerate(entry_keys)
            if _attachment_target_matches(target, path_keys, filenames)
        ]
        if not matches:
            missing_targets.append(target)
            continue
        identities: List[str] = []
        for index in matches:
            identity = _attachment_entry_identity(
                existing_entries[index], entry_keys[index][0], entry_keys[index][1]
            )
            if identity not in identities:
                identities.append(identity)
        if len(identities) > 1:
            ambiguous.append((target, identities))
            continue
        matched_indices.update(matches)

    if missing_targets:
        logger.warning(f"移除附件目标未找到：{missing_targets}")
        return (
            _remove_attachment_input_refusal(
                journal_path,
                "Attachment reference(s) not found: " + ", ".join(missing_targets),
                {"missing_targets": missing_targets},
                "Pass an exact attachment path or filename from the journal's"
                " attachments list; the journal was not changed",
            ),
            [],
            [],
        )
    if ambiguous:
        target, identities = ambiguous[0]
        logger.warning(f"移除附件目标有歧义：{target} -> {identities}")
        return (
            _remove_attachment_input_refusal(
                journal_path,
                f"Attachment reference is ambiguous: {target} matches multiple"
                " stored attachments with different paths: " + ", ".join(identities),
                {"ambiguous_target": target, "matches": identities},
                "Pass the full attachment path from the journal's attachments"
                " list to disambiguate; the journal was not changed",
            ),
            [],
            [],
        )

    ordered_indices = sorted(matched_indices)
    removed_paths: List[str] = []
    for index in ordered_indices:
        display = _attachment_entry_display_path(existing_entries[index])
        if display not in removed_paths:
            removed_paths.append(display)
    return None, ordered_indices, removed_paths


def _attachment_target_date(
    frontmatter_updates: Dict[str, Any], frontmatter: Dict[str, Any]
) -> str:
    """The ``YYYY-MM-DD`` date deciding the ``attachments/YYYY/MM/`` folder."""
    if "date" in frontmatter_updates:
        date_value = frontmatter_updates.get("date")
    else:
        date_value = frontmatter.get("date")
    if not date_value:
        return datetime.now().strftime("%Y-%m-%d")
    if isinstance(date_value, str):
        return date_value[:10]
    return str(date_value)[:10]


def _discard_attachment_staging_quietly(staging: Optional[AttachmentStaging]) -> None:
    """Drop staged attachment bytes; log, never raise, on leftover paths."""
    if staging is None:
        return
    cleanup_errors = discard_attachment_staging(staging)
    if cleanup_errors:
        logger.warning(f"附件暂存清理失败：{'; '.join(cleanup_errors)}")


def _compensate_published_attachments_quietly(staging: Optional[AttachmentStaging]) -> None:
    """Remove this transaction's published attachment files after a failure."""
    if staging is None:
        return
    compensation_errors = compensate_published_attachments(staging)
    if compensation_errors:
        logger.warning(f"附件补偿清理失败（请检查残留路径）：{'; '.join(compensation_errors)}")


def _add_attachment_input_refusal(
    journal_path: Path, message: str, details: Dict[str, Any], suggestion: str
) -> Dict[str, Any]:
    """The E0001 envelope for an invalid ``add_attachments`` value."""
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        message,
        {"path": str(journal_path), "field": "add_attachments", **details},
        suggestion,
    )


def _validate_add_attachments(
    journal_path: Path, add_attachments: Any
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, str]]]:
    """Validate ``add_attachments`` sources inside the lock, before staging.

    Every source must be a non-empty single-line local file path (never a URL
    or directory) that resolves to an existing regular file. Any failure
    refuses the whole request: nothing is copied, staged, revised or written.
    """
    if not isinstance(add_attachments, list) or not add_attachments:
        return (
            _add_attachment_input_refusal(
                journal_path,
                "add_attachments must be a non-empty list of local file paths",
                {},
                "Pass at least one existing local file path with --add-attachment;"
                " the journal was not changed",
            ),
            [],
        )

    resolved_items: List[Dict[str, str]] = []
    missing_paths: List[str] = []
    for raw_item in add_attachments:
        if (
            not isinstance(raw_item, str)
            or not raw_item.strip()
            or "\n" in raw_item
            or "\r" in raw_item
        ):
            return (
                _add_attachment_input_refusal(
                    journal_path,
                    "each add_attachments entry must be a non-empty single-line string",
                    {"value": raw_item if isinstance(raw_item, str) else repr(raw_item)},
                    "Pass one existing local file path per --add-attachment;"
                    " the journal was not changed",
                ),
                [],
            )
        source = raw_item.strip()
        if source.lower().startswith(("http://", "https://")):
            return (
                _add_attachment_input_refusal(
                    journal_path,
                    f"attachment must be a local file path, not a URL: {source}",
                    {"source": source},
                    "Download the file locally first, then pass its local path;"
                    " the journal was not changed",
                ),
                [],
            )
        converted = convert_path_for_platform(source)
        if os.path.isdir(source) or (converted != source and os.path.isdir(converted)):
            return (
                _add_attachment_input_refusal(
                    journal_path,
                    f"attachment source is a directory, not a file: {source}",
                    {"source": source},
                    "Pass a single file path; the journal was not changed",
                ),
                [],
            )
        resolved = _resolve_add_attachment_source(source, converted)
        if resolved is None:
            missing_paths.append(source)
            continue
        if os.path.isdir(resolved):
            return (
                _add_attachment_input_refusal(
                    journal_path,
                    f"attachment source is a directory, not a file: {source}",
                    {"source": source},
                    "Pass a single file path; the journal was not changed",
                ),
                [],
            )
        if not os.path.isfile(resolved):
            missing_paths.append(source)
            continue
        resolved_items.append({"source_path": resolved, "description": ""})

    if missing_paths:
        logger.warning(f"附件源文件不存在：{missing_paths}")
        return (
            create_error_response(
                ErrorCode.FILE_NOT_FOUND,
                "Attachment source file(s) not found: " + ", ".join(missing_paths),
                {"path": str(journal_path), "missing_paths": missing_paths},
                "Check the local file path(s) and retry; the journal was not changed"
                " and no attachment was copied",
            ),
            [],
        )
    return None, resolved_items


def _attachment_processing_refusal(
    journal_path: Path,
    processed: List[Dict[str, Any]],
    requested_sources: List[str],
) -> Dict[str, Any]:
    """The E0100 / E0200 envelope when attachment processing did not succeed."""
    failed = [entry for entry in processed if entry.get("error") or not entry.get("rel_path")]
    missing_paths: List[str] = []
    for entry in failed:
        filename = str(entry.get("filename", ""))
        if (
            entry.get("error") == "源文件不存在"
            and filename.startswith("[未找到: ")
            and filename.endswith("]")
        ):
            missing_paths.append(filename[len("[未找到: ") : -1])
    if missing_paths:
        return create_error_response(
            ErrorCode.FILE_NOT_FOUND,
            "Attachment source file(s) not found: " + ", ".join(missing_paths),
            {"path": str(journal_path), "missing_paths": missing_paths},
            "Check the local file path(s) and retry; the journal was not changed"
            " and no attachment was copied",
        )
    errors = [
        str(entry.get("error") or "attachment processing produced no rel_path") for entry in failed
    ]
    if len(processed) != len(requested_sources) and not errors:
        errors.append(
            f"expected {len(requested_sources)} processed attachment(s), got {len(processed)}"
        )
    return create_error_response(
        ErrorCode.WRITE_FAILED,
        "Attachment processing failed: " + "; ".join(errors),
        {"path": str(journal_path), "sources": requested_sources, "errors": errors},
        "Check the attachment source(s) and data directory permissions, then retry;"
        " the journal was not changed and no attachment was published",
    )


# A new-form fragment's editable surface is a **closed allowlist**: exactly the
# factual fields and incremental attachment mutations the CLI exposes for it
# (`--set-location` / `--set-date` / `--set-links` / `--add-attachment` /
# `--remove-attachment`). Raw bulk ``attachments`` overwrite, body edits,
# identity, interpretation, weather, or any unknown key remain refused with
# ``E0505``: a fragment's original words (and notes region) stay byte-immutable,
# corrections are added as notes (`fragment note`), and interpretation or the
# day's weather belongs to the digest. Keeping this closed (not a blocklist)
# and identical on both callers means CLI and Python callers cannot drift apart,
# and a malformed value cannot sneak in under a key the blocklist never
# anticipated (values and deletion rules are validated inside the lock by
# :func:`_locked_request_refusal`, :func:`_validate_add_attachments`, and
# :func:`_plan_remove_attachments`).
_NEW_FORM_FRAGMENT_ALLOWED_EDIT_FIELDS = frozenset(
    {"location", "date", "links", "add_attachments", "remove_attachments"}
)

# Disallowed keys that spell one of these names get the refusal that names
# their proper route (the digest) instead of the generic allowlist refusal.
_FRAGMENT_INTERPRETIVE_FIELDS = (
    "title",
    "topic",
    "mood",
    "tags",
    "abstract",
    "project",
    "people",
    "weather",
)

_FRAGMENT_NOTE_HINT = "a fragment's words are not edited; add a correction with `fragment note`"


def _journal_target_kind(journal_path: Path) -> JournalFileKind:
    """The kind that decides whether ``edit`` may rewrite this path.

    The one shared classifier decides by file name. Inside the journals tree
    the shared live-admission predicate also applies: a file in a dot-directory
    (``.revisions/``) is never a live fragment of any kind, so it is reported
    as ``unknown``. Paths outside the journals tree keep the classifier's
    answer (legacy callers pass fragment-named files outside it).
    """
    kind = classify_journal_path(journal_path)
    target = Path(journal_path)
    if not target.is_absolute():
        target = get_user_data_dir() / target
    target = Path(os.path.normpath(target))
    journals_dir = Path(os.path.normpath(get_journals_dir()))
    try:
        target.relative_to(journals_dir)
    except ValueError:
        return kind
    if is_live_fragment_path(target, journals_dir):
        return JournalFileKind.FRAGMENT
    return JournalFileKind.UNKNOWN if kind is JournalFileKind.FRAGMENT else kind


def _not_a_fragment_refusal(journal_path: Path, kind: JournalFileKind) -> Dict[str, Any]:
    """The E0001 envelope when the edit target is not a live fragment."""
    logger.warning(f"编辑目标不是 fragment（{kind.value}），拒绝编辑：{journal_path}")
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        f"Only a fragment (life-index_YYYY-MM-DD_NNN.md) can be edited;"
        f" this target is {kind.value}: {journal_path.name}",
        {"path": str(journal_path), "kind": kind.value},
        "Edit only a live fragment; digests, derived indexes and revisions" " are never edited",
    )


def _locked_request_refusal(  # noqa: C901 - flat refusal ladder, one branch per rule
    *,
    journal_path: Path,
    frontmatter_updates: Dict[str, Any],
    append_content: Optional[str],
    replace_content: Optional[str],
    journal_is_new_form_fragment: bool,
) -> Optional[Dict[str, Any]]:
    """The refusal (if any) for this request once the locked snapshot is read.

    Fragment protections use the identity read inside the lock, so changing
    ``kind`` / ``id`` in the same call cannot bypass them; legacy journals
    keep the no-content-smuggle rule and the coupled location/weather rule.
    ``kind`` is frozen on every journal file: setting, replacing, clearing or
    removing it through ``frontmatter_updates`` fails closed.

    A new-form fragment accepts a **closed allowlist** of factual fields
    (``location`` / ``date`` / ``links`` — exactly the fields the CLI exposes)
    and refuses every other key with ``E0505`` — identity, interpretation,
    weather, or any key the blocklists never anticipated (so a malformed value
    cannot sneak in under an unknown name either). Values and deletion rules
    are validated here too, inside the lock, before any file rewrite: the
    fragment's only required field (``date``) can be neither deleted nor set
    to a non-date, ``location`` deletes only via an empty value and otherwise
    stays a single-line string, and ``links`` deletes via an empty value and
    otherwise stays a comma-separated string or a list of single-line
    strings.
    """
    if journal_is_new_form_fragment:
        if replace_content is not None or append_content is not None:
            return _fragment_words_refusal(
                journal_path, "A fragment's own words cannot be replaced or appended"
            )
        disallowed_field = next(
            (
                key
                for key in frontmatter_updates
                if key not in _NEW_FORM_FRAGMENT_ALLOWED_EDIT_FIELDS
            ),
            None,
        )
        if disallowed_field is not None:
            if disallowed_field in _FRAGMENT_INTERPRETIVE_FIELDS:
                return _fragment_interpretation_refusal(journal_path, disallowed_field)
            return _fragment_field_refusal(journal_path, disallowed_field)
        value_refusal = _fragment_field_value_refusal(journal_path, frontmatter_updates)
        if value_refusal is not None:
            return value_refusal
        # 新形态 fragment 的 location 修改不再强制同步 weather。
        return None

    if "content" in frontmatter_updates:
        return _content_update_refusal(journal_path, "content")
    if "notes_boundary" in frontmatter_updates:
        return _content_update_refusal(journal_path, "notes_boundary")
    if "id" in frontmatter_updates:
        # The stored entry id is durable: no file — fragment or not — accepts
        # setting, replacing, clearing or removing it through an edit.
        return _content_update_refusal(journal_path, "id")
    if "kind" in frontmatter_updates:
        # ``kind`` is the file's stored kind declaration (the frontmatter side
        # of the filename rule): no journal — legacy or new-form — accepts
        # setting, replacing, clearing or removing it through an edit.
        return _content_update_refusal(journal_path, "kind")
    if "location" in frontmatter_updates:
        weather_value = frontmatter_updates.get("weather")
        if not isinstance(weather_value, str) or not weather_value.strip():
            logger.warning("修改地点时缺少同步天气")
            return create_error_response(
                ErrorCode.LOCATION_WEATHER_REQUIRED,
                "修改地点时，必须同时更新天气",
                {"required_fields": ["location", "weather"]},
                "请先查询新地点的天气；如果 query_weather 失败，可手动提供天气后再一起修改",
            )
    return None


def _fragment_words_refusal(
    journal_path: Path, what: str, field: Optional[str] = None
) -> Dict[str, Any]:
    """The E0505 envelope when an edit would touch a fragment's own words or identity."""
    details: Dict[str, Any] = {"path": str(journal_path)}
    if field is not None:
        details["field"] = field
    return create_error_response(
        ErrorCode.FRAGMENT_WORDS_IMMUTABLE,
        f"{what}: {_FRAGMENT_NOTE_HINT}",
        details,
        "Leave the fragment's words unchanged; add the correction as a note"
        " with `fragment note`",
    )


def _fragment_field_value_refusal(
    journal_path: Path, frontmatter_updates: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """The E0001 envelope when an allowed fragment field carries an invalid value.

    Runs inside the lock, before any file rewrite, so a fragment's stored
    facts can never be corrupted by a type the allowlist's key check does not
    see: the required ``date`` can be neither deleted nor set to a
    non-calendar value (``tools.lib.schema.fragment_date_problem`` is the one
    shared rule), ``location`` deletes only via an empty value and otherwise
    stays a single-line string, and ``links`` deletes via an empty value and
    otherwise stays a comma-separated string or a list of single-line
    strings.
    """
    if "date" in frontmatter_updates:
        problem = fragment_date_problem(frontmatter_updates["date"])
        if problem is not None:
            logger.warning(f"拒绝 fragment date 修改：{problem}")
            return create_error_response(
                ErrorCode.INVALID_INPUT,
                f"the fragment's 'date' field cannot be set to this value: {problem}",
                {"path": str(journal_path), "field": "date"},
                "Pass a real calendar date (YYYY-MM-DD, optionally a time);"
                " the fragment was not changed",
            )

    location = frontmatter_updates.get("location")
    if location is not None and location != "":
        if not isinstance(location, str) or "\n" in location or "\r" in location:
            logger.warning(f"拒绝 fragment location 修改：{type(location).__name__}")
            return create_error_response(
                ErrorCode.INVALID_INPUT,
                "the fragment's 'location' field must be a single-line string"
                " (or an empty value to delete it)",
                {"path": str(journal_path), "field": "location"},
                "Pass one line of text, or an empty value to delete the field;"
                " the fragment was not changed",
            )

    links = frontmatter_updates.get("links")
    if links is not None and links != "" and links != []:
        if isinstance(links, str):
            # The apply step comma-splits a string, so a multiline string can
            # only produce multiline items: refused here, inside the lock.
            if "\n" in links or "\r" in links:
                logger.warning("拒绝 fragment links 修改：逗号分隔字符串携带换行")
                return create_error_response(
                    ErrorCode.INVALID_INPUT,
                    "the fragment's 'links' field must be a comma-separated string or"
                    " a list of single-line strings (or an empty value to delete it)",
                    {"path": str(journal_path), "field": "links"},
                    "Pass comma-separated links or a list of strings, or an empty"
                    " value to delete the field; the fragment was not changed",
                )
        elif isinstance(links, list):
            bad_index = next(
                (
                    index
                    for index, item in enumerate(links)
                    if not isinstance(item, str) or "\n" in item or "\r" in item
                ),
                None,
            )
            if bad_index is not None:
                logger.warning(f"拒绝 fragment links 修改：第 {bad_index} 项不是单行字符串")
                return create_error_response(
                    ErrorCode.INVALID_INPUT,
                    "the fragment's 'links' field must be a comma-separated string or"
                    " a list of single-line strings (or an empty value to delete it)",
                    {"path": str(journal_path), "field": "links"},
                    "Pass comma-separated links or a list of strings, or an empty"
                    " value to delete the field; the fragment was not changed",
                )
        else:
            logger.warning(f"拒绝 fragment links 修改：{type(links).__name__}")
            return create_error_response(
                ErrorCode.INVALID_INPUT,
                "the fragment's 'links' field must be a comma-separated string or"
                " a list of single-line strings (or an empty value to delete it)",
                {"path": str(journal_path), "field": "links"},
                "Pass comma-separated links or a list of strings, or an empty"
                " value to delete the field; the fragment was not changed",
            )
    return None


def _collect_staged_attachment_exif(
    staging: Optional[AttachmentStaging],
) -> List[Dict[str, Any]]:
    """Best-effort compact EXIF facts on staged/reused ``--add-attachment`` bytes."""
    if staging is None:
        return []
    collected: List[Dict[str, Any]] = []
    for entry in staging.processed:
        if entry.get("error"):
            continue
        rel_path = entry.get("rel_path")
        filename = entry.get("filename")
        if not isinstance(filename, str) or not filename:
            continue
        if filename in staging.reused_in_place:
            target_path = staging.final_dir / filename
        elif staging.staged_dir is not None:
            target_path = staging.staged_dir / filename
        else:
            continue
        try:
            probe = inspect_image_file(target_path, rel_label=str(rel_path or target_path))
            compact = compact_attachment_exif(probe)
        except Exception:  # noqa: BLE001 - EXIF probe never blocks attachment add
            logger.debug("edit attachment EXIF probe failed: %s", target_path, exc_info=True)
            continue
        if compact is None:
            continue
        entry["exif"] = compact
        collected.append({"rel_path": str(rel_path), "exif": compact})
    return collected


def _fragment_field_refusal(journal_path: Path, field: Any) -> Dict[str, Any]:
    """The E0505 envelope for any key outside a raw fragment's editable allowlist.

    The allowlist is closed (``location`` / ``date`` / ``links`` /
    ``add_attachments`` / ``remove_attachments`` — exactly the factual fields
    and incremental attachment operations the CLI exposes), so this catches
    identity fields, stored bookkeeping the tools own, raw bulk ``attachments``
    replacement, and any unknown key alike: a raw fragment keeps its original
    words byte-immutable, corrections are notes, and interpretation belongs in
    the digest.
    """
    logger.warning(f"拒绝编辑原始 fragment 的不可编辑字段：{field!r}")
    return create_error_response(
        ErrorCode.FRAGMENT_WORDS_IMMUTABLE,
        f"The '{field}' field of a raw fragment cannot be edited: a raw fragment"
        " accepts only its factual fields (location, date, links) and incremental"
        " attachment edits (--add-attachment / --remove-attachment);"
        f" {_FRAGMENT_NOTE_HINT}, and interpretation and the day's weather belong"
        " in the day's `digest`",
        {"path": str(journal_path), "field": field},
        "Edit only the fragment's factual fields or incremental attachments; add"
        " corrections with `fragment note` and interpretation with `digest write`",
    )


def _normalize_fragment_field_updates(frontmatter_updates: Dict[str, Any]) -> Dict[str, Any]:
    """A new copy of ``frontmatter_updates`` with fragment deletions normalized.

    A whitespace-only ``location`` value means "delete the field": it maps to
    ``""`` (the deletion sentinel the serializer already treats as a removal)
    so a fragment never carries a whitespace-only fact, and an empty ``links``
    list is a clearing form too — it maps to the same sentinel instead of
    storing an empty list. The caller's own dict is never touched — this
    returns a fresh mapping.
    """
    normalized = dict(frontmatter_updates)
    location = normalized.get("location")
    if isinstance(location, str) and not location.strip():
        normalized["location"] = ""
    if normalized.get("links") == []:
        normalized["links"] = ""
    return normalized


def _fragment_interpretation_refusal(journal_path: Path, field: str) -> Dict[str, Any]:
    """The E0505 envelope when an edit would attach interpretation to a raw fragment.

    A raw fragment keeps only the original words and facts: interpretation
    (title, topic, mood, tags, abstract, project, people) and the day's
    weather belong in the digest, and a correction to the words themselves is
    a `fragment note`.
    """
    logger.warning(f"拒绝编辑原始 fragment 的解释性字段：{field}")
    return create_error_response(
        ErrorCode.FRAGMENT_WORDS_IMMUTABLE,
        f"The '{field}' field of a raw fragment cannot be edited: a raw fragment"
        " keeps only its original words and facts; corrections belong in"
        " `fragment note`, and interpretation and the day's weather belong in"
        " the day's `digest`",
        {"path": str(journal_path), "field": field},
        "Leave the raw fragment untouched; add corrections with `fragment note`"
        " and interpretation with `digest write`",
    )


def _content_update_refusal(journal_path: Path, key: str = "content") -> Dict[str, Any]:
    """The envelope when ``frontmatter_updates`` tries to smuggle a body change.

    ``notes_boundary`` gets the same refusal: it belongs to the notes
    machinery (`fragment note`), not to a caller's edit.
    """
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        f"The '{key}' key cannot be updated through frontmatter_updates;"
        " body text is changed with --replace-content / --append-content",
        {"path": str(journal_path), "field": key},
        "Use --replace-content or --append-content to change body text",
    )


def _boundary_in_content_refusal(journal_path: Path) -> Dict[str, Any]:
    """The E0001 envelope when supplied content carries the file's boundary."""
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        "supplied content contains the file's notes_boundary value;"
        " the notes region must stay unforgeable",
        {"path": str(journal_path), "field": "content"},
        "Remove the boundary value from the supplied content and retry;"
        " the journal was not changed",
    )


def _invalid_update_key(key: Any) -> bool:
    """Whether a ``frontmatter_updates`` key may never reach the serializer.

    The one shared key rule (:func:`frontmatter.unwritable_frontmatter_key`);
    the outgoing-file check refuses such keys at commit time, this predicate
    refuses them up front.
    """
    return unwritable_frontmatter_key(key)


def _invalid_update_key_refusal(journal_path: Path, key: Any) -> Dict[str, Any]:
    """The E0001 envelope when an update key itself cannot be written."""
    return create_error_response(
        ErrorCode.INVALID_INPUT,
        "frontmatter update keys must be non-empty stripped strings" " without line breaks or ':'",
        {"path": str(journal_path), "field": key if isinstance(key, str) else repr(key)},
        "Fix the field name and retry; the journal was not changed",
    )


def _apply_edit_updates(  # noqa: C901
    *,
    journal_path: Path,
    current_frontmatter: Dict[str, Any],
    current_body: str,
    frontmatter_updates: Dict[str, Any],
    append_content: Optional[str],
    replace_content: Optional[str],
    dry_run: bool,
    added_attachments: Optional[List[Dict[str, Any]]] = None,
    removed_attachment_indices: Optional[List[int]] = None,
    removed_attachment_paths: Optional[List[str]] = None,
) -> tuple[Dict[str, Any], Dict[str, Any], str, Dict[str, Any]]:
    result: Dict[str, Any] = {
        "changes": {},
        "content_modified": False,
    }

    old_frontmatter = dict(current_frontmatter)
    old_body = current_body

    # Internal attachment request keys are never written to the frontmatter.
    frontmatter_updates.pop("add_attachments", None)
    frontmatter_updates.pop("remove_attachments", None)

    # ===== 处理附件更新 =====
    # 如果 frontmatter_updates 包含附件，需要检查是否有需要处理的新附件
    # 已有附件（含 filename/rel_path 或相对路径）直接保留
    # 新附件（含 source_path 且是绝对路径）需要处理
    if "attachments" in frontmatter_updates:
        raw_attachments = frontmatter_updates["attachments"]
        if raw_attachments:
            # 分离已有附件和新附件
            # 附件可能是 dict (已有附件或新上传的) 或 str (已有附件路径)
            existing_attachments: list[dict[str, Any] | str] = []
            new_attachments: list[dict[str, Any] | str] = []

            for att in (
                raw_attachments if isinstance(raw_attachments, list) else [raw_attachments]
            ):
                if isinstance(att, str):
                    # 字符串：检查是否是相对路径
                    # 相对路径（如 ../../../attachments/...）视为已有附件引用
                    # 绝对路径（如 /tmp/... 或 C:\...）视为新上传的文件
                    if att.startswith("../") or att.startswith("./"):
                        existing_attachments.append(att)
                    else:
                        # 绝对路径，需要处理
                        new_attachments.append({"source_path": att, "description": ""})
                elif isinstance(att, dict):
                    # 检查是否已经是处理过的格式
                    if "filename" in att and "rel_path" in att:
                        # 已经是完整格式，直接保留
                        existing_attachments.append(att)
                    elif "source_path" in att:
                        # 检查 source_path 是否是绝对路径
                        source = att["source_path"]
                        is_absolute = os.path.isabs(source) or source.startswith("/tmp/")
                        if is_absolute:
                            # 新上传的附件，需要处理
                            new_attachments.append(att)
                        else:
                            # 相对路径，视为已有附件
                            existing_attachments.append(att)
                    else:
                        # 其他格式，直接保留
                        existing_attachments.append(att)
                else:
                    existing_attachments.append(att)

            # 如果有新附件需要处理
            if new_attachments:
                # 获取日期用于确定附件存储路径
                date_str = None
                if "date" in frontmatter_updates:
                    date_str = frontmatter_updates["date"]
                elif old_frontmatter.get("date"):
                    date_str = old_frontmatter["date"]

                # 解析日期字符串
                if date_str:
                    if isinstance(date_str, str):
                        date_str = date_str[:10]
                    else:
                        date_str = str(date_str)[:10]
                else:
                    date_str = datetime.now().strftime("%Y-%m-%d")

                logger.info(f"处理编辑中的新附件，日期: {date_str}")

                # 调用 CLI 标准附件处理流程
                processed_new = process_attachments(
                    attachments=new_attachments,
                    date_str=date_str,
                    dry_run=dry_run,
                )

                # 合并已有附件和处理后的新附件
                all_attachments = existing_attachments + processed_new
                frontmatter_updates["attachments"] = all_attachments
                logger.info(f"附件处理完成: {len(processed_new)} 个新附件")

                result["attachments_processed"] = len(processed_new)
            else:
                # 只有已有附件，直接使用
                frontmatter_updates["attachments"] = existing_attachments
        else:
            # 空附件列表，表示删除所有附件
            frontmatter_updates["attachments"] = []

    # ===== 移除附件引用（--remove-attachment）=====
    # ``remove_attachments`` is an internal request key and is never written to
    # the frontmatter. Targets were already validated/matched against the
    # locked frontmatter inside the lock; removal is reference-only (disk files
    # are never touched) and preserves the order of remaining entries.
    if removed_attachment_indices is not None:
        base_attachments = (
            frontmatter_updates["attachments"]
            if "attachments" in frontmatter_updates
            else old_frontmatter.get("attachments")
        )
        removed_set = set(removed_attachment_indices)
        remaining_attachments = [
            entry
            for index, entry in enumerate(_normalize_existing_attachments(base_attachments))
            if index not in removed_set
        ]
        frontmatter_updates["attachments"] = remaining_attachments
        result["attachments_removed"] = list(removed_attachment_paths or [])
        logger.info(f"移除附件引用完成: {len(removed_set)} 个附件引用")

    # ===== 追加附件（--add-attachment）=====
    # New entries were already validated, processed and staged inside the lock;
    # existing locked attachments are preserved verbatim (in order) and the new
    # entries are appended after them.
    if added_attachments is not None:
        base_attachments = (
            frontmatter_updates["attachments"]
            if "attachments" in frontmatter_updates
            else old_frontmatter.get("attachments")
        )
        existing_attachments = _normalize_existing_attachments(base_attachments)
        merged_attachments = existing_attachments + list(added_attachments)
        frontmatter_updates["attachments"] = merged_attachments
        result["attachments_processed"] = len(added_attachments)
        result["attachments_added"] = [str(entry.get("rel_path")) for entry in added_attachments]
        logger.info(f"追加附件完成: {len(added_attachments)} 个新附件")

    # 应用 frontmatter 更新
    new_frontmatter = dict(old_frontmatter)

    add_related_entries = frontmatter_updates.pop("add_related_entries", None)
    remove_related_entries = frontmatter_updates.pop("remove_related_entries", None)

    if add_related_entries or remove_related_entries:
        current_entries = new_frontmatter.get("related_entries", [])
        if isinstance(current_entries, str):
            current_entries = [item.strip() for item in current_entries.split(",") if item.strip()]
        elif not isinstance(current_entries, list):
            current_entries = []

        try:
            current_rel_path = os.path.relpath(journal_path, get_user_data_dir()).replace("\\", "/")
        except ValueError:
            current_rel_path = None
        merged_entries: list[str] = []
        seen_entries: set[str] = set()
        for item in current_entries:
            item_str = str(item).strip()
            if not item_str:
                continue
            if current_rel_path and item_str == current_rel_path:
                continue
            if not item_str.startswith("Journals/") or not item_str.endswith(".md"):
                continue
            if item_str not in seen_entries:
                merged_entries.append(item_str)
                seen_entries.add(item_str)

        for item in add_related_entries or []:
            item_str = str(item).strip()
            if not item_str:
                continue
            if current_rel_path and item_str == current_rel_path:
                continue
            if not item_str.startswith("Journals/") or not item_str.endswith(".md"):
                continue
            if item_str not in seen_entries:
                merged_entries.append(item_str)
                seen_entries.add(item_str)

        remove_set = {
            str(item).strip() for item in (remove_related_entries or []) if str(item).strip()
        }
        merged_entries = [item for item in merged_entries if item not in remove_set][:10]

        old_related_entries = new_frontmatter.get("related_entries")
        new_frontmatter["related_entries"] = merged_entries
        if old_related_entries != merged_entries:
            result["changes"]["related_entries"] = {
                "old": old_related_entries,
                "new": merged_entries,
            }

    for key, value in frontmatter_updates.items():
        old_value = new_frontmatter.get(key)

        # 特殊处理：空字符串视为删除字段
        if value == "" or value is None:
            if key in new_frontmatter:
                del new_frontmatter[key]
                result["changes"][key] = {"old": old_value, "new": None}
                logger.debug(f"删除字段：{key}")
        else:
            # 特殊处理：list 字段需要确保是数组格式
            list_fields = {
                "topic",
                "mood",
                "tags",
                "people",
                "links",
                "related_entries",
            }
            if key in list_fields and isinstance(value, str):
                # 按逗号分割
                value = [item.strip() for item in value.split(",") if item.strip()]
                logger.debug(f"分割 list 字段：{key} = {value}")

            if key == "related_entries" and isinstance(value, list):
                try:
                    current_rel_path = os.path.relpath(journal_path, get_user_data_dir()).replace(
                        "\\", "/"
                    )
                except ValueError:
                    current_rel_path = None
                filtered_values: list[str] = []
                seen_values: set[str] = set()
                for item in value:
                    item_str = str(item).strip()
                    if not item_str:
                        continue
                    if not item_str.startswith("Journals/") or not item_str.endswith(".md"):
                        continue
                    if current_rel_path and item_str == current_rel_path:
                        continue
                    if item_str not in seen_values:
                        filtered_values.append(item_str)
                        seen_values.add(item_str)
                value = filtered_values[:10]

            new_frontmatter[key] = value
            if not same_value(old_value, value):
                result["changes"][key] = {"old": old_value, "new": value}
                logger.debug(f"更新字段：{key} = {value}")

    # 处理正文修改
    new_body = old_body
    if replace_content is not None:
        new_body = replace_content
        result["content_modified"] = True
        logger.info("替换正文内容")
    elif append_content is not None:
        if old_body:
            new_body = old_body + "\n\n" + append_content
        else:
            new_body = append_content
        result["content_modified"] = True
        logger.info("追加正文内容")

    return old_frontmatter, new_frontmatter, new_body, result


def edit_journal(  # noqa: C901 - flat commit + post-commit ladder
    journal_path: Path,
    frontmatter_updates: Dict[str, Any],
    append_content: Optional[str] = None,
    replace_content: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    编辑日志文件

    Args:
        journal_path: 日志文件路径
        frontmatter_updates: 要更新的 frontmatter 字段
        append_content: 追加到正文的内容
        replace_content: 替换正文的内容（优先级高于 append）
        dry_run: 模拟运行

    Returns:
        {
            "success": bool,
            "journal_path": str,
            "changes": {"field": {"old": val, "new": val}, ...},
            "content_modified": bool,
            "indices_updated": [str],
            "error": str (optional)
        }
    """
    result: Dict[str, Any] = {
        "success": False,
        "journal_path": str(journal_path),
        "revision_path": None,
        "changes": {},
        "content_modified": False,
        "indices_updated": [],
        "metadata_cache_updated": False,
        "error": None,
    }

    try:
        logger.info(f"开始编辑日志：{journal_path.name}")

        if not journal_path.exists():
            logger.error(f"日志文件不存在：{journal_path}")
            return create_error_response(
                ErrorCode.JOURNAL_NOT_FOUND,
                f"日志文件不存在：{journal_path}",
                {"path": str(journal_path)},
                "请检查文件路径是否正确",
            )

        if not frontmatter_updates and not append_content and not replace_content:
            logger.warning("未指定任何修改")
            return create_error_response(
                ErrorCode.NO_CHANGES_SPECIFIED,
                "未指定任何修改内容",
                None,
                "请使用 --set-*, --append-content 或 --replace-content 指定修改",
            )

        invalid_key = next((key for key in frontmatter_updates if _invalid_update_key(key)), None)
        if invalid_key is not None:
            logger.warning(f"frontmatter 更新键本身不可写入：{invalid_key!r}")
            return _invalid_update_key_refusal(journal_path, invalid_key)

        # ===== 文件锁保护 =====
        # 使用文件锁保护写入操作，防止并发冲突。所有决定这次编辑的读取
        # （重写拒绝检查、fragment 身份、正文）、revision 与替换都发生在
        # 锁内的同一次字节快照上。
        lock = FileLock(get_journals_lock_path(), timeout=30.0)

        try:
            with lock:
                logger.debug("获取文件锁成功")
                # 目标种类判定在所有写入之前：digest、派生索引、.revisions/
                # 副本与其他文件一律拒绝，字节不变、无 revision。
                target_kind = _journal_target_kind(journal_path)
                if target_kind is not JournalFileKind.FRAGMENT:
                    return _not_a_fragment_refusal(journal_path, target_kind)
                raw_bytes = journal_path.read_bytes()
                split = split_journal_bytes(raw_bytes)
                if split is None:
                    return _no_block_refusal(journal_path)
                original_content = raw_bytes.decode("utf-8")
                refusal = _rewrite_refusal(journal_path, original_content)
                if refusal is not None:
                    return refusal
                locked_metadata, locked_body = parse_frontmatter(original_content)
                locked_frontmatter = {
                    k: v for k, v in locked_metadata.items() if not _is_private_key(k)
                }

                # 身份判定用锁内读到的 frontmatter，同一次调用里改 kind/id
                # 也绕不过它。
                journal_is_new_form_fragment = is_new_form_fragment(
                    journal_path, locked_frontmatter
                )
                # 新形态 fragment 的删除值（空白 location → ""）先归一到一份
                # 副本上：拒绝检查与实际应用看同一份数据，调用方的字典不动。
                if journal_is_new_form_fragment:
                    fragment_updates = _normalize_fragment_field_updates(frontmatter_updates)
                else:
                    fragment_updates = frontmatter_updates
                refusal = _locked_request_refusal(
                    journal_path=journal_path,
                    frontmatter_updates=fragment_updates,
                    append_content=append_content,
                    replace_content=replace_content,
                    journal_is_new_form_fragment=journal_is_new_form_fragment,
                )
                if refusal is not None:
                    return refusal

                # ``remove_attachments`` validation/matching happens inside the
                # lock before any file mutation or attachment staging: an
                # invalid, missing or ambiguous target refuses the whole
                # request with zero side effects.
                remove_attachments_requested = "remove_attachments" in fragment_updates
                removed_attachment_indices: Optional[List[int]] = None
                removed_attachment_paths: List[str] = []
                if remove_attachments_requested:
                    (
                        remove_attachments_refusal,
                        removed_attachment_indices,
                        removed_attachment_paths,
                    ) = _plan_remove_attachments(
                        journal_path,
                        fragment_updates.get("remove_attachments"),
                        locked_frontmatter.get("attachments"),
                    )
                    if remove_attachments_refusal is not None:
                        return remove_attachments_refusal

                # ``add_attachments`` validation happens inside the lock before
                # any file mutation or attachment staging: invalid or missing
                # sources refuse the whole request with zero side effects.
                add_attachments_requested = "add_attachments" in fragment_updates
                resolved_add_attachments: List[Dict[str, str]] = []
                if add_attachments_requested:
                    add_attachments_refusal, resolved_add_attachments = _validate_add_attachments(
                        journal_path, fragment_updates.get("add_attachments")
                    )
                    if add_attachments_refusal is not None:
                        return add_attachments_refusal

                # A file with notes: a content edit applies to the original
                # text and keeps the notes region bytes verbatim after it;
                # supplied content containing the boundary is refused (the
                # region must stay unforgeable). Metadata-only edits below
                # never touch the suffix, so the region rides along untouched.
                content_edit_requested = replace_content is not None or append_content is not None
                notes_boundary = boundary_of(locked_frontmatter)
                region_bytes = b""
                if notes_boundary is not None and content_edit_requested:
                    if notes_boundary in (replace_content or "") or notes_boundary in (
                        append_content or ""
                    ):
                        return _boundary_in_content_refusal(journal_path)
                    _original, region_bytes = split_suffix_region(split.suffix, notes_boundary)
                    locked_body = split_fragment_notes(
                        locked_frontmatter, locked_body
                    ).original_text

                # Process/stage new attachments before applying updates: the
                # journal's own replaceability is checked before staging so a
                # read-only/symlink journal leaves no staging dir and publishes
                # zero attachment bytes.
                add_attachments_processed: Optional[List[Dict[str, Any]]] = None
                attachment_staging: Optional[AttachmentStaging] = None
                added_attachment_exif: List[Dict[str, Any]] = []
                if add_attachments_requested:
                    attachment_date = _attachment_target_date(fragment_updates, locked_frontmatter)
                    requested_sources = [item["source_path"] for item in resolved_add_attachments]
                    if dry_run:
                        processed_attachments = process_attachments(
                            resolved_add_attachments, attachment_date, dry_run=True
                        )
                    else:
                        ensure_replaceable_journal(journal_path)
                        try:
                            attachment_staging = stage_attachments(
                                resolved_add_attachments, attachment_date
                            )
                        except (OSError, IOError, RuntimeError) as exc:
                            leftover_paths = list(getattr(exc, "leftover_paths", []))
                            logger.warning(f"附件暂存失败：{exc}")
                            return create_error_response(
                                ErrorCode.WRITE_FAILED,
                                f"附件暂存失败：{exc}",
                                {
                                    "path": str(journal_path),
                                    "leftover_paths": leftover_paths,
                                },
                                "检查附件源文件与数据目录权限后重试；日志未被修改，附件未发布",
                            )
                        processed_attachments = attachment_staging.processed
                    failed_attachments = [
                        entry
                        for entry in processed_attachments
                        if entry.get("error") or not entry.get("rel_path")
                    ]
                    if (
                        len(processed_attachments) != len(resolved_add_attachments)
                        or failed_attachments
                    ):
                        _discard_attachment_staging_quietly(attachment_staging)
                        attachment_staging = None
                        return _attachment_processing_refusal(
                            journal_path, processed_attachments, requested_sources
                        )
                    if attachment_staging is not None:
                        added_attachment_exif = _collect_staged_attachment_exif(attachment_staging)
                    add_attachments_processed = processed_attachments

                try:
                    old_frontmatter, new_frontmatter, new_body, computed_result = (
                        _apply_edit_updates(
                            journal_path=journal_path,
                            current_frontmatter=locked_frontmatter,
                            current_body=locked_body,
                            frontmatter_updates=dict(fragment_updates),
                            append_content=append_content,
                            replace_content=replace_content,
                            dry_run=dry_run,
                            added_attachments=add_attachments_processed,
                            removed_attachment_indices=removed_attachment_indices,
                            removed_attachment_paths=removed_attachment_paths,
                        )
                    )
                    result.update(computed_result)
                    if added_attachment_exif:
                        result["attachment_exif"] = added_attachment_exif
                    if "topic" in frontmatter_updates:
                        result.update(
                            topic_warnings(
                                new_frontmatter.get("topic"),
                                None if dry_run else str(journal_path),
                            )
                        )

                    # 正文编辑（legacy journal）写出的正文不含任何 CR：携带
                    # 旧正文的文本与调用方提供的文本都经同一个 LF 归一器。
                    # 带更正 note 的文件在正文之后按追加规则接回原样的 note
                    # 区字节（`fragment note` 的同一条 separator 规则）。
                    if content_edit_requested:
                        new_body = normalize_lf(new_body)
                        if region_bytes:
                            separator = region_append_separator(new_body.encode("utf-8"))
                            new_body = (
                                new_body + separator.decode("ascii") + region_bytes.decode("utf-8")
                            )

                    # content_modified 恰好在正文字节变化时为真：仅改元数据时
                    # 后缀逐字节不变；改正文时与原后缀比较。
                    new_body_bytes = new_body.encode("utf-8")
                    if replace_content is None and append_content is None:
                        result["content_modified"] = False
                    else:
                        result["content_modified"] = (b"\n\n" + new_body_bytes) != split.suffix

                    if dry_run:
                        logger.info("模拟运行模式（dry-run）")
                        result["success"] = True
                        result["preview"] = {
                            "frontmatter": format_frontmatter(new_frontmatter),
                            "body_preview": (
                                new_body[:200] + "..." if len(new_body) > 200 else new_body
                            ),
                        }
                        return result

                    metadata_only_edit = replace_content is None and append_content is None
                    if metadata_only_edit:
                        new_file_bytes = render_frontmatter_block(new_frontmatter) + split.suffix
                    else:
                        new_file_bytes = (
                            render_frontmatter_block(new_frontmatter) + b"\n\n" + new_body_bytes
                        )
                except BaseException:
                    # Any failure before the commit ladder discards
                    # transaction-owned staging bytes (nothing was published).
                    _discard_attachment_staging_quietly(attachment_staging)
                    attachment_staging = None
                    raise

                if metadata_only_edit and same_value(locked_frontmatter, new_frontmatter):
                    # 没有任何字段值变化（类型敏感比较，与提交前核验同一
                    # 规则）、也没有正文操作：成功返回，不重写文件、不保存
                    # revision（revision_path 保持为 None）。后续派生步骤照常
                    # 按当前文件执行，结果字段保持原形状。
                    logger.info("没有任何字段变化，文件未重写")
                    _discard_attachment_staging_quietly(attachment_staging)
                    attachment_staging = None
                else:
                    # 可替换前置检查（符号链接 / 只读）先于 revision 与一切
                    # 写入；拒绝时字节不变、无 revision、无临时文件。
                    try:
                        ensure_replaceable_journal(journal_path)
                    except BaseException:
                        _discard_attachment_staging_quietly(attachment_staging)
                        attachment_staging = None
                        raise
                    # 提交前用公共 reader 读回新文件做最后核验；拒绝时
                    # 不保存 revision、不创建临时文件、不替换任何字节。
                    try:
                        verify_outgoing_journal(
                            raw_bytes,
                            new_file_bytes,
                            new_frontmatter,
                            metadata_only=metadata_only_edit,
                            computed_body=None if metadata_only_edit else new_body,
                        )
                    except OutgoingJournalRefused:
                        _discard_attachment_staging_quietly(attachment_staging)
                        attachment_staging = None
                        return _not_round_trippable_refusal(journal_path)
                    except BaseException:
                        _discard_attachment_staging_quietly(attachment_staging)
                        attachment_staging = None
                        raise

                    # 崩溃安全发布顺序：先发布附件，再保存 revision 快照，
                    # 最后原子替换日志；发布之后任一步失败都补偿删除本次已
                    # 发布的附件文件，绝不留孤儿附件。
                    try:
                        if attachment_staging is not None:
                            publish_staged_attachments(attachment_staging)
                        # revision 保存原始字节（字节级一致）；失败则日志不被替换。
                        revision_path = save_revision_bytes(journal_path, raw_bytes)
                        result["revision_path"] = str(revision_path)
                        replace_journal_bytes(journal_path, new_file_bytes)
                    except BaseException:
                        _compensate_published_attachments_quietly(attachment_staging)
                        attachment_staging = None
                        raise
                    else:
                        _discard_attachment_staging_quietly(attachment_staging)
                        attachment_staging = None
                    logger.info(f"已写入文件：{journal_path.name}")

                # 走到这里 journal 的最终状态已经落盘：要么新字节已替换，要么
                # 本来就没有需要重写的变更，这次 edit 已经提交。其后的派生步骤
                # 各自独立守护——一个失败既不中止后面的步骤，也不把 edit 变成
                # 失败；失败按 write 的 side_effects 词表降级上报。
                result["side_effects"] = []
                _record_side_effect(
                    result,
                    name="journal_commit",
                    phase="commit",
                    status=SideEffectExecutionStatus.COMPLETE,
                    blocking=True,
                )

                if "related_entries" in new_frontmatter or "related_entries" in result["changes"]:
                    try:
                        metadata_conn = init_metadata_cache()
                        try:
                            try:
                                source_rel_path = os.path.relpath(
                                    journal_path, get_user_data_dir()
                                ).replace("\\", "/")
                            except ValueError:
                                source_rel_path = None
                            if source_rel_path:
                                # The shared rule turns whatever the file holds in
                                # this field into ``list[str]``; a malformed value
                                # must not raise after the file is written.
                                indexable = (
                                    normalize_indexable_metadata(new_frontmatter)
                                    or empty_indexable_metadata()
                                )
                                replace_entry_relations(
                                    metadata_conn,
                                    source_rel_path,
                                    indexable["related_entries"],
                                )
                        finally:
                            metadata_conn.close()
                    except Exception as e:  # noqa: BLE001 - 提交后的派生步骤失败只降级
                        logger.warning(f"元数据关系更新失败（不影响已提交的编辑）：{e}")
                        _record_side_effect(
                            result,
                            name="metadata_relations",
                            phase="post_commit",
                            status=SideEffectExecutionStatus.FAILED,
                            blocking=False,
                            error=str(e),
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

                # Phase 2B-2：legacy by-topic/*.md 索引不再随默认编辑重建；
                # 需要人类可读索引时显式运行 life-index generate-index。
                # update_indices_for_change 保持可用，仅供显式旧式工具直呼。
                if any(k in result["changes"] for k in ["topic", "project", "tags"]):
                    logger.info("索引相关字段变更；legacy Markdown 索引按需生成，默认跳过")
                    _record_side_effect(
                        result,
                        name="legacy_indices",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.SKIPPED,
                        blocking=False,
                    )
                    result["side_effects"][-1]["reason"] = "legacy_markdown_on_demand"
                    result["indices_updated"] = []

                # 编辑提交后即时写穿该日志的 FTS 行（file → row 与全量重建
                # 同一路径；非阻塞）。写穿成功时不入 pending queue；失败时回退
                # 到 pending queue，由下次搜索 preflight 或 life-index index 恢复。
                # 只有 journals 树中的 live fragment 才允许进入派生存储：
                # digest / derived index / .revisions/ 内的文件一律不写行。
                journal_is_live_fragment = is_live_fragment_path(journal_path, get_journals_dir())

                result["fts_row_updated"] = False
                result["pending_marked"] = False
                result["fts_row"] = {
                    "status": "skipped",
                    "reason": "not_a_live_fragment",
                    "recovery": None,
                }
                if journal_is_live_fragment:

                    def _queue_fts_repair(reason: str) -> None:
                        try:
                            rel_path = str(
                                journal_path.relative_to(resolve_user_data_dir())
                            ).replace("\\", "/")
                            mark_pending(rel_path)
                            logger.info(f"已标记待索引更新: {rel_path}")
                        except Exception as pending_e:
                            logger.warning(f"标记 pending 失败（不影响编辑）：{pending_e}")
                            result["fts_row"] = {
                                "status": "failed",
                                "reason": f"{reason}; pending_queue_failed: {pending_e}",
                                "recovery": "life-index index --rebuild",
                            }
                            _record_side_effect(
                                result,
                                name="fts_row",
                                phase="post_commit",
                                status=SideEffectExecutionStatus.FAILED,
                                blocking=False,
                                error=f"{reason}; pending_queue_failed: {pending_e}",
                                recovery_strategy="life-index index --rebuild",
                            )
                            _record_side_effect(
                                result,
                                name="mark_pending",
                                phase="post_commit",
                                status=SideEffectExecutionStatus.FAILED,
                                blocking=False,
                                error=str(pending_e),
                                recovery_strategy="life-index index --rebuild",
                            )
                        else:
                            result["pending_marked"] = True
                            result["fts_row"] = {
                                "status": "failed",
                                "reason": reason,
                                "recovery": "life-index index",
                            }
                            _record_side_effect(
                                result,
                                name="fts_row",
                                phase="post_commit",
                                status=SideEffectExecutionStatus.FAILED,
                                blocking=False,
                                error=reason,
                                recovery_strategy="life-index index",
                            )
                            _record_side_effect(
                                result,
                                name="mark_pending",
                                phase="post_commit",
                                status=SideEffectExecutionStatus.QUEUED,
                                blocking=False,
                            )

                    try:
                        upserted_fts_row = upsert_fts_row(journal_path, get_journals_dir())
                    except Exception as e:
                        logger.warning(f"FTS 行写穿失败，回退 pending queue（不影响编辑）：{e}")
                        _queue_fts_repair(f"write_through_failed: {e}")
                    else:
                        if upserted_fts_row is None:
                            # A live fragment always yields a row now; None here
                            # means the write-through did not see a row at all.
                            logger.warning("FTS 行写穿未产出 row，回退 pending queue")
                            _queue_fts_repair("write_through_produced_no_row")
                        else:
                            result["fts_row_updated"] = True
                            if upserted_fts_row.get("unparsable"):
                                # D1: frontmatter did not parse, so the file is
                                # indexed as raw text; this is a complete row,
                                # not a failure and not queued.
                                result["fts_row"] = {
                                    "status": "complete",
                                    "reason": "unparsable_frontmatter_indexed_as_text",
                                    "recovery": None,
                                }
                            else:
                                result["fts_row"] = {
                                    "status": "complete",
                                    "reason": None,
                                    "recovery": None,
                                }
                            _record_side_effect(
                                result,
                                name="fts_row",
                                phase="post_commit",
                                status=SideEffectExecutionStatus.COMPLETE,
                                blocking=False,
                            )
                            _record_side_effect(
                                result,
                                name="mark_pending",
                                phase="post_commit",
                                status=SideEffectExecutionStatus.SKIPPED,
                                blocking=False,
                            )
                else:
                    _record_side_effect(
                        result,
                        name="fts_row",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.SKIPPED,
                        blocking=False,
                    )
                    _record_side_effect(
                        result,
                        name="mark_pending",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.SKIPPED,
                        blocking=False,
                    )

                # 编辑提交后即时更新该日志的元数据缓存行（非阻塞；失败时
                # 由下次搜索的 reconcile 或 index --rebuild 恢复）。缓存只覆盖
                # journals 树中的 live fragment，与 FTS 写穿同一判定。
                if journal_is_live_fragment:
                    try:
                        upserted_row = upsert_journal_cache_row(journal_path, get_journals_dir())
                        if upserted_row is None:
                            raise RuntimeError("metadata cache row upsert produced no row")
                        result["metadata_cache_updated"] = True
                    except Exception as e:
                        result["metadata_cache_updated"] = False
                        logger.warning(f"元数据缓存行更新失败（不影响编辑）：{e}")
                        _record_side_effect(
                            result,
                            name="metadata_cache_row",
                            phase="post_commit",
                            status=SideEffectExecutionStatus.FAILED,
                            blocking=False,
                            error=str(e),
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
                else:
                    _record_side_effect(
                        result,
                        name="metadata_cache_row",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.SKIPPED,
                        blocking=False,
                    )

                try:
                    index_b_result = refresh_index_b(False)
                except Exception as e:  # noqa: BLE001 - 提交后的派生步骤失败只降级
                    index_b_result = {"success": False, "error": str(e)}
                result["index_b_updated"] = index_b_result
                if not index_b_result.get("success"):
                    logger.warning(
                        "Index B refresh failed after edit: %s",
                        index_b_result.get("error") or index_b_result,
                    )
                    _record_side_effect(
                        result,
                        name="index_b",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.FAILED,
                        blocking=False,
                        error=str(index_b_result.get("error") or "Index B refresh failed"),
                        recovery_strategy="life-index index-tree ensure --json",
                    )
                else:
                    _record_side_effect(
                        result,
                        name="index_b",
                        phase="post_commit",
                        status=SideEffectExecutionStatus.COMPLETE,
                        blocking=False,
                    )

                degraded = any(
                    record["status"]
                    in {
                        SideEffectExecutionStatus.FAILED,
                        SideEffectExecutionStatus.QUEUED,
                        SideEffectExecutionStatus.COMPENSATED,
                    }
                    for record in result["side_effects"]
                )
                if degraded:
                    result.update(
                        derive_write_statuses(result["side_effects"], needs_confirmation=False)
                    )
                    logger.warning("编辑已提交，但派生步骤失败（success_degraded）")
                else:
                    # 成功 envelope 保持既有形状：write_outcome / index_status /
                    # side_effects_status / side_effects 只在降级结果里出现。
                    result.pop("side_effects", None)

        except LockTimeoutError as e:
            # 锁超时，返回结构化错误
            logger.error(f"文件锁超时：{e}")
            return create_error_response(
                ErrorCode.LOCK_TIMEOUT,
                f"无法获取写入锁，请稍后重试：{e}",
                {"lock_path": str(get_journals_lock_path()), "timeout": 30.0},
                "等待几秒后重试，或检查是否有其他进程正在编辑",
            )

        result["success"] = True
        logger.info(f"编辑完成：{journal_path.name}")

    except (IOError, OSError, UnicodeDecodeError) as e:
        # A file whose bytes are not valid UTF-8 cannot be rewritten without
        # corrupting it; refuse with the standard error envelope instead of
        # letting UnicodeDecodeError escape. Whether edit should refuse such
        # files at all is decided elsewhere.
        logger.error(f"文件操作失败：{e}")
        return create_error_response(
            ErrorCode.WRITE_FAILED,
            f"文件操作失败：{e}",
            {"path": str(journal_path)},
            "请检查文件权限或磁盘空间",
        )

    return result


__all__ = ["edit_journal"]
