#!/usr/bin/env python3
"""
Life Index - Metadata Cache Module
L2搜索元数据缓存管理

特性:
- 增量更新：仅处理新增/修改的日志
- 自动初始化：首次使用时自动创建缓存表
- 文件变更检测：使用mtime+size检测文件变更
- 内存缓存：支持内存级缓存加速热点查询
"""

import datetime
import hashlib
import json
import posixpath
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from .paths import get_cache_dir, get_metadata_db_path, get_journals_dir, get_user_data_dir
from .frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
    parse_journal_file,
)
from .journal_files import (
    JournalFileKind,
    JournalFileScan,
    classify_entry_kind,
    classify_journal_path,
    digest_date_from_filename,
    display_label,
    fragment_date_from_filename,
    is_live_fragment_path,
    iter_month_journal_files,
    scan_journal_files,
)
from .path_contract import build_journal_path_fields
from .attachment import count_entry_attachments
from .chinese_tokenizer import count_cjk_words
from .sqlite_wal import connect_wal

# v2.0.0: freshness is decided per row from (mtime, size) against a stat-only
# walk (reconcile) instead of a whole-archive content hash; the sidecar
# ``source_hash`` now covers entity_graph.yaml only. Existing installations
# rebuild once on the version bump.
# v2.1.0: the list columns (topic/tags/mood/people/links/related_entries) use
# the shared indexable-metadata rule, so they are always stored as JSON arrays:
# a scalar value becomes a one-item array (it used to be stored as a JSON
# scalar) and null becomes [] (it used to be stored as JSON null). Existing
# installations rebuild once on the version bump.
# v2.2.0: rows carry the ``display_label`` column, computed by the one label
# rule when the row is written. Existing installations rebuild once on the
# version bump.
# v2.3.0: rows carry the ``entry_kind`` column, computed by
# ``classify_entry_kind`` when the row is written so cached L2/FTS search
# paths never re-open journal files for content identity. Existing
# installations rebuild once on the version bump.
# v2.4.0: rows carry the ``attachment_count`` INTEGER column, computed by
# ``count_entry_attachments`` (dual-source deduped frontmatter + original body
# local archive refs; zero disk IO). Existing installations rebuild once on
# the version bump.
CACHE_VERSION_SCHEMA_VERSION = "v2.4.0"

# 缓存存储目录 (deprecated: use getters)
CACHE_DIR = get_cache_dir()  # deprecated: use get_cache_dir()
METADATA_DB_PATH = get_metadata_db_path()  # deprecated: use get_metadata_db_path()
USER_DATA_DIR = get_user_data_dir()  # deprecated: use get_user_data_dir()
JOURNALS_DIR = get_journals_dir()  # deprecated: use get_journals_dir()
METADATA_CACHE_REBUILD_HINT = (
    "如发现旧缓存路径格式导致的异常，可执行 `life-index index --rebuild` 进行重建。"
)

# 内存缓存（进程生命周期）
_memory_cache: Dict[str, Any] = {}
_memory_cache_timestamp: float = 0
_memory_cache_ttl: int = 60  # 内存缓存TTL（秒）

# The platform-native Path class the reconcile scan builds (``Path()`` returns
# a subclass on every platform), so the cheap key rule only applies to paths it
# produced itself.
_NATIVE_PATH_TYPE = type(Path())


def _sql_lower(value: Any) -> str:
    """Python ``str.lower`` exposed to SQL as the deterministic ``l2_lower``.

    SQLite's built-in ``lower()`` folds ASCII only, so a pre-filter built on it
    could exclude a row Python's ``.lower()`` would match (``"İ".lower()`` is
    ``"i̇"``; SQLite leaves ``İ`` untouched). The L2 pre-filter therefore compares
    cached text with the same rule the Python filter applies.
    """
    return value.lower() if isinstance(value, str) else ""


def _cache_keys_for_scanned_path(file_path: Path) -> List[str]:
    """Cache keys for a path the archive scan produced (reconcile hot loop).

    Same values as ``_candidate_cache_keys`` for a platform-native ``Path``:
    its string form is already normalized, so the normalized key is that string
    with separators rewritten. Anything else (a ``Path`` of another flavour)
    falls back to the path-contract rule, which stays the only decider.
    """
    if not isinstance(file_path, _NATIVE_PATH_TYPE):
        return _candidate_cache_keys(file_path)
    legacy = str(file_path)
    normalized = legacy.replace("\\", "/")
    return [normalized] if legacy == normalized else [normalized, legacy]


def _candidate_cache_keys(file_path: Path) -> List[str]:
    """Return normalized and legacy cache keys for backward compatibility."""
    normalized = build_journal_path_fields(
        file_path, journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
    )["path"]
    legacy = str(file_path)

    keys = [normalized]
    if legacy != normalized:
        keys.append(legacy)
    return keys


def init_metadata_cache() -> sqlite3.Connection:
    """初始化元数据缓存数据库"""
    get_cache_dir().mkdir(parents=True, exist_ok=True)

    conn = connect_wal(get_metadata_db_path())
    conn.row_factory = sqlite3.Row
    # The exact Python case-folding rule for L2 pre-filter predicates (see
    # ``_sql_lower``). Registered on every cache connection so a caller's
    # ``WHERE`` clause can use it; no row is stored differently.
    conn.create_function("l2_lower", 1, _sql_lower, deterministic=True)
    cursor = conn.cursor()

    # 创建元数据缓存表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS metadata_cache (
            file_path TEXT PRIMARY KEY,
            date TEXT,
            title TEXT,
            display_label TEXT,
            entry_kind TEXT,
            attachment_count INTEGER,
            location TEXT,
            weather TEXT,
            topic TEXT,  -- JSON数组
            project TEXT,
            tags TEXT,   -- JSON数组
            mood TEXT,   -- JSON数组
            people TEXT, -- JSON数组
            abstract TEXT,
            links TEXT,  -- JSON数组
            related_entries TEXT,  -- JSON数组
            file_mtime REAL,
            file_size INTEGER,
            cached_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entry_relations (
            source_path TEXT NOT NULL,
            target_path TEXT NOT NULL,
            PRIMARY KEY (source_path, target_path)
        )
        """)

    _ensure_metadata_cache_columns(conn)

    # 创建索引加速查询
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_metadata_date
        ON metadata_cache(date)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_metadata_topic
        ON metadata_cache(topic)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_metadata_project
        ON metadata_cache(project)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_metadata_location
        ON metadata_cache(location)
    """)

    # 创建缓存状态表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cache_meta (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    conn.commit()
    return conn


def _ensure_metadata_cache_columns(conn: sqlite3.Connection) -> None:
    """Add newly introduced columns for existing cache databases."""
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(metadata_cache)")
    existing_columns = {row[1] for row in cursor.fetchall()}

    if "links" not in existing_columns:
        cursor.execute("ALTER TABLE metadata_cache ADD COLUMN links TEXT")
    if "related_entries" not in existing_columns:
        cursor.execute("ALTER TABLE metadata_cache ADD COLUMN related_entries TEXT")
    if "word_count" not in existing_columns:
        cursor.execute("ALTER TABLE metadata_cache ADD COLUMN word_count INTEGER")
    if "display_label" not in existing_columns:
        cursor.execute("ALTER TABLE metadata_cache ADD COLUMN display_label TEXT")
    if "entry_kind" not in existing_columns:
        cursor.execute("ALTER TABLE metadata_cache ADD COLUMN entry_kind TEXT")
    if "attachment_count" not in existing_columns:
        cursor.execute("ALTER TABLE metadata_cache ADD COLUMN attachment_count INTEGER")
    conn.commit()


def get_file_signature(file_path: Path) -> Tuple[float, int]:
    """获取文件签名（mtime, size）用于检测变更"""
    try:
        stat = file_path.stat()
        return (stat.st_mtime, stat.st_size)
    except (OSError, IOError):
        return (0, 0)


def is_cache_valid(file_path: Path, cached_mtime: float, cached_size: int) -> bool:
    """检查缓存是否有效（文件未变更）"""
    current_mtime, current_size = get_file_signature(file_path)
    return current_mtime == cached_mtime and current_size == cached_size


def parse_and_cache_journal(conn: sqlite3.Connection, file_path: Path) -> Optional[Dict[str, Any]]:
    """Parse one journal and upsert its metadata-cache row.

    The stored values come from ``normalize_indexable_metadata`` — the same
    rule the FTS row builder uses — so a row never carries a type SQLite cannot
    bind. ``date`` uses the shared fragment date rule (frontmatter date, else the
    canonical filename). When the frontmatter has no readable mapping root the
    row carries no metadata; a malformed field only costs that field. One
    malformed fragment can never make the cache raise.
    """
    try:
        # 解析日志文件；坏 UTF-8 等 _error 文件仍按文件名日期入库，但 attachment_count 记 NULL
        metadata = parse_journal_file(file_path)
        if not metadata:
            return None

        # 获取文件签名
        mtime, size = get_file_signature(file_path)

        # 提取可过滤字段
        path_fields = build_journal_path_fields(
            file_path, journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
        )
        file_path_str = path_fields["path"]
        # ``parse_journal_file`` adds private ``_``-prefixed keys; they are
        # ignored by the shared rule like any other unknown key. Do not filter
        # them into a "parsable" verdict: a frontmatter with only ``_custom`` is
        # still a readable mapping and must date exactly like the FTS row.
        indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
        date = indexable_date(indexable, file_path)
        title = indexable["title"]
        label = display_label(title, str(metadata.get("_body", "")), file_path)
        entry_kind = classify_entry_kind(file_path, metadata)
        body_text = str(metadata.get("_body", ""))
        attachment_count: Optional[int] = (
            None
            if metadata.get("_error")
            else count_entry_attachments(metadata, body_text, entry_path=file_path)
        )
        location = indexable["location"]
        weather = indexable["weather"]
        abstract = indexable["abstract"]
        project = indexable["project"]
        links = json.dumps(indexable["links"], ensure_ascii=False)
        related_entries = json.dumps(indexable["related_entries"], ensure_ascii=False)

        # 数组字段转为JSON
        topic = json.dumps(indexable["topic"], ensure_ascii=False)
        tags = json.dumps(indexable["tags"], ensure_ascii=False)
        mood = json.dumps(indexable["mood"], ensure_ascii=False)
        people = json.dumps(indexable["people"], ensure_ascii=False)

        # 计算字数（基于正文，不含 frontmatter）
        word_count = count_cjk_words(body_text)

        # 更新缓存
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT OR REPLACE INTO metadata_cache
            (file_path, date, title, display_label, entry_kind, attachment_count,
             location, weather, topic, project,
             tags, mood, people, abstract, links, related_entries,
             word_count, file_mtime, file_size)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                file_path_str,
                date,
                title,
                label,
                entry_kind,
                attachment_count,
                location,
                weather,
                topic,
                project,
                tags,
                mood,
                people,
                abstract,
                links,
                related_entries,
                word_count,
                mtime,
                size,
            ),
        )

        conn.commit()

        return {
            "file_path": file_path_str,
            "rel_path": path_fields["rel_path"],
            "journal_route_path": path_fields["journal_route_path"],
            "date": date,
            "title": title,
            "display_label": label,
            "entry_kind": entry_kind,
            "attachment_count": attachment_count,
            "location": location,
            "weather": weather,
            "topic": json.loads(topic),
            "project": project,
            "tags": json.loads(tags),
            "mood": json.loads(mood),
            "people": json.loads(people),
            "abstract": abstract,
            "links": json.loads(links),
            "related_entries": json.loads(related_entries),
            "word_count": word_count,
            "metadata": {**metadata, "word_count": word_count},
        }

    except (IOError, OSError, ValueError):
        return None


def get_cached_metadata(conn: sqlite3.Connection, file_path: Path) -> Optional[Dict[str, Any]]:
    """从缓存获取元数据（如果有效）"""
    cursor = conn.cursor()
    candidate_keys = _candidate_cache_keys(file_path)

    if len(candidate_keys) == 1:
        cursor.execute("SELECT * FROM metadata_cache WHERE file_path = ?", (candidate_keys[0],))
    else:
        cursor.execute(
            "SELECT * FROM metadata_cache WHERE file_path IN (?, ?)",
            (candidate_keys[0], candidate_keys[1]),
        )

    row = cursor.fetchone()
    if row is None:
        return None

    # 检查缓存是否有效
    if not is_cache_valid(file_path, row["file_mtime"], row["file_size"]):
        return None

    # 转换为字典
    normalized_fields = build_journal_path_fields(
        row["file_path"], journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
    )
    return {
        "file_path": normalized_fields["path"],
        **normalized_fields,
        "date": row["date"],
        "title": row["title"],
        "display_label": row["display_label"],
        "entry_kind": row["entry_kind"],
        "attachment_count": row["attachment_count"],
        "location": row["location"],
        "weather": row["weather"],
        "topic": json.loads(row["topic"]) if row["topic"] else [],
        "project": row["project"],
        "tags": json.loads(row["tags"]) if row["tags"] else [],
        "mood": json.loads(row["mood"]) if row["mood"] else [],
        "people": json.loads(row["people"]) if row["people"] else [],
        "abstract": row["abstract"],
        "links": json.loads(row["links"]) if row["links"] else [],
        "related_entries": json.loads(row["related_entries"]) if row["related_entries"] else [],
        "word_count": row["word_count"] if row["word_count"] is not None else 0,
        "metadata": {
            "date": row["date"],
            "title": row["title"],
            "location": row["location"],
            "weather": row["weather"],
            "topic": json.loads(row["topic"]) if row["topic"] else [],
            "project": row["project"],
            "tags": json.loads(row["tags"]) if row["tags"] else [],
            "mood": json.loads(row["mood"]) if row["mood"] else [],
            "people": json.loads(row["people"]) if row["people"] else [],
            "abstract": row["abstract"],
            "links": json.loads(row["links"]) if row["links"] else [],
            "related_entries": json.loads(row["related_entries"]) if row["related_entries"] else [],
            "word_count": row["word_count"] if row["word_count"] is not None else 0,
        },
    }


def get_display_labels_for_keys(keys: List[str]) -> Dict[str, str]:
    """Read-only ``display_label`` lookup by cache row key.

    Returns only the keys that have a row carrying a label; a caller that
    finds no row falls back to the file name without extension. Never
    writes: a missing cache database, or one whose table predates the
    ``display_label`` column, simply yields no labels.
    """
    db_path = get_metadata_db_path()
    if not db_path.exists():
        return {}

    wanted = list(dict.fromkeys(key for key in keys if key))
    labels: Dict[str, str] = {}
    try:
        conn = _open_readonly_sqlite(db_path)
    except (sqlite3.Error, OSError):
        return labels
    try:
        cursor = conn.cursor()
        for start in range(0, len(wanted), 100):
            chunk = wanted[start : start + 100]
            placeholders = ",".join("?" * len(chunk))
            cursor.execute(
                "SELECT file_path, display_label FROM metadata_cache "
                f"WHERE file_path IN ({placeholders})",
                chunk,
            )
            for key, label in cursor.fetchall():
                if label:
                    labels[str(key)] = str(label)
        missing = [key for key in wanted if key not in labels]
        if missing:
            missing_by_norm: Dict[str, List[str]] = {}
            for key in missing:
                norm_key = posixpath.normpath(key.replace("\\", "/")).casefold()
                missing_by_norm.setdefault(norm_key, []).append(key)
            cursor.execute(
                "SELECT file_path, display_label FROM metadata_cache "
                "WHERE display_label IS NOT NULL"
            )
            for row_key, label in cursor.fetchall():
                if not label:
                    continue
                norm_row = posixpath.normpath(str(row_key).replace("\\", "/")).casefold()
                for wanted_key in missing_by_norm.pop(norm_row, []):
                    labels[wanted_key] = str(label)
                if not missing_by_norm:
                    break
    except sqlite3.Error:
        # An unreadable or pre-column cache is simply "no labels available".
        return labels
    finally:
        conn.close()
    return labels


def get_entry_kinds_for_keys(keys: List[str]) -> Dict[str, str]:
    """Read-only ``entry_kind`` lookup by cache row key.

    Returns only the keys that have a row carrying an ``entry_kind``. Never
    writes and never opens journal files: a missing cache database, or one
    whose table predates the ``entry_kind`` column, simply yields no entries.
    """
    db_path = get_metadata_db_path()
    if not db_path.exists():
        return {}

    wanted = list(dict.fromkeys(key for key in keys if key))
    kinds: Dict[str, str] = {}
    try:
        conn = _open_readonly_sqlite(db_path)
    except (sqlite3.Error, OSError):
        return kinds
    try:
        cursor = conn.cursor()
        for start in range(0, len(wanted), 100):
            chunk = wanted[start : start + 100]
            placeholders = ",".join("?" * len(chunk))
            cursor.execute(
                "SELECT file_path, entry_kind FROM metadata_cache "
                f"WHERE file_path IN ({placeholders})",
                chunk,
            )
            for key, entry_kind in cursor.fetchall():
                if entry_kind:
                    kinds[str(key)] = str(entry_kind)
    except sqlite3.Error:
        return kinds
    finally:
        conn.close()
    return kinds


def get_attachment_counts_for_keys(keys: List[str]) -> Dict[str, int]:
    """Read-only ``attachment_count`` lookup by cache row key.

    Returns only keys that have a row with a non-NULL ``attachment_count``.
    Never writes and never opens journal files: a missing cache database, or
    one whose table predates the ``attachment_count`` column, simply yields no
    entries so the caller falls back to reading the file.
    """
    db_path = get_metadata_db_path()
    if not db_path.exists():
        return {}

    wanted = list(dict.fromkeys(key for key in keys if key))
    counts: Dict[str, int] = {}
    try:
        conn = _open_readonly_sqlite(db_path)
    except (sqlite3.Error, OSError):
        return counts
    try:
        cursor = conn.cursor()
        for start in range(0, len(wanted), 100):
            chunk = wanted[start : start + 100]
            placeholders = ",".join("?" * len(chunk))
            cursor.execute(
                "SELECT file_path, attachment_count FROM metadata_cache "
                f"WHERE file_path IN ({placeholders})",
                chunk,
            )
            for key, count in cursor.fetchall():
                if count is not None:
                    counts[str(key)] = int(count)
    except sqlite3.Error:
        return counts
    finally:
        conn.close()
    return counts


def get_or_update_metadata(
    file_path: Path, conn: Optional[sqlite3.Connection] = None
) -> Optional[Dict[str, Any]]:
    """获取元数据（优先从缓存，缓存未命中则解析并缓存）"""
    close_conn = False
    if conn is None:
        conn = init_metadata_cache()
        close_conn = True

    try:
        # 尝试从缓存获取
        cached = get_cached_metadata(conn, file_path)
        if cached:
            return cached

        # 缓存未命中，解析并缓存
        return parse_and_cache_journal(conn, file_path)

    finally:
        if close_conn:
            conn.close()


def upsert_journal_cache_row(
    file_path: Path, journals_dir: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    """Upsert exactly one journal's cache row (write/edit post-commit step).

    Only a live fragment of this journals tree may enter the cache (same
    admission rule as the FTS write-through); other paths return ``None``
    without writing. A failure never loses or blocks the journal; recovery is
    ``life-index index --rebuild`` (or the next search's reconcile pass).
    """
    if not is_live_fragment_path(
        file_path, journals_dir if journals_dir is not None else get_journals_dir()
    ):
        return None
    conn = init_metadata_cache()
    try:
        return parse_and_cache_journal(conn, file_path)
    finally:
        conn.close()


def _cached_row_to_entry(row: sqlite3.Row) -> Dict[str, Any]:
    """Materialise one cached row into the L2 entry shape.

    Builds the path fields and JSON-decodes the list columns. Kept separate so
    a filtered read pays this cost only for the rows the caller can use, and so
    the cost can be counted (no hidden per-row work remains outside it).
    """
    normalized_fields = build_journal_path_fields(
        row["file_path"],
        journals_dir=get_journals_dir(),
        user_data_dir=get_user_data_dir(),
    )
    return {
        "file_path": normalized_fields["path"],
        **normalized_fields,
        "date": row["date"],
        "title": row["title"],
        "display_label": row["display_label"],
        "entry_kind": row["entry_kind"],
        "attachment_count": row["attachment_count"],
        "location": row["location"],
        "weather": row["weather"],
        "topic": json.loads(row["topic"]) if row["topic"] else [],
        "project": row["project"],
        "tags": json.loads(row["tags"]) if row["tags"] else [],
        "mood": json.loads(row["mood"]) if row["mood"] else [],
        "people": json.loads(row["people"]) if row["people"] else [],
        "abstract": row["abstract"],
        "links": json.loads(row["links"]) if row["links"] else [],
        "related_entries": (json.loads(row["related_entries"]) if row["related_entries"] else []),
        "word_count": row["word_count"] if row["word_count"] is not None else 0,
        "metadata": {
            "date": row["date"],
            "title": row["title"],
            "location": row["location"],
            "weather": row["weather"],
            "topic": json.loads(row["topic"]) if row["topic"] else [],
            "project": row["project"],
            "tags": json.loads(row["tags"]) if row["tags"] else [],
            "mood": json.loads(row["mood"]) if row["mood"] else [],
            "people": json.loads(row["people"]) if row["people"] else [],
            "abstract": row["abstract"],
            "links": json.loads(row["links"]) if row["links"] else [],
            "related_entries": (
                json.loads(row["related_entries"]) if row["related_entries"] else []
            ),
            "word_count": row["word_count"] if row["word_count"] is not None else 0,
        },
    }


def get_all_cached_metadata(
    conn: Optional[sqlite3.Connection] = None,
    *,
    where_sql: Optional[str] = None,
    params: Iterable[Any] = (),
) -> List[Dict[str, Any]]:
    """获取缓存的元数据（用于L2搜索）。

    ``where_sql``/``params`` narrow the ``SELECT`` to a caller-supplied
    predicate. It is a pre-filter, not the filter: the caller still applies its
    exact rule to the returned rows. Rows the predicate excludes are never
    materialised (no path fields, no JSON decoding), which is what makes a
    selective L2 search cost less than a full pass over the cache. The clause
    is built by trusted code from fixed fragments and bound parameters; user
    values never enter it as text.

    Without a predicate this is the unchanged full fetch (``SELECT *`` order).
    With one, rows keep the same relative order (rowid order, the order a full
    scan returns).
    """
    close_conn = False
    if conn is None:
        ensure_cache_version_current()
        conn = init_metadata_cache()
        close_conn = True

    try:
        cursor = conn.cursor()
        if where_sql:
            cursor.execute(
                f"SELECT * FROM metadata_cache WHERE {where_sql} ORDER BY rowid",
                tuple(params),
            )
        else:
            cursor.execute("SELECT * FROM metadata_cache")

        return [_cached_row_to_entry(row) for row in cursor.fetchall()]

    finally:
        if close_conn:
            conn.close()


def ensure_cache_version_current() -> Dict[str, Any]:
    """Ensure metadata cache rows are current without re-reading the archive.

    Full rebuild only when ``evaluate_cache_state`` demands it (no sidecar,
    schema/tool version mismatch, or entity graph change). Otherwise reconcile
    rows against the files with a stat-only walk.
    """
    state = evaluate_cache_state()
    if not state["would_rebuild"]:
        return {
            "rebuilt": False,
            "cache_version": state,
            "reconcile": reconcile_cache_with_files(),
        }

    invalidate_cache()
    rebuild = update_cache_for_all_journals()
    write_cache_version(
        invalidation_reason=",".join(state["reasons"]),
        from_version=state.get("stored_schema_version") or "",
    )
    return {"rebuilt": True, "cache_version": state, "rebuild": rebuild}


def invalidate_cache(file_path: Optional[Path] = None) -> None:
    """使缓存失效"""
    conn = init_metadata_cache()
    try:
        cursor = conn.cursor()
        if file_path:
            candidate_keys = _candidate_cache_keys(file_path)
            if len(candidate_keys) == 1:
                cursor.execute(
                    "DELETE FROM metadata_cache WHERE file_path = ?",
                    (candidate_keys[0],),
                )
            else:
                cursor.execute(
                    "DELETE FROM metadata_cache WHERE file_path IN (?, ?)",
                    (candidate_keys[0], candidate_keys[1]),
                )
        else:
            cursor.execute("DELETE FROM metadata_cache")
        conn.commit()
    finally:
        conn.close()


def _insert_entry_relation_rows(
    cursor: sqlite3.Cursor, source_rel_path: str, target_paths: Iterable[Any]
) -> int:
    """Insert one source's deduplicated relation rows (no commit of its own).

    The caller owns the transaction: the rows land inside whatever transaction
    is open, so a delete plus these inserts can commit (or roll back) together.
    """
    inserted = 0
    seen_targets: set[str] = set()
    for target_path in target_paths:
        if not isinstance(target_path, str):
            continue
        normalized_target = target_path.strip()
        if not normalized_target or normalized_target in seen_targets:
            continue
        seen_targets.add(normalized_target)
        cursor.execute(
            "INSERT OR REPLACE INTO entry_relations (source_path, target_path) VALUES (?, ?)",
            (source_rel_path, normalized_target),
        )
        inserted += 1
    return inserted


def rebuild_entry_relations(
    conn: sqlite3.Connection,
    extra_relations: Sequence[tuple[str, Sequence[str]]] | None = None,
) -> int:
    """Rebuild relation table from cached related_entries metadata.

    ``extra_relations`` carries source→targets pairs from sources that are not
    metadata-cache rows (admitted day digests). The wipe, the journal rows and
    the extra rows all happen inside ONE transaction and commit together, so a
    reader never sees a half-rebuilt table.
    """
    cursor = conn.cursor()
    cursor.execute("DELETE FROM entry_relations")
    cursor.execute("SELECT file_path, related_entries FROM metadata_cache")

    inserted = 0
    for row in cursor.fetchall():
        normalized_fields = build_journal_path_fields(
            row["file_path"], journals_dir=get_journals_dir(), user_data_dir=get_user_data_dir()
        )
        source_rel_path = normalized_fields["rel_path"]
        raw_related_entries = row["related_entries"]
        related_entries = json.loads(raw_related_entries) if raw_related_entries else []
        if not isinstance(related_entries, list):
            continue
        inserted += _insert_entry_relation_rows(cursor, source_rel_path, related_entries)

    for source_rel_path, target_paths in extra_relations or ():
        inserted += _insert_entry_relation_rows(cursor, source_rel_path, target_paths)

    conn.commit()
    return inserted


def add_entry_relations(
    conn: sqlite3.Connection, source_rel_path: str, target_paths: List[str]
) -> int:
    """Add incremental relations for a single source entry."""
    cursor = conn.cursor()
    inserted = _insert_entry_relation_rows(cursor, source_rel_path, target_paths)
    conn.commit()
    return inserted


def replace_entry_relations(
    conn: sqlite3.Connection, source_rel_path: str, target_paths: List[str]
) -> int:
    """Replace all relations for a single source entry in ONE transaction.

    The ``DELETE`` of the source's previous rows and every ``INSERT OR
    REPLACE`` of its new rows commit together: a crash between them can never
    leave the source with no rows or a partial set.
    """
    cursor = conn.cursor()
    cursor.execute("DELETE FROM entry_relations WHERE source_path = ?", (source_rel_path,))
    inserted = _insert_entry_relation_rows(cursor, source_rel_path, target_paths)
    conn.commit()
    return inserted


def get_backlinked_by(conn: sqlite3.Connection, target_path: str) -> List[str]:
    """Return rel_paths that point to target_path."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT source_path FROM entry_relations WHERE target_path = ? ORDER BY source_path",
        (target_path,),
    )
    return [row[0] for row in cursor.fetchall()]


# Read-only open timeout (seconds) for backlink queries: a reader waits out a
# busy writer briefly instead of failing, but never long.
_BACKLINK_QUERY_TIMEOUT_SECONDS = 5.0


def query_backlinked_by_readonly(
    target_paths: Sequence[str], *, db_path: Path | None = None
) -> Tuple[Optional[Dict[str, List[str]]], str]:
    """Backlinks for ``target_paths`` from a strictly read-only lookup.

    Never creates a parent directory, the SQLite file, or any schema: a
    missing database answers ``(None, "missing")``, an unreadable one (missing
    table, corruption, lock) answers ``(None, "unavailable")``, and the OK
    answer maps every requested path to its sorted source list (``[]`` when
    nothing links to it). All requested targets are queried in ONE
    ``IN (...)`` statement, so a batch reader opens the database once. The
    connection is opened ``mode=ro`` by URI, so SQLite itself refuses any
    write, DDL included.
    """
    resolved = get_metadata_db_path() if db_path is None else db_path
    wanted = _wanted_backlink_targets(target_paths)
    if not wanted:
        return ({}, "ok")
    if not resolved.exists():
        return (None, "missing")
    try:
        conn = _open_backlink_db(resolved)
    except sqlite3.Error:
        return (None, "unavailable")
    try:
        return (_select_backlinks(conn, wanted), "ok")
    except sqlite3.Error:
        return (None, "unavailable")
    finally:
        conn.close()


def query_backlinked_by_items_readonly(
    target_paths: Sequence[str], *, db_path: Path | None = None
) -> Tuple[Optional[Dict[str, List[Dict[str, Any]]]], str]:
    """:func:`query_backlinked_by_readonly` with each source described.

    Same status values and, per target, the same sources in the same order:
    one item per source, each exactly ``{"rel_path", "display_label", "date",
    "entry_kind"}``. Both lookups run on one ``mode=ro`` connection; no journal
    file is ever opened.

    A day-digest source is described from its file name alone and is never
    looked up in ``metadata_cache`` (CHARTER §1.10 C3), so its label is
    ``None``. A source without a readable cache row is kept, with date and
    kind taken from the file name and a ``None`` label.
    """
    resolved = get_metadata_db_path() if db_path is None else db_path
    wanted = _wanted_backlink_targets(target_paths)
    if not wanted:
        return ({}, "ok")
    if not resolved.exists():
        return (None, "missing")
    try:
        conn = _open_backlink_db(resolved)
    except sqlite3.Error:
        return (None, "unavailable")
    try:
        try:
            backlinks = _select_backlinks(conn, wanted)
        except sqlite3.Error:
            return (None, "unavailable")
        cacheable = [
            source
            for source in dict.fromkeys(s for sources in backlinks.values() for s in sources)
            if classify_journal_path(Path(source)) is not JournalFileKind.DIGEST
        ]
        rows = _cached_rows_for_sources(conn, cacheable)
        return (
            {
                target: [_backlink_item(source, rows.get(source)) for source in sources]
                for target, sources in backlinks.items()
            },
            "ok",
        )
    finally:
        conn.close()


def _wanted_backlink_targets(target_paths: Sequence[str]) -> List[str]:
    return list(dict.fromkeys(path for path in target_paths if isinstance(path, str) and path))


def _open_readonly_sqlite(
    db_path: Path, *, timeout: float = _BACKLINK_QUERY_TIMEOUT_SECONDS
) -> sqlite3.Connection:
    """Open an existing SQLite file strictly read-only without creating sidecars.

    A plain ``mode=ro`` open of a WAL database creates empty ``-wal`` / ``-shm``
    files on disk. When no non-empty WAL exists, opening with ``immutable=1``
    reads the main database file with zero filesystem side effects; when a
    non-empty WAL exists, those sidecars already exist and are read normally.
    """
    uri_path = db_path.as_posix().replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    if uri_path.startswith("//"):
        uri_path = "//" + uri_path
    wal = db_path.with_name(db_path.name + "-wal")
    query = "mode=ro"
    if not wal.exists() or wal.stat().st_size == 0:
        query += "&immutable=1"
    return sqlite3.connect(
        f"file:{uri_path}?{query}",
        uri=True,
        timeout=timeout,
    )


def _open_backlink_db(db_path: Path) -> sqlite3.Connection:
    return _open_readonly_sqlite(db_path, timeout=_BACKLINK_QUERY_TIMEOUT_SECONDS)


def _select_backlinks(conn: sqlite3.Connection, wanted: List[str]) -> Dict[str, List[str]]:
    """Sorted source list per wanted target, in one ``IN (...)`` statement."""
    placeholders = ",".join("?" * len(wanted))
    cursor = conn.execute(
        "SELECT target_path, source_path FROM entry_relations "
        f"WHERE target_path IN ({placeholders})",
        wanted,
    )
    found: Dict[str, List[str]] = {path: [] for path in wanted}
    for target_path, source_path in cursor.fetchall():
        found.setdefault(str(target_path), []).append(str(source_path))
    return {path: sorted(sources) for path, sources in found.items()}


def _cache_match_key(key: str) -> str:
    return posixpath.normpath(key.replace("\\", "/")).casefold()


def _cached_rows_for_sources(
    conn: sqlite3.Connection, sources: List[str]
) -> Dict[str, Tuple[Any, Any, Any]]:
    """``(display_label, date, entry_kind)`` of each relation source's cache row.

    Relation sources are data-relative (``Journals/...``) while cache rows are
    keyed by the file's absolute path, so each source is first looked up under
    the current data directory's own keys. The rest are matched in one pass
    over the rows: the current-directory path ignoring case and separators,
    else the relative path as a tail (a data directory spelled or located
    differently when the row was written). A tail that fits rows which disagree
    is not guessed. An unreadable or older-schema cache table yields no rows.
    """
    if not sources:
        return {}
    data_dir = get_user_data_dir()
    keys_by_source = {source: _candidate_cache_keys(data_dir / source) for source in sources}
    select = "SELECT file_path, display_label, date, entry_kind FROM metadata_cache"
    found: Dict[str, Tuple[Any, Any, Any]] = {}
    try:
        wanted_keys = [key for keys in keys_by_source.values() for key in keys]
        exact: Dict[str, Tuple[Any, Any, Any]] = {}
        for start in range(0, len(wanted_keys), 100):
            chunk = wanted_keys[start : start + 100]
            placeholders = ",".join("?" * len(chunk))
            for row in conn.execute(f"{select} WHERE file_path IN ({placeholders})", chunk):
                exact[str(row[0])] = (row[1], row[2], row[3])
        for source, keys in keys_by_source.items():
            for key in keys:
                if key in exact:
                    found[source] = exact[key]
                    break

        missing = [source for source in sources if source not in found]
        if not missing:
            return found
        current = {source: _cache_match_key(keys_by_source[source][0]) for source in missing}
        tails = {source: _cache_match_key(source) for source in missing}
        tail_hits: Dict[str, set[Tuple[Any, Any, Any]]] = {source: set() for source in missing}
        for row in conn.execute(select):
            row_key = _cache_match_key(str(row[0]))
            values = (row[1], row[2], row[3])
            for source in missing:
                if row_key == current[source]:
                    found[source] = values
                elif row_key == tails[source] or row_key.endswith("/" + tails[source]):
                    tail_hits[source].add(values)
        for source, hits in tail_hits.items():
            if source not in found and len(hits) == 1:
                found[source] = next(iter(hits))
    except sqlite3.Error:
        return found
    return found


def _backlink_item(source: str, cached: Optional[Tuple[Any, Any, Any]]) -> Dict[str, Any]:
    """One ``backlinked_by_items`` entry; file-name facts fill what the cache lacks."""
    path = Path(source)
    label, cached_date, cached_kind = cached or (None, None, None)
    filename_date = digest_date_from_filename(path) or fragment_date_from_filename(path)
    return {
        "rel_path": source,
        "display_label": str(label) if label else None,
        "date": str(cached_date)[:10] if cached_date else filename_date,
        "entry_kind": str(cached_kind) if cached_kind else classify_entry_kind(path, None),
    }


def get_cache_stats() -> Dict[str, Any]:
    """获取缓存统计信息"""
    conn = init_metadata_cache()
    try:
        cursor = conn.cursor()

        # 总条目数
        cursor.execute("SELECT COUNT(*) FROM metadata_cache")
        total_entries = cursor.fetchone()[0]

        # 缓存大小
        db_size = get_metadata_db_path().stat().st_size if get_metadata_db_path().exists() else 0

        # 最后更新时间
        cursor.execute("SELECT MAX(cached_at) FROM metadata_cache")
        last_update = cursor.fetchone()[0]

        return {
            "total_entries": total_entries,
            "db_size_mb": round(db_size / (1024 * 1024), 2),
            "last_update": last_update,
            "cache_path": str(get_metadata_db_path()),
            "rebuild_hint": METADATA_CACHE_REBUILD_HINT,
        }
    finally:
        conn.close()


# ============================================================
# Cache Version Sidecar
# ============================================================


def _get_tool_version() -> str:
    try:
        from importlib.metadata import PackageNotFoundError, version as package_version

        return package_version("life-index")
    except PackageNotFoundError:
        pass
    try:
        bootstrap = Path(__file__).parent.parent.parent / "bootstrap-manifest.json"
        if bootstrap.exists():
            data = json.loads(bootstrap.read_text(encoding="utf-8"))
            v = data.get("repo_version")
            if isinstance(v, str) and v:
                return v
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return "dev"


def get_cache_version_dir() -> Path:
    return get_user_data_dir() / ".life-index" / "cache"


def get_cache_version_path() -> Path:
    return get_cache_version_dir() / "_version.json"


def _entity_graph_hash_for(data_dir: Path) -> str:
    """Hash entity_graph.yaml under data_dir (the cache's graph dependency)."""
    sha = hashlib.sha256()
    for meta_file in sorted(data_dir.glob("entity_graph.yaml")):
        try:
            sha.update(meta_file.read_bytes())
        except (IOError, OSError):
            continue
    return f"sha256:{sha.hexdigest()}"


def _compute_entity_graph_hash() -> str:
    """Hash the entity_graph.yaml dependency recorded in the version sidecar."""
    return _entity_graph_hash_for(get_user_data_dir())


def write_cache_version(
    source_hash: str = "",
    invalidation_reason: str = "",
    from_version: str = "",
) -> Dict[str, Any]:
    version_dir = get_cache_version_dir()
    version_dir.mkdir(parents=True, exist_ok=True)

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if not source_hash:
        source_hash = _compute_entity_graph_hash()

    existing = read_cache_version()
    invalidation_history: list = []
    if existing:
        invalidation_history = list(existing.get("invalidation_history", []))
    if invalidation_reason:
        invalidation_history.append(
            {
                "at": now_iso,
                "reason": invalidation_reason,
                "from_version": from_version,
            }
        )

    data: Dict[str, Any] = {
        "schema_version": CACHE_VERSION_SCHEMA_VERSION,
        "tool_version": _get_tool_version(),
        "created_at": now_iso,
        "source_hash": source_hash,
        "invalidation_history": invalidation_history,
    }

    version_path = get_cache_version_path()
    version_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


def read_cache_version() -> Optional[Dict[str, Any]]:
    version_path = get_cache_version_path()
    if not version_path.exists():
        return None
    try:
        data = json.loads(version_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def evaluate_cache_state(
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Decide whether the cache needs a full rebuild (never reads journals).

    A full rebuild is needed only when (a) there is no version sidecar, (b) the
    schema or tool version recorded in it does not match, or (c)
    entity_graph.yaml changed. File-level additions/edits/deletions are handled
    by the per-row reconcile pass, not by this evaluation.
    """
    stored = read_cache_version() if data_dir is None else None

    if data_dir is not None:
        version_path = data_dir / ".life-index" / "cache" / "_version.json"
        if version_path.exists():
            try:
                stored = json.loads(version_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                stored = None

    graph_dir = data_dir if data_dir is not None else get_user_data_dir()
    current_hash = _entity_graph_hash_for(graph_dir)

    exists = stored is not None
    schema_match = False
    tool_match = False
    hash_match = False
    would_rebuild = not exists

    if exists and stored:
        schema_match = stored.get("schema_version") == CACHE_VERSION_SCHEMA_VERSION
        tool_match = stored.get("tool_version") == _get_tool_version()
        stored_hash = stored.get("source_hash", "")
        hash_match = stored_hash == current_hash
        if not schema_match or not tool_match or not hash_match:
            would_rebuild = True

    reasons: List[str] = []
    if not exists:
        reasons.append("no_existing_version")
    elif not schema_match:
        reasons.append("schema_version_mismatch")
    elif not tool_match:
        reasons.append("tool_version_mismatch")
    elif not hash_match:
        reasons.append("entity_graph_changed")

    return {
        "exists": exists,
        "stored_schema_version": stored.get("schema_version") if stored else None,
        "stored_source_hash": stored.get("source_hash") if stored else None,
        "current_schema_version": CACHE_VERSION_SCHEMA_VERSION,
        "version_match": schema_match and tool_match,
        "hash_match": hash_match,
        "would_rebuild": would_rebuild,
        "reasons": reasons,
    }


def run_cache_audit() -> Dict[str, Any]:
    """Read-only cache audit from the same comparison the search path uses.

    Reports ``valid`` / ``stale`` / ``incompatible`` / ``missing``. ``stale``
    comes from the per-row (mtime, size) versus file comparison (dry-run, no
    writes, no journal parsing) or from an entity-graph change; ``incompatible``
    from a schema/tool version mismatch. Row comparison counts are additive
    detail fields.
    """
    stored = read_cache_version()
    version_exists = stored is not None
    status = "missing"
    detail: Dict[str, int] = {}

    if stored:
        state = evaluate_cache_state()
        if not state["version_match"]:
            status = "incompatible"
        elif not state["hash_match"]:
            status = "stale"
        else:
            detail = _scan_row_file_freshness()
            status = (
                "valid" if detail["stale_rows"] == 0 and detail["untracked_files"] == 0 else "stale"
            )

    audit: Dict[str, Any] = {
        "success": True,
        "cache_audit": {
            "version_exists": version_exists,
            "status": status,
            "json": True,
        },
    }
    if detail:
        audit["cache_audit"].update(detail)
    return audit


def update_cache_for_all_journals(
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
) -> Dict[str, int]:
    """更新所有日志的缓存（用于重建缓存）"""
    conn = init_metadata_cache()
    try:
        updated = 0
        skipped = 0
        errors = 0

        # 遍历所有日志文件
        if get_journals_dir().exists():
            for year_dir in get_journals_dir().iterdir():
                if not year_dir.is_dir() or not year_dir.name.isdigit():
                    continue

                for month_dir in year_dir.iterdir():
                    if not month_dir.is_dir():
                        continue

                    for journal_file in iter_month_journal_files(month_dir):
                        try:
                            # 检查缓存是否有效
                            cached = get_cached_metadata(conn, journal_file)
                            if cached:
                                skipped += 1
                                continue

                            # 更新缓存
                            result = parse_and_cache_journal(conn, journal_file)
                            if result:
                                updated += 1
                            else:
                                errors += 1

                            if progress_callback:
                                progress_callback(updated, skipped, errors)

                        except (IOError, OSError, ValueError):
                            errors += 1

        return {
            "updated": updated,
            "skipped": skipped,
            "errors": errors,
        }
    finally:
        conn.close()


# ============================================================
# Reconcile freshness (per-row stat comparison, no archive hashing)
# ============================================================


def _row_signature_map(conn: sqlite3.Connection) -> Dict[str, Tuple[float, int]]:
    """Map every cached row key to its recorded (mtime, size) signature."""
    cursor = conn.execute("SELECT file_path, file_mtime, file_size FROM metadata_cache")
    return {row[0]: (row[1], row[2]) for row in cursor.fetchall()}


def _walk_fragment_signatures() -> JournalFileScan:
    """Stat-only walk of live fragment files (never reads file content).

    One shared pass over the Journals tree; the mtime/size facts come from the
    directory scan instead of a ``Path.stat()`` per file. The scan also names
    the paths it could not stat or list.
    """
    return scan_journal_files(get_journals_dir())


def _row_is_current(
    journal_file: Path,
    scanned_signature: Optional[Tuple[float, int]],
    cached_signature: Optional[Tuple[float, int]],
) -> bool:
    """Whether the cached row still describes the file.

    Rows are written with ``get_file_signature`` (the file's own stat); the
    scan's facts come from the directory listing. A listing can lag behind or
    round differently from the file's own stat (a file still open for writing
    on Windows, some non-native filesystems), so a mismatch is confirmed with
    one real stat before the row is treated as stale. Without this, such a file
    would be parsed again on every search.
    """
    if cached_signature is None:
        return False
    if scanned_signature == cached_signature:
        return True
    return get_file_signature(journal_file) == cached_signature


def reconcile_cache_with_files(
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
) -> Dict[str, int]:
    """Reconcile cache rows with fragment files using a stat-only walk.

    Parses only files that are new or changed (their row is missing or its
    (mtime, size) differs) and deletes rows whose file is no longer a live
    fragment under Journals/. Never reads the content of an unchanged journal.
    Non-fragment files are never cached; a file changed outside the tool with
    identical mtime AND size is not detected until ``index --rebuild``.
    """
    conn = init_metadata_cache()
    try:
        rows = _row_signature_map(conn)
        cursor = conn.cursor()
        updated = 0
        skipped = 0
        removed = 0
        errors = 0

        walked_keys: set = set()
        scan = _walk_fragment_signatures()
        for journal in scan.stats:
            journal_file = journal.path
            signature = (journal.mtime, journal.size)
            keys = _cache_keys_for_scanned_path(journal_file)
            walked_keys.update(keys)
            cached_signature = next((rows.get(key) for key in keys if key in rows), None)
            if _row_is_current(journal_file, signature, cached_signature):
                skipped += 1
                continue

            try:
                result = parse_and_cache_journal(conn, journal_file)
            except (IOError, OSError, ValueError, sqlite3.Error):
                errors += 1
            else:
                if result:
                    updated += 1
                else:
                    errors += 1

            if progress_callback:
                progress_callback(updated, skipped, errors)

        for row_key in rows:
            if row_key in walked_keys:
                continue
            cursor.execute("DELETE FROM metadata_cache WHERE file_path = ?", (row_key,))
            # An entry that is gone links to nothing any more.
            cursor.execute(
                "DELETE FROM entry_relations WHERE source_path = ?",
                (
                    build_journal_path_fields(
                        row_key,
                        journals_dir=get_journals_dir(),
                        user_data_dir=get_user_data_dir(),
                    )["rel_path"],
                ),
            )
            removed += 1

        if removed:
            conn.commit()
        return {
            "updated": updated,
            "skipped": skipped,
            "removed": removed,
            "errors": errors,
        }
    finally:
        conn.close()


def _scan_row_file_freshness() -> Dict[str, int]:
    """Dry-run row-versus-file comparison: counts only, no writes, no parsing."""
    conn = init_metadata_cache()
    try:
        rows = _row_signature_map(conn)
        up_to_date = 0
        stale_rows = 0
        untracked = 0

        walked_keys: set = set()
        for journal in _walk_fragment_signatures().stats:
            journal_file = journal.path
            signature = (journal.mtime, journal.size)
            keys = _cache_keys_for_scanned_path(journal_file)
            walked_keys.update(keys)
            cached_signature = next((rows.get(key) for key in keys if key in rows), None)
            if cached_signature is None:
                untracked += 1
            elif _row_is_current(journal_file, signature, cached_signature):
                up_to_date += 1
            else:
                stale_rows += 1

        orphan_rows = sum(1 for row_key in rows if row_key not in walked_keys)
        return {
            "total_rows": len(rows),
            "up_to_date_rows": up_to_date,
            "stale_rows": stale_rows + orphan_rows,
            "untracked_files": untracked,
        }
    finally:
        conn.close()
