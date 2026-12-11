# AGENTS.md - tools/lib/

> **最后更新**: 2026-07-02 | **版本**: v1.7 | **状态**: 活跃维护

## OVERVIEW
Shared infrastructure library for all Life Index atomic tools.

## WHERE TO LOOK

| Task | File | Notes |
|------|------|-------|
| Add new error code | `errors.py` | Follow E{module}{type} format, add recovery strategy |
| Modify attachment handling | `attachment.py` | Normalize write-input and stored-metadata attachment entries |
| Modify frontmatter format | `frontmatter.py` | SSOT: update FIELD_ORDER and type mappings (re-exports attachment + schema). `parse_frontmatter()` always returns a mapping; `frontmatter_rewrite_blocker()` is the one "can an existing frontmatter be written back without loss?" rule; `normalize_indexable_metadata()` is the one "what is indexable metadata" rule for the derived stores |
| Change data directory paths | `config.py` | Update USER_DATA_DIR, all other paths derive from it |
| Decide what kind of file lives under Journals/ | `journal_files.py` | Closed kind rule (fragment / digest / derived_index / unknown) + enumeration helpers + `is_live_fragment_path()` admission predicate; all journals-tree walkers and single-path derived-store writes must use it |
| Label an entry for display | `journal_files.py` | `display_label(title, body, path)` is the one label rule; it never replaces `title`. The rule lives in `docs/ARCHITECTURE.md` (*条目标签规则*) |
| Validate required fields per kind | `schema.py` | `get_required_fields(kind)` / `validate_metadata(metadata, kind)`; the per-kind rule lives in `docs/ARCHITECTURE.md` (*每种类的必需字段*) |
| Debug concurrent write issues | `file_lock.py` | Cross-platform advisory locks for serialization |
| Rewrite an existing journal file | `journal_rewrite.py` | The one shared primitive: byte-level frontmatter/suffix split (suffix never decoded), LF frontmatter block render, mode-preserving atomic replace with Windows retry. Every rewriter of an existing journal goes through it inside the journals lock |
| Debug L2 search performance | `metadata_cache.py` | Check SQLite WAL mode, mtime/size detection |
| Fix FTS5 search issues | `search_index.py` | Supports auto-rebuild on corruption |
| Debug FTS search queries | `fts_search.py` | BM25 ranking, snippet extraction, JSON field parsing |
| Debug FTS index updates | `fts_update.py` | Incremental/full rebuild under the shared `.index/index.lock`, read-once single-row write-through insert, (mtime, size) signature scan + `inspect_fts_index()` preflight, raw-text rows for unparsable fragments, journal parsing |
| Debug FTS freshness decisions | `index_freshness.py`, `fs_consistency.py`, `event_detectors.py` | All consult the per-fragment signature check; no timestamp/count freshness rules remain |
| Search retrieval behavior | `search_index.py`, `fts_search.py`, `metadata_cache.py`, `entity_runtime.py` | Active retrieval is keyword + Entity Graph |
| Debug path normalization | `path_contract.py` | Canonical path normalization and route-safe path shaping |
| Modify schema validation | `schema.py` | SCHEMA_VERSION, validate/migrate metadata, required/recommended fields |
| Debug URL download pipeline | `url_download.py` | Shared remote-file download helper used by write/web flows |
| Modify topic taxonomy | `topics.py` | Deterministic `VALID_TOPICS` SSOT (no LLM dependency) |
| Tune search parameters | `search_constants.py` | Reviewed constants for deprecated semantic flag defaults, FTS, confidence, typo correction, and structured metadata |

## MODULES

- **attachment.py**: Attachment normalization for write-input and stored-metadata modes. Extracted from frontmatter.py.
- **config.py**: Centralized configuration, paths, templates. All paths use `pathlib.Path` for cross-platform compatibility.
- **entity_cache.py**: SQLite-backed lookup cache helper for entity graph. Round 7 Phase 1 提供 `is_cache_fresh()` + `resolve_entity_cached()`；当前 search/write 主热路径主要使用 `entity_runtime.py`。
- **entity_candidates.py**: Write-time entity candidate extraction (Round 7 Phase 2). Covers frontmatter + content body alias matching via runtime view.
- **entity_graph.py**: YAML entity graph load/save/resolve. Foundational module for entity operations. `load_entity_graph()` memoizes the validated parse per resolved path and file `(mtime_ns, size)` and returns a deep copy, so repeated loads in one process skip YAML parsing while in-place caller edits cannot corrupt the memo; `save_entity_graph()` updates the memo.
- **entity_relations.py**: Relation vocabulary normalization (Round 7 Phase 3). Canonical mapping + alias helper for search/review/check.
- **entity_runtime.py**: Runtime serving layer for entity graph (Round 7 Phase 1). Provides `EntityRuntimeView` with O(1) by_lookup, reverse_relationships, and phrase pattern registry.
- **entity_schema.py**: Entity graph schema validation. ENTITY_TYPES (new actor/artifact plus legacy person), alias conflict detection, relationship target verification, v1.2 relationship metadata defaults, and merge tombstone validation.
- **errors.py**: Structured error codes (E{module}{type}) with recovery strategies for Agent decision-making.
- **file_lock.py**: Cross-platform file locking for concurrent access control. Uses fcntl (Unix) and msvcrt (Windows).
- **journal_rewrite.py**: The one shared primitive for rewriting an existing journal file: `split_journal_bytes()` splits raw bytes into the stored frontmatter block (through the closing delimiter line with its line ending) and the untouched suffix — the block boundary comes from the **one** whole-line delimiter rule (`frontmatter.is_frontmatter_delimiter_line`) the text parser also uses, LF/CRLF/mixed files all cope, a file without a whole-line-delimiter block reports `None` and the caller refuses, and the suffix is never decoded and re-encoded; `render_frontmatter_block()` is the newly formatted LF block; `normalize_lf()` is the one CRLF/CR → LF normalizer for body writes (`edit` content edits) and `write`; `replace_journal_bytes()` refuses a journal the current user cannot write (`PermissionError` before any temp exists), then writes a same-directory exclusive temp with the **original file's mode**, fsyncs, and `os.replace`s onto the journal (bounded retry for Windows WinError 5/32, parent-dir fsync where supported, read-only-capable temp removal on every failure path, never truncates in place). Hard links, ACLs, xattrs and alternate data streams are documented as not preserved. Consumers: edit_journal, migrate, write_journal (LF rule).
- **journal_files.py**: Canonical journal file enumeration and closed kind classification under Journals/ (fragment / digest / derived_index / unknown). Path-only rules; dot-directories such as .revisions/ are never enumerated. All journals-tree walkers use these helpers. `is_live_fragment_path(path, journals_dir)` is the single admission predicate for writing one path into a derived per-fragment store (FTS row, metadata-cache row): inside the tree, no dot-directory component, filename classifies as fragment. `scan_journal_files()` walks fragments once and returns a `JournalFileScan`: `stats` (`path`, `mtime`, `size` from `DirEntry.stat()` for stat-only consumers — event detectors, metadata-cache reconcile, FTS signature preflight; its mtime equals `Path.stat().st_mtime`) plus `unreadable_paths`, the files it could not stat and the directories it could not list; `is_unreadable()` tells a caller whether an indexed path is affected, so no reader treats such a path as deleted. `display_label(title, body, path)` is the one entry display-label rule: pure and deterministic, a presentation aid that never replaces `title`. The rule itself lives in `docs/ARCHITECTURE.md` (*条目标签规则*).
- **frontmatter.py**: SSOT for YAML frontmatter parsing/formatting. Re-exports attachment.py and schema.py for backward compat. `parse_frontmatter()` always returns a mapping: no `---` block, a YAML root that is a list or a scalar, an unrecoverable invalid document, and a recursive structure all read as "no frontmatter" (`({}, body)`) instead of raising. `frontmatter_is_unreadable(content)` shares that one parser and is true only when a present block has no readable mapping (a list/scalar root, unrecoverable YAML, a recursive structure); an empty block is not unreadable. `frontmatter_rewrite_blocker(content)` is the one "can this existing frontmatter be rewritten without loss?" rule: it returns `None` when serializing the parsed mapping and parsing the result gives back what the serializer is meant to write, otherwise `"unreadable"` or `"not_round_trippable"` (non-string key, `_`-prefixed key, `!!set`, `!!pairs`, ...). Any tool that rewrites an existing user file must call it before computing or writing; new-file writers do not. `normalize_indexable_metadata()` is the one rule for "what is indexable metadata": it returns typed `title`/`date`/`location`/`weather`/`project`/`abstract` (text) and `topic`/`tags`/`mood`/`people`/`links`/`related_entries` (`list[str]`), or `None` only when the root is not a mapping / is empty. A malformed field is flattened to text instead of costing the other fields. `indexable_date()` is the one fragment date rule (frontmatter date, else canonical filename). Every derived per-fragment store and every date reader must go through these; never re-implement them. The full field/date rule lives in `docs/ARCHITECTURE.md` (*Metadata cache freshness*); the rewrite rule lives there under *Frontmatter 重写边界*.
- **fs_consistency.py**: `index_is_current()` — the L3 fallback's freshness gate, delegating to the same per-fragment signature check as the search preflight. The old mtime-vs-`last_updated` helpers are gone.
- **fts_search.py**: FTS5 full-text search with BM25 ranking. Extracted from search_index.py.
- **fts_update.py**: FTS5 index building/updating. `inspect_fts_index()` is the read-only signature check (one directory scan + journals/stats reads, never opens a journal) used by the search preflight, event detectors and L3 fallback. Every `update_index` caller holds the shared `<data>/.index/index.lock` (the wrapper takes it by default; `build_all` passes `lock_held=True`); under the lock an orphaned `.rebuilding` marker is removed and the rebuild continues. The incremental scan decides "unchanged" only when an FTS row exists *and* the (mtime, size) signature in `fts_file_stats` matches; pending paths are force-read; vanished files lose row+signature. Every readable live fragment gets a row: a fragment without a readable mapping root is indexed as raw text (empty metadata, the shared date rule's fallback to the canonical filename) and counted as `unparsable` when it is (re)read; a malformed field keeps the rest of the metadata (flattened text). The row's metadata and date come from `frontmatter.normalize_indexable_metadata()` / `frontmatter.indexable_date()` (the shared rule; see `docs/ARCHITECTURE.md`, *Metadata cache freshness*). Files are read once (bytes); a signature is recorded only when `(st_mtime_ns, st_size, st_ino)` is unchanged across that read. A file whose read raises `OSError` is counted and named in the additive `unreadable` / `unreadable_paths` result keys (incremental and full mode; `total` still counts it). A path the scan could not stat, or a directory it could not list, is not treated as vanished: incremental mode keeps its row and signature and names it in the same `unreadable` / `unreadable_paths` keys, and the signature check reports `unreadable: <path>` so the index is never called current. `insert_fts_doc` is the one "file → FTS row" insert shared by rebuild and write-through. Extracted from search_index.py.
- **index_freshness.py**: `check_full_freshness()` — signature-based freshness report for search preflight / `index --check`. Manifest presence/partial and version keys remain build signals; manifest row counts are no longer a freshness rule.
- **metadata_cache.py**: SQLite-based L2 search cache. It guarantees one current row per live fragment (write/edit upsert; `life-index index` reconciles it too) and that a filtered L2 search costs one stat-only reconcile walk plus only the rows that can match: `get_all_cached_metadata(where_sql=..., params=...)` applies a caller-built SQL pre-filter (a superset — the Python filter stays the decider) and materialises path fields and decoded JSON only for the admitted rows. The old "50-100x over file scanning" figure is not a contract: the per-search reconcile walk dominates as the archive grows, and a tool-external edit that keeps `(mtime, size)` unchanged is invisible until `index --rebuild`. `parse_and_cache_journal()` stores the values from `frontmatter.normalize_indexable_metadata()` (listed fields are JSON arrays), so a row never carries a type SQLite cannot bind. A fragment without a readable mapping root (a file without frontmatter included) gets a row with no metadata; its `date` follows the shared date rule (frontmatter date, else the canonical filename) like its raw-text FTS row — one file's content can never raise from the cache, and the fragment stays reachable by date range. A malformed field keeps its flattened text and costs no other field. `_`-prefixed keys get no special parsability verdict. Rows also carry `display_label`, computed with the one label rule (`journal_files.display_label`) when the row is written, so no reader opens a file just to label it; `get_display_labels_for_keys()` is the read-only by-path lookup the FTS-derived search results use (no row → the caller falls back to the file name without extension; no FTS column is added). `CACHE_VERSION_SCHEMA_VERSION` is v2.2.0 (v2.1.0 made list columns JSON arrays for scalar/null inputs too; v2.2.0 added the `display_label` column; existing installations rebuild once on each version bump).
- **path_contract.py**: Shared path normalization helpers for route-safe, user-safe journal paths.
- **pending_writes.py**: Generation-scoped pending repair queue. `mark_pending` bumps the path's generation; `ack_pending(snapshot, only=repaired)` has no permissive mode and removes a path only when its generation is unchanged and it is in the actual repaired list. The legacy `{"pending": [...]}` list format is still read (generation 0), and an unusable generation/counter value also reads as generation 0 instead of raising. Mutations serialize on a leaf queue lock.
- **schema.py**: Schema version management, metadata validation and migration. Extracted from frontmatter.py. `get_required_fields(kind)` / `validate_metadata(metadata, kind)` are per-kind; a kind with no defined rule raises `ValueError`, and no kind means fragment. The required fields and the accepted `date` shapes are stated once, in `docs/ARCHITECTURE.md` (*每种类的必需字段*).
- **search_index.py**: FTS5 index management (init, stats) + backward-compat wrappers for fts_search.py and fts_update.py. `upsert_fts_row` holds the shared `.index/index.lock` and returns the raw-text row (`unparsable: True`) for a live fragment whose frontmatter does not parse.
- **timing.py**: Performance timing utility for metrics collection. Used in tool outputs for monitoring.
- **topics.py**: Deterministic topic taxonomy SSOT (`VALID_TOPICS`). Importable without LLM dependency.
- **url_download.py**: Shared URL download helper for attachment ingestion and related flows.

## CONVENTIONS

**SSOT Pattern**: `frontmatter.py` is the single source of truth for YAML frontmatter. Any format change must happen here first, then propagate to tools. Its re-exports `get_required_fields` / `validate_metadata` pass the optional `kind` argument through to `schema.py` (fragment rule by default); callers validating a file of a known kind should pass `journal_files.classify_journal_path(path)`.

**Error Recovery**: All errors include a `recovery_strategy` field (`skip_optional`, `ask_user`, `continue`, `continue_empty`, `fail`, `retry`). `continue` preserves a degraded primary result while the caller follows the error-specific remediation; it is distinct from `continue_empty`, which returns an empty result. After a durable journal commit, `continue` must never instruct retrying the journal write.

**File Locking**: All write operations (journal, edit, index) use `FileLock` to prevent concurrent conflicts. Lock timeout defaults to 30s for journals, 60s for index operations.

**Semantic / vector search**: Removed from active L2 atomic tools. `--semantic*` flags are accepted by callers as deprecated no-ops, and active retrieval is keyword + Entity Graph. Do not add model loading, vector build, or semantic fallback to `tools/lib` without a new charter-level decision.

## ANTI-PATTERNS

- **Never** duplicate frontmatter parsing logic in tools. Always import from `lib.frontmatter`.
- **Never** hardcode paths. Use `config.USER_DATA_DIR` and derived constants.
- **Never** duplicate `USER_DATA_DIR` resolution outside `tools/lib/config.py` (e.g., in `web/runtime.py`). Web/runtime code must import `config.USER_DATA_DIR` / `config.JOURNALS_DIR` directly, not recompute via `Path.home()`.
- **Never** raise bare exceptions. Use `LifeIndexError` with structured codes.
- **Never** reintroduce vector index operations into active search/index/write paths without updating CHARTER, API, docs, and gates in the same change.
- **Never** write journals/indexes without acquiring the appropriate lock first.

## MODULE REGISTRY

> 本表记录每个 lib 模块的集成状态。任何新增模块必须登记；任何激活/弃用变更必须更新。

| 模块 | 消费者 | 集成状态 | 备注 |
|------|--------|---------|------|
| attachment.py | write_journal, frontmatter | ✅ 活跃 | |
| config.py | ALL tools | ✅ 活跃 | 路径 SSOT |
| content_analysis.py | write_journal | ✅ 活跃 | |
| chinese_tokenizer.py | search_journals (fts_search, fts_update, keyword_pipeline) | ✅ 活跃 | Round 8 Phase 1 新增：jieba 中文分词模块（index/query 双模式） |
| entity_cache.py | entity_runtime 相关 helper / tests | ✅ 活跃 | Round 7 Phase 1 已落地 cache-first helper，但不是当前 search/write 主热路径 |
| entity_candidates.py | write_journal | ✅ 活跃 | Round 7 Phase 2 新增：write-time candidate extraction |
| entity_graph.py | write_journal, entity tool, entity_runtime | ✅ 活跃 | Round 7 Phase 1 runtime view 底层 |
| entity_relations.py | entity_runtime, check, review | ✅ 活跃 | Round 7 Phase 3 新增：relation vocabulary normalization |
| index_manifest.py | build_index | ✅ 活跃 | Round 12 Phase 2 新增：索引构建状态 manifest（counts + checksums + partial flag） |
| index_freshness.py | search_journals, build_index (--check) | ✅ 活跃 | 逐 fragment 签名新鲜度；manifest 行数不再参与判定 |
| entity_runtime.py | search_journals | ✅ 活跃 | Round 7 Phase 1 新增：runtime serving layer（by_lookup + reverse_relationships + phrase patterns） |
| entity_schema.py | write_journal, entity_graph | ✅ 活跃 | Round 7 Phase 1 确认活跃；v1.2 负责 relationship metadata defaults 与 merge tombstone validation |
| errors.py | write_journal(core), query_weather, generate_index | ⚠️ 部分集成 | Round 5 Task 3 将全面激活 |
| file_lock.py | write_journal, edit_journal, migrate, build_index | ✅ 活跃 | |
| journal_rewrite.py | edit_journal, migrate | ✅ 活跃 | 既有日志重写的共享原语：字节级 split + LF frontmatter 块 + 保 mode 原子替换 |
| frontmatter.py | write_journal, edit_journal, search, fts_update, metadata_cache | ✅ 活跃 | SSOT；`normalize_indexable_metadata()` 是派生存储的“可索引字段”唯一规则 |
| fts_search.py | search_journals | ✅ 活跃 | |
| fs_consistency.py | search_journals (L3 fallback) | ✅ 活跃 | `index_is_current()` 签名检查；旧 mtime/last_updated 规则已删除 |
| fts_update.py | build_index, search_journals (preflight), event_detectors, search_index (write/edit write-through) | ✅ 活跃 | 只读签名检查 + 单次读取 + 唯一 file→row 插入路径；共享 index lock；pending 强制重读、不可解析文本按原始行索引；不可读文件计入 `unreadable`/`unreadable_paths` |
| llm_extract.py | 无 | 🗄️ 已退役 | backward-compat shim 已删除；隔离实现仅保留在 `tools/_optional/llm_extract.py`，不在核心工具默认路径导入 |
| journal_files.py | search_journals, entity, maintenance, backup, __main__, event_detectors, fts_update, metadata_cache | ✅ 活跃 | Journals/ 文件种类 SSOT + `is_live_fragment_path()` 准入谓词；枚举默认只返回 fragment |
| logger.py | ALL tools | ✅ 活跃 | |
| metadata_cache.py | search_journals, write_journal | ✅ 活跃 | |
| path_contract.py | write_journal, edit_journal | ✅ 活跃 | |
| paths.py | 多个 | ✅ 活跃 | |
| pending_writes.py | write_journal, edit_journal, search_journals, build_index | ✅ 活跃 | 写穿失败时的修复队列；generation 快照确认（`ack_pending`），同一 path 构建期间重新入队不丢事件；兼容旧列表格式 |
| related_candidates.py | write_journal | ✅ 活跃 | |
| revisions.py | edit_journal | ✅ 活跃 | |
| schema_validator.py | dev tools | ✅ 活跃 | |
| schema.py | frontmatter | ✅ 活跃 | |
| search_config.py | search_journals | ✅ 活跃 | |
| search_constants.py | search_journals | ✅ 活跃 | 包含 deprecated semantic flag defaults、FTS、confidence、fuzzy typo、structured metadata 常量 |
| search_diagnose.py | search_journals | ✅ 活跃 | Round 8 新增：按月 JSONL 指标聚合最近搜索诊断摘要 |
| search_index.py | build_index, search_journals, write_journal, edit_journal | ✅ 活跃 | `upsert_fts_row` 为 write/edit 提交后单行 FTS 写穿（单次读取、稳定才记签名、不碰 `last_updated`） |
| search_metrics.py | search_journals | ✅ 活跃 | Round 8 新增：按月 JSONL 追加搜索指标日志 |
| text_normalize.py | search, fts | ✅ 活跃 | |
| timing.py | write_journal | ✅ 活跃 | write_journal 使用 Timer 做性能计时；其他工具使用 trace.py |
| topics.py | write_journal | ✅ 活跃 | Charter 19 Phase 1 新增：deterministic VALID_TOPICS SSOT |
| trace.py | search_journals, build_index, write_journal | ✅ 活跃 | Round 7 观测层：step-based context manager |
| url_download.py | write_journal | ✅ 活跃 | |
| workflow_signals.py | write_journal, errors | ✅ 活跃 | Round 5 Task 1 新增 |
| yaml_utils.py | frontmatter | ✅ 活跃 | |

## DEPENDENCIES

**This lib depends on**: Python 3.11+, pyyaml, httpx, jieba, rapidfuzz, Pillow

**Tools depend on this lib**: write_journal, search_journals, edit_journal, generate_index, build_index, query_weather, backup, Web GUI service layer helpers
