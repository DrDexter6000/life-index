# Life Index API 规范

> **本文档职责**: 工具接口规范 SSOT，所有工具的参数、返回值、错误码定义
> **目标读者**: Agent、开发者
> **SSOT 引用**: SKILL.md 与公开 Agent 入口文档应引用本文档，不重复定义参数
> **平台边界权威**: `CHARTER.md §1.10` 独占闭合 Core 准入域；`docs/ARCHITECTURE.md` 的 `PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION` 命名块独占 public route 的精确分类。Distribution/Host Operations 即使与 Core 同包分发也属于 non-Core；`weather` 是 #166 跟踪的 Legacy External Adapter。本 API 不复制域目录或命令分类表。

---

## 域 API 目录

工具接口规范按领域拆分为 5 个子页；本文件保留跨命令通用规范、错误码契约、
可观测性契约与共享响应扩展字段。各命令的参数、返回值与错误契约以其所在
子页为权威。

| 子页 | 覆盖内容 |
|---|---|
| [capture-and-archive](./api/capture-and-archive.md) | `write_journal`、`edit_journal`、`fragment`、`brief`、`digest`、`attachment`、`import`、`journal`、`steward`、`user-profile` |
| [retrieval-and-navigation](./api/retrieval-and-navigation.md) | `search_journals`、`smart_search`、`index-tree`、`timeline`、`on-this-day`、`aggregate`、`trajectory`、`recall` |
| [entities](./api/entities.md) | `entity`、`entity-graph-eval` |
| [indexing-and-maintenance](./api/indexing-and-maintenance.md) | `build_index`、`generate_index`、`health`、`verify`、`maintenance`、`backup`、`migrate`、`query_weather` |
| [ops-and-platform](./api/ops-and-platform.md) | `eval`、`upgrade`、`bootstrap`、`sync-skill`、Topic 分类定义、配置文件、CLI version / bootstrap authority、Web runtime freshness fields |

> 独立 GUI（L4 消费者）的启动握手、移动端采集、阅读反链与媒体派生契约：
> [GUI_2_0_CONTRACT](./GUI_2_0_CONTRACT.md)。

---


## 通用规范

### 模块消费稳定契约（CHARTER §1.10）

Life Index CLI 向 L3/L4 模块提供**确定性、稳定、可组合的基础能力**。模块消费者可依赖以下四维契约：

| 维度 | 说明 | 稳定性承诺 |
|------|------|-----------|
| **JSON Shape** | 返回结构的顶层字段名称与类型；错误返回统一包含 `success` / `error`，成功返回采用工具自定义顶层字段 + `error: null` | 稳定：字段名称与顶层结构不变，不假设统一 `data` wrapper |
| **字段语义** | 每个字段的精确含义与枚举值 | 稳定：语义不变，允许新增字段 |
| **错误码** | `E{module}{type}` 分类与 `recovery_strategy` 语义 | 稳定：已有错误码不退化，允许新增 |
| **关键 SLO** | 核心延迟与质量指标 | 稳定：不恶化 ≥3%（退化 ≥3% 需附 RFC） |

**关键 SLO 基准**（CHARTER §4.5）：

| 指标 | 目标 | 基线 |
|------|------|------|
| `search` p95 延迟 | ≤ 500ms（warm keyword-only，≤ 10,000 fragments） | 10,000：359ms；100,000：3.7s |
| `smart-search` 默认路径 p95 | ≤ 8s | 降级模式 ≤ 500ms |
| 公开合成 Core recall assertion | 必须执行且通过 | 仓库内合成 fixture |
| 本地 / 私有 eval | advisory | 仅存于公开制品之外的 operator evidence |

**模块消费约束**：
- 模块应通过 CLI JSON-in/JSON-out 或 `tools.*` 公开 API 消费 L2 基元
- 模块不得假设 CLI core 内部实现细节（如 SQLite 表结构、索引文件格式、jieba 配置）
- 模块不得绕过 CLI 直接读写 `~/Documents/Life-Index/` 下的用户数据文件
- 模块-local 过程状态（cursor、checkpoint、中间产物）应存放在模块自己的物理目录，不进入用户数据目录

面向未来高级模块的开发者契约以本文档与 `docs/ARCHITECTURE.md` 为准；历史 RFC 文件不属于活跃公开文档面。

### 调用方式

所有工具通过 Bash CLI 调用，返回 JSON 格式：

```bash
python -m tools.{tool_name} --data '{json_data}'
```

CLI flags/默认值的实时权威：`life-index <cmd> --help`；分组命令（`fragment`/`digest`/`steward`/`import`/`entity`）用 `life-index <cmd> <subcommand> --help`。顶层命令菜单：`life-index --help`（`-h` / `help`）只列核心日常、分析与完整性命令；`life-index --help-all`（或 `help --all`）列出全部命令，包含 onboarding、维护、兼容别名与 eval 命令。
本文档拥有 JSON payload 契约、错误码、恢复策略、副作用与兼容性承诺。

### 验证模式数据目录守卫

自动化验证或 smoke test 可设 `LIFE_INDEX_VALIDATION_MODE=1`：CLI 在命令分发前
拒绝默认用户数据目录——`LIFE_INDEX_DATA_DIR` 未设置或解析到平台默认
`~/Documents/Life-Index` 时，以非零状态退出并提示设置隔离沙箱目录；未设该变量时
真实用户默认路径行为不变。

```bash
export LIFE_INDEX_VALIDATION_MODE=1
export LIFE_INDEX_DATA_DIR="/path/to/sandbox/Life-Index"
python -m tools health
```

### 通用返回约定

当前源码的**错误返回**遵循统一结构：

```json
{
  "success": false,
  "error": {
    "code": "E0000",
    "message": "错误信息",
    "details": { ... },
    "recovery_strategy": "ask_user|skip_optional|continue|continue_empty|fail|retry"
  }
}
```

恢复结果还明确报告证据等级：

```json
{
  "success": true,
  "files_restored": 42,
  "errors": [],
  "restore_mode": "manifest_verified",
  "recovery_manifest_verified": true,
  "warnings": []
}
```

当前源码的**成功返回**没有统一 `data` wrapper；通常采用工具自定义的顶层字段：

```json
{
  "success": true,
  "...tool_specific_fields": "...",
  "error": null
}
```

> 若未来要统一成功返回格式，应先修改源码，再回写本文档。

### 错误码分类

| 模块 | 代码范围 | 说明 |
|------|----------|------|
| 通用 | E00xx | 输入错误、权限错误 |
| 文件 | E01xx | 文件不存在、路径错误 |
| 写入 | E02xx | 写入失败、格式错误 |
| 搜索 | E03xx | 索引错误、查询错误 |
| 天气 | E04xx | API 失败、超时 |
| 编辑 | E05xx | 日志不存在、冲突 |
| 索引 | E06xx | 构建失败、损坏 |
| Web | E07xx | Web GUI / URL 下载 / LLM 提供方 / 地理定位相关错误 |
| 迁移 | E08xx | **Reserved / 未实现** — Schema 迁移错误码已预留，但当前 runtime 不发射结构化 E08xx 码 |
| digest | E09xx | day digest 命令（`pending` / `prepare` / `write` / `show` / `list` / `candidates` / `link`） |
| steward | E10xx | 常设文档 `alfred.md`（`show` / `write`） |

### Closed Host-Agent tool channel and optional MCP projection

`tools.host_agent_channel.registry.CAPABILITY_REGISTRY` is the single closed
authority for the initial Host-Agent tool channel.  Transports generate from
that registry; they must not add methods, schemas, write authority, filesystem
access, shell access, LLM/provider behavior, planning, or orchestration.

| Method ID | Operation class | MCP `readOnlyHint` | Bounded physical effect |
|---|---|---|---|
| `health` | `read` | `true` | None |
| `journal.get` | `read` | `true` | None; exactly one of `path` or `id` is required |
| `search` | `read` | `false` | May refresh only `.index`, a rebuildable derived tree |
| `attachment.inspect` | `read` | `true` | None; physically read-only EXIF/metadata probe over archived attachment refs, local files, or local directories (non-recursive batch) |
| `fragment.add` | `write` | `false` | Canonical create-only fragment commit under `Journals/` plus optional staged local `attachments/` and best-effort write-through to rebuildable derived state (SQLite `.index` plus Index B `.life-index/index-b`); never overwrites or deletes existing files |
| `brief` | `read` | `true` | None; physically read-only briefing snapshot (`brief.v1`) over the standing documents, calendar facts, digest backlog status, the exact seven-day calendar window, archive activity, and prior-year on-this-day matches |

The dispatcher validates structured parameters before Core and invokes the same
canonical application functions used by the direct CLI.  It preserves the
existing domain envelopes and direct CLI remains a supported canonical path.
`attachment.inspect` is physically read-only and performs no derived-state
write. `fragment.add` is a canonical create-only fragment commit that passes
through the same canonical fragment write, lock, staging, and index path as
direct CLI and introduces zero parallel write semantics; its write-through
refreshes the rebuildable SQLite `.index` store and the Index B
`.life-index/index-b` navigation tree exactly like `life-index fragment add`.
It adds no network or
LLM behavior. `search` does not mutate journals, frontmatter, attachments,
entity graph, metadata cache, or search metrics through this channel.
`brief` is physically read-only and performs no derived-state write: no locks,
no writes, no directories, no subprocesses, and no scheduling or cadence
policy fields (those belong to the Host Agent).
The optional MCP projection derives its tool annotations and tool `_meta` from the same
registry. `health` and `journal.get` declare `readOnlyHint=true`.
`attachment.inspect` also declares `readOnlyHint=true`. `brief` also declares
`readOnlyHint=true`. `search` remains a logical `read`, but its MCP `readOnlyHint=false` honestly
reflects that its only allowed effect is a refresh of rebuildable `.index` derived state. `fragment.add` remains a logical `write` with MCP `readOnlyHint=false`. Every method declares `destructiveHint=false` and `openWorldHint=false`;
`idempotentHint` remains registry-specific. Each projected MCP tool also carries standard `_meta` (`method_id`, `operation_class`: `"read"|"write"`, `derived_state_effect`: `"none"|"index_refresh"`, `derived_state_paths`, `derived_state_rebuildable`) so read-only MCP clients can filter canonically on `operation_class == "read"` without hardcoding tool names or weakening `readOnlyHint`'s physical honesty.
The validation-only tool-call trace remains available as external control
evidence for direct dispatcher validation; it is not an MCP capability effect.
The generic MCP projection explicitly disables trace emission even when
`LIFE_INDEX_VALIDATION_MODE=1` and `LIFE_INDEX_TOOL_CALL_LOG` are set. For
direct dispatcher validation, a configured trace target that resolves into or
overlaps the data directory is rejected before it can create source state.

`tools.mcp_projection` is a generic, removable stdio transport projection of
this registry.  It is optional: install its exact extra with
`python -m pip install "life-index[mcp]"` (`mcp==1.27.2`), then run:

```bash
python -m tools.mcp_projection
```

To remain compatible with host MCP clients enforcing the standard
`^[a-zA-Z0-9_-]{1,64}$` tool-name rule, `tools.mcp_projection` projects
canonical dotted method IDs 1:1 onto underscore MCP wire tool names
(`health`, `search`, `journal_get`, `attachment_inspect`, `fragment_add`,
`brief`)
without duplicating dotted names. Incoming wire calls resolve back to the
canonical `CAPABILITY_REGISTRY` method ID before validation and dispatch;
structured `ToolError` JSON envelopes continue to report canonical dotted
`error.method`, while unknown or raw dotted names fail with `Unknown tool`.
MCP responses serialize the canonical JSON dict as compact single-line UTF-8
`TextContent` (omitting `indent=2` whitespace without altering fields or
`isError` semantics). `search` accepts opt-in `compact: bool = False` (CLI
`--compact`) for a single-array primary-level projection (`merged_results` /
`l2_results` / `l1_results`) and `also` (CLI `--also`) for other wordings of
the same question, while `write` accepts opt-in `--compact`
(auto-expanding to the full envelope on any failure, degraded status, or
attachment error) and fail-closes malformed `attachments` items with `E0001`
before any persistence or download side effect.

It introduces no new environment variable and continues to use the existing
`LIFE_INDEX_DATA_DIR` data-boundary behavior.  There is
no D5 hand-written newline JSON-RPC server: stdio lifecycle is owned by the
optional official SDK.

## v1.1.1 Observability Contract

> **适用版本**: v1.1.1+
> **范围**: provenance envelope、step diagnostics、cache version governance

JSON 输出生成命令携带三层可观测性契约，全部 additive，不破坏 v1.1.0 客户端兼容。

### Provenance Envelope

六个生成 JSON 的命令在输出顶层附加 `schema_version` 与 `provenance` 字段：

| 命令 | `generator` 值 | 备注 |
|------|---------------|------|
| `search` | `search` | 取代旧 `schema_version: "m16.search.v0"` |
| `index` | `index` | 取代旧 `schema_version: "m16.index.v0"`（若存在） |
| `eval` | `eval` | 新增 |
| `entity` | `entity` | 取代旧 `schema_version: "m16.entity.v0"` |
| `maintenance` | `maintenance` | 取代旧 `schema_version: "m16.maintenance.v0"` |
| `trajectory` | `trajectory` | 取代旧 `schema_version: "m26.trajectory.v0"` |

**顶层字段**：

```json
{
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:abc...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "search|index|eval|entity|maintenance|trajectory",
    "params_hash": "sha256:def...",
    "fixture_version": null
  }
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `"v1.1.1"` |
| `provenance.source_hash` | string | 输入数据稳定 SHA-256（journal + entity_graph + 配置） |
| `provenance.tool_version` | string | Life Index package 版本（来自 `pyproject.toml`） |
| `provenance.generated_at` | string | ISO 8601 UTC 时间戳 |
| `provenance.generator` | string enum | 生成该输出的命令标识 |
| `provenance.params_hash` | string | 命令参数集稳定 SHA-256（时间相关 flag 除外） |
| `provenance.fixture_version` | string \| null | 仅 `eval` 使用，标识 eval baseline fixture 版本 |

**兼容策略**: v1.1.0 客户端可安全忽略未知顶层字段；字段语义 additive-only。

### Step Diagnostics (`--explain`)

`search --explain`、`smart-search --explain`、`index --explain` 在输出顶层附加 `diagnostics` 字段：

```json
{
  "diagnostics": {
    "input_count": 1234,
    "filter_drops": {},
    "cache_hits": 800,
    "cache_misses": 400,
    "latency_ms": {
      "total": 45
    },
    "fallback_path": null
  }
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `input_count` | int | 输入候选总数 |
| `filter_drops` | object | 过滤丢弃统计（当前保留为空对象占位） |
| `cache_hits` | int | 缓存命中数 |
| `cache_misses` | int | 缓存未命中数 |
| `latency_ms` | object | 各阶段耗时（键因命令而异） |
| `fallback_path` | string \| null | 降级路径标识，如 `"semantic"` |

**边界**: `diagnostics` 仅 `--explain` 请求时出现；不 `--explain` 时不存在。`latency_ms` 子键集合可能扩展，消费者应容忍未知键。

### Cache Version Governance

新增文件 `.life-index/cache/_version.json`：

```json
{
  "schema_version": "v2.4.0",
  "tool_version": "1.1.1",
  "created_at": "2026-05-23T10:00:00+00:00",
  "source_hash": "sha256:...",
  "invalidation_history": []
}
```

**字段语义**（`schema_version` v2.0.0 起）：

| 字段 | 说明 |
|------|------|
| `schema_version` | 当前为 `v2.4.0`。从更早版本升级后首次搜索/索引会触发一次全量重建 |
| `tool_version` | 写入该 sidecar 的工具版本；与当前工具版本不一致时触发一次全量重建 |
| `source_hash` | **仅 `entity_graph.yaml` 的 SHA-256**（graph 变化 → 全量重建）。v2.0.0 之前它是全部日志 + graph 的整体内容哈希；日志内容不再参与 freshness 判断 |

**v2.1.0 的存储表示变更**：列表列（`topic`/`tags`/`mood`/`people`/`links`/
`related_entries`）现在统一存放 JSON 数组——标量值存为单项数组（此前存为 JSON 标量，
如 `topic: life` → `"life"`，现为 `["life"]`），`null` 存为 `[]`（此前为 JSON `null`）。
原因：两个派生存储共用 `frontmatter.normalize_indexable_metadata()` 的“什么可索引”规则，
缓存必须拿到保证类型的 `list[str]`。读取端同时接受旧表示，但版本号提升会让存量安装
重建一次，从而不再保留混合表示。

**v2.2.0 的展示标签列**：cache 行新增 `display_label` 列，写行时按唯一的条目标签规则
（见 `docs/ARCHITECTURE.md` 的 *条目标签规则* 一节）计算。读取方（含 FTS 结果的按路径
取标签）不再为标签打开日志文件。版本号提升让存量安装重建一次。

**v2.3.0 的内容身份列**：cache 行新增 `entry_kind` 列，写行时按 `classify_entry_kind()`
计算（区分 `"fragment"` 与 `"journal"`），使缓存 L2 与 FTS 搜索路径在不重读磁盘原文件
的前提下准确输出 `entry_kind`。版本号提升让存量安装重建一次。

**v2.4.0 的附件计数列**：cache 行新增 `attachment_count INTEGER` 列，写行时按共享无磁盘 IO
函数 `count_entry_attachments()` 计算（`frontmatter.attachments` 与原话区正文局部附件引用
去重计数，排除外链、裸目录名与 note 区，不校验磁盘存在性）。版本号提升让存量安装重建一次。

**CLI 入口**：

| 命令 | 行为 | 副作用 |
|------|------|--------|
| `index --cache-dry-run` | 评估当前 cache 是否需要重建，返回 `would_rebuild` / `reasons` | **零写入** |
| `health --cache-audit --json` | 返回 cache 只读审计状态（见 health 章节） | **零写入** |

**失效策略**（v2.0.0）：全量重建只发生在 (a) 无 version sidecar、(b) `schema_version` 或 `tool_version` 不匹配、(c) `entity_graph.yaml` 变化（含 write 时的 entity 候选晋升改写 graph）三种情况。其余情况搜索路径执行 **reconcile**：以 stat-only 方式遍历 fragment 文件，逐行比较 `(mtime, size)`，只解析新增/变更文件并删除文件已消失的行——不会读取未变更日志的内容。写入/编辑路径在提交后即时 upsert 该日志的 cache 行（`metadata_cache_row` / `metadata_cache_updated`）。

**已知边界**：工具外修改若 mtime 与大小均未变化，则要到 `life-index index --rebuild` 才会被发现。cache 为派生产物，重建无损，不做 migration。

### Intermediate Schema Contracts

> **适用版本**: v1.1.1+
> **范围**: QueryPlan / SearchPlan / IndexManifest / EntityExpansion 中间结构 + Entity Graph alias metadata / boost_decay placeholder

四个内部中间结构从 v1.1.1 起携带显式 `schema_version`，使下游消费者可前向兼容地识别字段语义。全部为 additive，不改变现有管道行为。

#### QueryPlan

`QueryPlan` 描述 smart-search planner 对查询的分解策略。

```json
{
  "schema_version": "v1.1.1",
  "raw_query": "我和女儿之间有哪些珍贵的回忆？",
  "expanded_query": "我和女儿之间有哪些珍贵的回忆？",
  "sub_queries": [],
  "strategy": "keyword_only",
  "fallback_decision": false,
  "semantic_fallback_query": null
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `"v1.1.1"` |
| `raw_query` | string | 原始查询文本 |
| `expanded_query` | string \| null | 实体/别名扩展后的查询 |
| `sub_queries` | string[] | 实际搜索的说法：完整原话，加上调用方给出的 `also` |
| `strategy` | string | 信号组合策略；当前运行时发出 `"keyword_only"`；问句中含时间说法时为 `"keyword_temporal"`（时间只影响排序）。旧 semantic strategy 值不再由工具生成 |
| `fallback_decision` | bool | 是否选择了降级路径 |
| `semantic_fallback_query` | string \| null | Deprecated legacy 字段；当前恒为 `null` |

#### SearchPlan

`SearchPlan` 描述 L2 确定性预处理对查询的结构化理解，作为 `search` 返回值中的 `search_plan` 字段出现。

```json
{
  "schema_version": "v1.1.1",
  "raw_query": "我和女儿之间有哪些珍贵的回忆？",
  "normalized_query": "我和女儿之间有哪些珍贵的回忆",
  "intent_type": "recall",
  "query_mode": "natural_language",
  "keywords": ["女儿", "珍贵", "回忆"],
  "date_range": null,
  "topic_hints": ["family"],
  "entity_hints_used": [],
  "expanded_query": "我和女儿之间有哪些珍贵的回忆？",
  "pipelines": {"keyword": true, "semantic": false}
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `"v1.1.1"`（由输出层注入） |
| `raw_query` | string | 原始查询文本 |
| `normalized_query` | string | 标准化后查询（去标点、trim、全角转半角） |
| `intent_type` | string | `recall` / `count` / `compare` / `summarize` / `unknown` |
| `query_mode` | string | `keyword` / `natural_language` / `mixed` |
| `keywords` | string[] | 提取的关键词列表 |
| `date_range` | object \| null | 解析出的时间范围：`{since, until, source}` |
| `topic_hints` | string[] | 推断的主题映射 |
| `entity_hints_used` | array | 使用的实体 hint 列表 |
| `expanded_query` | string | 扩展后的查询文本 |
| `pipelines` | object | 启用的管道：`{keyword: bool, semantic: bool}` |

#### IndexManifest

`IndexManifest` 记录最后一次成功索引构建的快照，存储于索引目录的 `index_manifest.json`。

```json
{
  "fts_count": 100,
  "vector_count": 0,
  "file_count": 100,
  "fts_checksum": "abc123",
  "vector_checksum": "",
  "build_timestamp": "2026-05-23T00:00:00Z",
  "build_version": "1.1.1",
  "partial": false,
  "schema_version": "v1.1.1"
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `fts_count` | int | FTS 索引文档数 |
| `vector_count` | int | Legacy compatibility 字段；当前恒为 `0` |
| `file_count` | int | 实际文件数 |
| `fts_checksum` | string | FTS 数据库 MD5 校验和 |
| `vector_checksum` | string | Legacy compatibility 字段；当前恒为空字符串 |
| `build_timestamp` | string | 构建时间（ISO 8601） |
| `build_version` | string | 构建时 Life Index 版本 |
| `partial` | bool | FTS 构建是否未完整成功；向量索引不参与判定 |
| `schema_version` | string | 固定为 `"v1.1.1"` |

#### EntityExpansion

`EntityExpansion` 携带查询实体解析阶段产生的 entity hints，作为中间结构供搜索管道消费。

```json
{
  "schema_version": "v1.1.1",
  "entity_hints": [
    {
      "matched_term": "示例别名",
      "entity_id": "EXAMPLE-PERSON-001",
      "primary_name": "示例人物",
      "entity_type": "actor",
      "expansion_terms": ["示例人物", "示例别名"],
      "reason": "alias_match"
    }
  ]
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `"v1.1.1"` |
| `entity_hints` | array | 实体命中 hint 列表，每项含 `matched_term` / `entity_id` / `primary_name` / `entity_type` / `expansion_terms` / `reason` |

#### Entity Graph Alias Metadata (B4.1)

`entity_graph.yaml` 中的 `aliases` 字段从 v1.1.1 起支持两种写法，向下兼容：

**旧写法（字符串列表）** —— 加载时自动补默认元数据：

```yaml
aliases:
  - 示例别名
  - 示例称呼
```

**新写法（带元数据对象列表）** —— 显式声明来源与置信度：

```yaml
aliases:
  - name: 示例别名
    source: journal
    confidence: 0.95
    created_at: "2026-05-23T10:00:00+00:00"
  - name: 示例称呼
    source: manual
    confidence: 1.0
```

加载后每项别名均产生 `alias_metadata`：

| 字段 | 类型 | 说明 |
|------|------|------|
| `source` | string | `journal` / `wikilink` / `manual` / `system` |
| `confidence` | float | 0.0–1.0 |
| `created_at` | string | ISO 8601 时间戳 |

旧文件无 `source` 时默认 `system`，无 `confidence` 时默认 `1.0`，无 `created_at` 时默认加载时间。

#### Entity Graph Relationship Metadata (v1.2 additive)

`entity_graph.yaml` 中的 `relationships[]` 仍以 `target` 与 `relation` 为必填字段。v1.2
起支持边级可选元数据，旧裸边不强迁；加载时补默认值：

```yaml
relationships:
  - target: person-bob
    relation: friend_of
    evidence:
      - Journals/2026/07/life-index_2026-07-01_001.md
    source: review
    created_at: "2026-07-04T00:00:00+00:00"
    status: confirmed
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `target` | string | 目标实体 ID（必填） |
| `relation` | string | 关系类型（必填） |
| `evidence` | string[] | 支撑该关系的 journal rel_path 列表；旧边默认 `[]` |
| `source` | enum | `seed` / `review` / `user` / `agent` / `system`；旧边默认 `system` |
| `created_at` | string | ISO 8601 时间戳；旧边默认加载时间 |
| `status` | enum | `confirmed` / `candidate`；旧边默认 `confirmed` |
| `start` / `end` | string | 可选时间边界，不强制 |
| `weight` | number | 兼容既有可选权重 |
| `supporting_journal_ids` | string[] | 兼容既有支撑日志字段 |

`entity --review --action merge_as_alias` 会把被吸收实体的完整记录保存在目标实体的 `merged_entities[]`
墓碑中；`entity --unmerge --id MERGED_ID --target-id TARGET_ID` 用该墓碑完整复原。

#### boost_decay Echo-Only Placeholder (B4.2)

`entity --audit` 和 `entity --stats` 输出包含 `boost_decay` 字段，作为 v1.2.0 Cycle 2 校准的 schema 占位：

```json
{
  "boost_decay": {
    "formula": "1 / (1 + k * (n - 1)^2)",
    "k": 0.001,
    "note": "Placeholder constant. To be calibrated via eval gate in v1.2.0 Cycle 2."
  }
}
```

**重要**: `boost_decay` 当前仅为 echo-only 元数据，**不接入**搜索排序/BM25/RRF/校准逻辑。任何搜索排名文件不得引用 `boost_decay`。

## 错误码格式

格式：`E{module}{type}`

- **Module** (2位): 模块标识
- **Type** (2位): 错误类型

## 恢复策略

| 策略 | 说明 | Agent 行为 |
|------|------|-----------|
| `ask_user` | 需要用户干预 | 向用户展示错误并询问 |
| `skip_optional` | 可跳过的可选功能 | 跳过该功能，继续执行 |
| `continue` | 主结果/工作流可在降级状态继续 | 保留主结果并执行该错误的具体修复；若 `journal_commit` 已完成，只修复失败副作用，绝不重试 journal write |
| `continue_empty` | 无结果但可继续 | 返回空结果，不报错 |
| `fail` | 不可恢复 | 停止操作，报告错误 |
| `retry` | 可重试 | 自动重试一次，若仍失败则 `ask_user` |

## 错误码列表

### 通用错误 (E00xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0000 | 未知错误 | fail |
| E0001 | 无效输入 | ask_user |
| E0002 | 权限不足 | fail |
| E0003 | 配置错误 | fail |
| E0005 | 文件锁获取超时 | retry |
| E0006 | 文件锁获取失败 | retry |

### 文件模块 (E01xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0100 | 文件不存在 | ask_user |
| E0101 | 文件已存在 | ask_user |
| E0102 | 文件损坏 | fail |
| E0103 | 路径无效 | fail |
| E0104 | 路径遍历检测 | fail |
| E0105 | 目录不存在 | ask_user |

### 写入模块 (E02xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0200 | 写入失败 | fail |
| E0201 | 序列号错误 | fail |
| E0202 | Frontmatter 无效 | fail |
| E0203 | 内容为空 | ask_user |
| E0204 | 日期格式无效 | ask_user |
| E0205 | 附件复制失败 | continue |
| E0206 | 碎片去重键冲突（同 channel/message_id 已存不同正文） | ask_user |
| E0207 | `write` / `fragment add` create-only 发布冲突（未覆盖任何既有文件） | retry |
| E0208 | `fragment note`：目标或依据与调用方所说的不符（`expect_id`、依据 `id` 或 `quote` 不匹配；`details` 指明哪一项） | ask_user |
| E0209 | `fragment note` / `verify`：碎片更正 note 区损坏（`fragment note` 绝不在损坏区域后追加） | fail |

### 搜索模块 (E03xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0300 | 索引不存在 | continue |
| E0301 | 搜索失败 | fail |
| E0302 | 查询为空 | ask_user |
| E0303 | 无结果 | continue_empty |

### 天气模块 (E04xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0400 | 天气 API 失败 | skip_optional |
| E0401 | 天气 API 超时 | skip_optional |
| E0402 | 地点未找到 | ask_user |
| E0403 | 天气解析错误 | skip_optional |

### 编辑模块 (E05xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0500 | 日志不存在 | ask_user |
| E0501 | 编辑冲突 | ask_user |
| E0502 | 字段不识别 | ask_user |
| E0503 | 无变更指定 | ask_user |
| E0504 | 修改地点时缺少天气 | ask_user |
| E0505 | 碎片原话不可编辑（改用 `fragment note` 补记更正） | ask_user |

### 索引模块 (E06xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0600 | 索引构建失败 | fail |
| E0601 | 索引损坏 | fail |
| E0602 | 向量存储错误 | continue |
| E0603 | FTS 索引错误 | continue |

### Web 模块 (E07xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0700 | Web GUI 通用错误 | ask_user |
| E0701 | URL 附件下载失败 | skip_optional |
| E0702 | URL 文件类型被拒绝 | ask_user |
| E0703 | 所有 LLM 提供方不可用 | skip_optional |
| E0704 | LLM 元数据提取失败 | skip_optional |
| E0705 | 浏览器地理定位失败 | skip_optional |
| E0706 | Nominatim 反向地理编码失败 | skip_optional |
| E0707 | Web GUI 依赖未安装 | fail |

### Digest 模块 (E09xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0900 | 当日碎片无法完整快照（缺 id / id 格式错 / 重复 id / 文件或目录不可读）；未写入 | ask_user |
| E0901 | 磁盘上的当日内容已与会话回传的快照不一致（含 `day_boundary` 变更）；未写入 | ask_user |
| E0902 | 该日已有 digest（或发布时出现），未覆盖任何内容 | ask_user |
| E0903 | 既有 digest 不是本次请求预期的修订（缺文件 / id / revision / 指纹 / 修订副本冲突） | ask_user |
| E0904 | 正文中声明的引用没有通过检查（不存在、为空、来源不明或指向不明） | ask_user |
| E0905 | 既有 digest 文件不是可读的 day digest，拒绝读取或重写 | fail |
| E0906 | 该日（或该 id）没有 digest | ask_user |
| E0907 | 请求的修订没有存过 | ask_user |
| E0908 | 多个 digest 带同一个 id，不做猜测 | ask_user |
| E0909 | 没有 digest 带这个 id，但扫描不完整，答案不完整 | ask_user |

### Steward 模块 (E10xx)

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E1000 | `alfred.md` 不是本次请求预期的版本（首写冲突 / 文件缺失 / 指纹变了 / 发布碰撞 / 修订副本冲突）；未写入 | ask_user |
| E1001 | 既有 steward 文件（或请求正文）违反存储语法，点名行号；坏文件绝不重写、绝不修复 | fail |
| E1002 | 一条新增 / 变更的条目没有通过来源或身份检查（来源缺失 / 歧义 / 引文不逐字 / 指纹过期 / 指针悬空 / 新建 hand / 同请求内 id 重复 / `withdrawn` 点名的 id 又出现在同请求里）；未写入 | ask_user |
| E1003 | `withdrawn` 列表与实际移除的条目不完全一致（漏报或多报）；未写入 | ask_user |

## JSON 返回示例

```json
{
  "success": false,
  "error": {
    "code": "E0400",
    "message": "天气 API 请求失败",
    "details": {
      "location": "Lagos, Nigeria",
      "reason": "connection_timeout"
    },
    "recovery_strategy": "skip_optional",
    "suggestion": "请手动输入天气信息，或稍后重试"
  }
}
```

---


---

## 通用响应扩展字段

### Response: `events` 字段

所有 CLI 命令的 JSON 响应均可包含 `events` 字段（搭便车事件通知）。

| 事件类型 | 触发条件 | 严重级 |
|---------|---------|--------|
| `no_journal_streak` | 最新 fragment 文件名中的日历日期（`life-index_YYYY-MM-DD_NNN.md`，经日历校验）距今 7+ 天。新鲜度只看文件名日期，不看文件 mtime：`edit`、`fragment note`、`migrate` 或备份/恢复改动 mtime 都不会重置该事件。事件 `data` 携带 `days` 与 `last_journal_date`。**扫描不完整时绝不发出**：读不出/列不出的路径里可能藏着真正最新的日志，从不基于残缺扫描发出自信的"多少天没写"事件 | info |
| `entity_audit_due` | entity_graph.yaml 30+ 天未修改 | low |
| `entity_profiles_stale` | 用户已启用 `Entities/` 目录（该目录已存在）但 `Entities/index.md` 缺失或其 `source_hash` 与当前 `entity_graph.yaml` 不一致；事件给出 `life-index generate-index --entities`（从未生成过 `Entities/` 的归档默认不提醒） | info |
| `schema_migration_available` | 存在旧 schema 版本日志 | info |
| `index_stale` | 日志比索引更新 | low |

`monthly_review_due` 已退出默认注册：人类可读的
`index_YYYY-MM.md` 是 `life-index generate-index` 的按需产物，日常
`health`/`write` 不再因它缺失而提醒。`check_monthly_review_due` 函数保留在
`tools/lib/event_detectors.py` 中，仅供显式调用。

### Response: `_trace` 字段

运行时诊断数据（下划线前缀表示内部字段）。

```json
{
  "_trace": {
    "trace_id": "a1b2c3d4",
    "command": "write",
    "total_ms": 1823.5,
    "steps": [
      {"step": "write_journal", "ms": 1340.2, "status": "ok"},
      {"step": "auto_index", "ms": 483.3, "status": "ok", "detail": "FTS/index metadata refreshed"}
    ]
  }
}
```
- agent 仍需区分：runtime health ≠ checkout freshness；但 runtime API 现在会显式暴露 freshness 相关元数据
