# Life Index API — 索引与维护

[← 返回 API 总目录](../API.md)

## build_index

### 端点

```bash
python -m tools.build_index [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| rebuild | flag | ❌ | false | 全量重建索引 |
| validate | flag | ❌ | false | 验证索引完整性 |
| check | flag | ❌ | false | 索引一致性诊断（只读，不修改任何文件） |
| fts-only | flag | ❌ | false | 仅更新 FTS 索引 |
| vec-only | flag | ❌ | false | Deprecated compatibility no-op；接受但不构建向量索引 |
| stats | flag | ❌ | false | 显示索引统计信息 |
| json | flag | ❌ | false | 以 JSON 格式输出结果（含 `schema_version` + `provenance`） |
| explain | flag | ❌ | false | 输出构建诊断 JSON（含 `diagnostics`） |
| cache-dry-run | flag | ❌ | false | 评估 cache 失效状态，**零写入** |

### 返回值

**构建/重建模式**：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "index",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "fts": {
    "success": true,
    "added": 45,
    "updated": 0,
    "removed": 0,
    "total": 45,
    "unparsable": 0,
    "unparsable_paths": [],
    "unreadable": 0,
    "unreadable_paths": [],
    "pending_repaired": []
  },
  "semantic_status": "disabled",
  "warnings": [],
  "duration_seconds": 1.2
}
```

增量模式（`life-index index`，无 `--rebuild`）以每个 live fragment 的 `(mtime, size)` 签名
判定是否读取：新文件、签名变化、缺 FTS 行、缺签名行的文件才被读取；已消失文件删除其 FTS 行
与签名行；pending queue 中的 path 无论签名是否匹配都会重读，修复后按 generation 快照确认移除。
`unparsable`/`unparsable_paths` 是 additive 字段：只有 frontmatter **读不出 mapping root**
的 live fragment（没有 `---` 区块、list/scalar root、legacy 恢复也读不了的 YAML、递归结构、
非 UTF-8 字节）会按整篇原始文本建行（包括 frontmatter 区块里的文字；`title`/元数据列为空，
`date` 走共享日期规则：frontmatter 日期，否则规范文件名日期）并记录签名。字段里的 mapping/
list 或数字/布尔只影响该字段（按扁平文字入索引），不会让整行变成原始文本。这条规则对 FTS
行与元数据缓存是同一条，完整字段语义与日期规则见 `docs/ARCHITECTURE.md` 的
*Metadata cache freshness* 一节。它在全量重建和每次被重读时计数，但不会再重试或留在队列中
（不会触发全库 rebuild）。完全无法读取（`OSError`）的文件不写任何东西并保持
not-current：增量模式下已有行与签名保持不变；全量重建先清空再写入，该文件此时没有行，
由之后的扫描重试。扫描本身无法 `stat` 的文件、或无法列出的目录同样保持 not-current：
增量模式保留这些路径已有的行与签名（不当作已删除），其下路径都受影响；全量重建没有
可保留的行。两种不可读情形在**增量与全量两种模式**下都计入 additive 的 `unreadable`
（本次报告这类路径的数量）与 `unreadable_paths`（path 列表；无法列出的目录按其相对路径
计一项），读取失败的文件仍在 `total` 中照常计入——完整规则见 `docs/ARCHITECTURE.md` 的
*FTS index freshness* 一节。“重建成功”不会掩盖一个没有被索引的文件。`pending_repaired`
是本次实际修复的队列 path。全量重建（`--rebuild`）读取全部 live fragment，并清空签名表；若可重建的 `.index/journals_fts.db` 文件本身已损坏（如非数据库/坏页），`--rebuild` 会在索引写锁内安全移除损坏库及其 `-wal`/`-shm` 旁路文件后自动重建，写锁冲突时返回结构化 `E0005`（`LOCK_TIMEOUT`）错误与非 0 退出码。`life-index health` 对已存在的 FTS 数据库执行严格物理只读探活（`PRAGMA quick_check(1)` + `SELECT 1 FROM journals LIMIT 1`，无 WAL 内容时用 `immutable=1` 避免产生旁路文件），损坏时如实告警并建议运行 `life-index index --rebuild`。
持锁后发现遗留的 `.rebuilding` marker 会视为创建者已死而删除并继续。一次成功的 archive scan
（增量或全量）会推进 `index_meta.last_updated`；写穿不会。

**`--check` 模式**：

```json
{
  "healthy": true,
  "fts_count": 53,
  "vector_count": 0,
  "file_count": 53,
  "issues": []
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| healthy | bool | FTS path 集合与实际日志文件一致、manifest 存在且非 partial、且逐 fragment `(mtime, size)` 签名新鲜时为 true |
| fts_count | int | FTS 索引中的条目数 |
| vector_count | int | Legacy compatibility 字段；当前恒为 `0` |
| file_count | int | Journals/ 下实际日志文件数 |
| issues | string[] | 不一致描述列表；空列表表示健康 |

**`--cache-dry-run` 模式**：

```json
{
  "success": true,
  "dry_run": true,
  "cache_version": {
    "exists": true,
    "stored_schema_version": "v2.1.0",
    "stored_source_hash": "sha256:...",
    "current_schema_version": "v2.1.0",
    "version_match": true,
    "hash_match": true,
    "would_rebuild": false,
    "reasons": []
  }
}
```

`would_rebuild` 只在无 sidecar、`schema_version`/`tool_version` 不匹配或
`entity_graph.yaml` 变化（reasons：`no_existing_version` / `schema_version_mismatch` /
`tool_version_mismatch` / `entity_graph_changed`）时为 `true`；文件级增删改由搜索路径的
reconcile 处理，不触发全量重建。`stored_source_hash` 为 `entity_graph.yaml` 的哈希。

退出码：healthy → 0, unhealthy → 1（便于 CI 集成）

---

## generate_index

<!-- M16-CONTRACT: generate-index -->

### M16 Public JSON Contract: generate-index

#### JSON Shape / Top-Level Fields

`generate-index --json` emits a JSON **array** of result objects (not a single top-level response wrapper). Each element's shape depends on the operation:

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `type` | string | conditional | Operation type: `"monthly"` / `"yearly"` / `"root"` / `"rebuild"` / `"index-b"` / `"entity-profiles"` |
| `success` | bool | yes | Whether this specific operation succeeded |
| `year` | int | conditional | Year (monthly/yearly results) |
| `month` | int | conditional | Month (monthly results) |
| `output_path` | string | conditional | Generated index file path |
| `journal_count` | int | conditional | Number of journals indexed |
| `message` | string | conditional | Human-readable status message |
| `updated` | bool | conditional | Whether the index was actually updated |
| `monthly_indexes_rebuilt` | int | conditional | Rebuild mode: count of monthly indexes rebuilt |
| `yearly_indexes_rebuilt` | int | conditional | Rebuild mode: count of yearly indexes rebuilt |
| `root_index_rebuilt` | bool | conditional | Rebuild mode: whether root was rebuilt |
| `by_topic_pages_changed` | int | conditional | Rebuild mode: count of `by-topic/*.md` pages rewritten |
| `by_topic_links_dropped` | int | conditional | Rebuild mode: count of stale journal link lines dropped |
| `errors` | array | conditional | Rebuild mode: failed result objects |
| `profile_count` | int | conditional | Entity profile materialization: number of profile docs generated |
| `profile_paths` | array<string> | conditional | Entity profile materialization: generated profile doc paths relative to data root |
| `source_hash` | string | conditional | Entity profile materialization: source entity graph hash used in generated docs |

#### Field Semantics

- The output is a JSON array; each element represents one index operation result.
- `success: true` on an element means that specific index generation succeeded.
- Error objects from internal functions (`create_error_response`) are appended to the results array, not emitted as a separate top-level error envelope.
- `journal_count`: number of journals covered by the generated index. Monthly,
  yearly, and root results also carry an additive `digest_count` (the
  month/year/archive's admitted current day digests; admission per
  `docs/ARCHITECTURE.md` §4.8).
- Monthly index (CHARTER v1.19.0 C3/D2): frontmatter adds `digests` plus a
  deterministic `source_signature` over the month's user files and admitted
  digests. `entries` stays the exact user-file count (never inflated by
  digests); `topics` / `moods` / `locations` / `people` / `notable_tags`
  aggregate structured `write` journals and admitted digests (each doc
  contributes each value at most once). The frontmatter is serialized by
  `yaml.safe_dump` (one `key: value` per line, flow collections, quoted root
  strings), so values such as `"Paris, France"` or `"calm: reflective"`
  round-trip exactly. `moods` is a mapping of per-document counts. The main
  `条目列表` table keeps legacy rows plus one `[整理稿]` row per digest
  (`（覆盖 N 条）`); new-form raw fragments render as compact day-grouped links
  under `## 原始碎片` instead of empty six-column rows; the footer reads
  `Total: N entries · M digests · Last updated: …` when `M > 0` and the
  legacy `Total: N entries · Last updated: …` otherwise. The `## 月度回顾`
  narrative is never generated: a body that is present and not the default
  placeholder is carried over verbatim into the regenerated file (published
  atomically via a same-directory temp file + `os.replace`).
- A yearly index reuses a month summary only when that summary is provably
  about the month as it is now: its `source_signature` is present **and** still
  matches the month's current user files and admitted digests, its stored
  `digests` equals the month's admitted digest count, and its `entries` equals
  the month's live entry-file count. A summary without a signature (a legacy
  hand-written or old-format month index) is always recounted from its files —
  it can no longer serve a stale `digests: 0` forever. Fast-path summaries
  return `topics`, `digests` and per-document `mood_counts`, so yearly
  `entries` / `digests` / `topics` / `moods` / `locations` / `people` /
  `notable_tags` aggregate from all month summaries and are no longer empty
  when every month hits the fast path; yearly `moods` sums the per-document
  counts exactly like `topics`. Months or years holding only an admitted digest
  (zero entries) still generate their indexes, and root `INDEX.md` includes a
  digest-only year. The `## 年度回顾` narrative is carried over verbatim on
  regeneration just like the monthly one. When a month or year now holds zero
  entries and zero admitted digests, its obsolete generated index is cleared
  (its stale digest pointers never linger): the file is removed when it carries
  no user-written review, or rewritten with only the review body kept when it
  does. `by-topic/` stays fragment-only: digests never enter it.
  `generate-index --rebuild` refreshes month → year → root in that order and
  revisits months/years whose generated index still carries derived rows, so
  the root count follows the same rule and a hand-added or hand-removed entry
  never leaves a stale count in the generated indexes.
- `generate-index --rebuild` drops a `by-topic/*.md` row only when the row has
  the writer shape (`- [YYYY-MM-DD] [title](Journals/....md)`, optionally
  followed by `— summary`) and that row's own link target no longer exists
  under the data directory; every other line is kept byte-for-byte, a page is
  rewritten only when such a row was dropped, and a page is never deleted.
  A page that resolves outside the derived area (inside `Journals/`, outside
  the data directory, or a symbolic link), cannot be decoded, or cannot be
  rewritten is left exactly as it is, reported in `errors` by its
  data-root-relative path, and does not stop the remaining pages.
  `by_topic_pages_changed` / `by_topic_links_dropped` report how many pages
  and rows this step changed.
- The root `INDEX.md` carries the `Entities/index.md` link only while that
  generated profile index exists.
- `generate-index --all-months` and `generate-index --rebuild` append an additive
  `type: "index-b"` element that refreshes `.life-index/index-b/` navigation docs
  and manifest. Legacy generated indexes remain compatibility artifacts; Index B
  is the host-agent navigation surface.

#### Error Behavior / Error Codes

**Known deviation**: `generate-index` error handling is inconsistent with the unified error format.

- **Parse errors** (e.g., invalid `--month` format): the CLI raises `SystemExit` and outputs a plain text error message. No JSON error payload is emitted.
- **I/O errors** during index generation: `create_error_response` objects are appended as elements within the results array. These are not top-level CLI error envelopes.
- No structured `{success: false, error: {code, message, ...}}` envelope is emitted for CLI-level errors.
- Runtime alignment to the unified error format is deferred to a post-M16 milestone.

#### schema_version Policy

`generate-index` does **not** emit a `schema_version` field at any level. Top-level field names and types are stable; new fields may be added without a version bump. **BLOCKED**: `generate-index --json` emits a JSON **array**, not a dict; wrapping it with a top-level `schema_version` would be a breaking shape change for existing consumers. A future milestone may introduce versioning by migrating the output to a dict wrapper (`{schema_version, results}`), which requires a documented migration path.

<!-- /M16-CONTRACT -->

> ⚡ 别名：`life-index abstract`（向后兼容）

### 端点

```bash
python -m tools.generate_index [options]
life-index generate-index [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| month | string | ❌ | - | 生成月度索引 (YYYY-MM)，输出 `index_YYYY-MM.md` |
| year | int | ❌ | - | 生成年度索引 (YYYY)，输出 `index_YYYY.md` |
| all-months | flag | ❌ | false | 批量生成所有有日志月份的月度索引，并同步刷新 Index B；与 `year` 一起使用时仅生成该年月份 |
| rebuild | flag | ❌ | false | 全量重建 legacy 三层索引树（月→年→根）并清理 stale `by-topic` 链接行，同时刷新 Index B |
| entities | flag | ❌ | false | 物化 confirmed 实体档案，输出 `Entities/index.md` 与 `Entities/<entity_id>.md`，并在根 `INDEX.md` 加入口 |
| id | string | ❌ | - | 与 `entities` 一起使用时，仅物化指定实体 ID 的档案 |
| dry-run | flag | ❌ | false | 预览模式 |

### 返回值

月度索引：

```json
{
  "success": true,
  "type": "monthly",
  "year": 2026,
  "month": 3,
  "output_path": "~/Documents/Life-Index/Journals/2026/03/index_2026-03.md",
  "journal_count": 15,
  "message": "月度索引已生成"
}
```

全量重建：

```json
{
  "success": true,
  "monthly_indexes_rebuilt": 12,
  "yearly_indexes_rebuilt": 1,
  "root_index_rebuilt": true,
  "by_topic_pages_changed": 1,
  "by_topic_links_dropped": 2,
  "errors": []
}
```

实体档案物化：

```bash
life-index generate-index --entities --json
life-index generate-index --entities --id actor-alice --json
```

```json
{
  "success": true,
  "type": "entity-profiles",
  "updated": true,
  "dry_run": false,
  "entity_id": null,
  "profile_count": 2,
  "skipped_candidate_count": 1,
  "source_hash": "sha256:...",
  "index_path": "~/Documents/Life-Index/Entities/index.md",
  "root_index_path": "~/Documents/Life-Index/INDEX.md",
  "profile_paths": [
    "Entities/actor-alice.md",
    "Entities/actor-bob.md"
  ],
  "removed_stale_profiles": [],
  "message": "Generated 2 entity profile(s)"
}
```

`Entities/*.md` 是派生视图：只读 `entity_graph.yaml` 和搜索索引生成，不回写图谱。
candidate 实体不会进入清单或档案。档案文件名使用稳定 opaque `entity_id`；
frontmatter 含 `entity_id`、`type`、`kind`、`status`、`generated_at` 与 `source_hash`。

---

## health

<!-- M16-CONTRACT: health -->

### M16 Public JSON Contract: health

#### JSON Shape / Top-Level Fields

**Standard mode:**

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Always `true` (even when degraded) |
| `schema_version` | string | yes | `"m16.health.v0"` — top-level output schema version |
| `data` | object | yes | `{status, checks[], upgrade_freshness, entity_maintenance, issues[], issue_count, actionable_issues[], chronic_debt[], issue_summary}` |
| `data.status` | string | yes | `"healthy"` / `"degraded"` / `"unhealthy"` |
| `data.checks` | array | yes | Individual check results |
| `data.upgrade_freshness` | object | yes | Session-visible local freshness signal for host agents |
| `data.entity_maintenance` | object | yes | Entity graph rhythm signal: traffic light, pending count, audit age, duplicate count, and review command |
| `data.issues` | array | yes | Issue descriptions |
| `data.issue_count` | int | yes | Number of issues found |
| `data.actionable_issues` | array | yes | Issues with immediate commands or setup fixes to run now |
| `data.chronic_debt` | array | yes | Non-blocking recurring maintenance reminders |
| `data.issue_summary` | object | yes | Counts for actionable and chronic issue groups |
| `events` | array | no | Piggyback event notifications |

**`--data-audit` mode:**

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Always `true` |
| `schema_version` | string | yes | `"m16.health.v0"` — top-level output schema version |
| `data` | object | yes | Data Doctor summary and next-step commands |
| `data.source` | string | yes | `"maintenance audit"` |
| `data.status` | string | yes | `"ok"` or `"issues_found"` |
| `data.issue_count` | int | yes | Total Data Doctor issue count |
| `data.summary` | object | yes | `maintenance audit` summary object |
| `data.detectors` | array | yes | Per-domain detector rows from Data Doctor |
| `data.issues_preview` | array | yes | Bounded preview of audit issues |
| `data.next_command` | string | yes | Full audit command (`life-index maintenance audit --json`) |
| `data.plan_command_template` | string | yes | Plan command template for one issue id |

#### Field Semantics

- `success`: always `true` for health checks. Degraded/unhealthy status is communicated via `data.status`, not via `success: false`.
- `data.status`: the primary health indicator. `degraded` means partial functionality; `unhealthy` means critical issues.
- `data.checks`: additive; new checks may be added (e.g., `index_tree` check).
- Suggested commands in `data.checks`, `data.upgrade_freshness`, and
  `events[].data` may include additive `side_effect: "read" | "write"` and
  `side_effect_note` metadata. Host agents should inspect this metadata before
  executing a suggestion. `write` may still mean a derived-artifact refresh
  rather than source-data mutation; the note states the boundary.
- `data.upgrade_freshness`: non-blocking session signal. It reports local
  installed/manifest mismatch and checkout-vs-upstream metadata, including
  `suggested_refresh_step: "life-index upgrade --plan --json"` when a local
  update signal is visible, with `side_effect: "read"`. It does not replace
  `bootstrap --json`. Editable checkouts also report dirty worktree
  hints under `git.dirty` / `git.dirty_count`; a dirty-only checkout adds
  `warning` plus the read-only `suggested_command: "git --no-optional-locks status --short"` with
  `side_effect: "read"`. Its note tells the caller to leave changes untouched
  and ask the owner; it does not add a health issue or block other operations.
- `data.entity_maintenance`: `traffic_light` is `green` when pending review is
  clear and the graph was touched within 30 days; `yellow` when candidates are
  pending or the audit is stale; `red` when structural errors or duplicate
  confirmed names need review. Entity suggestions point to
  `life-index entity --review`. When `traffic_light == "green"` and
  `pending_count == 0`, `suggested_next_step.command` is `null`.
- `data.actionable_issues`: install/runtime or index-readiness items that can be acted on immediately.
- `data.chronic_debt`: non-blocking maintenance reminders such as entity graph or Index Tree upkeep. These remain visible without implying an install failure.
- `data.checks[name="data_directory"].journal_count`: counts only canonical journal filenames matching `life-index_YYYY-MM-DD_NNN.md`; this is the same journal enumeration used by `bootstrap` and `migrate --dry-run`.
- `data.checks[name="data_directory"].last_journal_date`: newest canonical
  journal filename date (`YYYY-MM-DD`) or `null` when no canonical journals
  exist. The date is calendar-validated: a filename that spells a
  non-existent day (for example `2026-02-30`) is never counted as the newest
  journal.
- `data.checks[name="data_directory"].days_since_last_journal`: full days
  between `last_journal_date` and the local today; `null` when
  `last_journal_date` is `null` (empty or digest-only archive), `0` for a
  today or future journal date (future dates clamp to `0` instead of going
  negative). This is the same canonical calendar-date freshness rule the
  `no_journal_streak` event uses.
- `data.checks[name="data_directory"].scan_complete`: `true` exactly when the
  single journals-tree walk behind `journal_count` / `last_journal_date`
  could read and list everything. `journal_count` and `last_journal_date`
  come from that same walk (`scan.stats`).
  When the walk could not read or list some path(s), the check reports
  `"status": "warning"` with `scan_complete: false`, names them in
  `unreadable_paths`, and sets `days_since_last_journal` to `null`: unreadable
  directories or files may hold the real newest journal, so the freshness
  number would be a confident answer built on an incomplete scan; an issue
  describing the incomplete scan is appended. The `no_journal_streak` event
  follows the same rule and emits nothing from an incomplete scan.
- `data.checks[name="entity_graph"].has_self_anchor` / `self_entity_id`:
  additive lightweight self-anchor visibility (`true` + entity id when an
  entity has `attributes.self: true`; `false` + `null` when missing/unanchored;
  `null` + `null` when the graph cannot be read). Allows host agents to avoid
  listing the full graph solely to check self-anchor readiness.
- `health --data-audit`: compatibility summary over `maintenance audit`; Data
  Doctor is the SSOT for data-health issue detection, planning, and low-risk
  repairs.
- `events`: piggyback notifications; same format as other commands.

#### Error Behavior / Error Codes

**Known deviation**: `health` does not use the structured error format for error paths.

- Standard mode always returns `success: true`. Health status degradation is communicated through `data.status` and `data.issues`, not through structured error codes.
- No `{success: false, error: {code, message, ...}}` envelope is emitted in normal operation.
- Runtime alignment to the unified error format is deferred to a post-M16 milestone.

#### schema_version Policy

`health` emits a top-level `schema_version` field set to `"m16.health.v0"`. The output shape is stable; new `data.checks` entries and additive `health --data-audit` summary fields may be added without a version bump. A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
python -m tools health [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| json | flag | ❌ | true | 输出 JSON（默认行为） |
| data-audit | flag | ❌ | false | 数据目录清洁度审计 |
| cache-audit | flag | ❌ | false | Cache 版本只读审计（JSON） |
| help / h | flag | ❌ | false | 显示 usage/help 文本，不执行 health checks |

### 返回值

**标准模式**：

```json
{
  "success": true,
  "data": {
    "status": "healthy|degraded|unhealthy",
    "checks": [ ... ],
    "issues": [ ... ],
    "issue_count": 0,
    "actionable_issues": [ ... ],
    "chronic_debt": [ ... ],
    "issue_summary": {
      "actionable_count": 0,
      "chronic_debt_count": 0,
      "non_blocking_count": 0
    }
  },
  "events": [ ... ]
}
```

**`--cache-audit` 模式**：

```json
{
  "success": true,
  "cache_audit": {
    "version_exists": true,
    "status": "valid|stale|incompatible|missing",
    "json": true,
    "total_rows": 120,
    "up_to_date_rows": 118,
    "stale_rows": 1,
    "untracked_files": 1
  }
}
```

`status` 判定（v2.0.0 起不再对全部日志做内容哈希）：

| status | 含义 |
|--------|------|
| `valid` | sidecar 存在且 schema/tool 版本匹配、graph 未变化，且每行 cache 记录与文件 stat 一致、无缺行文件 |
| `stale` | 版本匹配但存在行级不一致（文件已变更/删除/新增未入缓存），或 `entity_graph.yaml` 变化 |
| `incompatible` | sidecar 的 `schema_version` 或 `tool_version` 与当前工具不匹配（需一次全量重建） |
| `missing` | 无 version sidecar |

`total_rows` / `up_to_date_rows` / `stale_rows` / `untracked_files` 为 additive 行级计数
（dry-run 对比结果，零写入、零日志解析）。正常写入（含 `metadata_cache_row` upsert）之后
audit 应为 `valid`；工具外编辑后为 `stale`。

Additive standard checks may include:

| check.name | status | meaning |
|------------|--------|---------|
| index_tree | ok / warning / info | Internal Index Tree freshness visibility. Warnings are non-critical; run `life-index generate-index --all-months` to refresh missing/stale month nodes and Index B navigation docs. |

**`--data-audit` 模式**：

```json
{
  "success": true,
  "data": {
    "status": "issues_found",
    "source": "maintenance audit",
    "issue_count": 1,
    "summary": {"total_issues": 1, "domain_counts": {"revisions": 1}},
    "detectors": [{"domain": "revisions", "status": "ok", "issue_count": 1}],
    "issues_preview": [
      {
        "issue_id": "revisions.entity_graph_backup_copy:entity_graph.yaml.backup_20260621_120000",
        "domain": "revisions",
        "type": "entity_graph_backup_copy",
        "repairable": true
      }
    ],
    "next_command": "life-index maintenance audit --json",
    "plan_command_template": "life-index maintenance plan --issue-id <issue-id> --json"
  }
}
```

`health --data-audit` 不再维护独立 detector 栈。它只显示 Data Doctor 摘要和跳转命令；
完整 issue 列表、dry-run plan 和可确认 repair 均由 `maintenance audit|plan|repair`
提供。

---

## verify

### 端点

```bash
life-index verify [--json]
python -m tools verify [--json]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--json` | flag | ❌ | false | 以 JSON 格式输出结果 |

### 返回值

```json
{
  "success": true,
  "total_journals": 42,
  "total_digests": 3,
  "checks": [
    {
      "name": "frontmatter_valid",
      "status": "ok",
      "count": 42,
      "issues": []
    },
    {
      "name": "required_fields",
      "status": "ok",
      "count": 42,
      "issues": []
    },
    {
      "name": "fts_consistency",
      "status": "ok",
      "count": 42,
      "issues": []
    },
    {
      "name": "attachment_refs",
      "status": "ok",
      "count": 3,
      "issues": []
    },
    {
      "name": "topic_consistency",
      "status": "ok",
      "count": 15,
      "issues": []
    },
    {
      "name": "entry_ids",
      "status": "ok",
      "count": 42,
      "issues": []
    },
    {
      "name": "digest_files",
      "status": "ok",
      "count": 3,
      "issues": []
    }
  ],
  "issues_count": 0,
  "suggestion": ""
}
```

### 检查项说明

| 检查名 | 说明 |
|--------|------|
| `frontmatter_valid` | 每篇日志的 YAML frontmatter 是否可正常解析；frontmatter 里声明的 `kind` 不是已知值、或与文件名种类不一致时，记一条 warning（文件名决定种类，声明值不改变任何读取行为） |
| `required_fields` | 按文件种类的必填字段（fragment 只有 `date`；规则见 `docs/ARCHITECTURE.md` 的*每种类的必需字段*一节）是否完整 |
| `fts_consistency` | FTS 索引条目与实际日志文件的一致性（缺失 / 孤儿） |
| `attachment_refs` | 正文附件引用与 frontmatter `attachments` 条目引用的附件文件是否存在：正文引用包括图片链接，以及不在图片链接里的 `(../)*attachments/...` / `attachments/...` 写法；链接相对条目文件所在目录解析，以 `attachments/` 开头和相对 attachments 根的两种旧写法保留为回退；带 URL scheme 的链接不是附件引用，不计入。同一文件被正文与 frontmatter 同时引用时计两次（不去重） |
| `topic_consistency` | `by-topic/` 索引中链接的日志路径是否有效 |
| `entry_ids` | 条目身份（只看 live entry 文件；规则见 `docs/ARCHITECTURE.md` 的 *Entry identity* 一节）：没有 id 的条目不是完整性缺陷（档案只是还没迁移）：记在该检查的 `without_id`（数量）与 `note`（修复命令为 `migrate`）里，不计入 issue，不使 `verify` 失败；畸形 id 逐文件记 issue；跨文件重复的 id 每个记一条 issue、点名每个携带它的文件。本检查只报告，绝不修改 |
| `digest_files` | 每个 day digest 文件的**存储形态**（规则见 `docs/ARCHITECTURE.md` 的 *Day digest 存储形态*）：文件名不是 `digest_YYYY-MM-DD.md`、字节读不出、或任一 `E0905` 结构问题（封闭键集、`kind`/`level`、`id`、`revision`、`date` 与文件名是否一致、`day_boundary`、`inputs`、`written_at`、`written_by`）各记一条 issue 并点名 `rel_path`。`.revisions/` 里的历史修订**不是** journal 也不是 digest，不参与任何计数；digest 的“过期”不是完整性问题（它在读取时算），FTS 也从不期待 digest 行。本检查只报告，绝不修改 |

`fts_consistency` 的 canonical journal 集合不包含 co-located `.revisions/` 编辑快照；FTS rebuild 同样不索引这些快照。真实 canonical journal 缺失和真实孤儿 FTS 行仍会报告。`total_journals` 只数 fragment；`total_digests`（additive）数 canonical 的 day digest 文件。

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- `success` 为 `true` 当且仅当 `issues_count == 0`。
- 存在问题时，`suggestion` 按每个失败检查给出修复方式：`fts_consistency`
  → `life-index index --rebuild`；`topic_consistency` →
  `life-index generate-index --rebuild`；`entry_ids` →
  `life-index migrate`（畸形/重复 id 需要人工查看）；frontmatter、必填字段与
  附件问题没有可自动修复的命令，说明需要用户或 host agent 查看。各句用空格
  连接成一个字符串。
- `date` 形状检查（警告级）：仅形状检查，不做日历校验；接受的形状见
  `docs/ARCHITECTURE.md` 的*每种类的必需字段*一节。

---

## maintenance

> **Maintenance cycle.** Dry-run/report-only maintenance command that
> aggregates six health checks without any production writes. All external CLI calls
> are delegated via subprocess. Default path is fully deterministic — zero LLM calls.
> Output schema version: `m16.maintenance.v0`.
>
> **Data Doctor maintenance contract.** The `maintenance audit|plan|repair|restore|proposal`
> family adds stable `m33.maintenance_*.v0` JSON envelopes for user-data
> maintenance. It coexists with the legacy `m16.maintenance.v0` dry-run cycle.
> Audit, plan, repair dry-run, restore list/dry-run, and proposal validation are
> read-only. Repair apply is limited to low-risk rebuildable artifacts and
> explicitly confirmed safe archive moves; `maintenance restore` reverses those
> archive moves byte-for-byte.

### 端点

```bash
life-index maintenance --dry-run [--output text|json] [--data-dir <dir>]
python -m tools maintenance --dry-run [--output text|json] [--data-dir <dir>]

life-index maintenance audit --json [--domain <domains>] [--data-dir <dir>]
life-index maintenance plan --issue-id <id> --json [--data-dir <dir>]
life-index maintenance repair --issue-id <id> --dry-run --json [--data-dir <dir>]
life-index maintenance repair --issue-id <id> --apply --json [--data-dir <dir>]
life-index maintenance repair --issue-id <id> --ack --apply --json [--data-dir <dir>]
life-index maintenance restore --list --json [--data-dir <dir>]
life-index maintenance restore --archive-path <rel> --dry-run --json [--data-dir <dir>]
life-index maintenance restore --archive-path <rel> --apply --json [--data-dir <dir>]
life-index maintenance proposal validate --file proposal.json --json [--data-dir <dir>]
```

### 参数

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| dry-run | flag | (default) | Run maintenance in dry-run/report-only mode |
| output | enum | `text` | Output format: `text` (human-readable) or `json` |
| data-dir | path | — | Override data directory (sets `LIFE_INDEX_DATA_DIR`) |
| json | flag | — | Emit JSON for `audit`, `plan`, `repair`, `restore`, or `proposal validate` |
| domain | CSV | all domains | Optional audit domain filter |
| issue-id | string | — | Stable issue ID from `maintenance audit` |
| file | path | — | Proposal JSON file for deterministic validation |
| apply | flag | — | Apply an allowed low-risk repair or restore |
| ack | flag | false | Explicit confirmation required to archive an orphan attachment |
| list | flag | false | List restorable files under `.trash/maintenance/` |
| archive-path | path | — | Data-relative archived path under `.trash/maintenance/` |

### 六项检查

| 检查 | 说明 | 调用的 CLI |
|------|------|-----------|
| `index_freshness` | FTS index health and freshness | `index --check --json` |
| `entity_audit` | Entity graph quality audit (duplicates, pending candidates, incomplete relationships) | `entity --audit` |
| `orphan_related_entries` | Fragments and day digests with broken or invalid `related_entries` target paths; a link to an entry removed with `journal delete` is not broken | Read-only shared relation audit (`audit_related_entries`) |
| `search_eval_smoke` | Minimal ablation eval smoke test (3 queries) | `entity-graph-eval --queries <fixture>` |
| `backup_verification` | Backup catalog accessibility check (0 backups → `needs-user-action`; >0 backups → `pass`; restore/recovery is not verified) | `backup --list --dest <path>` |
| `candidate_edges` | Candidate relationship edges report | `entity --candidate-edges` |

`backup_verification` 通过 `backup --list` 确认备份目录可达：找到 0 个备份时返回
`needs-user-action`（提示先运行 `life-index backup --dest <path>` 创建首个备份）；
找到至少 1 个备份时返回 `pass`，仅确认备份目录（catalog）可访问，不验证恢复/还原。

### 状态枚举

每项检查返回以下状态之一：

| 状态 | 含义 |
|------|------|
| `pass` | 检查通过，无需操作 |
| `fail` | 检查失败，需要调查 |
| `needs-user-action` | 需要用户手动操作 |

### JSON 返回值

```json
{
  "success": true,
  "command": "maintenance",
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "maintenance",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "checks": [
    {
      "category": "index_freshness",
      "status": "pass",
      "details": {
        "fts_count": 56,
        "vector_count": 0,
        "file_count": 56,
        "healthy": true
      },
      "timestamp": "2026-05-21T10:00:00.000000+00:00"
    }
  ],
  "summary": {
    "pass_count": 4,
    "fail_count": 0,
    "needs_user_action_count": 2,
    "overall_healthy": true
  },
  "timestamp": "2026-05-21T10:00:05.000000+00:00",
  "error": null
}
```

### LLM 边界

- Default path: **zero LLM calls**. All checks use subprocess delegation or read-only file inspection.
- No `anthropic`, `openai`, or `llm_client` imports in the module.
- Search eval smoke delegates to `entity-graph-eval` which is itself LLM-free.

### 设计约束

- **零生产写入**: maintenance 自身及其所有子进程调用均为只读操作
- **Subprocess 边界**: 所有外部 CLI 调用通过 subprocess，不直接 import 被调用模块内部
- **Legacy report-only**: `maintenance --dry-run` 只报告状态，不执行自动修复
- **Data Doctor repair boundary**: `maintenance repair --apply` can write only
  rebuildable derived artifacts such as generated Markdown indexes, `.index/`,
  `.cache/`, and `.life-index/cache/`, or archive recognized non-canonical
  timestamped journal copies from `Journals/`, loose `entity_graph.yaml.backup_*`
  files, and `--ack`-confirmed orphan attachments from `attachments/` into
  `.trash/maintenance/`. Orphan-attachment archives are moved under the shared
  journals lock only after re-verifying the file is still a regular file inside
  `attachments/` with zero live Markdown references, with a durable sidecar
  manifest recording sha256, size, original/archive paths, and historical
  `.revisions/` references. Repair must not modify canonical journals,
  `entity_graph.yaml`, import source files, config secrets, hand-curated
  Markdown, or migration state, and never physically unlinks user bytes.

### Data Doctor Audit Envelope

Schema: `m33.maintenance_audit.v0`

```json
{
  "success": true,
  "schema_version": "m33.maintenance_audit.v0",
  "command": "maintenance audit",
  "generated_at": "2026-06-01T00:00:00+00:00",
  "summary": {
    "total_issues": 3,
    "domain_counts": {
      "layout": 2,
      "search_index": 1
    },
    "detector_status": {
      "layout": "ok",
      "search_index": "ok"
    },
    "truncated": false,
    "limit": null,
    "offset": 0,
    "has_more": false
  },
  "detectors": [
    {
      "domain": "layout",
      "status": "ok",
      "issue_count": 2
    }
  ],
  "issues": [
    {
      "issue_id": "layout.stale_index_b:.life-index/index-b",
      "domain": "layout",
      "type": "stale_index_b",
      "severity": "warning",
      "risk": "low",
      "repair_class": "derived",
      "repairable": true,
      "message": "Index B navigation index is missing; materialize it from the journals.",
      "evidence": [
        {
          "path": ".life-index/index-b",
          "kind": "missing"
        }
      ]
    }
  ],
  "error": null
}
```

Audit domains:

`layout`, `search_index`, `frontmatter`, `text_encoding`, `links`,
`attachments`, `revisions`, `entity_nodes`, `entity_relations`, `import_jobs`,
`migration`, `backup`, `config`, `path_portability`, `privacy`.

All evidence paths are relative to `LIFE_INDEX_DATA_DIR`. Public output must not
include absolute local paths or raw secret values. Detector failures are reported
per domain as `status: "error"` and do not truncate unrelated detector output.

Detector rules relevant to tool-written data: the `frontmatter` detector reports
one `invalid_yaml` finding for a file whose frontmatter cannot be parsed
(including an impossible date such as `date: 2026-02-30`) and keeps auditing the
remaining files; the `links` detector accepts a Markdown link target that exists
under the page's directory or under the data root; the `attachments` detector
resolves body image links and frontmatter `attachments` entries through the
same candidate rule `verify` uses (a reference is present when any candidate
exists), so a data-root-relative body image and an entry-file-relative
frontmatter attachment both count as references and a frontmatter-only
attachment is not an orphan candidate. An unreferenced attachment under
`attachments/` is reported as `attachments.orphan_attachment_candidate` with
`repair_class: "archive"` and `repairable: true`; when historical `.revisions/`
snapshots still reference it, advisory
`{"kind": "historical_revision_reference"}` evidence items are appended after
the primary `orphan_candidate` evidence without changing the issue ID or the
plan's `touched_paths`.

### Data Doctor Plan Envelope

Schema: `m33.maintenance_plan.v0`

`maintenance plan --issue-id <id> --json` returns a dry-run plan for the current
audit issue. Repairable plans include `risk`, `touched_paths`, `preconditions`,
`post_check_command`, `rollback_story`, `requires_user_ack`, and `plan_steps`.
Human-judgment issues return `repairable: false` with a
`non_repairable_reason`.

### Data Doctor Repair Envelope

Schema: `m33.maintenance_repair.v0`

`maintenance repair --dry-run` changes no files and reports `planned_paths`.
`maintenance repair --apply` is implemented only for low-risk repairs:

- Index B navigation tree via `index-tree materialize` (`layout.stale_index_b:.life-index/index-b`, aligned with `health`; legacy `INDEX.md` / `index_YYYY*.md` exports are on-demand via `generate-index` and their absence is never a layout issue);
- search index/cache artifacts via `index --rebuild --fts-only`.
- loose timestamped journal copies such as
  `life-index_YYYY-MM-DD_NNN_YYYYMMDD_HHMMSS_ffffff.md`, archived under
  `.trash/maintenance/timestamped-journal-copies/` only when the matching
  canonical `life-index_YYYY-MM-DD_NNN.md` file still exists.
- loose `entity_graph.yaml.backup_*` files, archived under
  `.trash/maintenance/entity-graph-backups/` only when the canonical
  `entity_graph.yaml` file still exists. The canonical graph is never modified
  by this repair.
- unreferenced orphan attachments (`attachments.orphan_attachment_candidate`):
  `--dry-run` previews `archive_destination` under
  `.trash/maintenance/orphan-attachments/` with or without `--ack`; `--apply`
  without `--ack` fails closed with `MAINTENANCE_REPAIR_ACK_REQUIRED` (exit 2,
  zero disk changes); `--apply --ack` runs under the shared journals lock,
  re-verifies the regular file inside `attachments/` and zero live references
  (`MAINTENANCE_REPAIR_PRECONDITION_FAILED` on stale preconditions), persists a
  durable sidecar manifest (`<archive>.manifest.json`,
  `schema_version: "m33.maintenance_archive_manifest.v0"`), moves the bytes
  with `replace` (never unlink), verifies byte equality, and reports
  `archive_path` + `manifest_path`.

Unsafe or non-repairable issue IDs return structured errors such as
`MAINTENANCE_REPAIR_NOT_ALLOWED`, `MAINTENANCE_REPAIR_ACK_REQUIRED`,
`MAINTENANCE_REPAIR_PRECONDITION_FAILED`,
`MAINTENANCE_REPAIR_COMMAND_FAILED`, or
`MAINTENANCE_REPAIR_UNSAFE_CHANGED_PATH`.

### Data Doctor Restore Envelope

Schema: `m33.maintenance_restore.v0`

`maintenance restore --list --json` lists restorable archived files under
`.trash/maintenance/` (excluding `*.manifest.json` sidecars and dot-prefixed
staging temps). It trusts a sidecar manifest's `original_path` and `sha256` when
present, infers the original path by stripping the
`.trash/maintenance/<category>/` prefix for legacy archives, and skips entries
whose manifest status is `restored`. Entries removed with `journal delete` are
listed too; bring those back with `journal restore`, which also returns their
attachments and refreshes the index.

`maintenance restore --archive-path <rel> (--dry-run | --apply) --json` moves
one archived file back to its original data-relative path:

- `archive_path` must stay strictly inside `.trash/maintenance/`; escapes,
  non-files, and manifest files fail with `MAINTENANCE_RESTORE_PATH_INVALID`
  (exit 2).
- A sidecar manifest's `original_path`, `archive_path`, and `sha256` are
  verified against the archived bytes; mismatch fails with
  `MAINTENANCE_RESTORE_HASH_MISMATCH` (exit 2).
- Under the shared journals lock, an occupied original path fails closed with
  `MAINTENANCE_RESTORE_TARGET_EXISTS` (exit 2, zero overwrite).
- `--dry-run` returns `dry_run: true`, `applied: false`, `archive_path`,
  `original_path`, `sha256`, and `historical_revision_refs`.
- `--apply` creates parent directories, moves the archived bytes with `replace`
  (never unlink), verifies byte-for-byte equality, updates the sidecar manifest
  to `status: "restored"` with `restored_at` via atomic replace, and returns
  `dry_run: false`, `applied: true`, `archive_path`, `original_path`, `sha256`.

### Data Doctor Proposal Validation

Schema: `m33.maintenance_proposal.v0`

`maintenance proposal validate --file proposal.json --json` validates proposal
files produced by users, GUI flows, or L3 agents. It does not call an LLM and it
does not apply changes. It verifies:

- proposal schema version;
- evidence presence;
- relative paths confined to `LIFE_INDEX_DATA_DIR`;
- source file hash freshness;
- explicit `requires_user_ack: true`;
- supported frontmatter fields;
- secret-like token absence;
- entity alias collision safety;
- entity relation source/target existence.

Representative rejection codes include
`MAINTENANCE_PROPOSAL_INVALID_SCHEMA`,
`MAINTENANCE_PROPOSAL_MISSING_EVIDENCE`,
`MAINTENANCE_PROPOSAL_PATH_ESCAPE`,
`MAINTENANCE_PROPOSAL_SECRET_EXPOSURE`,
`MAINTENANCE_PROPOSAL_UNSUPPORTED_FIELD`,
`MAINTENANCE_PROPOSAL_ENTITY_ALIAS_COLLISION`,
`MAINTENANCE_PROPOSAL_MISSING_USER_ACK`, and
`MAINTENANCE_PROPOSAL_STALE_SOURCE_HASH`.

Compatibility: `m33.maintenance_*.v0` is a stable initial public contract.
Additive optional fields may be added without a schema bump; incompatible shape
or semantic changes require a new schema version or schema name.

---

## backup

### 端点

```bash
python -m tools.backup [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| dest | string | 条件必填 | - | 备份目标目录；create/list 模式需要 |
| full | flag | ❌ | false | 执行全量备份 |
| dry-run | flag | ❌ | false | 模拟运行，不实际复制文件 |
| list | flag | ❌ | false | 列出指定备份目录下的备份记录 |
| restore | string | ❌ | - | 从指定备份目录恢复 |

### 返回值

创建备份示例：

```json
{
  "success": true,
  "backup_path": "D:/backup/life-index-backup-20260325_120000",
  "files_backed_up": 42,
  "files_skipped": 10,
  "files_excluded": 3,
  "errors": [],
  "manifest_path": "D:/backup/.life-index-backup-manifest.json",
  "recovery_manifest_path": "D:/backup/life-index-backup-20260325_120000/.life-index-recovery-manifest.json"
}
```

### 说明

- `backup` 属于数据安全与 operator 工具，不改变 journal/frontmatter 契约
- 备份去向：Life Index 强烈不建议把数据目录未加密地镜像或同步到任何第三方云服务；
  优先使用离线介质备份，确需放到云端时先在本地加密。条件允许时建议使用本地模型。
  该规则由 [`CHARTER.md` §1.1](../../CHARTER.md) 拥有。
- `files_excluded` 是 additive 计数：被内置排除规则（任一相对路径组件为
  `.cache`、文件名为 `.life-index-backup-manifest.json`）或 caller
  `exclude_patterns` 跳过的源文件数。排除规则只匹配源根相对路径，绝不匹配
  数据目录的绝对路径。源根下名字以 `.tmp` 结尾的文件没有内置排除规则，照常
  备份。
- caller `exclude_patterns` 按相对路径匹配：glob（`fnmatch`，可匹配 slash
  分隔的相对路径或文件名）或子串。full backup 的 canonical-source 拒绝
  同样只看相对路径，因此数据目录的位置不会触发或漏掉该拒绝。
- 发现源文件但全部被排除时（`files_backed_up == 0`、`files_skipped == 0`
  且 `files_excluded > 0`），结果不是普通成功：`success: false`，
  `errors[]` 说明被排除的文件数。没有任何源文件的空备份仍返回
  `success: true`。
- `--full` 成功时，timestamped backup 内的
  `.life-index-recovery-manifest.json` 是自包含恢复证据。它使用
  `schema_version: "life-index.backup-manifest.v1"`、`hash_algorithm: "sha256"`
  和按相对路径排序的 `artifacts[]`。每项包含 `path`、`classification`、
  `included`、`sha256`、`size`。
- journals、attachments、`entity_graph.yaml` 与 `.trash/maintenance/` 下的可逆维护
  归档（含 archived 文件与其 sidecar manifest）分类为 `canonical_source`；C8 常设
  文档（`alfred.md`、`user_profile.md`）与数据根 `.revisions/` 下的存储修订
  （`alfred.rev<N>.md`、`user_profile.rev<N>.md`）同样是 `canonical_source`。staging
  临时文件（`.` 开头）不进 canonical 清单也不进拷贝；B3 之前的 legacy 备份不可能含有
  C8 常设文档，legacy 恢复路径不扩宽。
  `.trash/maintenance/` 在 `--full` 备份中进入 inventory 与 recovery manifest，
  `backup --restore` 将其恢复到目标数据目录，quarantined 唯一字节不会在换机恢复中
  丢失。
  已发现的 `.index/` 文件分类为 `rebuildable_derived` 且 `included: false`；
  restore 后用 `life-index index --rebuild` 重建，不把旧机器缓存恢复为真相源。
- full backup 不允许 caller exclusion 移除任何 canonical source；这种
  请求会 fail closed，不发布 recovery manifest。同一秒内的多次备份
  使用独立的 create-only 后缀目录，catalog 保留每个 recovery point。
- recovery artifact 路径以规范化后的精确字符串为身份。大小写不同
  的合法源文件可在 case-sensitive 备份/恢复文件系统上保留；若目标
  文件系统无法区分，则在发布或恢复数据前 fail closed。
- 任一 source copy 失败时，结果 `success: false` 且 `errors[]` 指明 artifact；
  该 backup 不发布 complete recovery manifest，也不追加成功 catalog record。
- manifest-backed restore 在任何复制前校验封闭的 manifest/artifact
  schema、`complete: true`、唯一且规范化的相对路径、固定的 path-to-
  classification/included 映射、size 与 SHA-256。备份源和恢复目标路径
  中的 symlink/reparse point 会 fail closed。
- 目标必须不存在或完全为空；非空目标会在零变更前失败，restore 不
  提供 overlay/overwrite 语义。若复制中途失败，restore 精确撤销本次
  已创建的文件/目录，将目标恢复为可重试的空状态。
- 通过 recovery manifest 校验的恢复返回 `restore_mode:
  "manifest_verified"` 和 `recovery_manifest_verified: true`。无 recovery
  manifest 的旧备份保持兼容，但返回 `restore_mode: "legacy_unverified"`、
  `recovery_manifest_verified: false` 及明确的 `warnings[]`；不得将其表述为
  manifest-verified recovery。
- destination-level catalog 只在文件复制完成后持有专用文件锁，重新
  读取最新 history/files 并合并本次记录，然后通过临时文件原子替换。
  发布中断保留旧 catalog 字节不变，当前 backup 返回 `success: false`。
- CLI restore 的目标是当前 `LIFE_INDEX_DATA_DIR`。自动化恢复必须设置
  `LIFE_INDEX_VALIDATION_MODE=1` 和显式 sandbox `LIFE_INDEX_DATA_DIR`，并先证明
  目标为空。

---

## migrate

`life-index migrate` — Schema 迁移工具：扫描存量 journal，确定性迁移 schema 版本与条目 id。

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `--dry-run` | flag | true | 扫描并报告，不修改文件 |
| `--apply` | flag | false | 执行确定性迁移 |
| `--version` | int | latest | 目标 schema 版本 |
| `--json` | flag | true | JSON 输出 |

**dry-run 输出**：

```json
{
  "total_scanned": 42,
  "version_distribution": {"1": 5, "3": 37},
  "needs_migration": 5,
  "needs_id": 3,
  "outdated_files": [
    {"path": "...", "current_version": 2, "missing_fields": ["entities"],
     "needs_schema_migration": true, "needs_id": true}
  ],
  "refused_files": [{"path": "...", "reason": "malformed_id", "error": "..."}]
}
```

**apply 输出**：

```json
{
  "migrated_count": 5,
  "already_current": 37,
  "failed_count": 0,
  "failed_files": [],
  "needs_agent": [{"path": "...", "items": ["abstract/summary missing — needs Agent extraction"]}],
  "deterministic_changes": [{"path": "...", "changes": ["removed sentiment_score", "removed themes", "assigned entry id"]}],
  "needs_id": 3,
  "assigned_ids": [{"path": "...", "id": "8f14e45fceea167a5a36dedd4bea2543"}]
}
```

> **补条目 id**：一个文件被重写的理由有两个，彼此独立——schema 版本低于当前版本，
> 或存储的条目 `id` 缺失（无、null 或空白字符串）。已是当前 schema 但没有 id 的文件
> 会被补上；补 id 与 schema 链在同一次重写里完成（一个文件一次快照、一次渲染、一次
> 原子替换，绝不重写两次）。畸形 id、跨文件重复的 id，以及一个将要被分配的 id 若已
> 被某个文件存储、或已在本轮迁移中被分配，都绝不写入：文件以 `duplicate_id` 拒绝并
> 点名，字节原样保留并被报告。一个只需要补 id 的文件，重写后的 metadata 除 `id` 外
> 必须与旧文件读出的完全一致，否则以 `would_change_metadata` 拒绝并点名会变的字段
> （需要 schema 步骤的文件保持既有归一化行为）。id 规则（生成、有效性、旧条目推导
> 配方、两遍次序）见 `docs/ARCHITECTURE.md` 的 *Entry identity* 一节。
>
> **两遍次序**：`migrate` 先做一遍 census（每个可读文件的存储 id 状态，只保留 id
> 字符串），然后逐个文件处理——`--apply` 下每个文件**先被替换，下一个文件才被读**：
> 迁移中途被普通编辑器改动的文件不会被陈旧快照覆盖。dry-run 与 apply 共用同一个
> 逐文件函数（dry-run 不做替换）。
>
> **dry-run 讲全部故事**：dry-run 与 apply 共用同一个规划器——逐文件算出将要发生的
> 重写（含提交前读回核验与"该路径能否被替换"前置检查），但不发布任何字节、不预留
> 任何状态；apply 重新读取并重新检查一切。每个不会被迁移的文件都在
> `refused_files` 里带路径与 reason，reason 取值：`unreadable`、各 rewrite-blocker
> reason（`content_key_in_frontmatter` / `not_round_trippable`）、
> `no_frontmatter_block`、`not_replaceable`（符号链接或不可写）、
> `outgoing_check_refused`（读回核验拒绝）、`malformed_id`、`duplicate_id`（含将要
> 分配的 id 与已存储/已分配 id 碰撞）、`would_change_metadata`（仅补 id 的重写会
> 改变其他存储值），以及
> `invalid_schema_version`（`schema_version` 不是数字，无法比较）。`--apply` 对它
> 实际执行的结果报告同一组类别（`failed_files[].error` 内含 reason）。
>
> **不可读 frontmatter**：一个带 `---` 区块但读不出 mapping root 的文件（list/scalar root，
> 含 `false`/`0`/`[]` 这类假值；legacy 恢复也读不了的 YAML；递归结构）在 dry-run 中计入
> `version_distribution.unparseable`，不进入 `outdated_files`；`--apply` 不重写它，而是按
> 解析失败列入 `failed_files`，文件字节保持不变。空区块（`---\n---`）与字段畸形
> （mapping/list 出现在标量字段等）都不算不可读，仍按正常 schema 迁移；字段规则见
> `docs/ARCHITECTURE.md` 的 *Metadata cache freshness* 一节。
>
> **可读但写不回去的 frontmatter**：区块可读、但序列化器写不回去（非字符串键、`_` 开头
> 的键、`!!set`、`!!pairs` 等）的文件，版本读得出来，所以 dry-run 按它的真实版本计数；
> 需要迁移时照常列入 `outdated_files`，并多带一个 `rewrite_blocker`（值为
> `not_round_trippable`）。区块里物理存在字符串 `content:` 键的文件同理，`rewrite_blocker`
> 为 `content_key_in_frontmatter`——重写解析结果会丢掉该键存储的文本。`--apply` 不重写
> 这样的文件，列入 `failed_files` 且 `error` 含该 reason，文件字节保持不变。已是当前版本
> 且已带合法 id 的文件本来就不会被重写，计入 `already_current`。判定规则见
> `docs/ARCHITECTURE.md` 的 *Frontmatter 重写边界*。
>
> **没有 frontmatter 区块的文件**：一个连字节级 `---` 区块都没有的 journal 文件（无/残缺
> 分隔线、BOM 开头）dry-run 照常按 v1 计入 `outdated_files` 并多带
> `rewrite_blocker: no_frontmatter_block`；`--apply` 不把它包进新区块（那会改掉正文的
> 每一个字节），而是列入 `failed_files`，字节保持不变。
>
> **锁与重写字节**：`--apply` 整批在 journals 锁内执行（拿不到锁时返回零计数的报告并附
> `E0005` 错误 envelope），每个文件在锁内重新读取，经共享原子原语重写：迁移后的
> frontmatter 块（LF）+ 原后缀逐字节不变。
>
> **单个文件不会中断整次迁移**：`--apply` 对某个文件算不出迁移结果时（`schema_version`
> 不是数字、frontmatter 含序列化器写不回去的非字符串键等），该文件列入 `failed_files`、
> 字节保持不变，其余文件照常迁移。

> **E08xx 状态**: Reserved / 未实现。`tools/migrate/` 当前不发射结构化 E08xx 错误码；迁移失败以非结构化日志或异常形式报告。E0800–E0803 为预留编码，未来若迁移模块统一接入 `tools/lib/errors.py` 结构化错误体系时可启用。

---

## query_weather

### 端点

```bash
python -m tools.query_weather --location "<location>" [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| location | string | ❌ | - | 地点名称；无内置默认城市。`--location` 与 `--lat`/`--lon` 至少提供其一，否则 `E0001` |
| lat | float | ❌ | - | 纬度 |
| lon | float | ❌ | - | 经度 |
| date | string | ❌ | "today" | 日期 (YYYY-MM-DD) |

### 返回值

```json
{
  "success": true,
  "location_name": "Beijing, Beijing, China",
  "date": "2026-03-10",
  "location": {"lat": 39.9, "lon": 116.4},
  "weather": {
    "code": 2,
    "description": "Partly cloudy (多云)",
    "simple": "多云",
    "temperature_max": 18.5,
    "temperature_min": 8.2,
    "precipitation": 0.0
  },
  "error": null
}
```

`location_name` 为展示用规范名：按 `name, admin1, country` 拼接并跳过空段；当仅命中到国家（`name` 与 `country` 相同且 `admin1` 为空）时只输出国家名，不会出现 `", , "` 或重复国家名。

### 多级行政区与精度回退

`--location` 支持 `<district>, <state>, <country>` 这类多级行政区输入。地理编码会逐级简化，并在回退到国家之前先去掉常见行政后缀（`State` / `Province` / `District` / `Prefecture` / `Municipality` 等），用 `<city>, <country>` 候选重试；全部城市级候选失败后才回退到国家级别。

当多段 `--location` 最终只解析到国家级坐标时，返回值额外包含：

| 字段 | 类型 | 说明 |
|------|------|------|
| `precision_fallback` | object | `requested_location` / `matched_query` / `level: "country"` / `warning` |
| `warning` | string | 显式精度告警，提示坐标可能不代表请求的城市；应改用 `"<city>, <country>"` 或 `--lat` / `--lon` 重查 |

`precision_fallback` 只在多段查询回退到国家级别时出现；单段国家查询（如 `--location "Nigeria"`）和城市级命中（如 `--location "Lagos, Nigeria"`）不会带该字段。

`write_journal` 自动填充天气时，若 `query_weather` 返回 `precision_fallback`，会跳过自动填充并返回空天气（调用方按 `weather_auto_filled: false`、`needs_confirmation: true` 处理），需按上面的方式重查。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0400 | API 请求失败 | skip_optional |
| E0401 | API 超时 | skip_optional |
| E0402 | 地点未找到 | ask_user |

### 离线模式（LIFE_INDEX_NO_NET=1）

设置环境变量 `LIFE_INDEX_NO_NET=1`（显式离线 opt-in；自动化测试与本地门禁测试进程默认设置它）时，本命令不发起任何出站网络请求：无论是 `--location` 还是 `--lat/--lon`，均在顶层直接返回 `E0400`（`error.details.reason: "offline"`，恢复策略仍为 `skip_optional`，带恢复建议 `suggestion`）并退出码 `1`；reverse geocode 返回扁平失败结构（`success: false`）。未设置该变量时行为完全不变。

### 天气失败后的兜底

- `query_weather` 是首选天气来源
- 如果 `query_weather` 失败，先检查是否显式离线（环境中设置了 `LIFE_INDEX_NO_NET=1` 或 CLI 返回了 `error.details.reason == "offline"`）：显式离线时不得联网兜底；非离线供应商失败时，Agent 可手动联网查询天气并将结果提供给 `edit_journal`
- 对于地点修改场景，只有 `query_weather` 和 Agent 手动查询都失败时，才允许把本次修改判定为失败
- `query_weather` 是 capability tool，不是 recovery orchestrator；失败后的流程判断由 Agent / caller 负责

---
