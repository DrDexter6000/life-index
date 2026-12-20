# Life Index API 规范

> **本文档职责**: 工具接口规范 SSOT，所有工具的参数、返回值、错误码定义
> **目标读者**: Agent、开发者
> **SSOT 引用**: SKILL.md 与公开 Agent 入口文档应引用本文档，不重复定义参数
> **平台边界权威**: `CHARTER.md §1.10` 独占闭合 Core 准入域；`docs/ARCHITECTURE.md` 的 `PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION` 命名块独占 public route 的精确分类。Distribution/Host Operations 即使与 Core 同包分发也属于 non-Core；`weather` 是 #166 跟踪的 Legacy External Adapter。本 API 不复制域目录或命令分类表。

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
| digest | E09xx | day digest 命令（`pending` / `prepare` / `write` / `show`） |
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
The optional MCP projection derives its tool annotations from the same
registry. `health` and `journal.get` declare `readOnlyHint=true`.
`attachment.inspect` also declares `readOnlyHint=true`. `brief` also declares
`readOnlyHint=true`. `search` remains a logical `read`, but its MCP `readOnlyHint=false` honestly
reflects that its only allowed effect is a refresh of rebuildable `.index` derived state. `fragment.add` remains a logical `write` with MCP `readOnlyHint=false`. Every method declares `destructiveHint=false` and `openWorldHint=false`;
`idempotentHint` remains registry-specific.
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
`l2_results` / `l1_results`), while `write` accepts opt-in `--compact`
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
  "schema_version": "v2.3.0",
  "tool_version": "1.1.1",
  "created_at": "2026-05-23T10:00:00+00:00",
  "source_hash": "sha256:...",
  "invalidation_history": []
}
```

**字段语义**（`schema_version` v2.0.0 起）：

| 字段 | 说明 |
|------|------|
| `schema_version` | 当前为 `v2.3.0`。从更早版本升级后首次搜索/索引会触发一次全量重建 |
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
| `sub_queries` | string[] | 分解后的子查询（空列表表示未分解） |
| `strategy` | string | 信号组合策略；当前运行时发出 `"keyword_only"` 或确定性多关键词策略。旧 semantic strategy 值不再由工具生成 |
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

## write_journal

### 端点

```bash
life-index write --data '<json>'
life-index write --data-file '<payload.json>'
python -m tools.write_journal --data '<json>'
```

- `--data` 接受内联 JSON、`@entry.json`（从文件读）与 `-`（stdin）；`--data-file <path>` 从 UTF-8 JSON 文件读取 payload，三者等价
- `write` 支持 `--json` 输出稳定 envelope（`search` / `timeline` 同样支持 `--json`）

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| title | string | ❌ | 自动生成/调用方补齐 | 日志标题（≤20字） |
| content | string | ⚠️ workflow 通常要求 | - | 日志正文（原样保留） |
| date | string | ❌ | today | 日期（ISO 8601: YYYY-MM-DD）；省略时使用本地今天日期并记录 `field_sources.date="auto"`。校验（形状检查）也接受带时间与时区的写法，接受的形状见 `docs/ARCHITECTURE.md` 的*每种类的必需字段*一节 |
| location | string | ❌ | 默认地点兜底 | 结构化地点；trim 后非空即为权威值，仅空白或缺失时使用配置默认地点（未配置则为空，无内置城市默认值） |
| weather | string | ❌ | 自动查询/手动兜底 | 结构化天气；trim 后非空即为权威值，仅空白或缺失且地点非空时按已解析地点自动查询（空地点跳过查询） |
| mood | array | ❌ | [] | 心情标签 |
| people | array | ❌ | [] | 相关人物 |
| topic | array | ❌ | 调用方补齐 | 主题分类（7类之一）；LLM 提炼需显式 opt-in |
| project | string | ❌ | "" | 关联项目 |
| tags | array | ❌ | [] | 标签 |
| summary | string | ❌ | 调用方补齐 | 摘要（≤100字，**Agent生成**）；`abstract` 为向后兼容别名 |
| links | array | ❌ | [] | 相关链接 |
| related_entries | array | ❌ | [] | 关联日志相对路径（如 `Journals/2026/03/xxx.md`） |
| attachments | array | ❌ | [] | 附件列表；输入阶段支持本地路径自动检测，也支持显式对象输入；写入后以 frontmatter `attachments` 作为唯一 SSOT |

> 离线模式：设置 `LIFE_INDEX_NO_NET=1`（自动化测试与本地门禁默认设置它）时，`write` 不发起天气自动查询，`weather_auto_filled` 为 `false`，日志照常 durable 写入（`confirmation.persisted: true`，`weather` 留空），按 Save-First 确认语义展示；未设置该变量时行为完全不变。

### 附件对象格式

#### 输入阶段（调用 `write_journal` 时）

```json
{
  "source_path": "C:/Users/xxx/file.png",
  "description": "附件说明",
  "content_type": "image/png",
  "size": 12345
}
```

或：

```json
{
  "source_url": "https://example.com/file.png",
  "description": "附件说明",
  "content_type": "image/png",
  "size": 12345
}
```

> `content_type` / `size` 在输入阶段均为可选；如果调用方未提供，系统会在本地文件复制或 URL 下载阶段尽力自动推断。

#### 写入后 stored attachment 对象（frontmatter `attachments`）

```json
{
  "filename": "file.png",
  "rel_path": "../../../attachments/2026/03/file.png",
  "description": "附件说明",
  "original_name": "file.png",
  "auto_detected": false,
  "source_url": "https://example.com/file.png",
  "content_type": "image/png",
  "size": 12345
}
```

> 对于本地附件，`source_url` 通常为 `null` / 缺省；对于 legacy journals，读取侧应允许 `content_type` 与 `size` 缺省，并按文件扩展名做兼容推断。

### 附件输入契约说明

- 聊天 / Agent 场景下，Life Index **保留自动从 `content` 中识别本地文件路径** 的能力
- 因此类似下面的输入仍然有效：

```text
/life-index 记日志：今天……
附件路径：C:\Users\me\Desktop\photo.png
```

- 也支持显式 `attachments` 对象输入
- 显式 `attachments` 对象既支持本地文件：`source_path`，也支持远程文件：`source_url`
- 当提供 `source_url` 时，系统会先下载远程文件，再按 Life Index 附件归档流程写入 frontmatter `attachments`
- **不要求**额外魔法词或强制 DSL 语法
- 推荐表达方式是把附件路径单独成段，以提升 Agent 解析稳定性，但这只是推荐，不是强制要求

### 附件存储契约说明

- 新 journal 写入时，附件信息仅写入 frontmatter `attachments`
- 不再自动向正文追加 `## Attachments` / `## 附件` 区块
- 读取侧应兼容：
  - legacy string attachment entries
  - structured attachment objects

### 返回值

```json
{
  "success": true,
  "write_outcome": "success_pending_confirmation",
  "id": "8f14e45fceea167a5a36dedd4bea2543",
  "journal_path": "C:/Users/.../Documents/Life-Index/Journals/2026/03/life-index_2026-03-10_001.md",
  "updated_indices": [],
  "index_status": "complete",
  "side_effects_status": "complete",
  "side_effects": [
    {"name": "attachments", "phase": "pre_commit", "status": "complete", "blocking": true},
    {"name": "journal_stage", "phase": "pre_commit", "status": "complete", "blocking": true},
    {"name": "journal_commit", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "monthly_abstract", "phase": "post_commit", "status": "skipped", "blocking": false, "reason": "legacy_markdown_on_demand"},
    {"name": "legacy_indices", "phase": "post_commit", "status": "skipped", "blocking": false, "reason": "legacy_markdown_on_demand"},
    {"name": "metadata_relations", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "metadata_cache_row", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "fts_row", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "mark_pending", "phase": "post_commit", "status": "skipped", "blocking": false},
    {"name": "index_b", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "entity_candidates", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "confirmation_snapshot", "phase": "post_commit", "status": "complete", "blocking": false}
  ],
  "attachments_processed": [...],
  "attachments_detected_count": 1,
  "attachments_processed_count": 1,
  "attachments_failed_count": 0,
  "index_b_updated": {
    "success": true,
    "updated": true,
    "artifact": "index-b"
  },
  "location_used": "Beijing, China",
  "location_auto_filled": false,
  "weather_used": "Sunny 25°C",
  "weather_auto_filled": true,
  "needs_confirmation": true,
  "confirmation": {
    "location": "Beijing, China",
    "weather": "Sunny 25°C",
    "related_candidates": [],
    "journal_path": "C:/Users/.../Documents/Life-Index/Journals/2026/03/life-index_2026-03-10_001.md",
    "supports_related_entry_approval": true,
    "persisted": true,
    "auto_filled_fields": ["weather"],
    "pending_approval_candidates": false
  },
  "related_candidates": [],
  "new_entities_detected": [],
  "entity_candidates": [
    {
      "text": "示例别名",
      "source": "content",
      "kind": "person",
      "matched_entity_id": "EXAMPLE-PERSON-001",
      "matched_primary_name": "示例人物",
      "suggested_action": "confirm_match",
      "risk_level": "low"
    }
  ],
  "confirmation_message": "日志已保存至：C:/Users/.../Documents/Life-Index/Journals/...",
  "error": null,
  "metrics": {"total_ms": 142.5}
}
```

返回的 `journal_path` 是实际创建文件的权威路径。若分配的文件名被并发写入者占用，
日志顺延到下一个可用序号，绝不替换既有文件；确认载荷与派生索引也使用该实际路径。

**条目 id**：`id` 是本次写入为日志生成的持久条目身份（32 位小写十六进制），存进
该文件自己的 frontmatter；只要 journal 已提交就返回它（含降级的 post-commit 结果，
且就是发布文件里存的那个 id），dry run 返回 `id: null`；调用方的字典永远不会被加上
`id`。`id`、`notes_boundary` 与 `kind` 同为保留键：调用方传入（含伪装拼写）以
`E0001` 拒绝、点名该字段——`kind` 是文件种类的声明，`write` 写出的 journal 永远
不带 `kind` 字段（既不是 `kind: fragment` 的原始碎片，也不是 `kind: digest` 的
day digest）。会成为 frontmatter 键的 payload 键（除 `content` 与 `_` 前缀键外
的全部）遵守与 `edit` 更新键相同的唯一键规则（非空字符串、等于自身 strip、不含换行
或 `:`），违者以 `E0001` 点名拒绝、零写入；发布前还会把最终渲染的日志读回核验：
存储的 `id` 必须就是生成的 id，且渲染结果里**不得出现 `kind` 键**（防伪造的第
二道核验，任一不过即 `E0001`、零写入）。规则（生成、有效性、旧条目由 `migrate`
补 id）见 `docs/ARCHITECTURE.md` 的 *Entry identity* 一节。

### 实体候选返回字段

- `entity_candidates`：write-time candidate layer 输出。来自 frontmatter + 正文中的实体候选匹配；只作为候选，不直接写回 `entity_graph.yaml`
- `entity_candidates[].matched_primary_name`：当 `matched_entity_id` 非空时提供确定性显示名；未匹配时为空字符串，调用方不得从 ID 猜测人名
- `new_entities_detected`：向后兼容字段；语义比 `entity_candidates` 更粗糙，后续调用方应优先消费 `entity_candidates`

### 当前源码校验语义

- `write_journal()` 会在缺少 `date` 时使用本地今天日期；显式传入 `date` 时保持原值
- `prepare_journal_metadata()` 和直接 `write_journal()` 路径都会为自动日期记录 `field_sources.date="auto"`
- `content` 在产品 / workflow 语义上通常应提供，但并非这里定义的同级硬校验项
- `title` / `topic` / `abstract` 更准确地说是 **Agent / Web workflow 负责补齐**，不是 `write_journal()` 当前源码的硬必填
- 新日志文件在所有平台上都是 UTF-8、LF 字节：`content` 里携带的 CRLF 或孤立 CR 统一归一为
  LF，新写入的 journal 不含任何 `\r`。既有文件不做迁移，原样保留

### Structured Input Authority

- Host Agent 必须把自然语言意图翻译成结构化 CLI 参数；GUI 的设备采集值与用户编辑值也必须通过同一组结构化参数传给 Core
- trim 后非空的结构化 `location` / `weather` 是权威值；只有空字符串、纯空白或缺失字段才分别允许配置地点默认值或基于已解析地点的天气查询
- 配置默认地点（优先级 `LIFE_INDEX_DEFAULT_LOCATION` > `config.yaml` 的 `defaults.location`）均未配置时不存在兜底城市：`location` 以空值写入、跳过天气查询、`location_auto_filled` 为 `false`，`prepare_journal_metadata()` 的 `field_sources` 也不标记 `location` 来源；工具没有内置城市默认值
- `location` / `weather` 取 `null` 或纯空白时视同**未提供**：`prepare_journal_metadata()` 绝不把 `str(None)` 当值——`field_sources` 不会出现 `"None"` 值或虚假的 `"user"` 来源；最终地点解析为空时，`field_sources`（在 `write_journal()` 内经副本）也不保留任何过期的 `location` 键，调用方自己的字典不被改动
- Core 不解析正文中的 `地点` / `位置` / `location` / `天气` / `weather` marker 行来覆盖或补充字段；这些行始终作为普通正文逐字保留

### 写入与确认语义（Save-First：保存与确认解耦）

- **保存永远先行且独立成立**：`journal_commit.status == "complete"` 即日志 durable 保存，`confirmation.persisted` 固定为 `true`；任何确认环节都不改变保存状态，调用方对用户永远先表述"已保存"，绝不把保存说成"待确认后才生效"
- **`needs_confirmation` 是条件位，不是常态门槛**：仅当地点/天气被自动补全（`confirmation.auto_filled_fields` 非空）、对应字段缺失/为空，或存在候选关联（`confirmation.pending_approval_candidates: true`）时为 `true`；用户明示地点与天气且无候选关联时为 `false`——本次写入无需任何后续确认回复，调用方干净收尾
- **默认值按 opt-out 处理**：`confirmation.auto_filled_fields` 列出本次未经用户提供的字段（`"location"` / `"weather"`）；展示 `confirmation_message`（内含实际记录值与"无需专门回复确认"措辞）即可，不要求用户回复；用户事后要求修改时走 correction flow
- **候选关联仅 opt-in**：`confirmation.pending_approval_candidates` 为 `true` 时，`related_candidates` 只在用户显式批准后才写回 `related_entries`；沉默绝不视为同意，不得替用户默认批准
- Host Agent / GUI 已提交的非空结构化地点和天气优先级最高；默认地点与自动天气查询只处理对应的缺失字段
- `location_auto_filled` / `weather_auto_filled` 用于解释字段来源；确认环节的决策字段是 `confirmation.auto_filled_fields` / `confirmation.pending_approval_candidates`
- 如果用户要求修正地点/天气，后续应进入 correction flow（`confirm` / `edit` 原地更新已保存日志），而不是把原写入描述为失败
- `confirmation` 是 machine-readable 的确认载荷；`confirmation_message` 是面向人类的展示文本，首行即"日志已正式落盘保存至：..."（Save-First 措辞由工具生成）
- `confirmation.supports_related_entry_approval: true` 表示调用方可在确认阶段直接批准候选 `related_candidates` 并写回 `related_entries`
- `related_candidates[*].rel_path` 是候选日志的稳定关联键；`candidate_id` 是写入响应内的展示/兼容 ID，不应在丢失写入时确认快照后重新计算使用

### 写入结果解读（Agent / Web 调用方）

| 字段 | 值 | 含义 | 调用方行为 |
|:---|:---:|:---|:---|
| `success` | true/false | 日志是否成功写入 | false → 告知用户写入失败 |
| `needs_confirmation` | true/false | 是否还有需要用户知晓/处理的后续事项（自动补全默认值、缺失字段或候选关联）；明示地点+天气且无候选时为 false | false → 干净收尾，无需回复；true → 展示 `confirmation_message`（默认值无需回复、候选关联仅 opt-in），保存状态不变 |
| `index_status` | complete/degraded/not_started | 索引更新状态 | degraded → 告知用户“已保存，但搜索可能暂时找不到” |
| `side_effects_status` | complete/degraded/not_started | 附件/摘要等副作用状态 | degraded → 告知用户“已保存，但部分信息未更新” |
| `side_effects` | array | 唯一执行记录序列；每项含 `name/phase/status/blocking`，失败项另含 `error/recovery_strategy` | 以 `journal_commit` 判断核心日志是否已 durable；只修复失败步骤，不重复写 journal |
| `weather_auto_filled` | true/false | 天气是否自动填充 | true → 在确认信息中标注“自动获取” |
| `attachments_detected_count` | int | 从正文自动检测到的本地附件路径数量 | 向用户反馈检测结果 |
| `attachments_processed_count` | int | 成功归档的附件数量 | 向用户反馈成功归档数量 |
| `attachments_failed_count` | int | 检测到但处理失败的附件数量 | >0 时提示用户检查失败附件 |

`attachments_processed` 保留成功项与失败诊断；journal frontmatter 的 `attachments`
只保存已发布且具有有效 `rel_path` 的成功项，绝不引用缺失字节。附件发布采用原子
create-only 语义；事务不会覆盖同名目标。补偿只删除仍可证明由本事务创建的文件，
staging 清理失败则以具体残留路径报告 `failed`。

**降级状态处理示例**：

```json
{
  "success": true,
  "index_status": "degraded"
}
```

`side_effects[*].status` 只允许 `complete / queued / skipped / failed / compensated`。
`skipped`（如 `mark_pending`）表示本次操作没有入队任何内容；队列里可能仍有更早的条目。
`queued` 只出现在写穿失败的降级路径上（包括索引构建锁被长时间占用、写穿短超时）：
pending queue 已原子落盘，等待搜索 preflight 消费修复，因此 freshness 仍为 degraded。
`compensated` 表示 pre-commit 操作曾发生但已完成补偿，journal 未提交，可在解决原始错误后重试。
`metadata_cache_row/post_commit` 表示该日志的元数据缓存行已在提交后即时 upsert（失败时
`recovery_strategy` 为 `life-index index --rebuild`；下一次搜索的 reconcile 也会自愈该行）。
`fts_row/post_commit` 表示该日志的 FTS 行已在提交后即时写穿——行由提交后的文件经与全量重建
同一条 "file → FTS row" 路径构建（真实 `file_hash`、文件真实 mtime）。文件只读取一次：
行内容、`file_hash` 与 `(mtime, size)` 签名都来自这一次读取；只有读取前后的
`(st_mtime_ns, st_size, st_ino)` 一致时才记录签名，否则行照常写入但不记录签名，下一次扫描
会重新读取该文件。写穿不修改 `index_meta.last_updated`（只有一次完成的 archive scan 才能
推进它），因此正常写入即刻可被全文检索，且 `index_status: complete`。写穿持有索引构建的
同一把 index lock（`docs/ARCHITECTURE.md` §5.7；短超时），因此不会与全量重建交错而丢行；
拿不到锁（典型场景：重建正在进行）同样计为写穿失败，`recovery_strategy` 为
`life-index index`，`mark_pending` 退回 `queued`，由下一次搜索 preflight 或
`life-index index` 修复。
`write --auto-index` 在 journal 已提交时追加 `auto_index/post_commit` 记录，并从完整
记录序列重新投影兼容摘要；未提交 journal 时不会运行 auto-index。
`monthly_abstract` 与 `legacy_indices` 两条记录在默认 `write` 中恒为
`skipped`（`reason: "legacy_markdown_on_demand"`，不带 `error`/`recovery_strategy`）：
人类可读 Markdown 索引（`INDEX.md`、`index_YYYY.md`、`index_YYYY-MM.md`、
`by-topic/*.md`）只在显式 `life-index generate-index` 时生成，`updated_indices` 恒为
`[]`；活跃的派生投影是 SQLite（`metadata_cache_row`/`fts_row`）与 Index B（`index_b`），
`index_b` 失败时同样按上表降级并给出 `life-index index-tree ensure --json`。
Dry-run 记录 `write_preview=complete`，但不伪造 `journal_commit`；其 `index_status` 仍为 `not_started`。

建议调用方表述：

> 日志已保存，但索引更新遇到问题，新日志可能暂时无法被搜索到。

### confirm 子命令

```bash
life-index confirm --journal "Journals/2026/03/life-index_2026-03-10_001.md" --location "Beijing, China" --weather "Sunny 25°C" --approve-related "Journals/2026/03/other.md"
python -m tools.write_journal confirm --journal "Journals/2026/03/life-index_2026-03-10_001.md" --location "Beijing, China" --weather "Sunny 25°C" --approve-related "Journals/2026/03/other.md"
```

- `confirm` 会调用 `apply_confirmation_updates()`
- 可同时修正 `location` / `weather`
- 可通过重复 `--approve-related` 参数批准多个候选关联日志并写回
- 可通过重复 `--approve-related-id` / `--reject-related-id` 传入候选 ID；新调用方应优先传 `--approve-related` / `--reject-related` 的 `rel_path`
- 数字候选 ID 会优先按写入时保存的确认快照解析；旧日志没有快照时，必须传回原始 `candidate_context`，不要用重新 suggest 后的候选列表替代
- 可通过重复 `--reject-related` 参数显式标记拒绝的候选关联日志
- 内部统一委托到 `edit_journal`，不另起一套写入逻辑
- 确认会原地更新指定 canonical journal，不会创建第二篇 canonical journal；既有 `edit_journal` 修订快照与派生索引副作用仍按其契约执行
- 派生步骤失败不会把确认变成失败：`confirm` 继承 `edit` 的降级成功（`success: true`，`write_outcome` / `side_effects` 等字段与修复命令见 *重写的字节保证*）；`confirm_status` 仍只按请求字段是否已写回推导

### confirm 返回值

```json
{
  "success": true,
  "confirm_status": "complete",
  "journal_path": "Journals/2026/03/life-index_2026-03-10_001.md",
  "applied_fields": ["location", "weather", "related_entries"],
  "ignored_fields": [],
  "approved_related_entries": ["Journals/2026/03/other.md"],
  "requested_related_entries": ["Journals/2026/03/other.md"],
  "approved_candidate_ids": [1],
  "rejected_related_entries": ["Journals/2026/03/skip.md"],
  "rejected_candidate_ids": [2],
  "approval_summary": {
    "approved": [
      {
        "candidate_id": 1,
        "rel_path": "Journals/2026/03/other.md",
        "title": "Other"
      }
    ],
    "rejected": [
      {
        "candidate_id": 2,
        "rel_path": "Journals/2026/03/skip.md",
        "title": "Skip"
      }
    ]
  },
  "relation_summary": {
    "source_entry": {
      "rel_path": "Journals/2026/03/life-index_2026-03-10_001.md",
      "related_entries": ["Journals/2026/03/other.md"],
      "backlinked_by": []
    },
    "approved_related_context": [
      {
        "rel_path": "Journals/2026/03/other.md",
        "backlinked_by": ["Journals/2026/03/life-index_2026-03-10_001.md"]
      }
    ]
  },
  "changes": {},
  "error": null
}
```

- `confirm_status`：确认执行语义状态。`complete` = 全部请求字段都已写回；`partial` = 仅部分字段生效；`noop` = 请求已处理但没有实际变化；`failed` = 确认失败
- `applied_fields`：这次确认中实际发生写回的字段
- `ignored_fields`：本次请求里提供了，但最终未发生变化的字段（例如与原值相同）
- `approved_related_entries`：本次真正写回成功的关联日志
- `requested_related_entries`：调用方请求批准写回的关联日志列表
- `approved_candidate_ids`：本次被成功解析并批准的候选 ID；用于兼容和展示，稳定写回结果以 `approved_related_entries` 为准
- `rejected_related_entries`：本次显式拒绝的候选关联日志列表
- `rejected_candidate_ids`：本次被成功解析并拒绝的候选 ID；用于兼容和展示，稳定拒绝结果以 `rejected_related_entries` 为准
- `approval_summary`：为 GUI/service 准备的批准/拒绝摘要；每项都包含 `candidate_id/rel_path/title`
- `relation_summary`：确认完成后的新鲜关联关系摘要，避免调用方再额外跑一次 search 才知道 `related_entries/backlinked_by` 当前状态
- `relation_summary.source_entry.backlinked_by`：有哪些日志当前指向本条日志
- `relation_summary.approved_related_context[*].backlinked_by`：每个本次批准关联日志当前被哪些日志反向链接
- `changes`：来自底层 `edit_journal` 的变更明细，结构类似 `{"location": {"old": "旧值", "new": "新值"}}`
- `error`：失败时为结构化错误对象，格式与 `tools/lib/errors.py` 中的 `LifeIndexError.to_json()` 一致（含 `code/message/details/recovery_strategy/suggestion`）
- 参数命名映射：CLI 使用 `--approve-related` / `--approve-related-id` / `--reject-related` / `--reject-related-id`，schema 使用 `approve_related` / `approve_related_id` / `reject_related` / `reject_related_id`，底层 helper 使用 `approved_related_entries` / `approved_related_candidate_ids` / `rejected_related_entries` / `rejected_related_candidate_ids`

### 附件检测与处理语义

- `attachments_detected_count`：从最终 `content` 中自动检测到的本地附件路径数量
- `attachments_processed_count`：成功归档到 Life Index `attachments/` 目录的附件数量
- `attachments_failed_count`：检测到但处理失败的附件数量
- Agent / Web 成功反馈必须显式消费这些字段，不得把附件处理结果留给模型自行猜测

### 写入成功 / 降级 / 修复语义

- `side_effects` 中 `journal_commit.status == "complete"` 是核心 journal 已 durable saved 的唯一执行事实；`journal_path` 保持为兼容字段
- `needs_confirmation: true` 表示“写入成功，仍有默认值/缺失字段/候选关联需要用户知晓或修正”，**不等于写入失败**；`false` 表示地点与天气均为用户明示且无候选关联，无需任何确认回复
- journal commit 后的索引、摘要、metadata、pending、Index B 或候选池失败，应报告为“已保存，但仍有后续修复或可见性问题”；执行对应 `recovery_strategy`，只修复失败步骤，绝不得重试 journal write 或重复调用 write 创建同一篇日志
- Agent 必须保留这三种区别：
  1. 写入失败
  2. 写入成功，但仍需 confirmation / correction
  3. 写入成功，但 side effects / index visibility 不完整

### write_outcome 值定义

`write_outcome` 是兼容顶层摘要；它与 `index_status`、`side_effects_status` 都由同一 `side_effects` 执行记录序列投影。Agent 可用摘要做分支，但恢复时必须读取失败记录。

| 值 | 含义 | Agent 应做什么 |
|---|---|---|
| `success` | 全部完成 | 告知用户成功 |
| `success_pending_confirmation` | 日志已保存，仍有默认值/缺失字段/候选关联待用户知晓 | 展示 `confirmation_message`；默认值无需回复，候选关联仅 opt-in，保存已完成 |
| `success_degraded` | 日志已保存，但索引/附件等后续操作部分失败 | 告知用户已保存但存在降级，建议后续修复 |
| `failed` | 写入失败 | 查看 `error` 字段的 `recovery_strategy` 决定下一步 |

推导规则（`derive_write_statuses()`）：
1. `journal_commit` 未 `complete` → `success: false`、`failed`、两个状态均 `not_started`
2. durable commit 后任一相关记录为 `failed / queued / compensated` → `success_degraded`（降级真相优先于 confirmation 摘要）
3. 无降级且 `needs_confirmation == true` → `success_pending_confirmation`
4. 以上均否 → `success`

### Tool hard-required vs workflow-required

- `docs/API.md` 描述的是 **tool contract / 运行时硬契约**
- 某些字段（如 `title` / `abstract` / `topic` / `mood` / `tags`）在产品 workflow 中通常应由 Agent 或 Web 层补齐
- 但这不自动等同于 `write_journal()` 当前源码层面的硬校验必填
- 如两者需要同时表述，应优先区分：
  1. **tool hard-required**（工具自身拒绝缺失）
  2. **workflow-required**（调用方在进入工具前应补齐）

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0001 | 必填参数缺失 | ask_user |
| E0203 | content 为空 | ask_user |
| E0204 | 日期格式无效 | ask_user |
| E0205 | 附件复制失败 | continue |
| E0207 | PUBLISH_COLLISION：create-only 发布有界重试后仍冲突；未覆盖任何既有文件。附件补偿失败时 message 明确指出，`details.leftover_attachments` 列出残留路径 | retry |
| E0200 | 其他写入失败。日志硬链接发布被拒时未提交 journal，`details.os_error` 保留原始 OS 错误；附件补偿失败时 message 明确指出，`details.leftover_attachments` 列出残留路径 | fail |
| E0400 | 天气 API 失败 | skip_optional |

---

## fragment

字段与错误码以命令自己的 `--help` 为准（`life-index fragment add --help`、
`life-index fragment note --help`，随程序同一版本下发）；本节是对同一契约的
展开说明。

### 端点

```bash
life-index fragment add --data '<json>'
life-index fragment add --data-file <path>
life-index fragment add --data -            # JSON on stdin
life-index fragment note --data '<json>'
life-index fragment note --data-file <path>
life-index fragment note --data -
python -m tools fragment add --data '<json>'
```

`fragment add` 把用户刚说过的话原样存为一条**碎片**：无标题、无摘要、无解
释、无确认步骤、无网络。返回成功即已落盘、可被 `search` 找到、可用返回的
`rel_path` 通过 `journal get` 读回。`write` 命令及其一切行为保持不变；带标题
与 topic 的既有日志仍走 `write`。

`--data -` 读的是 stdin 的**字节**并按 UTF-8 解码（管线里的 payload 是 UTF-8，
不用控制台代码页）；不是合法 UTF-8 时以 `E0001` 拒绝。`--data @file` / `--data-file`
同样按 UTF-8 读文件。

### 参数

| 名称 | 类型 | 必填 | 规则 |
|------|------|------|------|
| text | string | 是 | 用户原话。行尾统一为 LF、去首尾空白，其余一字不改；trim 后为空则拒绝 |
| expressed_at | string | 否 | ISO 8601 date-time，**必须带 offset**，真实解析（拒绝不存在的日历日期）。省略时用本机当前时区、带 offset、秒精度的时间 |
| date | string | 否 | **显式归档日期**：纯日历日期 `YYYY-MM-DD`（原样存储），或墙钟 date-time `YYYY-MM-DD[T ]HH:MM[:SS]`（可选 offset 只剥掉转墙钟 `YYYY-MM-DDTHH:MM:SS`，**绝不**换算到本机时区），真实日历（拒绝 `2026-02-30`）。它决定 `Journals/YYYY/MM/`、文件名日期、`attachments/YYYY/MM/` 归档与去重窗口；`expressed_at` 保持真实说话时刻不变。省略时与旧版完全一致：取 `expressed_at` 的墙钟 |
| occurred | object | 否 | `{from, to, precision}`；`from`/`to` 为年、`YYYY-MM`、`YYYY-MM-DD` 或完整 date-time（真实日历），`precision` ∈ `year\|month\|day\|time` |
| source | object | 否 | 可选非空字符串 `channel` / `input` / `persona` / `message_id`；空白串按错误拒绝，不当缺失处理 |
| location | string | 否 | 一行文字。**永不施加任何默认值** |
| place | object | 否 | `lat`、`lon`（范围内数字）、`from` ∈ `device\|stated\|carried` 必填；可选 `observed_at`（带 offset 的 date-time）、`carried_from`（来源碎片的非空字符串 id；只校验形状，不检查该碎片是否存在） |
| weather | string | 否 | 一行文字。永不查询 |
| reply_to | array | 否 | 对象列表，每条二选一：`{id}`（非空字符串，可选 `version` 整数或非空字符串、`quote` 字符串）或 `{prompt}`（问题原文，非空字符串；换行允许，行尾统一 LF、去首尾空白，其余原样；可选 `by` 单行非空字符串，标明谁问的）。同时给 `id` 与 `prompt`、两者都不给、`version`/`quote` 配 `prompt`、或 `by` 配 `id` 都按错误拒绝并点名条目；只校验形状，不检查指向的条目是否存在 |
| attachments | array | 否 | `{source_path, description?}` 对象列表；仅本地文件，含 `source_url` 的条目直接拒绝（本命令永不联网）。**不**从 text 中扫描文件路径 |

未知顶层键一律拒绝并点名；`title`、`topic`、`people`、`mood`、`tags`、
`abstract`、`project`、`content` 被拒绝时说明：碎片只存用户本人的原话与事
实。嵌套对象内的未知键同样拒绝并点名。`location` / `weather` 的空白值也按
错误拒绝（事实字段不接受空白）。

### 存储形态（stored form）

frontmatter 固定六字段：`schema_version: 3`、`kind: fragment`、`id`（32 位
小写十六进制，规则见 `docs/ARCHITECTURE.md` 的 *Entry identity* 一节）、`date`
（显式归档 `date` 原样存储；否则 `expressed_at` 自身墙钟时间去掉
offset，**不**换算到本机时区）、`expressed_at`、`ingested_at`；其后仅写调用
方实际提供的可选字段（字段顺序由共享序列化器决定）。正文就是 `text`（LF、
去首尾空白；共享解析器读取正文时会做同样的 strip，因此读回与写入幂等），
无标题行，文件以单个换行符结尾。文件以字节写入：UTF-8、LF、无 BOM，所有
平台一致。月目录与文件名日期取 `date` 的同一日历日。

### 去重（retry without duplicates）

仅当 `source.channel` 与 `source.message_id` 同时存在时生效。**权威是文件本
身，不是 metadata cache**：在 journals 锁内扫描**归档 `date`**（显式 `date`，
否则 `expressed_at` 墙钟）所在月与相邻两个月的
fragment 文件，按 channel + message_id 双相等匹配。仅当 message_id 全部由可证明
序列化时始终原样写出的 ASCII 字母、数字、`.`、`_`、`-` 组成时使用文本预筛；
其他 id 解析窗口内每个可读文件，不会因 YAML 转义而绕过去重：

- 一个匹配且存储正文与新 text 经同样的行尾、首尾空白规范化后相等、`reply_to`
  也相同（省略即无）：返回成功，`deduplicated: true`，携带存储的 `id`、
  `journal_path`、`rel_path`、`expressed_at`、`ingested_at`、存储的 `date`，
  以及 frontmatter 中已存附件的 `rel_path` 列表 `attachments`（与首次写入返回
  一致）与已存附件的 `attachment_exif` 摘要；不写任何
  文件；side effects 描述**本次**调用（`journal_commit: skipped`，reason
  `already stored`）。
- 一个匹配但正文不同，或正文相同而 `reply_to` 不同（含新增、删除或换用另一
  种形式）：错误 `FRAGMENT_KEY_CONFLICT`（E0206），零写入，envelope 的
  `details.existing` 携带已存的 `id` 与 `rel_path`，`details.reason` 为
  `text`（正文不同，缺省）或 `reply_to`。
- 匹配文件缺少非空 `id`：同一错误，message 点名该文件的 `rel_path` 并说明存储文件
  没有 fragment id；零写入，绝不返回空 id 的去重成功。
- 多个匹配：同一错误，逐一列出。
- 窗口内已存在目录无法列举、文件无法读取或不是合法 UTF-8，或未被安全预筛排除的
  文件 frontmatter 不可解析为 mapping：写入照常进行，`dedupe_check: "incomplete"`
  并在 `dedupe_unreadable_count` 给出总数；否则 `"complete"`；未提供 key 时为
  `"not_requested"`。

**窗口契约**：重试的候选日落在已存碎片所在日的一个日历月之内（含相邻月跨
界）时，重试会被识别；更早的重试不被识别，会存为新碎片。

### 事务与附件

取 journals 锁（与 `write` 相同的超时与 `LOCK_TIMEOUT` 锁错误 envelope）。
锁内依次：去重检查 → 分配路径 → staging 附件 → 写临时文件（字节、fsync）→
create-only 发布（`os.link`，目标已存在即顺延序号有界重试，绝不覆盖；文件
系统拒绝硬链接时明确报错，绝不退回 replace）。附件**全有或全无**：任一附
件无法 staging，则零提交、零孤儿附件、零临时文件，错误点名该附件。发布前
的任何失败都不留下日志文件与临时文件。

### 提交后（what is and is not refreshed）

提交后仅在本次调用内尽力写穿**一行 FTS**与**一行 metadata cache**（side
effect 记 `complete` / `queued` / `failed` 与恢复命令，与 `write` 相同），并
**非阻断刷新 Index B**（`.life-index/index-b/`，与 `write` / `edit` /
`digest write` 同一热路径；失败记 `index_b: failed`，恢复命令
`life-index index-tree ensure --json`，绝不使已提交的碎片失败）。
起人类可读 Markdown 索引（月/年/根与 `by-topic/*.md`）不重建：一条
`generated_indexes: skipped` side effect，`reason: "legacy_markdown_on_demand"`
（需要时显式运行 `life-index generate-index`）。以下能力**完全不调用**：地点默认值、天
气、entity 富化、关联候选、确认快照、entity 候选捕获。

### 返回值

```json
{
  "success": true,
  "id": "ad86283d8d39441ab4dce4419307bdde",
  "journal_path": "C:/.../Journals/2026/11/life-index_2026-11-12_001.md",
  "rel_path": "Journals/2026/11/life-index_2026-11-12_001.md",
  "expressed_at": "2026-11-12T15:02:10+01:00",
  "ingested_at": "2026-11-13T23:20:33+01:00",
  "date": "2026-11-12T15:02:10",
  "deduplicated": false,
  "dedupe_check": "complete",
  "attachments": ["../../../attachments/2026/11/photo.jpg"],
  "attachment_exif": [
    {
      "rel_path": "../../../attachments/2026/11/photo.jpg",
      "exif": {
        "capture_time": "2026-09-08T18:45:00+08:00",
        "gps": {"lat": 29.5625, "lon": 106.553333, "altitude": 250.0},
        "camera": "iPhone 15 Pro"
      }
    }
  ],
  "side_effects": [
    {"name": "attachments", "phase": "pre_commit", "status": "complete", "blocking": true},
    {"name": "journal_stage", "phase": "pre_commit", "status": "complete", "blocking": true},
    {"name": "journal_commit", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "metadata_cache_row", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "fts_row", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "mark_pending", "phase": "post_commit", "status": "skipped", "blocking": false},
    {
      "name": "generated_indexes",
      "phase": "post_commit",
      "status": "skipped",
      "blocking": false,
      "reason": "legacy_markdown_on_demand"
    },
    {"name": "index_b", "phase": "post_commit", "status": "complete", "blocking": false}
  ],
  "write_outcome": "success",
  "index_status": "complete",
  "side_effects_status": "complete",
  "error": null,
  "metrics": {"total_ms": 42.5}
}
```

无 `needs_confirmation` 字段（碎片没有确认流程）。去重命中时
`journal_commit: skipped` 使 `derive_write_statuses` 不适用，状态字段直接描
述本次调用：`write_outcome: "success"`、`index_status: "not_started"`、
`side_effects_status: "complete"`。

**新增返回字段**：`date` 是本条碎片的存储归档日期（显式 `date` 的规范化值；
否则 `expressed_at` 的墙钟），与 frontmatter 的 `date` 一致。`attachment_exif`
是每张照片附件的**客观事实摘要**列表（`{rel_path, exif}`），仅当
`attachment inspect` 同款只读探针读到可读 EXIF 且至少有拍摄时间或 GPS 时才
有该附件的条目：`capture_time`（EXIF 自带可信 offset 时附在值后，否则按
naive 存储——绝不猜时区）、`gps`（`lat`/`lon` 六位小数，`altitude` 一位小数
可选）、`camera`（型号优先，缺省厂牌）；没有照片 EXIF 时为 `[]`。照片 GPS
只是该附件的事实，**绝不**升格为碎片的 `place` / `location`；晚间 `digest`
经 `digest prepare` 的 `fragments[].attachments[].exif` 读取同一份事实。

**`--compact`（精简成功回包）**：`life-index fragment add --compact` 在健康
写入（`success: true` 且 `write_outcome: "success"`，含干净去重）时只输出
精简对象：`success` / `id` / `rel_path` / `date` / `expressed_at` /
`ingested_at` / `deduplicated` / `write_outcome` / `index_status` /
`stored_text`（**精确存储原文回显**，宿主可立即确认中文未被转码损伤）/
`attachments`，外加非空时的 `attachment_exif`；`side_effects`、`metrics`、
`events`、`journal_path`、`dedupe_check`、`error` 一律省略。**任何错误或
`success_degraded` 仍输出完整诊断 envelope**（`error`、`side_effects` 与
恢复指引永不隐藏），因此连续批录可以放心每条都带 `--compact`。

**id 与读取语义**：这里返回的 `id` 是碎片的持久身份，供 `reply_to` 与后续
引用使用；`journal get --id <id>` 按它取回碎片（文件移动或改名后仍然有效），
`journal get --path <rel_path>` 也始终可用。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0001 | 输入无效（未知键、字段畸形、空白字段、`source_url` 附件等；错误点名） | ask_user |
| E0100 | payload 文件（`--data-file` 或 `--data @file`）不存在 | ask_user |
| E0205 | 附件无法全部 staging（错误点名附件；零提交） | continue |
| E0206 | FRAGMENT_KEY_CONFLICT：同 channel/message_id 已存不同正文 | ask_user |
| E0207 | PUBLISH_COLLISION：create-only 发布有界重试后仍冲突；未覆盖任何既有文件。附件补偿失败时 message 明确指出，`details.leftover_attachments` 列出残留路径 | retry |
| E0200 | 其他写入失败。日志发布的硬链接被数据目录文件系统拒绝时记 `journal_commit: failed`，message 明确说明 `fragment add` 需要硬链接以无覆盖发布且未提交 fragment，`details.os_error` 保留原始 OS 错误；附件补偿失败时 message 明确指出，`details.leftover_attachments` 列出残留路径；附件发布失败仍记 `attachments` | fail |
| E0005 | journals 锁超时（与 `write` 同一 envelope） | retry |
| E0500 | `path` 或 `based_on[].path` 指向的碎片文件不存在 | ask_user |
| E0208 | 目标或依据与调用方所说的不符：`expect_id` 缺失/多余/不匹配、依据 `id` 不匹配、`quote` 不在该依据的原文中（`details.reason` 指明哪一项） | ask_user |
| E0209 | 目标碎片的 note 区已损坏；绝不在损坏区域后追加 | fail |
| E0202 | 目标 frontmatter 无法无损重写（与 `edit` 同一 envelope、同一组 `details.reason`，含 `no_frontmatter_block`）；提交前读回核验不过也是这个码 | fail |

### fragment note（补记更正）

```bash
life-index fragment note --data '{"path":"Journals/2026/11/life-index_2026-11-12_001.md","expect_id":"<碎片id>","text":"是周二，不是周一","based_on":[{"path":"Journals/2026/11/life-index_2026-11-12_002.md","id":"<依据碎片id或省略>","quote":"他说周一"}],"by":"host-agent"}'
```

用户确认某条碎片里的话说错了（"是周二，不是周一"）时，宿主 agent 用 `fragment
note` 把更正**记在原话旁边**：原话一字节不动，更正以 note 形式追加在文件末尾的
note 区，读者拿到的原文与 note 是两样东西，搜更正后的词也能命中这条碎片。存储形
态（`notes_boundary` frontmatter 键与 note 区语法）只在 `docs/ARCHITECTURE.md`
的*碎片更正 note 存储形态*一节描述；何时该记 note 的操作规则见
`references/FRAGMENT_PLAYBOOK.md`。

| 名称 | 类型 | 必填 | 规则 |
|------|------|------|------|
| path | string | 是 | 被更正碎片的 `rel_path`；必须是数据目录内的 live fragment 文件（现有准入判定），不能是符号链接；不接受 revisions/digest/树外路径 |
| expect_id | string | 目标带 `id` 时必填 | 必须等于目标 frontmatter 的 `id`（即 `journal get` 输出的顶层 `id`，也是 `fragment add` 返回的 `id`）；目标无 `id`（该值为 `null`）时必须省略 |
| text | string | 是 | 用户确认过的更正；与碎片正文同样规范化（LF、去首尾空白），非空；不得包含目标的 `notes_boundary` 值；任何一行不得以 note 开/闭标记前缀（`<!-- life-index:note ` / `<!-- /life-index:note `）开头——同样的字符在行中间是普通文字 |
| based_on | array | 是，非空 | 每项 `{path, id?, quote}`：用户在哪条碎片里确认了更正。`path` 同样必须是 live fragment 且非符号链接；`id` 给出时必须等于该文件 frontmatter 的 `id`（即 `journal get` 输出的顶层 `id`，为 `null` 时省略）；`quote` 必填非空，必须逐字出现在该文件**原文**（LF 归一化）中——note 里的文字不算 |
| by | string | 是 | 非空一行：谁写入了这条 note |
| noted_at | string | 否 | 带 offset 的 ISO 8601 date-time；默认现在（本机时区、秒精度） |

嵌套未知键一律拒绝并点名。每条依据实际存下的是：规范化 `path`、该文件实读的
`id`（或 null）、`quote`、以及该文件原文（`journal get` 返回的 `content`）UTF-8
字节的 sha256。所有规则都在 journals 锁内对每个文件的一次快照执行；写入经
`replace_journal_bytes`，替换前用公共 reader 读回新文件核验（老后缀是新后缀的字节
前缀、frontmatter 区块至多多一行、元数据恰好多出 `notes_boundary`、原文不变、
note 恰好多一条）。不保存 revision：没有任何内容被移除。

**重放**：同样的规范化 `text` + `by` + 同样的依据记录列表（按 path、id、quote 比
较）再次提交时，什么都不写，返回已存 note 的真实字段与 `deduplicated: true`，并
再次刷新派生行（重试可修复此前失败的索引更新）。任何一项不同即另一条 note。

**提交后**：与 `fragment add` 相同，仅尽力写穿该碎片的 FTS 行与 metadata cache 行
（非阻塞 side effect 同款），生成索引不重建（`generated_indexes: skipped`）。

### 返回值

```json
{
  "success": true,
  "note": {
    "id": "e713d900a53e4c52834ca1526e166297",
    "noted_at": "2026-11-14T22:36:59+01:00",
    "by": "host-agent",
    "text": "It was Tuesday, not Monday",
    "based_on": [
      {
        "path": "Journals/2026/11/life-index_2026-11-12_002.md",
        "id": "d561da92d9984b38a8fe534b95d70b96",
        "quote": "he said Monday",
        "sha256": "14463fefa253175517939b00b834cc83ceec9e097454d89370e4f88f605640a4"
      }
    ]
  },
  "journal_path": "C:/.../Journals/2026/11/life-index_2026-11-12_001.md",
  "rel_path": "Journals/2026/11/life-index_2026-11-12_001.md",
  "deduplicated": false,
  "notes_count": 1,
  "side_effects": [
    {"name": "journal_commit", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "metadata_cache_row", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "fts_row", "phase": "post_commit", "status": "complete", "blocking": false},
    {"name": "mark_pending", "phase": "post_commit", "status": "skipped", "blocking": false},
    {"name": "generated_indexes", "phase": "post_commit", "status": "skipped", "blocking": false}
  ],
  "write_outcome": "success",
  "index_status": "complete",
  "side_effects_status": "complete",
  "error": null,
  "metrics": {"total_ms": 18.2}
}
```

**note 如何被读到**：`journal get` / `batch-get` 的 `content` 始终是原文，note 在
独立的 `notes` 数组（`id` / `noted_at` / `by` / `text` / `based_on`）；note 区损坏
时额外给出 `notes_malformed: true` 且 `content` 仍是原文。FTS / L3 / index-tree
content terms / `aggregate` 词条谓词索引原文 + 各 note 的 `text`（note 头、标记、
`by`、id、quote 一律不入）；标签与字数（`journal list`、timeline、生成索引、
metadata cache、on-this-day）只取原文；`fragment add` 去重只比较原文；entity 候
选、`verify` 附件扫描、maintenance 链接审计只扫原文；`search --read-top` 的
`full_content` 是原文、`notes` 与 `journal get` 相同；`backup` 保持字节复制不变。

---

## brief

字段与错误码以命令自己的 `--help` 为准（`life-index brief --help`）；本节是对
同一契约的展开说明。

```bash
life-index brief                          # session 视图（默认）
life-index brief --view day --date 2026-12-20
life-index brief --json                   # --json 为兼容 no-op（本命令只输出 JSON）
python -m tools brief --view day
```

`brief` 一次给出**纯确定性事实**的会话/当日简报快照（`schema_version` 为
`brief.v1`）：宿主 agent 用它做会话开场或当日概览；调度、沉默节律、建议动作
等一切判断属于 Host Agent，本命令**绝不输出**任何策略字段
（`should_knock` / `silence_cadence_hit` / `sunday_sweep` /
`recommended_action` 均不存在）。

**严格物理只读**：无锁、零写入、零目录创建、零派生索引刷新、零子进程——在
不存在的 `LIFE_INDEX_DATA_DIR` 上运行 `brief` 后该目录仍然不存在。

### 参数

| Flag | 说明 |
|---|---|
| `--view session\|day` | 默认 `session`（常设文档会话快照）；`day` 为完整当日事实包 |
| `--date YYYY-MM-DD` | 锚定日期；缺省为本地墙钟今天；非真实日历日返回 `E0001`、exit 1 |
| `--json` | 兼容 no-op；输出恒为单个 JSON 对象，`success: true` exit 0、`success: false` exit 1 |

### 输出结构（`brief.v1`）

公共字段：`success`、`command`（`"brief"`）、`schema_version`、`view`、
`as_of`（本地时间 ISO）、`date`（锚定日）、`timezone`（`±HH:MM`）、
`steward`（`steward show --view session` 的完整 payload，仅去掉外层
`success`）、`user_profile`（同上）。两路读取之一失败时返回结构化错误
envelope（`success: false`，error 携带底层失败），绝不静默吞掉。

`--view day` 额外携带：

- **`calendar`**：`date` / `yesterday` / `weekday`（ISO 1=周一..7=周日）/
  `weekday_name`（英文星期名）/ `is_sunday` —— 纯日历事实。
- **`standing_ages`**：从 `steward.items` 的 `open` / `watch` 段与
  `user_profile.items` 的 `focus` 段逐条给出
  `{id, text, date, age_days, source_kind}`；`age_days = 锚定日 − 条目日期`
  （按天），条目无合法 `YYYY-MM-DD` 日期时 `date` 与 `age_days` 均为 `null`。
- **`digest_status`**：复用只读的 `digest pending` 扫描——
  `today` / `yesterday` 各给 `{date, pending, stale, has_digest,
  digest_revision, fragment_count}`（`has_digest`/`digest_revision` 来自该日
  canonical `digest_YYYY-MM-DD.md` 的只读读取，`fragment_count` 为当日原始
  碎片数）；`backlog_pending_count` 为准确的全库待写天数，
  `backlog_pending_dates` 只回列其中**严格早于昨天**的日期（降序、最多 20 条
  预览）；`stale_dates` 为全部过期整理稿日期（降序）；`scan_complete: false`
  时如实给出 `scan_problems` / `unreadable_paths`，绝不把读不到的日期当作
  空日期。
- **`recent_7_days`**：精确的 `[锚定日−6 .. 锚定日]` 日历窗口，自动跨月/跨年
  （如 `2026-01-03` 同时扫 `Journals/2025/12/` 与 `Journals/2026/01/`）；
  只读扫描涉及的 1–2 个月目录，**不依赖 Index B 新鲜度、不写任何东西**；
  同时计入碎片（`entry_kind: "fragment"`）、结构化日志（`"journal"`）与当日
  已归档日整理稿（`"digest"`）；`entries` 按 `(date, rel_path)` 升序，每条含
  `date` / `rel_path` / `entry_kind` / `title` / `display_label` / `topic` /
  `mood` / `tags`；`months_scanned` 列出实际扫过的月份。
- **`archive_activity`**：`last_entry_date`（`YYYY-MM-DD` | `null`）与
  `days_since_last_journal`（int | `null`）锚定到 `--date`——**严格晚于锚定
  日的条目一律忽略**，历史日期查询保持确定性；扫描不完整且锚定日当天没有
  读到条目时 `days_since_last_journal` 如实为 `null`（不拿残缺扫描冒充天数）。
- **`on_this_day`**：直接调用纯读取的 on-this-day reader
  （`years_back=10`、`limit=5`），返回 `{total, matches}`。

### 拒绝（exit 1，单个 JSON envelope）

| 码 | 条件 |
|---|---|
| E0001 | `--view` 不是 `session` / `day`，或 `--date` 不是 `YYYY-MM-DD` 形式的真实日历日 |

---

## digest

字段与错误码以命令自己的 `--help` 为准（`life-index digest pending --help` /
`prepare` / `write` / `show`，随程序同一版本下发）；本节是对同一契约的展开说明。

### 端点

```bash
life-index digest pending [--range A..B]
life-index digest prepare --date YYYY-MM-DD
life-index digest write --data '<json>'
life-index digest write --data-file <path>
life-index digest write --data -            # JSON on stdin
life-index digest write --data @file        # '@' 前缀，与 fragment 相同的加载器
life-index digest show --date YYYY-MM-DD [--revision N]
life-index digest show --id <32 lowercase hex> [--revision N]
life-index digest link --date YYYY-MM-DD [--add PATH ...] [--remove PATH ...] [--expected-revision N] [--expected-file-sha256 SHA]
life-index digest candidates (--date YYYY-MM-DD | --data '<json>' | --data-file <path> | --all-missing) [--limit N]
python -m tools digest prepare --date 2026-03-07
```

一条 **day digest** 是 Host-Agent 为某个“归属日”撰写的叙事稿：正文是 Markdown，
其中用块引用逐字引用当天碎片的原话；frontmatter 记录它写自哪些碎片字节，并可选地
携带 9 个**宿主署名的日级描述字段**（`title`/`abstract`/`location`/`weather`/
`project`/`topic`/`mood`/`tags`/`people`，平铺顶层键，形状规则见 `digest write`
一节与 `docs/ARCHITECTURE.md`）。存储
形态、引用语法、归属规则与“读时判定过期”的规则只由 `docs/ARCHITECTURE.md` 描述
（*Day attribution and ordering*、*Digest stored form*、*Digest quote grammar*、
*Digest staleness on read*、*每种类的必需字段*），本节只写命令契约。

六个子命令都只在 stdout 打印**一个** JSON 对象并以 `0`（成功）/`1`（拒绝）退出；
成功 envelope 与错误 envelope 都带 `schema_version: "m16.digest.v1"`。控制台编码
无法表示输出内容时（例如 Windows 的 GBK 无法表示 `〔` `〕` 或中文正文），
JSON 以 `ensure_ascii=True` 重新序列化，stdout 因此始终可直接解析。

`prepare` / `show` / `pending` / `candidates` 都是**只读**命令：不取锁、不写文件、不创建任何目录或 SQLite 文件。

`digest write --data -` 读的是 stdin 的**字节**并按 UTF-8 解码（管线里的 payload 是
UTF-8，不用控制台代码页）；不是合法 UTF-8 时以 `E0001` 拒绝，绝不按 GBK 猜。

### `digest pending`

archive 级工作清单：哪些天还没有 digest（`pending`）、哪些 digest 已经不是那一天
现在的样子（`stale`）、哪些碎片被放错了月份目录（`misfiled`）。一次全档遍历，顺序
确定（按日升序）。

| 名称 | 类型 | 必填 | 规则 |
|------|------|------|------|
| --range | string | 否 | `A..B`，两个**含端点**的日历日（`YYYY-MM-DD..YYYY-MM-DD`，A ≤ B）；省略即全档。只过滤输出里的日，扫描始终是全档 |

```json
{
  "success": true,
  "schema_version": "m16.digest.v1",
  "day_boundary": "00:00",
  "current_day": "2026-03-08",
  "range": null,
  "scan": {
    "complete": true,
    "unreadable_paths": [],
    "problems": [],
    "fragment_files_seen": 214,
    "digest_files_seen": 9
  },
  "pending": [
    {"date": "2026-03-07", "fragment_count": 2, "raw_fragment_count": 1, "writable": true, "problems": []}
  ],
  "pending_count": 1,
  "stale": [
    {"date": "2026-03-05", "id": "9f8e7d6c5b4a39281706f5e4d3c2b1a0", "revision": 1,
     "rel_path": "Journals/2026/03/digest_2026-03-05.md",
     "reasons": [{"kind": "missing", "path": "Journals/2026/03/life-index_2026-03-05_001.md",
                  "expected": "3f2a..."}],
     "problems": []}
  ],
  "stale_count": 1,
  "misfiled": [
    {"path": "Journals/2025/12/life-index_2026-03-07_001.md",
     "attributed_day": "2026-03-07", "folder_month": "2025/12",
     "covered_by_legacy_digest": null}
  ],
  "misfiled_count": 1,
  "digest_problems": [],
  "digest_problem_count": 0,
  "up_to_date_count": 7,
  "error": null
}
```

- `pending` — 该日没有 digest 文件、且至少有一条**未覆盖的新形态原始碎片**
  （`is_new_form_fragment`：文件名判定为 fragment、frontmatter `kind: fragment`、
  非空 `id`）。只含结构化 `write` journal（0 条原始碎片）的日**不进** pending——
  对它显式 `digest prepare --date <D>` / `digest write` 仍然可用。某条原始碎片已被
  一个**有效且位置正确**的遗留非 `"00:00"` digest 覆盖时，不在 `"00:00"` 归属日上
  重复触发；覆盖是**严格**判定：该 digest 存储的 `inputs` 必须以 **path 和 id
  一起**点名这条碎片，且把这条碎片按该 digest 自己存储的日界重新归属后仍落在
  该 digest 的归属日（并处于其目录窗口内）。例如遗留 `digest_2026-03-31`
  （`"04:00"`）覆盖了 `2026-04-01T02:00:00+08:00` 的碎片，则 `2026-04-01` 不因此
  进 pending；但这条碎片后来被改到 `08:00` 或换了 id，就**不再**被覆盖——
  `2026-04-01` 会重新出现在 pending 里。
  `fragment_count` 是该日 `snapshot.inputs` 的全部条目数（`prepare` 会读到的）；
  `raw_fragment_count` 是其中原始碎片的条数；`writable` 为 `problems == []`
  （问题的形状与 `prepare` 的 `problems` 相同，含该日窗口目录里读不出、无法归属
  的候选文件）；不可写的日仍然列出，因为宿主 agent 需要知道它被卡住。`writable`
  与同一日的 `digest prepare` 的 `snapshot.complete` 一致——两边用同一个窗口规则
  与同一个问题构造函数。
- `stale` — 有可读 digest、且与那一天**现在**（按**该 digest 自己存储的**
  `day_boundary` 重扫）的样子不一致的日；`reasons` 的 `kind` 与 `digest write`
  的 `E0901` 差异完全相同（见 `docs/ARCHITECTURE.md` 的 *Digest staleness on
  read*）。碎片全被删掉的 digest 仍在这里（`missing`），不会被删除或重指向。
  遗留非 `"00:00"` digest 按自己的日界评估，绝不因配置退役而假性出现
  `day_boundary_changed` / `source_missing`。`problems` 与 `pending` 的
  `problems` 同形：该日扫描不完整时它非空而 `reasons` 可以为空——那样的日不算
  `up_to_date`。
- `misfiled` — 碎片归属日自己的窗口目录（自然日 `"00:00"` 下是归属日自己月份的
  单个目录）不是它**物理所在**的目录（按 journals 树内的**完整相对路径**计：只有
  `Journals/YYYY/MM/<文件>` 是 canonical 键，月份目录里的嵌套子目录
  `Journals/2026/04/import/`、前缀目录 `Journals/import/2026/04/`、以及直接放在
  `Journals/` 下的文件都不算该日的目录），因此 `prepare` / `write`
  的窗口扫描看不到它。**这样的碎片只出现在这里**：它不进任何一天的 `pending` /
  `stale` / `up_to_date_count`，否则那天会永远“过期”却无法重写。每项的
  `covered_by_legacy_digest` 区分两种情形：`null`（真放错）或一个对象
  `{"date", "day_boundary", "rel_path"}`（被遗留非 `"00:00"` digest 的跨月窗口
  按 path+id+重新归属的同一严格规则合法覆盖）。只报告，不移动任何文件。
- `digest_problems` — 该日的 digest 文件读不成 day digest（问题 `kind` 与 `E0905`
  相同），或该日的 day digest **放错位置 / 一天多份**：`misplaced_digest`
  （`digest_YYYY-MM-DD.md` 不在它的 canonical `Journals/YYYY/MM/` 目录；`paths`
  列出放错的文件，`expected` 给出 canonical 位置）与 `duplicate_day_digest`
  （同一天有多个 `digest_YYYY-MM-DD.md`；`paths` 列出全部，绝不静默取舍）。
  文件名日期**不是真实日历日**的 `digest_YYYY-MM-DD.md`（如
  `digest_2026-02-30.md`）无法归属到任何一天，也在这里单独报告：
  `{"date": "<文件名日期>", "path", "problems": [{"kind":
  "invalid_digest_filename_date", "path", "filename_date"}]}`，扫描继续其余各日，
  绝不抛错。这些日既不算 `pending` 也不算 `stale`，因为这里无法判断它们。
- `current_day` — 按自然日界 `"00:00"` 把“现在”归到的日。当前日与其他日**完全
  一样**地报告；什么时候适合写是宿主 agent 的判断，工具不添加“还太早”规则。
- `scan.complete` 为 `false` 时答案明确不完整：`unreadable_paths` 点名列不出/读不出的
  路径；`problems`（**全档范围**，不受 `--range` 限制）点名其余被上面的日清单漏掉的
  文件——`kind: unattributable`（读得出但归属不到任何一天）；`kind:
  raw_fragment_invalid_id`（frontmatter 声明 `kind: fragment` 而 `id` 缺失、空白或
  畸形，因此不算原始碎片；`reason` 为 `missing` / `malformed`，这样的日绝不因
  `pending: []` 而被悄悄略过）；`kind: orphaned_by_legacy_boundary`（一条原始碎片按
  自然日归属到 D，D 自己的有效 digest 用遗留日界且不含它，又没有任何其他有效
  digest 的评估窗口覆盖它——`date` 是归属日，`legacy_digest_date` 点名遮蔽它的那份
  digest）。日清单仍包含可读的部分。

拒绝：`--range` 形状/顺序非法 → `E0001`（`details.field = "range"`）。`pending`
从不因为某天被卡住或某个 digest 过期而拒绝。

### `digest prepare`

只读。返回的 `snapshot` 就是随后的 `digest write` **可以原样回传**的前置条件对象；
`fragments` 是写正文用的阅读材料。两者顺序一致。

这一天按**自然日界 `"00:00"`** 扫描；该日已有有效存储 digest 时，改按**那个
digest 自己存储的 `day_boundary`** 扫描（响应的 `day_boundary` 与
`snapshot.day_boundary` 即实际所用值），因此对遗留 digest 的重写回传的正是它
需要的前置条件。这一天的碎片是**直接**放在它月份目录里的碎片：嵌套子目录
（如 `Journals/2026/04/import/`）里的碎片不进 `fragments`，由 `digest pending`
作为 `misfiled` 报告——两条命令对"这一天有什么"完全一致。

| 名称 | 类型 | 必填 | 规则 |
|------|------|------|------|
| --date | string | 是 | `YYYY-MM-DD`，真实日历日期；其他形状或不存在日期 → `E0001`（`details.field = "date"`） |

```json
{
  "success": true,
  "schema_version": "m16.digest.v1",
  "date": "2026-03-07",
  "day_boundary": "00:00",
  "snapshot": {
    "complete": true,
    "day_boundary": "00:00",
    "inputs": [
      {
        "id": "5bad8594aa11bb22cc33dd44ee55ff66",
        "path": "Journals/2026/03/life-index_2026-03-07_001.md",
        "sha256": "123e85bd3f9dedf3ff7b39cbff2aef0558d761f4ebeb226251fe6b580e41344c"
      }
    ],
    "existing": null
  },
  "fragments": [
    {
      "id": "5bad8594aa11bb22cc33dd44ee55ff66",
      "path": "Journals/2026/03/life-index_2026-03-07_001.md",
      "sha256": "123e85bd3f9dedf3ff7b39cbff2aef0558d761f4ebeb226251fe6b580e41344c",
      "date": "2026-03-07T09:15:00",
      "expressed_at": "2026-03-07T09:15:00+08:00",
      "instant_utc": "2026-03-07T01:15:00Z",
      "attribution": {
        "rule": "expressed_at",
        "instant_source": "offset",
        "has_offset": true,
        "wall_clock": "2026-03-07T09:15:00",
        "file_date": "2026-03-07",
        "folder_month": "2026/03"
      },
      "location": "Chongqing, China",
      "place": null,
      "weather": null,
      "attachments": [
        {
          "filename": "photo.jpg",
          "rel_path": "../../../attachments/2026/03/photo.jpg",
          "description": "晚饭",
          "exif": {
            "capture_time": "2026-09-08T18:45:00+08:00",
            "gps": {"lat": 29.5625, "lon": 106.553333, "altitude": 250.0},
            "camera": "iPhone 15 Pro"
          }
        }
      ],
      "text": "The meeting moved to Tuesday.\nI told them I would bring the notes.",
      "notes": [],
      "reply_to": null
    }
  ],
  "problems": [],
  "inputs_total": 1,
  "existing": null,
  "scan": {"complete": true, "unreadable_paths": []},
  "error": null
}
```

- `snapshot` — **原样回传**即可写：键恰好 `complete`、`day_boundary`、`inputs`
  （每项恰好 `{id, path, sha256}`）、`existing`（`{id, revision, file_sha256}` 或
  `null`）。`existing` 只在既有文件是可读 day digest 时才给值：既有文件本身有问题时
  它在这里是 `null`（`write` 会自己读该文件并报 `E0905`），而下面的顶层 `existing`
  仍带着问题细节。`day_boundary` 是本次扫描实际用的日界（无既有 digest 恒为
  `"00:00"`；有则为其存储值）。
- `fragments` — 每个归属该日的碎片一项，顺序见 `docs/ARCHITECTURE.md`
  （*Day attribution and ordering*）。每个文件只读一次；`sha256` 就是**那次读到的
  字节**的 sha256，因此 prepare 之后给碎片加一条 note 会改变它。
- `text` 是碎片的原文（note 区已剔除），`notes` 是解析出的 note 列表，`reply_to`
  按存储原样返回。`location` / `place` / `weather` 是碎片**存储的事实字段**，按
  存储原样返回（缺失为 `null`，绝不猜测）：解释仍由宿主 agent 在 digest 正文里
  做。`attachments` 是该碎片存储的附件条目原样列表（无附件为 `[]`）：每条含
  `filename` / `rel_path` / `description`，照片附件另带存储时的 `exif` 事实
  （`capture_time`、`gps`、`camera`，与 `fragment add` 存入的
  `attachment_exif` 同一份）——撰写日级地点提案时把它当作**该附件的客观拍摄
  事实**，绝不升格为碎片自身的 `place`。`snapshot.inputs` 仍然严格是
  `{id, path, sha256}`，不含这些字段。
- `attribution.rule` ∈ `expressed_at | date_time | date_plus_time | date_only |
  filename_date`；显式归档 `date` 与 `expressed_at` 的日历日不同时（历史补录），
  `date` 规则胜出（见 `docs/ARCHITECTURE.md` §4.10 规则 0）；同日时保持
  `expressed_at` 规则不变。`attribution.folder_month` 是该碎片**物理所在**的目录
  键——按
  journals 树内的完整相对路径计，只有 `Journals/YYYY/MM/<文件>` 给出 canonical
  `YYYY/MM`，其他任何深度给出完整父目录路径（`import/2026/04`、`2026/04/import`），
  用于看出“碎片文件夹与归属日的目录对不上”的情形（`pending` 的
  `misfiled` 用的是同一份信息）。
- `existing`（顶层）— 该日已有 digest 时为当前修订的身份、正文、存储的 9 个可选
  描述字段与结构问题，否则 `null`。它只是**信息**，本身不是前置条件；`revisions_available`
  含当前修订；`day_boundary` 是该 digest 存储的日界（有结构问题时为 `null`）；
  `descriptive` 是该 digest **存储的描述元数据**（`title`/`abstract`/`location`/
  `weather`/`project`/`topic`/`mood`/`tags`/`people` 中出现的键，按存储原样返回，
  未存的键省略，没有任何描述字段时为 `{}`）——只改正文的重写从这里取回已有元数据，
  不要把它静默丢掉。该日存在**放错
  位置或重复**的 day digest 时 `existing` **绝不为 `null`**：其 `problems` 载有
  `misplaced_digest` / `duplicate_day_digest` 问题（与该日文件自身的结构问题并列，
  形状同 `pending` 的 `digest_problems[].problems`）——日上有 digest 文件这件事
  本身就不可装作没有。同样地，**该日 digest 文件的冲突扫描无法完整列举归档**时
  （有目录读不出），`existing` 也绝不为 `null`：`problems` 载有
  `{"kind": "conflict_scan_incomplete", "unreadable_paths": [...]}`——放错的 digest
  可能正藏在读不出的目录后面，读不出就当作"该日没有 digest"是错的。
- `snapshot.complete`（=`problems == []`）为 `false` 时 `digest write` 不会写入；
  `scan.complete` 为 `false` 表示当天的窗口目录或该日 digest 文件的冲突扫描无法
  完整列举（后者以 `problems` 里的 `conflict_scan_incomplete` 点名），`scan.problems`
  点名读得出但无法归属的候选文件（`kind` 为 `unattributable`，同时是这一天的
  `problems`）。`scan.unreadable_paths` 是两次 walk（当日碎片窗口与 digest 冲突扫描）
  读不出路径的去重并集。
- 顶层 `problems` — 该日快照的碎片问题，**外加**该日 day digest 的放错/重复问题
  （`misplaced_digest` / `duplicate_day_digest`，同 `existing.problems` 中的形状）
  与冲突扫描不完整问题（`conflict_scan_incomplete`）：只要该日的 digest 文件彼此
  冲突、或冲突扫描无法确认归档全貌，这一天就不会被报告成"干净可写"。
- `problems` 的形状与 `kind` 见 `docs/ARCHITECTURE.md`（*Digest snapshot problems*）。

### `digest write`

#### 请求

| 字段 | 类型 | 必填 | 规则 |
|------|------|------|------|
| date | string | 是 | `YYYY-MM-DD`，真实日历日期 |
| body | string | 是 | 自由 Markdown。行尾归一为 LF、去首尾空白后必须非空（否则 `E0001`）；其余一字不改 |
| title | string | 否* | 单行非空字符串（归一 LF、去首尾空白后必须非空、不得含换行），否则 `E0001`。宿主署名的日级描述字段，原样存入 frontmatter |
| abstract | string | 否* | 同 `title` |
| location | string | 否* | 同 `title`（列表按 `E0001` 拒绝） |
| weather | string | 否* | 同 `title` |
| project | string | 否* | 同 `title` |
| topic | string \| string[] | 否* | 单个合法 topic 字符串或非空字符串列表（二选一）；**每项都必须属于 topic 词表**（`work`/`learn`/`health`/`relation`/`think`/`create`/`life`），否则 `E0001`。请求期归一为 `list[str]`（保序），请求、重放比较与存储 YAML 三者形状一致 |
| mood | string[] | 否* | 非空列表，每项是单行非空字符串。**裸字符串按 `E0001` 拒绝**（绝不当作单项列表接受——共享序列化器会把存储的字符串按逗号拆开，重放比较会因此漂移） |
| tags | string[] | 否* | 同 `mood` |
| people | string[] | 否* | 同 `mood` |
| written_by | object | 否；带任一描述字段时必填 | `persona` / `harness` / `model` 中 1–3 个键，每个是非空单行字符串（禁止换行）；其他键按错误点名；省略则**不写该字段**。值自报，除形状外不再校验 |
| snapshot | object | 是 | 来自 `digest prepare`，且**恰好**这四个键：`complete`、`day_boundary`、`inputs`、`existing` |
| snapshot.complete | bool | 是 | 必须为 `true`（否则 `E0001`，`details.reason = "incomplete_snapshot"`，要求重新 prepare） |
| snapshot.day_boundary | string | 是 | `HH:MM`；必须等于写入时实际评估当天所用的日界（无既有 digest 恒为 `"00:00"`；有则为其存储值——即 `digest prepare` 回报的值），否则 `E0901`（`day_boundary_changed`） |
| snapshot.inputs | array | 是 | `[{id, path, sha256}]`，无其他键；`id` 为 32 位小写十六进制，`path` 是 `Journals/YYYY/MM/life-index_YYYY-MM-DD_NNN.md` 形状的 `rel_path`，`sha256` 为 64 位小写十六进制；重复 `path` → `E0001`。空数组形状合法但写入时以 `E0001`（`details.reason = "empty_inputs"`）拒绝：一条 day digest 至少要有一个碎片 |
| snapshot.existing | object \| null | 是 | 该日在 prepare 时已有 digest 时为 `{id, revision, file_sha256}`，否则 `null` |

\* 九个描述字段（`title`/`abstract`/`location`/`weather`/`project`/`topic`/`mood`/
`tags`/`people`）是宿主署名的日级描述元数据（CHARTER §1.10 C1 范围说明，修订 19）：
**任意一个出现时 `written_by` 必须同时提供且有效**，否则 `E0001`
（`details.reason = "descriptive_fields_require_written_by"`，
`details.descriptive_fields` 列出出现的字段）。它们按**平铺顶层键**原样写入
frontmatter，写请求对这些字段是**全量替换**：重写时省略某个描述字段即从新修订中
移除它，给出新值即替换（旧修订的原字节保存在 `.revisions/`，
`digest show --revision N` 可读回）。Core 只校验形状、原样存读，绝不推断或修改这些
解释。`digest write --help` 的 payload 字段表与上表同源（同一
`DIGEST_WRITE_FIELDS`，新增字段自动出现在 help 里）。

以下顶层键由工具写入，调用方给了就按 `E0001` 拒绝并点名（`details.reason =
"reserved"`）：`id`、`revision`、`kind`、`level`、`schema_version`、`inputs`、
`written_at`；`written_by` 内的 `note` 同理。其他未知顶层键按 `E0001` 点名。

#### 顺序（normative）

读既存 digest 的一切动作都在 **journals 锁内**完成：校验 payload 形状 → 取锁
（超时 `E0005`） → **一次性**读取既存 digest 文件（不是可读 day digest 则
`E0905`） → **该日 digest 放错/重复检查**（`misplaced_digest` /
`duplicate_day_digest` 则 `E0905`，先于重放判定——日状态不可判定时连幂等重放也
拒绝，绝不为一个日生成或移动第二份 digest 文件） → **该日 digest 冲突扫描完整性
检查**（有目录读不出、冲突扫描无法确认归档全貌时，先于重放判定以 `E0900`
拒绝，`problems` 载 `conflict_scan_incomplete` 与 `unreadable_paths`——读不出就
当作该日可写，等目录恢复可读时会造出重复的 day digest） → 以实际评估日界（无既有
digest 恒为
`"00:00"`；有则为其存储的
`day_boundary`）做重放判定 → 前置条件 → 重新扫描当天并与回传快照比较 → 引用检查
→ 渲染并自检 → 发布。锁外做的检查不能证明锁内替换掉的是什么，因此重放也要取锁
（代价很小）。

#### 幂等（重放）

只有当**当前文件**逐项满足下列全部条件时，这次请求才算“已存过的同一请求”：
`file.date` 相同；`inputs` 的 `(path, id, sha256)` 集合相同；`file.day_boundary`
= 本次写入实际评估用的日界 = `snapshot.day_boundary`（首写为 `"00:00"`；重写为
既有 digest 的存储值，因此遗留 digest 的幂等重放永远成立）；`written_by` 相同
（都省略也算相同）；**9 个描述字段逐键相同**（都省略也算相同；请求侧按归一化后的
形状比较——`topic` 已是 `list[str]`——因此只改 `mood`/`title`/`tags`/`topic` 等
任一描述字段的请求**绝不是重放**，而是一次新的修订）；读取器给出的正文等于归一化后的
`body`；`file.revision` 在
`snapshot.existing = null` 时为 `1`、否则为 `existing.revision + 1`；且
`existing` 为 `null` 或 `file.id = existing.id`。匹配时**零写入**，返回成功
envelope 并置 `deduplicated: true`（`written_at`、`file_sha256` 与 payload 的
`inputs` 顺序不参与比较）。任一条件不成立就是一个新请求，走全部拒绝路径。

#### 返回值

```json
{
  "success": true,
  "schema_version": "m16.digest.v1",
  "date": "2026-03-07",
  "id": "0123456789abcdef0123456789abcdef",
  "revision": 2,
  "revision_rel_path": "Journals/2026/03/.revisions/digest_2026-03-07.rev1.md",
  "rel_path": "Journals/2026/03/digest_2026-03-07.md",
  "path": "C:/.../Journals/2026/03/digest_2026-03-07.md",
  "file_sha256": "9a1c...",
  "day_boundary": "00:00",
  "written_at": "2026-03-08T10:04:51+08:00",
  "written_by": {"persona": "host-agent", "harness": "example-harness", "model": "example-model"},
  "inputs": [
    {
      "id": "5bad8594aa11bb22cc33dd44ee55ff66",
      "path": "Journals/2026/03/life-index_2026-03-07_001.md",
      "sha256": "123e85bd3f9dedf3ff7b39cbff2aef0558d761f4ebeb226251fe6b580e41344c"
    }
  ],
  "inputs_total": 1,
  "quoted_ids": ["5bad8594aa11bb22cc33dd44ee55ff66"],
  "fragments_not_quoted": [],
  "unchecked_blockquotes": [{"body_line": 8}],
  "unchecked_markers": [{"body_line": 12, "marker": "5bad8594"}],
  "deduplicated": false,
  "side_effects": [
    {"name": "revision_publish", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "journal_commit", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "search_index", "phase": "post_commit", "status": "skipped", "blocking": false,
     "reason": "a digest is never indexed in search, metadata cache, or entity candidates"},
    {"name": "legacy_indices", "phase": "post_commit", "status": "skipped", "blocking": false,
     "reason": "legacy_markdown_on_demand"},
    {"name": "index_b", "phase": "post_commit", "status": "complete", "blocking": false}
  ],
  "write_outcome": "success",
  "index_status": "complete",
  "side_effects_status": "complete",
  "error": null,
  "metrics": {"total_ms": 31.7}
}
```

- 首次写入：`revision` 为 `1`、`revision_rel_path` 为 `null`、
  `revision_publish` 记 `skipped`（`reason`：first write has no previous revision）。
- 重写：上一修订的**原字节**先以 create-only 方式落入
  `Journals/<Y>/<M>/.revisions/digest_<D>.rev<N>.md`，再原子替换正文文件。
- 重放：`deduplicated: true`，`revision_publish` 与 `journal_commit` 均为
  `skipped`（`reason`：already stored），磁盘一字节不动。
- `quoted_ids` 是至少被一条引用声明过的碎片 id（按日序去重）；`fragments_not_quoted`
  是没有任何引用声明的当日碎片（仅信息，永不构成拒绝）。
- `unchecked_blockquotes` 列出**没有**被读成引用的块引用块（`body_line` 是该块第
  一行的 1 基行号）：括号里不是正好 8–32 位小写十六进制的块就是普通 Markdown，
  不检查、不拒绝，只在这里告知作者。
- `unchecked_markers` 列出**合法但不在声明位置**的标记（`body_line`、`marker`）：一条
  非围栏行以合法标记结尾、又不是某个已识别声明的最后一行，且读者不会把它看成引用
  （普通正文里的标记，例如指路用的引用）——接受，但不检查，因此在这里告知作者。
  读者会看成引用的位置（列表项里的块引用、续行）不是这条路径，而是 `E0904
  marker_outside_quote` 拒绝。规则表见 `docs/ARCHITECTURE.md` §4.9。
- `write_outcome` / `index_status` / `side_effects_status` 由
  `derive_write_statuses` 从完整 `side_effects` 序列派生。真实首写或重写提交后，
  `write` 以**非阻断** `post_commit` 步骤刷新派生投影（CHARTER v1.19.0 C3/D4）：两条
  额外的 `side_effects` 记录——`legacy_indices` 与 `index_b`——`phase: "post_commit"`、
  `blocking: false`。`legacy_indices`（人类可读 Markdown 月/年/根索引）
  **恒为 `skipped`**（`reason: "legacy_markdown_on_demand"`）：默认 digest write/link
  不再重建它们，需要时显式运行 `life-index generate-index`；该记录不带 `error` 或
  `recovery_strategy`。`index_b` 是仍活跃的增量刷新：成功时 `status: "complete"`，
  `write_outcome: "success"`；失败时提交仍 `success: true`，但
  `write_outcome: "success_degraded"`、`index_status`/`side_effects_status` 为
  `degraded`，失败记录带 `error` 与显式 `recovery_strategy`
  （`life-index index-tree ensure --json`）。幂等重放（`deduplicated: true`）零写入、
  零刷新：不追加任何刷新记录，`index_status` 保持 `not_started`。digest 依旧不产生
  FTS 行、metadata cache 行、entity 候选或 pending_writes 条目，`search_index` 恒为
  `skipped`（digest 的唯一活跃派生投影是可重建的 Index B）。

#### 拒绝

| 情形 | 代码 | `details` |
|------|------|-----------|
| JSON 解析失败 | E0001 | `{"raw_input": "<前 200 字符>"}` |
| 未知 / 保留顶层键 | E0001 | `{"unknown_keys": [...], "field": "<第一个>"}` 或 `{"field": "id", "reason": "reserved"}` |
| 字段形状错误（date/body/written_by/snapshot.*/9 个描述字段） | E0001 | `{"field": "body"｜"written_by.persona"｜"snapshot.inputs[0].sha256"｜"location"｜"mood[0]"｜…, "value": <given>}`；描述字段带出时另有 `{"field": "written_by", "reason": "descriptive_fields_require_written_by", "descriptive_fields": [...]}`；非法 `topic` 项附 `{"valid_topics": [...], "value": <given>}` |
| `snapshot.complete` 不为 `true` | E0001 | `{"field": "snapshot.complete", "reason": "incomplete_snapshot", "message": "run digest prepare again"}` |
| `snapshot.inputs` 为空 | E0001 | `{"field": "snapshot.inputs", "reason": "empty_inputs"}` |
| `snapshot.day_boundary` 不是规范 `HH:MM` | E0001 | `{"field": "snapshot.day_boundary", "value": <given>}` |
| 既存 digest 文件不是可读 day digest | E0905 | `{"path": "<rel_path>", "problems": [{"kind": "missing_fields"｜"unexpected_fields"｜"kind_mismatch"｜"level_mismatch"｜"date_mismatch"｜"bad_id"｜"bad_revision"｜"bad_field"｜"unreadable_frontmatter"｜"unreadable_file", "fields"?: [...]}]}` |
| 该日的 day digest 放错位置或一天多份 | E0905 | `{"path": "<canonical rel_path>", "problems": [{"kind": "misplaced_digest", "paths": [...], "expected"}, {"kind": "duplicate_day_digest", "paths": [...]}]}`（先于重放判定；绝不写入，绝不为该日生成第二份 digest） |
| 首次写入时该日已有 digest，或发布时文件出现 | E0902 | `{"path", "reason": "digest_already_exists"｜"publish_collision", "current_revision"?, "current_id"?, "last_allocated_path"?}` |
| 重写前置条件不成立 | E0903 | `{"path", "reason": "digest_missing"｜"id_mismatch"｜"revision_mismatch"｜"file_changed"｜"revision_sidecar_conflict", "expected": {...}, "actual": {...}}` |
| 当天无法完整快照 | E0900 | `{"date", "problems": [<snapshot problem>], "unreadable_paths": [...]}` |
| 磁盘上的当天已与回传快照不符 | E0901 | `{"date", "differences": [{"kind": "added"｜"missing"｜"content_changed"｜"id_changed", "path", "expected"?, "actual"?}, {"kind": "day_boundary_changed", "expected", "actual"}]}` |
| 声明的引用未通过检查 | E0904 | `{"reason": "marker_outside_quote"｜"quote_not_found"｜"quote_empty"｜"source_unknown"｜"source_ambiguous", "marker", "body_line", "quote"?, "path"?, "candidates"?, "input_ids"?}` |
| 取锁超时 | E0005 | `{"lock_path": "<…>/.cache/journals.lock", "timeout": 30}` |
| staging / 发布时的文件系统失败 | E0200 | `{"path", "os_error"}` |
| 既有 frontmatter 无法无损重写 | E0202 | `{"path", "reason"}`（`unreadable` / `content_key_in_frontmatter` / `not_round_trippable` / `no_frontmatter_block`） |

`E0905` 在读取既存文件之后、重放判定之前发生：一个读不出 frontmatter 的既有
digest 一律先报 `E0905`，而不会被 `E0202` 抢先（见 `docs/ARCHITECTURE.md` 的
*Digest stored form*）。

`snapshot.complete` 反映的是**碎片集合**（`problems`），不反映既有 digest 文件本身
的问题：既有文件坏了，`write` 会以 `E0905` 说明；把它算进 `snapshot.complete` 只会
让宿主 agent 陷入“反复 prepare 仍不完整”的死循环。

### `digest show`

只读：不取锁、不写文件、不创建任何目录。返回**存下来的** digest（header、正文、
fingerprint）、已存的历史修订清单、正文里声明的引用及其现在的状态，以及读时算出的
过期报告与回复清单。规则（过期判定的 `kind`、引用的解析与校验）见
`docs/ARCHITECTURE.md` 的 *Digest staleness on read* 与 *Digest quote grammar*。

| 名称 | 类型 | 必填 | 规则 |
|------|------|------|------|
| --date | string | 二选一 | `YYYY-MM-DD`，解析该日的 digest 文件 |
| --id | string | 二选一 | 该 digest 自己的 32 位小写十六进制 id（**不接受**短前缀） |
| --revision | int | 否 | ≥ 1。省略或等于当前修订 → 现役文件；更小的已存修订 → `.revisions/` 里的那一份；没存过 → `E0907` |

```json
{
  "success": true,
  "schema_version": "m16.digest.v1",
  "displayed_revision": 2,
  "digest": {
    "id": "0123456789abcdef0123456789abcdef",
    "date": "2026-03-07",
    "level": "day",
    "revision": 2,
    "revisions_available": [1, 2],
    "rel_path": "Journals/2026/03/digest_2026-03-07.md",
    "path": "C:/…/Journals/2026/03/digest_2026-03-07.md",
    "file_sha256": "9a1c…",
    "day_boundary": "00:00",
    "inputs": [
      {"id": "5bad8594aa11bb22cc33dd44ee55ff66",
       "path": "Journals/2026/03/life-index_2026-03-07_001.md",
       "sha256": "123e85bd3f9dedf3ff7b39cbff2aef0558d761f4ebeb226251fe6b580e41344c"}
    ],
    "written_at": "2026-03-08T10:04:51+08:00",
    "written_by": {"persona": "host-agent", "model": "example-model"},
    "descriptive": {
      "title": "周一的重置",
      "mood": ["calm"],
      "topic": ["work"]
    },
    "body": "## 一天的开头\n\n> 今天下雨了，我带了伞。\n> 〔15c1cf2c〕",
    "parsed": true,
    "problems": [],
    "quotes": [
      {"body_line": 3, "claimed": true, "marker": "15c1cf2c",
       "id": "15c1cf2c…", "path": "Journals/2026/03/life-index_2026-03-07_001.md",
       "text": "今天下雨了，我带了伞。", "verified": true}
    ],
    "unchecked_markers": []
  },
  "revisions": [
    {"revision": 1, "rel_path": "Journals/2026/03/.revisions/digest_2026-03-07.rev1.md",
     "file_sha256": "46f6…", "problems": []}
  ],
  "stale": true,
  "stale_reasons": [
    {"kind": "added", "path": "Journals/2026/03/life-index_2026-03-07_002.md",
     "id": "d561da92d9984b38a8fe534b95d70b96", "sha256": "3f2a…"}
  ],
  "replies": [
    {"id": "d561da92d9984b38a8fe534b95d70b96",
     "path": "Journals/2026/03/life-index_2026-03-08_001.md",
     "sha256": "3f2a…", "version": 1, "version_state": "revision",
     "responds_to_revision": 1, "addressed_to_current_revision": false,
     "quote": "今天下雨了，我带了伞。", "text": "那天其实没下雨。",
     "expressed_at": "2026-03-08T08:40:00+08:00", "path_date": "2026-03-08"}
  ],
  "replies_total": 1,
  "scan": {
    "sources": {"complete": true, "unreadable_paths": [], "problems": []},
    "replies": {"complete": true, "unreadable_paths": [], "problems": []}
  },
  "error": null
}
```

- `digest` — 被服务的那个文件（现役文件或 `--revision` 选中的历史修订）。
  `revisions_available` 永远相对于**现役**文件。`descriptive` 是**被服务修订**
  存储的 9 个可选描述字段（`title`/`abstract`/`location`/`weather`/`project`/
  `topic`/`mood`/`tags`/`people` 中出现的键，按存储原样返回，未存的键省略，没有
  描述字段时为 `{}`）：历史修订返回**它自己那一版**的元数据，旧值不因新修订覆盖而
  丢失。
- `digest.related_entries` — 所选修订存储的结构化外链列表（无则为空数组）。
- `backlinked_by` / `backlinked_by_scope` / `relation_index_status` — 严格只读查询 `entry_relations` 得到的当前现役反链来源列表（`backlinked_by_scope: "current_live_sources"`，含日志与日整理稿）；当关系索引不存在或不可读时返回 `backlinked_by: null` 与 `relation_index_status: "missing" | "unavailable"`，绝不创建目录或数据库。
- `revisions` — 已存的历史修订（`list_digest_revisions` 的结果，按修订号排序；
  不含现役文件）。每项带自己的 `file_sha256` 与结构问题。**同一个修订号被两个文件
  声明时**，两项都带上 `{"kind": "duplicate_revision", "revision": N, "rel_paths":
  [p1, p2]}`，不做取舍；此时 `--revision N` 以 `E0905` 拒绝并给出同一条问题。
- `stale` / `stale_reasons` — 只在服务**现役文件**时给出：读时按**该 digest 自己
  存储的 `day_boundary`** 重扫该日、与存储的 `inputs` 比对，`kind` 与 `write` 的
  `E0901` 差集完全一致。`stale` 为 `true` 当且仅当 `stale_reasons` 非空。服务历史
  修订时不做这个判定：`stale` 为 `null`，`stale_reasons` 为空（历史不是对今天的
  断言）；`--revision N` 的引用与输入按**该修订自己存储的 `day_boundary`**
  校验。规则见 `docs/ARCHITECTURE.md` §4.12。
- `digest.quotes` — 正文里**声明了来源**的块引用（未声明的块不在这里）：`verified`
  ∈ `true` | `false` | `"source_unknown"` | `"source_ambiguous"` | `"source_missing"`。
  引用始终对照**当前**碎片文本校验（历史修订也一样，因为只有这一份文本）。
- `digest.unchecked_markers` — 正文里合法、但不在声明位置的标记（`body_line`、
  `marker`）；与 `digest write` 响应的同名字段一致。
- `replies` — `reply_to` 里点名本 digest id 的碎片：`version` 是它回答的修订号，
  `version_state` ∈ `revision`（整数 1..当前修订）| `version_unrecognized`（存在但
  不是这样的整数）| `version_unknown`（省略）；`responds_to_revision` 只在
  `revision` 时给出数字，绝不从日期或位置猜；`addressed_to_current_revision` 对比
  **当前**修订（即使正在显示历史修订）。`{"prompt","by"}` 形式的 `reply_to` 只是
  对话上下文，永不计入。顺序按 (`path_date`, `path`) 升序。
- `scan.sources` / `scan.replies` — 两次扫描各自的完整性；`complete: false` 时
  `unreadable_paths` 点名读不到的路径、`problems` 点名无法归属的文件（`kind` 为
  `unattributable`），答案明确不完整。

拒绝：

| 情形 | 代码 | `details` |
|------|------|-----------|
| `--date`/`--id` 都没给或都给了；`--date` 非日历日；`--id` 不是 32 位小写十六进制；`--revision` 不是整数 ≥ 1 | E0001 | `{"field": "date"｜"id"｜"revision", "value": <given>}` |
| 该日没有 digest 文件 | E0906 | `{"date": "<D>", "rel_path": "<应有的 rel_path>"}` |
| 没有 digest 带这个 id，且扫描完整 | E0906 | `{"id": "<X>"}` |
| 两个以上 digest 带这个 id | E0908 | `{"id": "<X>", "rel_paths": ["…", "…"]}` |
| 没有 digest 带这个 id，但扫描不完整 | E0909 | `{"id": "<X>", "unread_paths": <int>, "unreadable_paths": [...]}`（**绝不**报 `E0906`） |
| `--revision N` 没有存过 | E0907 | `{"date"｜"id": …, "revision": N, "revisions_available": [...]}` |
| `--revision N` 被两个已存文件同时声明 | E0905 | `{"path", "problems": [{"kind": "duplicate_revision", "revision": N, "rel_paths": ["…", "…"]}]}`（不取舍） |
| 选中的 digest 文件（或其历史修订）不是可读 day digest | E0905 | `{"path", "problems": [...]}`（问题 `kind` 同 `write`；含其存储 `day_boundary` 不是规范 `HH:MM` 的情形） |

### `digest link`

对已存在的现役有效 day digest 做轻量、确定性的仅改关系修订（在 journals 锁内）：只更新 `revision`、`written_at` 与 `related_entries`，原样保留 `body` 字节、`inputs`、`day_boundary`、`written_by`、全部描述字段及 `schema_version`，旧版原字节归档至 `.revisions/`。允许 `stale`、`04:00` 遗留日界及无 `written_by` 的 10 字段旧稿补链。

- 参数：`--date YYYY-MM-DD`（必填）、`--add PATH ...` / `--remove PATH ...`（至少提供一个；同一路径不可同时出现；`--add` 须为磁盘存在的规范日志/digest 路径且非自链/非已覆盖当日原始碎片；`--remove` 允许清理断链）、可选乐观并发前置条件 `--expected-revision N` / `--expected-file-sha256 SHA`。
- 上限与幂等：最终列表上限 10 项，超出直接 `E0001` 拒绝（绝不静默截断）；删除最后一项时从 YAML 省略 `related_entries` 键；集合无变化返回 `deduplicated: true`、`revision_change_kind: "none"`（不递增修订号，但仍会重试 `metadata_relations` 投影）；真实修改返回 `revision_change_kind: "relation_only"` 并执行非阻断 `post_commit` 刷新——`legacy_indices` 恒为 `skipped`（`reason: "legacy_markdown_on_demand"`，不再随默认写入重建人类可读索引），`index_b` 与 `metadata_relations` 保持活跃。

### `digest candidates`

严格只读的跨种类关联候选备料命令（零写盘、零建目录、零建 SQLite），候选池同时覆盖正式日志与现役有效 day digest，并自动折叠已被现役 digest 严格覆盖的原始碎片（保留同日结构化 `write` 日志）。三选一模式（默认 `--limit 8`，范围 `1..50`）：

- `--date YYYY-MM-DD`：为指定现役 digest 生成候选及乐观并发身份（`id` / `revision` / `file_sha256`）。
- `--data '<json>'` / `--data-file <path>`：写新 digest 前按草稿元数据（`date` 必填，可选 `title`/`abstract`/`topic`/`people`/`project`/`tags`/`related_entries`）预查候选。
- `--all-missing`：一次性返回所有尚未填写 `related_entries` 的现役 digest 的紧凑身份与各自候选列表（不含正文与全量 `inputs`），供宿主批量补链。

### `show` 不做什么

`show` 从不修复、重指向或删除任何东西；一个所有来源都消失的 digest 照样服务，
只是 `stale_reasons` 每个输入一条 `missing`。它也不判定正文好坏：引用解析给出的是
“这句话还是不是被引碎片的逐字原文”，不是评价。

---

## steward

字段与错误码以命令自己的 `--help` 为准（`life-index steward show --help` /
`life-index steward write --help`，随程序同一版本下发）；本节是对同一契约的
展开说明。

### 端点

```bash
life-index steward show
life-index steward write --data '<json>'
life-index steward write --data-file <path>
life-index steward write --data -            # JSON on stdin
life-index steward write --data @file        # '@' 前缀，与 fragment 相同的加载器
python -m tools steward show
```

`alfred.md` 是一份**用户拥有的常设文档**（数据目录根，C8）：五段固定结构
（`persona` / `about` / `watch` / `rules` / `open`），装着人格设定、长期背景、要
留意的事、长期吩咐与未完事项。用户拥有内容并可以手改；工具守护**形状与引用**，
从不评判内容、从不修复、从不替用户解释它。存储形态与条目行语法只由
`docs/ARCHITECTURE.md` §4.13 描述，本节只写命令契约；宿主 agent 的使用手册是
[STEWARD_PLAYBOOK.md](../references/STEWARD_PLAYBOOK.md)。

两个命令都只在 stdout 打印**一个** JSON 对象并以 `0`（成功）/`1`（拒绝）退出；
envelope 都带 `schema_version: "m16.steward.v1"`。控制台编码无法表示输出时
（例如 Windows 的 GBK 无法表示 `⤷` 或中文），JSON 以 `ensure_ascii=True` 重新
序列化，stdout 因此始终可直接解析。`--data -` 读 stdin **字节**并按 UTF-8 解码，
不是合法 UTF-8 时以 `E0001` 拒绝，绝不按控制台代码页猜。

`show` 是**只读**命令：不取锁、不写文件、不创建任何目录——文件缺失是正常的
首写前状态，`show` 如实报告 `exists: false`，什么都不创建。

会话开头运行 `life-index steward show --view session`。此视图仅读取当前文档，
返回 persona、精简条目、手写行及结构问题。写入前运行默认的完整 `steward show`，
取得原文与文件指纹。about 记录管家服务背景，watch 记录管家要留意的触发条件；
用户本人的事实、偏好、状态与关注点写入 user_profile.md。

### `steward show`

```json
{
  "success": true,
  "schema_version": "m16.steward.v1",
  "exists": true,
  "current_time": "2026-12-11T10:00:00+08:00",
  "revision": 2,
  "written_at": "2026-12-11T09:30:00+08:00",
  "rel_path": "alfred.md",
  "path": "C:/…/Life-Index/alfred.md",
  "file_sha256": "8c1d…",
  "text": "…原样解码的文件全文…",
  "has_bom": false,
  "crlf": false,
  "line_count": 14,
  "byte_count": 912,
  "long": false,
  "long_reference": 200,
  "written_bytes_verified": true,
  "structure_valid": true,
  "problems": [],
  "items": [
    {"id": "b1c2d3e4", "section": "about", "text": "每周三傍晚去做志愿者。", "line": 7,
     "source": {"kind": "fragment", "fragment_id": "5bad8594aa11bb22cc33dd44ee55ff66",
                "sha256": "3f2a6d…", "quote": "每周三傍晚去做志愿者。"},
     "source_state": "unchanged", "source_path": "Journals/2026/03/life-index_2026-03-07_001.md"},
    {"id": "e4f5a6b7", "section": "watch", "text": "", "line": 9,
     "source": {"kind": "pointer", "target_id": "b1c2d3e4"},
     "source_state": null, "source_path": null, "target_present": true},
    {"id": "d3e4f5a6", "section": "about", "text": "…", "line": 10,
     "source": {"kind": "inferred"}, "source_state": null, "source_path": null}
  ],
  "items_total": 3,
  "bare_lines": [],
  "revisions": [
    {"revision": 1, "rel_path": ".revisions/alfred.rev1.md", "file_sha256": "…", "problems": []}
  ],
  "sources_complete": true,
  "unreadable_paths": [],
  "error": null
}
```

字段规则：

- **`source_state`**（仅 `kind: "fragment"` 的条目）：`unchanged`（该碎片当前
  全文件 sha256 等于条目里存的三元组 sha）、`changed`（不同——例如后来补了一条
  note 或改了原话）、`missing`（扫描完整且没有任何 live 碎片带这个 id）、
  `ambiguous`（多个 live 碎片带同一 id，另加一条 `ambiguous_source` problem，
  绝不任选）。`inferred` / `hand` 条目没有可查的来源，恒为 `null`；指针条目改为
  报 `target_present`。**扫描不完整时没有任何条目可以报 `missing`**：全部置
  `null` 并各加一条 `source_scan_incomplete` problem，`sources_complete` 为
  `false`，`unreadable_paths` 点名读不出的路径——缺失的答案绝不伪装成空答案。
- **`written_bytes_verified`**：重算 body 区 sha256 对照 frontmatter `body_sha256`
  的结果。`false` = 文件在命令之外被改过（用户手改是**用户的权利**，不是错误）；
  `null` = 文件缺失、不是合法 UTF-8 或 frontmatter 读不出，检查无法运行。
  `true` 不排除手改发生在 frontmatter 之外但 body 区未动的情形（例如只在标题行
  之外加了 BOM——`has_bom` 如实报告）。
- **语法损坏的文件照常服务**：`success: true`、`structure_valid: false`、
  `problems` 逐条带 1 基行号（`stray_line` / `bad_item_id` / `bad_source` /
  `pending_sha` / `missing_section` / `section_order` / `duplicate_section` /
  `unexpected_field` / `bad_revision` / …），`text` 始终是原样解码全文，`items`
  带出损坏行之前解析成功的每一条。读**绝不**拒绝、**绝不**修复；损坏行的修复是
  用户（或经用户明确委托的宿主 agent）的事。
- **重复的条目 id 是内容缺陷，不是语法损坏**：`problems` 里多一条
  `duplicate_id`（`lines` 带两个行号），`structure_valid` 保持 `true`，修好重复
  （给其中一行新 id）的写入照常接受。
- **bare line 单独列出**：条目段里不带 id + 来源形状的手写列表行是合法存储语法，
  在 `bare_lines: [{section, line, text}]` 里报告，不算问题。
- **文件缺失**：成功返回 `exists: false`（`text`、`revision`、`written_at`、
  `file_sha256` 为 `null`，`items`/`problems`/`bare_lines` 为空）——并且**什么都不
  创建**。这与 digest 的 `E0906` 有意不同：一个已知日子缺 digest 是异常，缺
  steward 文件是首写前的常态。
- **成本契约**：`show` 是会话开头的第一个调用。没有任何条目引用碎片时（以及文件
  缺失时），它**完全不打开任何碎片文件**；有引用时用一次只读遍历解析全部被引用
  id（`journal get --id` 同款机制——metadata cache 无 id 列、FTS 表无 id 字段），
  每个碎片文件至多读一次。

### `steward write`

**请求**（整文件往返：调用方把它最后读到的全文加 sha 交回来）：

| 字段 | 类型 | 必填 | 规则 |
|------|------|------|------|
| text | string | 是 | 完整的 steward 文件文本：`steward show` 服务的那份（frontmatter 可带可不带——**带了也忽略**，工具自己重新推导每个 frontmatter 键），或只有五段正文。LF 归一解析；正文区违反语法即拒绝（`E0001` 形状 / `E1001` 语法）。请求**不得**携带 bare line（E1001 点名该行）：管家要么收养它（新 id + `hand`），要么不带上它 |
| expected_sha256 | string \| null | 是 | 调用方最后一次读到的 `file_sha256`；**恰好在文件不存在时**为 `null`（首写） |
| withdrawn | array | 是 | 本次移除的条目 id（8 位小写十六进制）。必须**恰好等于** `text` 里消失的既有 id（没有移除时为空列表） |

未知顶层键按 `E0001` 点名。没有保留键：frontmatter 在 `text` 里且被忽略，调用方
给不出工具写入的键。

#### 顺序（normative）

读既存文件与碎片的一切动作都在 **journals 锁内**完成：校验 payload 形状（锁外，
`E0001`）→ `ensure_dirs()` → 取锁（超时 `E0005`）→ 一次性读取既存 `alfred.md`
（语法损坏 → `E1001`，**绝不重写、绝不修复**）→ sha 前置条件（`E1000`）→ 请求
正文语法（`E1001`，行号相对请求文本）→ 条目 id 完整性（`E1002`）→ withdrawn
集合相等（`E1003`）→ 指针完整性（请求里的**每一条**指针都必须指向请求保留的
id，无 I/O，`E1002`）→ 差异 → 来源核验（**只核验新增 + 变更的条目**；未变更
条目永不重验——它们的来源后来漂移了，那是 `show` 的报告，不是写阻塞）→ 重放
判定（按字节）→ 渲染并自检（`E0202`）→ 发布（stage → 上一修订 create-only 落盘
→ **重读 `alfred.md` 一次**：字节已变（编辑器不取锁，手改发生在本次写入运行
中）即拒绝 `E1000 sha_changed`，上一修订已安全存好，手改一字不丢 → 原子替换）。

#### 幂等（重放）

本次请求**将要存储的正文区字节**（第 7 步的 sha 盖章之后）与既有文件的正文区
逐字节相同、且 `withdrawn` 为空，且 sha 前置条件已通过 → 成功返回
`deduplicated: true`，**零写入**、无新修订、所有 side effects `skipped`（reason:
already stored）。按字节判定意味着：把一条条目挪到另一段、只在 persona 增删一个
空行，都解析相等但字节不同——都是真实写入；把已存条目以 `-` 形态原样重发、且
被引碎片未变，盖章后的字节相同——是重放。指纹过期的请求早已在 sha 前置条件处
被拒——重放绝不绕过前置条件。

#### 返回值（非重放）

```json
{
  "success": true,
  "schema_version": "m16.steward.v1",
  "revision": 3,
  "rel_path": "alfred.md",
  "path": "C:/…/Life-Index/alfred.md",
  "file_sha256": "…",
  "revision_rel_path": ".revisions/alfred.rev2.md",
  "written_at": "2026-12-11T10:05:00+08:00",
  "added": ["c9d8e7f6"],
  "changed": ["b1c2d3e4"],
  "withdrawn": ["b7c8d9e0"],
  "items_total": 5,
  "deduplicated": false,
  "replaced_hand_edited": false,
  "bare_lines_dropped": [],
  "side_effects": [
    {"name": "revision_publish", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "file_commit", "phase": "commit", "status": "complete", "blocking": true},
    {"name": "search_index", "phase": "post_commit", "status": "skipped", "blocking": false,
     "reason": "a steward document is never indexed (search, metadata cache, generated indexes)"}
  ],
  "write_outcome": "success",
  "index_status": "not_started",
  "side_effects_status": "complete",
  "error": null,
  "metrics": {"total_ms": 12.3}
}
```

- 首次写入：`revision` 为 `1`、`revision_rel_path` 为 `null`、`revision_publish`
  记 `skipped`（reason：first write has no previous revision）。
- **修订号（L1）**：新 revision = max(现役 revision，已存最高 revision) + 1——
  修订号丢失或被手改都不阻塞写入。上一版本的原字节以 create-only 方式落到
  `.revisions/alfred.rev<现役 revision>.md`；主名已有相同字节（崩溃后重试）则
  复用，已有**不同**字节（改名碰撞）时改落 sha-suffixed 名
  `.revisions/alfred.rev<N>.<sha 前 12 位>.md`（同名同字节复用），两个文件都
  绝不覆盖；`revision_rel_path` 点名实际写入的那份。`E1000
  revision_sidecar_conflict` 只剩一个原因：suffixed 名也已存在且字节不同。
- **`replaced_hand_edited`**（L3，文件级）：本次替换的旧文件 `body_sha256` 没有校
 验通过（即文件在命令之外被改过）时为 `true`。没有逐条目归因，没有状态文件。
- **`bare_lines_dropped`**（L2）：被略去的存储 bare line 的文本列表（上一版本在
  `.revisions/` 里，什么都不会丢）。
- steward 写不碰任何派生存储：无 FTS 行、无 metadata cache 行、无生成索引条目、
  无 pending_writes 条目；`index_status` 恒为 `not_started`，`search_index` 恒为
  `skipped`。

#### 拒绝

| 情形 | 代码 | `details` |
|------|------|-----------|
| JSON 解析失败 / 非法 UTF-8 / payload 文件缺失 | E0001 / E0100 | 与 digest 同款 |
| 未知顶层键 / 字段形状错误 | E0001 | `{"unknown_keys": [...], "field": "<第一个>"}` 或 `{"field": "text"｜"expected_sha256"｜"withdrawn[0]", …}` |
| 既存文件读不出或语法损坏；请求正文语法损坏（含 bare line） | E1001 | `{"path"｜"field": "text", "problems": [{"line", "kind", "detail"}]}`——`kind` 含 `bare_line`（点名该行） |
| sha 前置条件不成立；发布碰撞；修订副本冲突 | E1000 | `{"path", "reason": "first_write_conflict"｜"file_missing"｜"sha_changed"｜"publish_collision"｜"revision_sidecar_conflict", "expected": {…}, "actual": {…}}` |
| 新增/变更条目来源或身份检查失败 | E1002 | `{"reason": "source_missing"｜"source_ambiguous"｜"quote_not_found"｜"source_sha_changed"｜"pointer_dangling"｜"hand_created"｜"id_duplicate"｜"id_reuse", "item_id", "fragment_id"?, "quote"?, "path"?, "rel_paths"?}` |
| withdrawn 命名不一致 | E1003 | `{"reason": "withdrawn_unnamed"｜"withdrawn_unknown", "missing"｜"unknown": [<id>…]}` |
| 取锁超时 | E0005 | `{"lock_path", "timeout"}` |
| 渲染自检失败（工具 bug 领域） | E0202 | `{"path", "reason": "not_round_trippable"}` |
| staging / 发布时的文件系统失败 | E0200 | `{"path", "os_error"}` |

两条约定：

- **空引文是请求语法问题**（`E1001 bad_source`），不是来源核验问题：语法检查先于
  来源核验，因此拒绝表里没有 `quote_empty` 这一 `E1002` 原因。
- 引文核验用与 `fragment note`、digest 同一条规则
  （`tools/lib/quote_check.py`）：逐字、无空白/大小写/Unicode 折叠；只存在于
  note 区的文字永远不能被引用。

---

## user-profile

`life-index user-profile show [--view full|session]` 读取用户数据目录根的 `user_profile.md`。
响应版本为 `m16.user_profile.v1`。会话开头用 session：返回当前时间、路径、修订与写入时间、
条目总数、long、long_reference、结构状态、problems、bare_lines 以及精简条目
（id、section、text、date、source_kind，指针另有 target_id）。它跳过碎片与旧版扫描。
两种视图都从 entity_graph.yaml 读取 self_entity_id 并给出 entity_graph_hint；
缺失、旧格式或读不出的图返回 null。实体关系可通过 `life-index entity profile` 查询。

`life-index user-profile write (--data DATA | --data-file DATA_FILE)` 使用与 steward 相同的整档替换契约。
写入前用默认 full show 读取 text、file_sha256。提交 text、expected_sha256
（首写 null，否则用 file_sha256）与 withdrawn（精确列出删除的 id）。四段依次为
identity、preferences、wellbeing、focus。每条文本后插入日期槽，再接碎片引用、
inferred、指针或 hand 来源（存储语法见 ARCHITECTURE §4.1）。新条目、移动或改动条目
必须用 `-` 请求工具盖本地当天日期，具体日期仅可原样回传，否则 E1002，原因 date_must_be_pending。
以 `-` 回传既有条目可刷新日期；采用手写行用新 id、`-` 和 hand。写入不读取实体图或管家档案。
手工修改的合法日期按原样读取，非法日期列入 problems。超过 80 个条目与手写行仅提示 long。
画像及其 .revisions/user_profile.rev* 旧版参与备份和清单恢复。

## attachment

### 端点

```bash
life-index attachment --info <path>
life-index attachment --export <path>
life-index attachment media <path> [--variant thumbnail|preview|original] [--max-px N] [--output PATH|-]
life-index attachment inspect <path(s)> [--limit N] [--json]
python -m tools attachment --info <path>
python -m tools attachment --export <path>
python -m tools attachment media <path> [--variant thumbnail|preview|original] [--max-px N] [--output PATH|-]
python -m tools attachment inspect <path(s)> [--limit N] [--json]
python -m tools.attachment media <path> [--variant thumbnail|preview|original] [--max-px N] [--output PATH|-]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--info` | string | 与 `--export` 二选一 | - | 返回附件元数据，不包含字节内容 |
| `--export` | string | 与 `--info` 二选一 | - | 返回附件元数据与 base64 编码字节内容 |

`<path>` 必须指向 Life Index `attachments/` 内的附件引用。支持三类输入：

- `2026/05/photo.png`
- `attachments/2026/05/photo.png`
- frontmatter 中保存的历史相对形式：`../../../attachments/2026/05/photo.png`

绝对路径、空路径、NUL 字节、以及会逃逸出 `attachments/` 根目录的路径遍历输入必须被拒绝。

`--info` / `--export` 的 `content_type` 通过共享的媒体类型映射解析：`.heic` →
`image/heic`、`.heif` → `image/heif`（不依赖宿主 OS 的 MIME 数据库），其余常见图片
扩展名（`.jpg`/`.jpeg`/`.png`/`.webp`/`.gif`/`.bmp`/`.svg`/`.tif`/`.tiff`）同样显式映射，
未知扩展名回退到系统 `mimetypes`。

### Media raw/file-export contract

`attachment media` 是面向 GUI/backend 与 host agent 的 raw bytes 媒体契约。
它不替代 `--export`；旧 `--export` 继续返回 JSON/base64。新契约用于
thumbnail/preview/original 的 file-export 或 stdout streaming，避免把新媒体主路径
建立在 base64 JSON 上。

```bash
life-index attachment media attachments/2026/05/photo.png --variant thumbnail --output thumb.png
life-index attachment media attachments/2026/05/photo.png --variant preview --max-px 1400 --output preview.png
life-index attachment media attachments/2026/05/video.mp4 --variant original --range bytes=0-1023 --output -
life-index attachment media attachments/2026/09/iphone.heic --variant thumbnail --output thumb.jpg
```

参数：

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| positional `<path>` | string | ✅ | - | 附件引用，规则同 `--info` / `--export` |
| `--variant` | enum | ❌ | `original` | `thumbnail`、`preview` 或 `original` |
| `--max-px` | int | ❌ | thumbnail=160；preview=1400 | thumbnail/preview 最大宽高；`original` 忽略 |
| `--output` | path 或 `-` | ❌ | `-` | 输出文件；`-` 表示 raw bytes 写 stdout |
| `--metadata-output` | path | ❌ | - | stdout streaming 时把 JSON metadata 写入此文件 |
| `--range` | string | ❌ | - | 仅 `original` 支持单段 byte range，如 `bytes=0-1023` |
| `--chunk-size` | int | ❌ | 1048576 | stdout/file streaming chunk 大小 |

当 `--output` 是文件路径时，命令把 bytes 写入该文件，并在 stdout 返回 metadata：

```json
{
  "success": true,
  "schema_version": "m17.attachment-media.v1",
  "data": {
    "rel_path": "attachments/2026/05/photo.png",
    "filename": "photo.png",
    "variant": "preview",
    "max_px": 1400,
    "content_type": "image/png",
    "size": 34567,
    "sha256": "hex-encoded-output-sha256",
    "source": {
      "size": 1234567,
      "sha256": "hex-encoded-source-sha256",
      "mtime_ns": 1790000000000000000
    },
    "cache": {
      "eligible": true,
      "hit": false,
      "key": "deterministic-cache-key",
      "implementation": "v1"
    },
    "stream": {
      "status_code": 200,
      "range": null
    },
    "headers": {
      "Content-Type": "image/png",
      "Content-Length": "34567",
      "ETag": "\"sha256-hex-encoded-source-sha256\"",
      "Cache-Control": "private, max-age=3600",
      "Content-Disposition": "attachment; filename=\"photo.png\"; filename*=UTF-8''photo.png"
    },
    "output": "preview.png"
  },
  "error": null
}
```

When `--output -` is used, stdout is raw bytes only. Use `--metadata-output`
to receive the same JSON metadata as a sidecar file. GUI/backend consumers
should forward `headers` into their own HTTP response and stream stdout/file
bytes without directly reading the Life Index data directory.

`original` supports range streaming. A satisfiable range reports
`stream.status_code = 206` and includes `Content-Range`; invalid ranges fail
with `ATTACHMENT_RANGE_INVALID`.

`thumbnail` and `preview` are deterministic image derivatives. They are cached
under the Life Index cache directory, never in `Journals/` or the attachment
source directory. The cache key includes the attachment reference, source
content hash, source size/mtime, variant, max-px, output format, and
implementation version, so source changes invalidate cached derivatives.

HEIC/HEIF（`.heic` / `.heif`）是原生支持的图片附件（依赖 `pillow-heif`）：

- `original` 原样流式输出存储的 `.heic` / `.heif` 字节，`Content-Type` 为
  `image/heic` / `image/heif`（仍支持 `--range`）；
- `thumbnail` / `preview` 通过 `pillow-heif` 解码，输出浏览器可渲染的 JPEG 衍生图
  （`Content-Type: image/jpeg`，缓存文件扩展名 `.jpg`）；
- `pillow-heif` 不可用且没有可复用的衍生图缓存时，解码请求以
  `ATTACHMENT_DECODE_FAILED`（`HEIC/HEIF decoding requires pillow-heif.`）失败。

### Single-image EXIF probe（`attachment inspect`）

`life-index attachment inspect <path(s)> [--limit N] [--json]` 是严格只读的
EXIF / 元数据探针，同时适用于已归档附件、本地图片文件、**本地或归档目录**，
以及一次调用里的**多个路径**。它不写 journal、不复制文件、不写媒体衍生图缓存；
输出始终为 JSON（`--json` 作为兼容标志被接受，无额外效果）。

```bash
life-index attachment inspect attachments/2026/09/photo.heic
life-index attachment inspect ./photo.heic --json
life-index attachment inspect /Users/me/Photos/IMG_0001.jpg
life-index attachment inspect "F:\\新建文件夹"          # 照片目录直接探，无需先 Get-ChildItem
life-index attachment inspect attachments/2026/09       # 归档月目录
life-index attachment inspect a.jpg b.heic ./c.png --limit 20
```

**两种模式**：

- **单文件**（恰传一个路径且它解析为文件）：返回与旧版完全一致的
  `schema_version = "m18.attachment-inspect.v1"` envelope（`data.file` /
  `data.image` / `data.exif` / `conflicts` / `warnings`）。
- **批量**（一个目录路径，或一次传多个路径）：返回
  `schema_version = "m18.attachment-inspect-batch.v1"`：`data.mode = "batch"`，
  目录做**非递归**、按文件名 casefold 排序的即时文件扫描（子目录跳过并计入
  `summary.skipped_dirs`）；`--limit`（默认 `50`，正整数）限制实际检查的文件
  数——候选更多时只检查前 `limit` 个并置 `truncated: true`、
  `total_candidates` 记录候选总数。`items[]` 里每项是
  `{path, ok: true, data: <同款单文件 data>}`，单个路径失败（批量调用中的
  缺失路径、读不出的文件）记录为
  `{path, ok: false, error: {code, message}}`，**绝不**让整批崩溃；
  `summary` 汇总 `total`（items 数）、`inspected`、`images`、`with_exif`
  （`has_exif`）、`with_gps`（含经纬度的 GPS）、`exif_stripped_suspected`、
  `errors`、`skipped_dirs`，全部可由 `items[]` 复核。批量 envelope 自身
  `success: true`（退出码 0）；**单个**路径不存在或非法时仍和旧版一样返回
  顶层 `ATTACHMENT_NOT_FOUND` / `ATTACHMENT_PATH_INVALID` 错误 envelope。

路径解析规则：

- 空路径或包含 NUL 字节 → `ATTACHMENT_PATH_INVALID`；
- 绝对路径（POSIX `/...`、UNC `//...`、Windows 盘符 `C:/...` 或 `C:\...`）→
  `scope = "local"`、`rel_path = null`；文件不存在为 `ATTACHMENT_NOT_FOUND`，
  目录进入批量扫描，既非文件也非目录为
  `ATTACHMENT_NOT_FILE`；
- 相对路径：先尝试在 Life Index `attachments/` 归档内查找（受限；除非是 frontmatter
  规范形式 `../../../attachments/...`，否则拒绝逃逸归档的遍历）；找到已存在文件或
  目录时 `scope = "archive"`、`rel_path = "attachments/..."`（目录进入批量扫描）。
  否则回退到相对当前工作目录的本地
  文件（如 `./photo.heic`、`photos/shot.jpg`），存在则 `scope = "local"`、
  `rel_path = null`（目录进入批量扫描）；两者都不存在返回
  `ATTACHMENT_NOT_FOUND`。

成功 envelope（`schema_version = "m18.attachment-inspect.v1"`）：

```json
{
  "success": true,
  "schema_version": "m18.attachment-inspect.v1",
  "data": {
    "file": {
      "scope": "local",
      "rel_path": null,
      "filename": "iphone.heic",
      "extension": ".heic",
      "content_type": "image/heic",
      "size": 12345,
      "sha256": "hex-encoded-sha256"
    },
    "image": {
      "is_image": true,
      "decodable": true,
      "format": "HEIF",
      "width": 24,
      "height": 32,
      "heif_decoder_available": true
    },
    "exif": {
      "has_exif": true,
      "exif_readable": true,
      "exif_stripped_suspected": false,
      "capture_time_iso": "2026-09-06T13:28:45",
      "capture_date": "2026-09-06",
      "capture_source_tag": "DateTimeOriginal",
      "timezone_authority": "exif_offset",
      "offset": "+08:00",
      "gps": {
        "latitude": 29.5625,
        "longitude": 106.55333333333333,
        "altitude": 250.0,
        "source": "exif.GPSInfo"
      },
      "camera_make": "Apple",
      "camera_model": "iPhone 15 Pro",
      "orientation": 1,
      "orientation_hint": "normal"
    },
    "conflicts": [],
    "warnings": []
  },
  "error": null
}
```

`image.format` 来自 Pillow（`.heic` / `.heif` 解码后为 `HEIF`）。`exif` 中的 capture
time 与 GPS 字段复用 `media.photo_timeline` 的 EXIF 权威规则（配对 offset、不借用
兄弟 tag、不换算 UTC）。当可解码的照片格式（`JPEG` / `HEIF` / `TIFF` / `WEBP`）
没有 EXIF（`not has_exif`）或 `capture_time_iso == null` 且 `exif_tag_count == 0`
时，`exif_stripped_suspected = true`，并在 `warnings[]` 中附加
`PHOTO_EXIF_STRIPPED_SUSPECTED` warning。损坏或无法解码的文件不会抛异常：
`image.decodable = false`，`warnings[]` 携带 `PHOTO_EXIF_UNREADABLE`，
`conflicts[]` 携带 `PHOTO_CAPTURE_TIME_MISSING`。

### 返回值

`--info`：

```json
{
  "success": true,
  "schema_version": "m16.attachment.v0",
  "data": {
    "rel_path": "attachments/2026/05/photo.png",
    "filename": "photo.png",
    "content_type": "image/png",
    "size": 12345
  },
  "error": null
}
```

`--export` 在 `--info` 字段基础上增加：

```json
{
  "sha256": "hex-encoded-sha256",
  "content_base64": "..."
}
```

### 错误行为

错误以 JSON 输出到 stdout，并以非零状态码退出：

```json
{
  "success": false,
  "schema_version": "m16.attachment.v0",
  "data": null,
  "error": {
    "code": "ATTACHMENT_NOT_FOUND",
    "message": "Attachment file was not found."
  }
}
```

当前错误码：

| code | 说明 |
|------|------|
| `ATTACHMENT_PATH_INVALID` | 路径为空、包含 NUL、路径遍历，或解析后不在 `attachments/` 根目录内（`--info`/`--export`/`media` 亦拒绝绝对路径；`inspect` 接受绝对本地路径） |
| `ATTACHMENT_NOT_FOUND` | 附件或本地文件不存在 |
| `ATTACHMENT_NOT_FILE` | 附件引用或本地路径不是文件 |
| `ATTACHMENT_READ_FAILED` | 读取附件时发生 OS 错误 |
| `ATTACHMENT_UNSUPPORTED_MEDIA` | 请求 thumbnail/preview 但附件不是支持的图片媒体 |
| `ATTACHMENT_DECODE_FAILED` | 图片媒体解码失败 |
| `ATTACHMENT_RANGE_INVALID` | byte range 语法无效、越界，或用于非 `original` variant |
| `ATTACHMENT_DATA_DIR_INVALID` | validation mode 或数据目录边界拒绝当前数据目录 |
| `ATTACHMENT_MEDIA_INVALID` | media 参数无效，例如 `--max-px <= 0` 或 `--chunk-size <= 0` |

### schema_version Policy

`attachment --info` and `attachment --export` emit top-level
`schema_version = "m16.attachment.v0"`. `attachment media` emits
`schema_version = "m17.attachment-media.v1"`. `attachment inspect` emits
`schema_version = "m18.attachment-inspect.v1"` for a single file and
`schema_version = "m18.attachment-inspect-batch.v1"` for a directory or
multi-path batch. Top-level fields and `data`
field names are stable; additive metadata fields may be added without a version
bump. A version bump will accompany any backward-incompatible payload change.

---

## journal

### 端点

```bash
life-index journal get --path <rel-path>
life-index journal get --id <journal-id>
life-index journal batch-get --path <rel-path> [--path <rel-path> ...]
life-index journal list --recent [--limit <n>] [--offset <n>]
python -m tools journal get --path <rel-path>
python -m tools journal batch-get --path <rel-path> --path <rel-path>
python -m tools journal list --recent
```

`journal` 是面向 GUI / 高级模块消费者的只读 journal 读取契约。它不修改
`Journals/`、索引、附件或 entity graph。

### 参数

#### `journal get`

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--path` | string | 与 `--id` 二选一 | - | journal 相对路径，必须形如 `Journals/YYYY/MM/life-index_YYYY-MM-DD_NNN.md` |
| `--id` | string | 与 `--path` 二选一 | - | 持久 entry id（32 个小写十六进制字符，即 `journal get` / `journal list` 输出的 `id`）。以 `Journals/` 开头的值按 `--path` 处理；其他值以 `JOURNAL_ARGUMENT_INVALID` 拒绝 |
| `--json` | flag | 否 | false | 兼容参数；当前输出始终为 JSON |

#### `journal batch-get`

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--path` | string[] | 与 `--id` 至少一项 | - | journal 相对路径，可重复；每项必须匹配 `journal get` 路径规则 |
| `--id` | string[] | 与 `--path` 至少一项 | - | 持久 entry id，可重复；同一调用内全部 id 选择器由**一次**档案扫描解析。以 `Journals/` 开头的值按 `--path` 处理 |
| `--json` | flag | 否 | false | 兼容参数；当前输出始终为 JSON |

#### `journal list --recent`

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--recent` | flag | 是 | - | 按日期 + 序号倒序返回真实 journal 文件 |
| `--limit` | int | 否 | 20 | 返回条数；`0` 表示不限制当前页大小 |
| `--offset` | int | 否 | 0 | 分页偏移量 |
| `--json` | flag | 否 | false | 兼容参数；当前输出始终为 JSON |

### 路径与身份语义

- `rel_path` 是相对 `LIFE_INDEX_DATA_DIR` 的稳定路径，使用 `/` 分隔符。
- `id` 是文件自身 frontmatter 里存储的持久 entry id（规则见
  `docs/ARCHITECTURE.md` 的*条目身份*一节）：文件存了合法 id 时返回该值，
  否则返回 `null`——绝不是路径，也不是任何计算值。`metadata.id` 仍原样展示
  文件存储的内容。
- `--id <value>` 的解析：合法 id（32 个小写十六进制字符）由一次对 live entry
  文件的只读扫描解析（文件是唯一权威；无缓存、无索引）；以 `Journals/` 开头的
  值永远按 `--path` 处理；其他值以 `JOURNAL_ARGUMENT_INVALID` 拒绝。
- 按 id 查找的结局（扫描的候选文件与 `get --path` 会服务的文件完全一致——
  共享同一套判定，实现于 `tools/lib/journal_ref.py`：canonical 路径形状
  （`Journals/<目录>/<目录>/life-index_*.md`，恰好四段）加上解析后仍在数据
  目录内；更深层嵌套的条目、dot-directory（如 `.revisions/`）与指向数据
  目录外的符号链接都不是候选，既不算命中也不算未读）：
  - 恰好一个文件携带该 id：返回该条目（响应由扫描时读到的字节构建，不重开文件）。
  - 两个及以上文件携带：`JOURNAL_ID_AMBIGUOUS`，`error.details.rel_paths`
    点名每个文件；绝不静默任选。
  - 没有文件携带且扫描完整：`JOURNAL_NOT_FOUND`。
  - 没有文件携带且扫描不完整（某目录无法列出或某文件无法读取）：
    `JOURNAL_LOOKUP_INCOMPLETE`，`error.details.unread_paths` 给出未能读取的
    路径数；绝不报 `JOURNAL_NOT_FOUND`。
  - 恰好一个文件携带但扫描不完整：仍返回该条目，并在 `data.lookup.unread_paths`
    报告未读路径数——一个永远读不出的杂散文件不会让整个档案的 id 查找失效。
  - 扫描中每个文件只读一次；UTF-8 解码失败的文件按"无法读取"计入未读数。
- `--path` / 路径形 `--id` 拒绝空路径、绝对路径、NUL 字节、路径遍历，以及不匹配
  `Journals/YYYY/MM/life-index_YYYY-MM-DD_NNN.md` 的输入。
- `journal list --recent` 只扫描 `Journals/YYYY/MM/life-index_*.md`，不会返回
  `INDEX.md`、topic/year/month 派生索引或其他非 journal 文件。
- `batch-get` 可混用 path 与 id 选择器；条目顺序与该命令既往行为一致：先全部
  `--path`（按给出顺序），再全部 `--id`（按给出顺序）。两个选择器解析到同一
  文件时只产生一个条目，位置在该文件第一次被选到处；若其中一个是 id 选择器，
  该条目由 id 扫描的那次读取构建（一次路径重读不会取代它）。任一选择器失败
  （缺失路径、`JOURNAL_ID_AMBIGUOUS`、`JOURNAL_LOOKUP_INCOMPLETE`、未找到的
  id）都使整批失败；`--id` 值两端的空白在分类前剥除（`get` 与 `batch-get`
  同一规则）。

### `journal get` 返回值

```json
{
  "success": true,
  "schema_version": "m16.journal.v1",
  "data": {
    "id": "5f0d3b6a9c214e7f8d2ab3c4d5e6f701",
    "rel_path": "Journals/2026/05/life-index_2026-05-28_001.md",
    "journal_route_path": "2026/05/life-index_2026-05-28_001.md",
    "metadata": {
      "title": "示例日志",
      "date": "2026-05-28",
      "id": "5f0d3b6a9c214e7f8d2ab3c4d5e6f701",
      "attachments": []
    },
    "content": "# 示例日志\n\n正文内容",
    "attachments": [],
    "word_count": 3
  },
  "error": null
}
```

字段语义：

| 字段 | 类型 | 说明 |
|------|------|------|
| `data.id` | string \| null | 文件存储的持久 entry id（合法时），文件没有合法 id 时为 `null`；从不是路径 |
| `data.rel_path` | string | 相对 `LIFE_INDEX_DATA_DIR` 的 journal 路径 |
| `data.journal_route_path` | string | 去掉 `Journals/` 前缀后的路由友好路径 |
| `data.metadata` | object | frontmatter 解析结果 |
| `data.content` | string | journal 正文，不含 frontmatter；带碎片更正 note 的文件这里始终是**原文**（note 区被剥离） |
| `data.notes` | array | 碎片更正 note 列表（additive），每项 `id` / `noted_at` / `by` / `text` / `based_on`；无 note 的文件为空数组。语法见 `docs/ARCHITECTURE.md` 的*碎片更正 note 存储形态*；其 `notes_boundary` 是 note 机制的内部 frontmatter 键，只有 `fragment note` 写它，任何命令都不接受它作为输入（`write` 以 `E0001` 拒绝并点名该字段） |
| `data.notes_malformed` | boolean | 仅在 note 区损坏时出现（additive，为 true）：`content` 仍是原文，`notes` 只含损坏点之前成功解析的 note |
| `data.attachments` | array | 从 frontmatter `attachments` 规范化后的附件元数据 |
| `data.word_count` | int | 基于**原文**的轻量计数：CJK 字符按字符计，非 CJK 字母数字连续片段按词计；纯非 CJK 文本保持空白分词口径 |
| `data.lookup` | object | 仅按 id 读取且扫描不完整时出现（additive）：`{"unread_paths": <n>}`，条目已找到，但档案里有 n 个路径没读出来 |

附件项字段与 `attachment` 读取侧一致，当前包含
`raw_path`、`path`、`name`、`description`、`source_url`、`content_type`、`size`。

`journal get`（含 `--id` / `batch-get` 的 id 选择器）只服务 live fragment：day
digest 携带的 `id` **不能**通过它解析，`--path` 也不服务 digest（见
`docs/ARCHITECTURE.md` §4.8）。读取 digest 请用 `digest show --id`。

### `journal batch-get` 返回值

`batch-get` 是 `journal get` 的有界批量形态，用于 agent 在确定性窄化后减少
多次 CLI 往返。它复用同一套路径校验与读取语义（含 `content` 为原文、`notes` /
`notes_malformed` 的 note 语义），不做排序、筛选或事实判断。

```json
{
  "success": true,
  "schema_version": "m16.journal.v1",
  "data": {
    "items": [
      {
        "id": "5f0d3b6a9c214e7f8d2ab3c4d5e6f701",
        "rel_path": "Journals/2026/05/life-index_2026-05-28_001.md",
        "journal_route_path": "2026/05/life-index_2026-05-28_001.md",
        "metadata": {"title": "示例日志", "date": "2026-05-28", "id": "5f0d3b6a9c214e7f8d2ab3c4d5e6f701"},
        "content": "# 示例日志\n\n正文内容",
        "attachments": [],
        "word_count": 3
      }
    ],
    "total_requested": 1,
    "total_found": 1,
    "max_items": 50
  },
  "error": null
}
```

### `journal list --recent` 返回值

```json
{
  "success": true,
  "schema_version": "m16.journal.v1",
  "data": {
    "items": [
      {
        "id": "5f0d3b6a9c214e7f8d2ab3c4d5e6f701",
        "rel_path": "Journals/2026/05/life-index_2026-05-28_001.md",
        "journal_route_path": "2026/05/life-index_2026-05-28_001.md",
        "title": "示例日志",
        "kind": "fragment",
        "display_label": "示例日志",
        "date": "2026-05-28",
        "metadata": {"id": "5f0d3b6a9c214e7f8d2ab3c4d5e6f701"},
        "attachments": [],
        "word_count": 3
      }
    ],
    "total_matches": 1,
    "total_found": 1,
    "limit": 20,
    "offset": 0,
    "has_more": false,
    "sort": "date_desc",
    "unreadable_paths": [],
    "unreadable_count": 0
  },
  "error": null
}
```

列表项不返回 `content`，用于目录、最近日志列表和后续 `journal get` 导航。
`total_matches` 是分页前匹配总数，`total_found` 是本次返回条数。每项的 `id`
取自该文件自己读到的 frontmatter（无合法 id 时为 `null`）。`unreadable_paths`
与 `unreadable_count` 是 additive 字段：不是合法 UTF-8 的文件无法读取，它被
跳过并以相对 `LIFE_INDEX_DATA_DIR` 的路径列在 `unreadable_paths` 中，也不计入
`total_matches`。

`title` 是文件所写的标题，无标题 fragment 为空字符串（不是占位符）；展示时
用 `display_label`（规则见 `docs/ARCHITECTURE.md` 的*条目标签规则*一节），`kind` 是文件名
种类（如 `"fragment"`）。

**`entry_kind`（内容身份判别，additive）**：`journal get` / `journal list` /
`search`（parsed metadata 与 content 路径）/ `timeline` / `on-this-day` 的条目另带
`entry_kind`，它是"原始碎片 vs 结构化日志"的权威判别字段：`"fragment"` = 经
`fragment add` 落盘的新形态原话碎片；`"journal"` = 结构化标题日志（`write` 生成，
或碎片命名但 frontmatter 无合法碎片身份的旧文件）；其余值（`digest` 等）照文件
种类。调用方据此分流后续操作——`entry_kind == "fragment"` 走 `fragment note`
更正、`entry_kind == "journal"` 走 `edit`。旧 `kind` 字段保持纯文件名分类不变、
仅作向后兼容（它可能把旧结构化文件也标成 `"fragment"`），不得再单独作为
内容身份判据。拿不到 frontmatter 的表面（如 FTS 索引行结果）保持旧 shape
（不带 `entry_kind`），绝不猜测。

### 错误行为

错误以 JSON 输出到 stdout，并以非零状态码退出：

```json
{
  "success": false,
  "schema_version": "m16.journal.v1",
  "data": null,
  "error": {
    "code": "JOURNAL_NOT_FOUND",
    "message": "No entry file carries this id.",
    "details": {"id": "0123456789abcdef0123456789abcdef"}
  }
}
```

部分错误（`JOURNAL_ID_AMBIGUOUS`、`JOURNAL_LOOKUP_INCOMPLETE`、按 id 未找到）
在 `error.details` 里携带机器可读细节（additive）；其余错误保持
`code` + `message` 两键。

当前错误码：

| code | 说明 |
|------|------|
| `JOURNAL_PATH_INVALID` | journal 引用为空、绝对路径、包含 NUL、路径遍历，不匹配 journal 路径格式，或解析后实际是 digest / 派生索引文件（同名符号链接指向 digest 时不作为条目读取） |
| `JOURNAL_NOT_FOUND` | journal 文件不存在（按 id 查找时：扫描完整但无文件携带该 id） |
| `JOURNAL_ID_AMBIGUOUS` | 两个及以上文件携带同一 id；`details.rel_paths` 点名每个文件 |
| `JOURNAL_LOOKUP_INCOMPLETE` | 无文件携带该 id 且扫描不完整；`details.unread_paths` 给出未能读取的路径数 |
| `JOURNAL_ARGUMENT_INVALID` | 参数无效：负数 `--limit` / `--offset`、既不是合法 id 也不以 `Journals/` 开头的 `--id` 值等 |
| `JOURNAL_BATCH_TOO_LARGE` | `batch-get` 请求超过单次批量读取上限 |
| `JOURNAL_READ_FAILED` | 读取 journal 时发生 OS 错误，或文件不是合法 UTF-8 |

### schema_version Policy

`journal` emits top-level `schema_version = "m16.journal.v1"`.
Top-level fields and `data` field names are stable; additive metadata fields may
be added without a version bump. A version bump will accompany any
backward-incompatible payload change. `notes` / `notes_malformed` are such
additive fields: files carrying notes did not exist before the notes feature,
so no contract version bump accompanies them.

`m16.journal.v1` is a **breaking change** of the payload: in `get`, every
`batch-get` item and every `list` item, `id` was the entry's `rel_path` and is
now the durable entry id stored in the file's frontmatter (`null` when the file
has none); `rel_path` is unchanged. The bump also introduces the `--id <durable
id>` selector, the `JOURNAL_ID_AMBIGUOUS` / `JOURNAL_LOOKUP_INCOMPLETE` errors
and the additive `data.lookup.unread_paths` field. Consumers that used `id` as
a path must read `rel_path` instead.

---

## index-tree

### 端点

```bash
life-index index-tree materialize --from 2026-03 --to 2026-06 --json
life-index index-tree materialize --from 2026-03 --to 2026-06 --incremental --json
life-index index-tree freshness --from 2026-03 --to 2026-06 --json
life-index index-tree ensure --from 2026-03 --to 2026-06 --json
life-index index-tree discover --from 2026-03 --to 2026-06 --facet location --facet project --json
life-index index-tree navigate --from 2026-03 --to 2026-06 --filter "location=London, United Kingdom" --filter "project=Life Index" --json
life-index index-tree navigate --entity-neighbors "Alice" --entity-relation works_on --json
python -m tools index-tree navigate --from 2026-03 --to 2026-06 --filter "project=Life Index" --json
```

`index-tree` 是 Index Tree Evidence Navigation 公共契约。Canonical navigation
主路径是 Index B 物化、freshness guard、facet 值发现、结构化导航和显式 entity-neighbor 遍历，供 host
agent 做有界候选集规划和读取。`nodes`、`lens`、`shadow` 是 debug-only legacy
诊断接口：保留兼容和内部排障，不作为 host-agent retrieval/navigation playbook，不应出现在
agent 面向的主流程示例中。

`nodes`、`lens`、`shadow` 不会写入或修改 journal、index、cache、attachment 或任何
durable data。`materialize` 只写 `.life-index/index-b/` 下可重建的导航文档和
`manifest.json` 哈希清单，不写 journal、attachment 或 durable truth source。
自 Index B schema `m31.index_tree.index_b.v1` 起，现役有效 day digest
（准入规则见 `docs/ARCHITECTURE.md` §4.8 *C3 现役日稿投影*）被确定性投影进
Index B：root/year/month frontmatter 携带 `entry_count`（仅用户条目，绝不被
digest 膨胀）、`digest_count`、`day_count`；月文档新增 `## Digest Pointers` 与
`## Digest Facets`；manifest 每个 scope 记录三个计数。digest 创建、纯元数据重写
或删除都会使相关 scope 的 source hash 失配并触发重建；未准入的 digest 文件不参与
投影，只在 `digest_skipped` 里逐项列出。
`freshness` 只读并比较 journal 内容哈希；`ensure` 在 Index B 缺失或陈旧时尝试刷新，
并在成功刷新后报告刷新后的 `freshness`。刷新失败则返回 journal fallback pointers。`discover` 只枚举调用方请求的 facet 值菜单；
`navigate` 只执行调用方给定的结构化谓词，不会从自然语言推断 facet、实体或关系。Journal 仍是唯一
truth source；index、lens、shadow report、Index B docs 和 manifest 都是可重建派生产物。

### 通用返回 Envelope

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.nodes",
  "generated_at": "2026-05-31T00:00:00Z",
  "data": {},
  "errors": []
}
```

错误时：

```json
{
  "success": false,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.lens",
  "generated_at": "2026-05-31T00:00:00Z",
  "data": null,
  "errors": [
    {
      "code": "INDEX_TREE_INVALID_SIGNAL",
      "message": "signal must be one of ['topic', 'people', 'project'], got 'mood'",
      "details": {"signal": "mood", "allowed": ["topic", "people", "project"]}
    }
  ]
}
```

### Debug-only legacy diagnostics

以下接口保留用于兼容、内部诊断和回归测试。Host-agent 查询流程应使用
`ensure`、`discover`、`navigate`；不要把 `nodes`、`lens`、`shadow` 当作事实检索、
facet 导航或 ranking API。

```bash
life-index index-tree nodes --level all --json
life-index index-tree nodes --level month --json
life-index index-tree lens --signal topic --json
life-index index-tree lens --signal people --json
life-index index-tree lens --signal project --json
life-index index-tree shadow --query "Alpha" --json
python -m tools index-tree nodes --level month --json
```

### `nodes`

`nodes` 是 debug-only legacy 诊断接口。它输出 root/year/month 节点摘要、
freshness、entry refs 和可导航 frontmatter 信号。所有路径均为相对
`LIFE_INDEX_DATA_DIR` 的 POSIX-style 路径；不得出现绝对路径。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.nodes",
  "data": {
    "truth_source": "journals",
    "level": "month",
    "nodes": [
      {
        "node_id": "month:2026-03",
        "level": "month",
        "relative_path": "Journals/2026/03/index_2026-03.md",
        "entry_count": 1,
        "freshness": "fresh",
        "entry_refs": [
          {
            "relative_path": "Journals/2026/03/life-index_2026-03-14_001.md",
            "signals": {"topic": ["work"]},
            "node_ref": {
              "type": "month",
              "node_id": "month:2026-03",
              "id": "Journals/2026/03",
              "path": "Journals/2026/03/index_2026-03.md"
            }
          }
        ],
        "signal_coverage": {
          "topic": {"entries_in_scope": 1, "present": 1, "parseable": 1}
        }
      }
    ]
  },
  "errors": []
}
```

### `lens`

`lens` 是 debug-only legacy 诊断接口。它输出 `topic`、`people`、`project`
三类 allowlisted frontmatter signal 的跨时间派生视图。它是 diagnostic aid，不是
事实裁决、host-agent 导航主路径或 persona/relationship judgment。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.lens",
  "data": {
    "truth_source": "journals",
    "privacy_level": "same_as_journals",
    "signal": "topic",
    "coverage": {"entries_in_scope": 2, "present": 2, "parseable": 2},
    "items": [
      {
        "value": "work",
        "count": 1,
        "node_refs": [{"type": "month", "node_id": "month:2026-03"}],
        "evidence_paths": ["Journals/2026/03/life-index_2026-03-14_001.md"],
        "freshness": ["fresh"]
      }
    ]
  },
  "errors": []
}
```

### `shadow`

`shadow` 是 debug-only legacy 诊断接口。它输出 Search Shadow Mode 诊断。它只报告
candidate narrowing、baseline subset 检查、stale/missing index disable reason 和
dropped-path evidence；不会改变 `search` 或 `smart-search` 默认 ranking / order /
output semantics，也不是 ranking API。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.shadow",
  "data": {
    "query": "Alpha",
    "enabled": true,
    "diagnostic_only": true,
    "baseline_paths": ["Journals/2026/03/life-index_2026-03-14_001.md"],
    "shadow_candidate_paths": ["Journals/2026/03/life-index_2026-03-14_001.md"],
    "recall_preserved": true,
    "dropped_paths": [],
    "default_search_mutated": false,
    "default_smart_search_mutated": false
  },
  "errors": []
}
```

### `materialize`

`materialize` 为指定月份范围写入确定性 Index B facet 导航文档。输出目录固定为
`.life-index/index-b/`，以 root/year/month 三层组织。文档包含
weather/location/topic/project/tag/people facet 的计数，以及指向下层导航文档或 journal
条目的相对路径。它同时写入 `manifest.json`，记录每个 root/year/month scope 的
journal 内容哈希和文档哈希。它不做 LLM 摘要，不改变 search / smart-search ranking。
带 `--incremental` 时，只重写陈旧 scope 及其受影响祖先，不重写仍 fresh 的 sibling
月份文档。仅含准入 digest（零条目）的月份同样会生成月文档，digest 永不缺席：root 与
year 文档的 `## Child Nodes` 表同时列出条目数与 digest 数，纯 digest 的年/月也出现在
其中。当前来源已不再产生的 scope（例如删掉最后一条 digest 的纯 digest 月）的过期
Index B 文档会被删除，路径记录在 `unlinked_docs`。渲染 Markdown 与计算 manifest
`source_hash` 使用同一份读取快照：一次读取同时带走条目字节哈希与准入 digest 的
`file_sha256`，因此渲染后的文件改动不会被误标成已刷新。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.materialize",
  "data": {
    "truth_source": "journals",
    "artifact": "index-b",
    "schema_version": "m31.index_tree.index_b.v1",
    "output_dir": ".life-index/index-b",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "entry_count": 42,
    "digest_count": 3,
    "day_count": 41,
    "digest_skipped": [],
    "year_count": 1,
    "month_count": 4,
    "facets": ["weather", "location", "topic", "project", "tag", "people"],
    "written_docs": [
      ".life-index/index-b/INDEX.md",
      ".life-index/index-b/Journals/2026/index.md",
      ".life-index/index-b/Journals/2026/03/index.md",
      ".life-index/index-b/manifest.json"
    ],
    "skipped_fresh_docs": [],
    "incremental": false,
    "freshness_before": {
      "fresh": false,
      "stale_scopes": ["root", "year:2026", "month:2026-03"],
      "fresh_scopes": [],
      "removed_scopes": [],
      "manifest_present": false
    },
    "dry_run": false
  },
  "errors": []
}
```

### `freshness`

`freshness` 只读当前 journals 和 `.life-index/index-b/manifest.json`，重算每个
root/year/month scope 的 source hash。任何 journal 或准入 digest 内容哈希、skip
ledger、manifest schema 版本、生成文档哈希、范围或 scope 缺失不匹配都会标为 stale
（原因包括 `source_hash_mismatch` 与 `schema_version_mismatch`）。manifest 里仍记录、
但当前来源已不再产生的 scope（例如删掉最后一条 digest 的纯 digest 月）同样标为 stale
（原因 `scope_removed`，并列入 `removed_scopes`），`materialize` 随后删除它的过期
文档。它不写入任何文件。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.freshness",
  "data": {
    "truth_source": "journals",
    "artifact": "index-b",
    "schema_version": "m31.index_tree.index_b.manifest.v1",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "entry_count": 42,
    "digest_count": 3,
    "day_count": 41,
    "digest_skipped": [],
    "year_count": 1,
    "month_count": 4,
    "fresh": false,
    "stale_scopes": ["root", "year:2026", "month:2026-03"],
    "fresh_scopes": ["month:2026-04", "month:2026-05", "month:2026-06"],
    "removed_scopes": [],
    "reasons": {"month:2026-03": "source_hash_mismatch"},
    "manifest_present": true
  },
  "errors": []
}
```

### `ensure`

`ensure` 是 consumer-friendly guard。它先执行 freshness check；若 Index B 陈旧或缺失，
则尝试 `materialize --incremental`。刷新成功时返回 `source: "index-b"`，
`freshness_before` 保存刷新前状态，`freshness` 保存刷新后状态。如果刷新失败，返回
`source: "journals"` 和 journal entry pointers，调用方应直接读取这些 journal 条目，
而不是把 Index B 缺失当作查询失败。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.ensure",
  "data": {
    "source": "journals",
    "artifact": "index-b-fallback",
    "date_from": "2026-03",
    "date_to": "2026-03",
    "entry_count": 1,
    "entries": [
      {
        "date": "2026-03-14",
        "title": "Fallback Work",
        "path": "Journals/2026/03/life-index_2026-03-14_001.md"
      }
    ],
    "fallback": {"used": true, "reason": "refresh failed"}
  },
  "errors": []
}
```

### `discover`

`discover` 在月份范围内返回一个紧凑的 facet 值菜单，供调用方 agent 自己选择相关值。
它只接受显式 facet 名称，不接受自然语言查询，不做相关性判断。当前支持的 facet 与
Index B 文档一致：`weather`、`location`、`topic`、`project`、`tag`、`people`。
默认菜单只包含这些前台元数据 facet。调用方也可以显式请求 `content_term`，返回指定
月份范围内 journal 标题和正文中已经出现的词项；这些值是语料观察结果，不是同义词、
概念词表或自然语言推断。遇到概念类问题时，调用方应先检查实际 facet 值菜单并从数据中
选择匹配值，不预设任何特定主题词表。

`project`、`people`、`location` 和 `tag` facet 会使用用户数据目录中的
`entity_graph.yaml` 显式 `primary_name` / `aliases` 做确定性规范化：`project` 只使用
project 实体，`people` 只使用 person 实体，`location` 只使用 place 实体，`tag` 允许所有
实体类型的精确图谱标签。`topic` 与 `weather` 不做规范化。无映射值保留 trim 后原值；
lookup key 使用 trim、空白折叠和 `casefold()`，但 canonical 输出保留图谱
`primary_name` 的原大小写。歧义 label fail-closed 为原值并在
`canonicalization.diagnostics` 中报告。图谱缺失或加载失败不会阻断导航；加载失败时
规范化降级为 no-op 并输出诊断。

顶层 `exhaustive` 由枚举事实推导而非硬编码 `true`：范围扫描完整执行
且未跳过任何候选时为 `true`；否则为 `false`，并在原生 `exhaustive_reasons` 数组中逐项
列出被跳过候选的 `{path, reason}`（digest 相关的跳过绝不混进这里，只出现在
`digest_skipped`）。

现役 day digest 以独立通道出现在菜单里：6 个元数据 facet 各自新增
`digest_values`（与用户条目 `values` 完全分开的列表，每项
`{"value", "count", "sample_digest_pointers"}`，每个准入 digest 每个 canonical
值至多计 1）；`content_term` **没有** `digest_values`——digest 正文词永不进入
`content_term` 词表。顶层另有 `scope_counts`
（`{"entry_count", "digest_count", "day_count"}`，`day_count` 是条目日期与准入
digest 日期并集的去重日历日数）、与之重复的顶层 `digest_count` / `day_count`，
以及 `digest_skipped`（全档未准入 digest 文件的 `{"path", "reason"}` 台账，reason
取 `invalid_filename_date` / `misplaced_digest` / `duplicate_day_digest` /
`unreadable_digest` / `invalid_digest` / `unreadable_directory`；与范围无关，
因为放错位置的 digest 没有明确的范围月）。同一响应还携带同语汇的 `retrieval_coverage`
（`retrieval_coverage.v1`）对象：`complete`/`partial` 与 `exhaustive` 一致，
`observed_total` 与 `returned` 均等于进入响应的范围条目数，`next_offset` 恒为 `null`
（无分页）。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.discover",
  "data": {
    "truth_source": "journals",
    "privacy_level": "same_as_journals",
    "source": "index-b",
    "artifact": "index-b",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "operation_model": "deterministic_navigation.v1",
    "selection_contract": "host_agent_selects_values; tool_executes_only",
    "exhaustive": true,
    "exhaustive_reasons": [],
    "facets": {
      "location": {
        "facet": "location",
        "value_count": 1,
        "values": [
          {
            "value": "London, United Kingdom",
            "count": 2,
            "sample_entry_pointers": [
              "Journals/2026/03/life-index_2026-03-14_001.md"
            ],
            "raw_values": ["London, United Kingdom"]
          }
        ],
        "digest_values": [
          {
            "value": "London, United Kingdom",
            "count": 1,
            "sample_digest_pointers": ["Journals/2026/03/digest_2026-03-15.md"]
          }
        ]
      }
    },
    "canonicalization": {
      "status": "active",
      "canonicalization_hash": "sha256-like-hex",
      "diagnostics": []
    },
    "coverage": {"candidate_count": 2, "facet_count": 1},
    "scope_counts": {"entry_count": 2, "digest_count": 1, "day_count": 2},
    "digest_count": 1,
    "day_count": 2,
    "digest_skipped": [],
    "retrieval_coverage": {
      "schema_version": "retrieval_coverage.v1",
      "status": "complete",
      "observed_total": 2,
      "returned": 2,
      "next_offset": null,
      "partial_reasons": [],
      "limits_applied": []
    },
    "navigation_docs": [".life-index/index-b/INDEX.md"],
    "extension_points": ["entity_neighbors"]
  },
  "errors": []
}
```

### `navigate`

`navigate` 在已物化的 Index B 范围上执行确定性结构化导航。它只接受显式谓词：
`--filter facet=value`，重复 `--filter` 表示跨 facet 交集，同一个 filter 内的
`value1||value2` 表示该 facet 的确定性 OR。当前支持的 facet 与 Index B 文档一致：
`weather`、`location`、`topic`、`project`、`tag`、`people`。`content_term` 也可作为
显式过滤 facet，用于匹配调用方已从 `discover --facet content_term`、`search` 或其他
确定性读取中观察到的正文词项。工具不会从自然语言推断应该查哪个 facet；调用方 agent
负责规划和选择谓词。

facet filter 与 `discover` 使用同一套确定性规范化。调用方可以传规范名或显式 alias；
工具会在执行谓词前映射到同一 canonical value。alias lookup 大小写不敏感，显示值保留
图谱 `primary_name` 的原样大小写。规范化不改变 journal 事实来源，不猜测未写入图谱的
同义词，也不做模糊或标点启发式合并。`content_term` 是正文观察词，不使用
`entity_graph.yaml` alias 规范化。

关系型问题可使用同级确定性 op：`--entity-neighbors ENTITY`。调用方 agent 选择实体、
可选 `--entity-relation RELATION` 和 `--entity-max-hops N`；工具只遍历
`entity_graph.yaml` 中显式存在的关系边，返回相邻实体、连接边、关系类型、权重和边上
已经记录的 `supporting_journal_ids`。如果当前 graph 边没有支撑 journal id，工具不会猜测
journal 候选，`entry_pointers` 可为空；调用方可用返回的实体邻居继续规划下一步确定性读取或
搜索。

`navigate` 先执行 `ensure`。Index B fresh 或成功刷新时返回 `source: "index-b"` 和
本次范围涉及的 `navigation_docs`；刷新失败时可返回 journal fallback source。返回的
`entry_pointers` 是候选 journal 路径，调用方仍需用 `journal batch-get` 或 `journal get`
读取 journal 内容后才能引用为事实证据。

现役 day digest 作为**独立记录**参与匹配并单独返回，绝不混入
`count` / `entries` / `entry_pointers`（这三者 100% 仅用户条目，永不出现
`digest_*.md` 路径）：

- 顶层新增 `scope_counts` / `match_counts`（各含 `entry_count` / `digest_count` /
  `day_count`；`scope_counts` 描述过滤前的整个范围，`match_counts` 描述过滤后的
  匹配集，其中 `day_count` 是匹配条目与匹配 digest 的日期并集去重数），以及范围级
  `digest_count` / `day_count` / `digest_skipped`（语义同 `discover`）。
- 新增 `digest_pointers`（匹配 digest 的 rel_path 列表）与 `digests[]`：每项
  `{"kind": "digest", "date", "title", "display_label", "rel_path", "id",
  "revision", "written_by", "input_count", "input_paths", "matched_facets"}`。
  digest 的读取入口是 `digest show --date YYYY-MM-DD`（核对 `stale_reasons`），
  再用 `digests[].input_paths` → `journal batch-get` 验证用户原话——**绝不把
  digest 路径传给 `journal batch-get`**。
- 匹配规则（零泄漏 + 按记录 AND）：每个 digest 只用**自己存储的描述字段**满足
  全部 facet 条件；同一天的 write journal 与 digest 绝不合并字段凑条件；
  查询含任何 `content_term` 或 `entity_neighbors` 操作时 `digests` 与
  `digest_pointers` 必为空 `[]`（digest 永不进入正文词表或实体图）。
与 `discover` 相同，顶层 `exhaustive` 由枚举事实推导而非硬编码 `true`：
枚举完整执行且无跳过候选才为 `true`，否则为 `false` 并在原生 `exhaustive_reasons`
数组中逐项列出跳过项的 `{path, reason}`；同响应携带同语汇的 `retrieval_coverage`
对象（`complete`/`partial` 与 `exhaustive` 一致；`observed_total`=`returned`=进入响应
的范围条目数；`next_offset` 恒为 `null`）。注意区分：`entity_neighbors[]` 内每个操作
自带的 `exhaustive` 描述的是该次实体图遍历是否因 limit 截断，与本响应级枚举穷尽性是
两个不同字段。
对于干净的 facet 计数或枚举问题，当响应级 `exhaustive` 为 `true`（即
`retrieval_coverage.status` 为 `"complete"`）时，`count`、`entries` 和 `entry_pointers`
是穷尽候选源；调用方应仅读取支撑答案所需的有界 journal 条目（例如边界日期、代表条目
或用于消除日期缺口歧义的条目），不应在成功穷尽导航后默认重启宽泛搜索；
`exhaustive=false` 时应先核对 `exhaustive_reasons` 再决定下一步。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.navigate",
  "data": {
    "truth_source": "journals",
    "privacy_level": "same_as_journals",
    "source": "index-b",
    "artifact": "index-b",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "operation_model": "deterministic_navigation.v1",
    "operations": [
      {
        "type": "facet_value_filter",
        "facet": "location",
        "values": ["London, United Kingdom"],
        "match": "any"
      },
      {
        "type": "facet_value_filter",
        "facet": "project",
        "values": ["Life Index"],
        "match": "any"
      },
      {
        "type": "entity_neighbors",
        "entity": "Alice",
        "max_hops": 1,
        "relations": ["works_on"]
      }
    ],
    "implemented_extensions": ["entity_neighbors"],
    "exhaustive": true,
    "exhaustive_reasons": [],
    "count": 1,
    "entry_pointers": ["Journals/2026/03/life-index_2026-03-14_001.md"],
    "entries": [
      {
        "date": "2026-03-14",
        "title": "Facet Work",
        "path": "Journals/2026/03/life-index_2026-03-14_001.md",
        "matched_facets": {
          "location": ["London, United Kingdom"],
          "project": ["Life Index"]
        }
      }
    ],
    "entity_neighbors": [
      {
        "query": "Alice",
        "status": "ok",
        "resolved_entity": {
          "id": "person-alice",
          "type": "actor",
          "attributes": {"kind": "human"},
          "primary_name": "Alice",
          "aliases": []
        },
        "max_hops": 1,
        "relations": ["works_on"],
        "exhaustive": true,
        "neighbor_count": 1,
        "neighbors": [
          {
            "entity_id": "project-atlas",
            "entity_type": "project",
            "primary_name": "Atlas",
            "aliases": [],
            "hops": 1,
            "edges": [
              {
                "source": "person-alice",
                "target": "project-atlas",
                "relation": "works_on",
                "direction": "outgoing",
                "weight": 1.0,
                "supporting_journal_ids": [
                  "Journals/2026/03/life-index_2026-03-14_001.md"
                ]
              }
            ]
          }
        ]
      }
    ],
    "navigation_docs": [
      ".life-index/index-b/INDEX.md",
      ".life-index/index-b/Journals/2026/index.md",
      ".life-index/index-b/Journals/2026/03/index.md"
    ],
    "coverage": {
      "candidate_count_before_filters": 2,
      "candidate_count_after_filters": 1,
      "filter_count": 3,
      "facet_filter_count": 2,
      "entity_neighbor_operation_count": 1,
      "entity_neighbor_supporting_journal_count": 1
    },
    "retrieval_coverage": {
      "schema_version": "retrieval_coverage.v1",
      "status": "complete",
      "observed_total": 2,
      "returned": 2,
      "next_offset": null,
      "partial_reasons": [],
      "limits_applied": []
    },
    "fallback": {"used": false, "reason": null},
    "extension_points": ["entity_neighbors"]
  },
  "errors": []
}
```

### GUI / Consumer 边界

- GUI 只能消费 `index-tree` public JSON envelope；不得读取私有开发 artifact。
- GUI 不得把 lens / shadow diagnostic 当作 truth claim；展示时应保留 evidence paths / node refs。
- GUI 不得绕过 CLI 写入 `Journals/`、`attachments/` 或任何 durable data。
- `frontmatter_signals`、lens value、people/project/location 等 key 可能含真实人名、项目名或地点；隐私等级等同 journal。
- `shadow` 仅诊断，不是 ranking API。任何 search / smart-search ranking 变更必须另走授权和 recall-preservation gate。

### schema_version Policy

`index-tree` emits top-level `schema_version = "m31.index_tree.v1"`.
Existing fields and semantics are stable. Additive optional fields may be added
without a schema bump. Backward-incompatible shape or semantic changes require
a new schema version.

---

## import

### 端点

```bash
life-index import plan --source fixture.import_records --input <fixture.json> --json
life-index import plan --source media.photo_timeline --input <photo-dir> --json
life-index import run --plan <plan.json> --confirm <import_id> --json
life-index import run --plan <plan.json> --confirm <import_id> --source-root <photo-dir> --json
life-index import status --import-id <import_id> --json
life-index import rollback --import-id <import_id> --json
python -m tools import plan --source fixture.import_records --input <fixture.json> --json
```

`import` 是 Tranche A batch import provider contract。它是 durable journal /
attachment 写入的唯一 owner；GUI 或高级模块只能消费 plan、请求 confirmed
run、查询 status、触发 rollback，不能直接写 `Journals/` 或 `attachments/`。

当前 source adapters：

| source | 输入 | 状态 | 说明 |
|---|---|---|---|
| `fixture.import_records` | fixture JSON | Tranche A stable | contract tests 和后续 adapter 对齐用 fixture adapter |
| `media.photo_timeline` | 本地 JPEG/HEIC/HEIF 目录 | Tranche B additive | 通过 Pillow（及 `pillow-heif`）读取 JPEG/HEIC/HEIF EXIF，生成照片 timeline import proposals |

`media.photo_timeline` 支持 `.jpg` / `.jpeg`，并在 `pillow-heif` 可注册时原生支持
`.heic` / `.heif`（保留原始字节、`.heic` / `.heif` 目标扩展名与
`image/heic` / `image/heif` media type）。它提取 capture time、GPS
（可选）、camera make/model（可选）、orientation、content SHA-256、
size、media type，并生成 deterministic journal + attachment proposal。
`import plan` 不写 durable data，不暴露绝对 source path；attachment 中的
`source_rel_path` 只是相对 `--source-root` 的文件名/相对路径，用于
`import run` 复制原始照片字节。社媒 export parsing、Google Photos sidecar
解析、AI drafting、GUI flow 不属于当前命令契约。

### 通用返回 Envelope

所有 `import` 子命令返回同一 envelope：

```json
{
  "schema_version": "import_job.v1",
  "success": true,
  "command": "import.plan",
  "data": {},
  "error": null
}
```

失败时：

```json
{
  "schema_version": "import_job.v1",
  "success": false,
  "command": "import.rollback",
  "data": null,
  "error": {
    "code": "IMPORT_ROLLBACK_CHECKSUM_MISMATCH",
    "message": "Rollback blocked.",
    "details": {},
    "retryable": false
  }
}
```

### `import_id` lexical contract

所有外部 `import_id` 与 plan 内的 `import_id` 在任何 per-parent path/lock、
review-plan、rollback manifest、ledger state 或 durable data 访问前，先做纯 lexical
校验（外层 transaction 取得 data-dir 内固定
`.life-index/import-jobs/ledger.lock` 及创建其父目录仍被允许）：

- parent：lowercase ASCII `[a-z0-9][a-z0-9_-]*`，长度 1..128；
  `CON` / `PRN` / `AUX` / `NUL` / `COM1..9` / `LPT1..9` 大小写不敏感地保留；
- child：`<valid-parent>#batch-[1-9][0-9]{0,8}`，parent 部分长度 1..128、整体总长
  不超过 144（parent 预算 128 + 固定后缀 `#batch-` 7 + 最多 9 位 sequence），sequence
  不得前导零且不超过 `999999999`；child 分支拥有**独立长度预算**，故一个合法 parent
  必然 mint 出合法 child——`run_batch` 追加 `#batch-<seq>` 后缀后，child id 不会超过
  ledger job-key gate 的闭合词法预算（避免系统自身 mint 出的 child id 在下次
  `_read_ledger` 被判为 `job_id_invalid` 的自我腐蚀）；
- parent-only surfaces：`confirm` 的 external override 与 plan id、`confirm --edit`、
  `stage` 的 external override 与 plan id、`review`、`rebind`、`preview`、batch
  `run --import-id`、legacy `run` 的 plan id 与非缺席 `--confirm`；
- parent-or-child surfaces：`status`、`rollback`（含 runner rollback）；
- `reviews --after` 是 opaque pagination cursor，不适用本 lexical contract。

parent-only surface 收到 canonical child 返回 `reason=child_syntax`。失败 envelope
的 error 精确为：

```json
{
  "code": "IMPORT_ID_INVALID",
  "message": "Import id is invalid.",
  "details": {"reason": "syntax"},
  "retryable": false
}
```

`details` 只含一个安全 `reason`，绝不回显原始输入。closed reasons 为
`type` / `empty` / `non_ascii` / `reserved_name` / `child_syntax` /
`child_parent_length` / `child_sequence` / `length` / `syntax` /
`outside_data_dir` / `containment_unavailable`；lexical precedence 为 type → empty →
non-ASCII → reserved name → child recognition/structure → child parent length →
child sequence → total length → syntax。绝对 Windows path、drive-relative path、
UNC、traversal、非 ASCII、malformed child 都在到达 filesystem/network helper 前确定
失败。

`confirm` / `stage` 若 external override 存在，先校验 override，再读取 plan
一次；有效到达的 plan 仍总是校验其 `import_id`，有效但不同的 override 继续作为
effective parent authority。legacy `run --plan` 的**缺席** `--confirm` 不是 hostile
id，继续返回 `IMPORT_CONFIRMATION_REQUIRED`；非缺席 confirm id 先做 lexical
校验，有效但与 plan 不匹配也继续返回 `IMPORT_CONFIRMATION_REQUIRED`。

### `import plan`

`plan` 是 dry-run，只读 source 和当前 data dir 状态，默认只向 stdout 输出
JSON，不写 journal、attachment、ledger、manifest 或 index。

返回 `data.schema_version = "import_plan.v1"`，核心字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `import_id` | string | `imp_YYYYMMDD_<hash>` 格式的本次计划 ID |
| `dry_run` | bool | 恒为 `true` |
| `source.source_fingerprint` | string | source adapter + source records 的稳定 SHA-256 |
| `plan_fingerprint` | string | plan 内容指纹 |
| `idempotency_key` | string | source + plan + target root 的幂等 key |
| `proposals[]` | array | 拟写入 journal / attachment proposal |
| `proposals[].proposal_fingerprint` | string | 单条 durable write proposal 指纹 |
| `write_set_preview.create_files[]` | array | 预计创建的相对路径 |
| `conflicts[]` | array | 现有目标路径冲突；Tranche A fail-closed |

`media.photo_timeline` attachment proposal 额外包含 `source_rel_path`。GUI
可以展示 `source_ref`、`source_sha256`、`target_rel_path`、`media_type`、
`size_bytes` 和 `copy_mode`，但不得自行读取照片、解析 EXIF、推导目标路径或
写 durable data。执行 `import run` 时，调用方应传回同一照片目录作为
`--source-root`；CLI 会在写入前校验 source hash/size 是否仍与 plan 匹配。

`media.photo_timeline` structured warnings/conflicts：

| code | severity | runnable | 说明 |
|---|---|---|---|
| `PHOTO_GPS_MISSING` | warning | yes | 没有 GPS metadata；不阻塞 run |
| `PHOTO_CAMERA_MISSING` | warning | yes | make/model metadata 缺失 |
| `PHOTO_ORIENTATION_MISSING` | warning | yes | orientation tag 缺失 |
| `PHOTO_UNSUPPORTED_FILE_SKIPPED` | warning | yes | 当前 tranche 不支持的文件被跳过 |
| `PHOTO_UNSUPPORTED_FORMAT` | warning | no | 明确不支持的相机 RAW 格式（如 `.dng` / `.cr2` / `.cr3` / `.nef` / `.arw` / `.raf` / `.orf` / `.rw2`），以及 `pillow-heif` 不可用时的 `.heic` / `.heif`（preview unavailable），不静默跳过；额外携带安全字段 `format`（如 `.dng` 或 `.heic`）与 `preview_available=false`，供 GUI 如实展示该限制 |
| `PHOTO_EXIF_UNREADABLE` | warning | yes | EXIF 无法读取，adapter 会降级并同时输出缺失 capture time conflict |
| `PHOTO_CAPTURE_TIME_MISSING` | conflict | no | 没有可信 capture date；阻塞 run |
| `PHOTO_CAPTURE_TIME_AMBIGUOUS` | conflict | no | 多个日期来源冲突；阻塞 run |
| `PHOTO_SOURCE_UNREADABLE` | conflict | no | 源文件无法读取 |
| `PHOTO_TARGET_PATH_CONFLICT` | conflict | no | 计划 journal 或 attachment path 已存在 |

### `import run`

`run` 先按 `--import-id` 选项是否出现确定性选择 route：

- 只有 `--import-id` 完全缺席时，才进入 legacy `--plan/--confirm` route；
- `--import-id` 一旦显式出现，就选择 batch route，再校验其值。显式空值或 lexical
  非法值返回既有 `IMPORT_ID_INVALID`；lexical 合法但未知的值返回既有
  `IMPORT_JOB_NOT_FOUND`；
- `--import-id` 与 `--plan/--confirm` 同时出现时，batch route 优先，legacy plan
  不执行。

legacy route 必须带 `--confirm <import_id>`，且 `<import_id>` 必须匹配 plan；缺席或
有效但不匹配仍返回 `IMPORT_CONFIRMATION_REQUIRED`，无效的非缺席 confirm 或无效的
plan `import_id` 返回 `IMPORT_ID_INVALID`。legacy route 按 create-only /
fail-closed 策略写入 plan 中的 journal 和 attachment path，并在写入前建立固定
ledger 和 rollback manifest。写出的 journal frontmatter 由
`tools/lib/frontmatter.py` 的共享 serializer 生成：始终包含 `schema_version`，plan
的标量 `topic` 以单元素 canonical 数组写入，`title` / `date` / `tags` 按 YAML
安全转义后写入，正文为 plan 的 `content` 原样。每篇发布的 journal 还携带发布时
生成的持久条目 `id`（规则见 `docs/ARCHITECTURE.md` 的 *Entry identity* 一节；识别到
"已发布"的幂等重跑保留该文件里已存的 id）。

对 `media.photo_timeline`，`run` 还应带 `--source-root <photo-dir>`。CLI 只
使用该 root 解析 plan 中的 `source_rel_path`，并在复制 attachment 前校验
`source_sha256` 与 `size_bytes`；绝对 source path 不进入 plan fingerprint。

固定路径：

```text
.life-index/import-jobs/ledger.json
.life-index/import-jobs/ledger.lock
.life-index/import-jobs/<import_id>/rollback-manifest.json
```

所有 import ledger 读改写事务共用 `ledger.lock` 跨进程串行化；`ledger.json` 通过同目录
temp + fsync + atomic replace 更新。已存在但 malformed/torn/unreadable 的 ledger 返回
`IMPORT_LEDGER_CORRUPT`，绝不按空 ledger 重置或覆盖。

返回 `data.schema_version = "import_run.v1"`，核心字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `state` | string | `committed` / `already_committed` / `partially_committed` |
| `created_files[]` | array | 实际创建文件；每项含 `kind`、`rel_path`、`sha256_after`、`created_by_import`；M7 hard-link publish 还含 additive `size_bytes`、`publication_state` 与 `ownership_proof` |
| `rollback_manifest_rel_path` | string | 固定 rollback manifest 相对路径 |
| `post_run_actions.index_rebuild_recommended` | bool | Tranche A 不自动 index，只建议后续重建 |

重复运行同一 committed plan 返回 `state=already_committed`，不重复写入。
`running`、`failed`、`partially_committed` 不会被误报为 committed。

`run` 会在写 ledger 或 durable file 之前重新校验 plan 内容：

- journal / attachment `target_rel_path` 必须 resolve 在 `LIFE_INDEX_DATA_DIR`
  内；路径遍历或绝对路径属于 `IMPORT_PLAN_INVALID`；
- `proposal_fingerprint`、`plan_fingerprint`、`idempotency_key` 必须按当前
  plan 内容和目标 data dir 重新计算并匹配；
- `summary.conflict_count > 0`、顶层 `conflicts[]` 非空，或任一
  `proposals[].conflicts[]` 非空时，返回
  `IMPORT_PLAN_CONFLICTS_UNRESOLVED`，不创建 ledger 或 durable files。

### `import status`

`status` 从固定 ledger 和 rollback manifest 读取 job state，不启动 daemon、不扫
描 source、不推断未记录 job。

返回 `data.schema_version = "import_status.v1"`，核心字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `state` | string | `running` / `committed` / `partially_committed` / `rollback_failed` / `rolled_back` 等 |
| `counts` | object | planned/created journal 与 attachment 计数 |
| `rollback_available` | bool | 是否存在 rollback manifest |
| `rollback_manifest_rel_path` | string | 固定 manifest 相对路径 |

通过 lexical 校验但未知的 `import_id` 返回 `IMPORT_JOB_NOT_FOUND`；lexical 非法输入
返回 `IMPORT_ID_INVALID`。

### `import rollback`

`rollback` 只处理 manifest 中 `created_by_import=true` 的文件。删除前重新计算
当前 SHA-256 / size，并与 manifest 证据精确匹配；带 `ownership_proof` 的 M7 条目还
必须匹配 manifest 在 publish 前记录的 hard-link filesystem identity。任何已发布条目
的 checksum / size / identity mismatch 都会拒绝整个 rollback，返回
`IMPORT_ROLLBACK_CHECKSUM_MISMATCH`，不会删除部分文件。`prepared` 条目若遇到
create-only racing target 且 identity 不同，该 target 被证明不是 import-owned，rollback
只清理自己的 staging 并保留该 target，即使两者 bytes/checksum 相同。
初检通过后，rollback 在既有 shared journals lock 内完成 pending queue、所有 target /
staging 的最终 confinement / identity / SHA-256 / size 复检以及全部 unlink；任一最终
证据变化都在第一次删除前 fail closed。journals lock timeout/unavailable 返回可重试的
既有 `IMPORT_INTERNAL_ERROR`，删除数为零。

rollback 还会 resolve 每个 manifest path，确认目标仍在 `LIFE_INDEX_DATA_DIR`
内；路径遍历、绝对路径、非普通文件等 unsafe path 返回
`IMPORT_ROLLBACK_UNSAFE`，且不会删除任何文件。该错误 fail-closed，但外向 envelope
只含 locator-free 诊断（见下「Resolved path containment (R1b)」）：`reason`、计数与
`created_files` entry index——绝不回显原始 hostile 绝对/遍历路径（原始路径仅写入
用户自有 data dir 内的 durable manifest audit 记录）。

成功 rollback 后：

- created files 被删除；
- rollback manifest 保留为 audit evidence，并更新为 `state=rolled_back`；
- ledger job state 更新为 `rolled_back`；
- 再次 rollback 幂等返回 `rolled_back`。

### 错误码

| code | 说明 |
|---|---|
| `IMPORT_SOURCE_UNSUPPORTED` | 未知 source adapter |
| `IMPORT_SOURCE_UNREADABLE` | source / fixture 无法读取 |
| `IMPORT_ID_INVALID` | external / plan import id lexical 校验失败；不回显原始输入 |
| `IMPORT_PLAN_SCHEMA_UNSUPPORTED` | plan schema version 不支持 |
| `IMPORT_PLAN_INVALID` | plan JSON 缺少必要字段或语义非法 |
| `IMPORT_PLAN_CONFLICTS_UNRESOLVED` | plan 含 unresolved conflicts，Tranche A fail-closed |
| `IMPORT_CONFIRMATION_REQUIRED` | `run` 缺少匹配的 `--confirm <import_id>` |
| `IMPORT_CONFLICT_EXISTING_PATH` | 目标路径已存在且非同一幂等证据 |
| `IMPORT_IDEMPOTENCY_CONFLICT` | 同一 key 映射到不兼容 import job |
| `IMPORT_JOB_NOT_COMMITTED` | 同一 import/idempotency 记录存在但不是 committed 状态 |
| `IMPORT_WRITE_FAILURE` | durable write 在创建任何文件前失败 |
| `IMPORT_JOB_NOT_FOUND` | `status` / `rollback` 找不到 job |
| `IMPORT_ROLLBACK_MANIFEST_MISSING` | 缺失 rollback evidence |
| `IMPORT_ROLLBACK_CHECKSUM_MISMATCH` | rollback 文件当前 hash 与 manifest 不一致 |
| `IMPORT_ROLLBACK_UNSAFE` | rollback 会触碰非安全 import-owned 文件或逃逸 data dir |
| `IMPORT_LEDGER_CORRUPT` | 固定 ledger malformed/torn/unreadable；fail closed 且不重置/覆盖 |
| `IMPORT_INTERNAL_ERROR` | 未归类内部错误 |

#### Resolved path containment (R1b)

每个由 external / plan-contained / stored / newly-minted id 或 relative locator 派生的
import-job 路径，在首次使用前都会被 resolve 并按 component-wise（`relative_to`，非字符串
前缀）证明是 resolved data dir 的严格后代。任何 traversal、绝对路径、junction/reparse/
symlink 逃逸、sibling 前缀混淆、或 resolve 失败都在**产生任何 ledger / manifest / staging
/ attachment 副作用之前** fail closed：不创建/读取/删除根外文件，不预留 child job，source
字节不变，且错误输出不含 hostile 绝对路径或 traceback。

下列既有错误码为此新增**附加安全 `reason`**（在 `error.details.reason`，不改变既有 error 含义、
success shape 或 exit code 映射；`reason` 为开放描述，调用方不应视为闭合枚举严格校验）：

| code | additive `reason` | 触发 |
|---|---|---|
| `IMPORT_WRITE_FAILURE` | `job_path_not_confined` | run / batch 的 manifest 派生路径逃逸 data dir |
| `IMPORT_WRITE_FAILURE` | `review_path_not_confined` | confirm/stage/edit/review/run 的 parent job 路径逃逸（per-parent lock 之前）；rollback 对存储 `parent_review_job_id` 派生路径逃逸（同样 lock 之前） |
| `IMPORT_ROLLBACK_UNSAFE` | `rollback_manifest_path_not_confined` | 存储的 `rollback_manifest_rel_path` 为绝对/遍历/逃逸 locator |
| `IMPORT_ROLLBACK_UNSAFE` | `unsafe_manifest_entries` | manifest 中某 `created_by_import` 条目的 `rel_path` 逃逸 data dir，或其 `ownership_proof` 非法；`details` 另含 `unsafe_path_count` / `invalid_ownership_count` 与 `unsafe_entry_indices` / `invalid_ownership_entry_indices`（`created_files` 数组下标），均 locator-free、不回显原始路径 |
| `IMPORT_LEDGER_CORRUPT` | `import_jobs_area_not_confined` | `.life-index/import-jobs` 区域本身是逃逸 link（首次 ledger I/O 前） |
| `IMPORT_LEDGER_CORRUPT` | `review_plan_path_not_confined` | review-plan 派生路径逃逸 data dir（读写两侧均 raise，见下） |
| `IMPORT_LEDGER_CORRUPT` | `job_id_invalid` | 持久化 ledger 的某个 `jobs` key 非闭合词法 import id（path-like/遍历/非词法）；在首次 `_read_ledger` 读时 fail-closed（见下） |
| `IMPORT_LEDGER_CORRUPT` | `parent_authority_unrecoverable` | parent review job 缺失但 ledger 中存在其 batch child（`kind=="batch"` 且 `parent_review_job_id==parent`）时，从幸存 review plan rebuild 会把已导入 proposal 重置为 `confirmed`、`next_batch_sequence` 重置为 1（第二权威、re-import 风险），故 reconcile 的 rebuild 分支 fail-closed raise 而非 rebuild——覆盖 reconcile 的全部入口（status/confirm/edit/review/run/rollback，含 child rollback）；无 child 时仍保留 genuine first-confirm rebuild（既有行为不变） |
| `IMPORT_PLAN_INVALID` | `duplicate_runnable_target` | `run` 的 runnable 集合中两个 proposal 声称同一 canonical journal/attachment `target_rel_path`（legacy/crafted plan，或 allocation 漏洞残留）；在 batching transition / 首次 durable write **之前** fail-closed，绝不产生 partial publish。`details` 另含 `kind`（`journal`/`attachment`）与 `proposal_ids` |
| `IMPORT_PLAN_INVALID` | `source_facts_drift` | `run` 时从实际 source 文件 re-derive 的不可变 metadata（至少 `metadata_hash`，含 `capture_time` 的 value/source_tag/timezone_authority）与 plan 存储的 `source_facts` 不一致（plan 在 confirm 后被篡改：capture_time + coherently 重算的 metadata_hash）；在 publish **之前** fail-closed。source 无法 re-parse（不支持格式/不可读）同样 fail-closed。`details.proposals` 列出漂移 proposal ids |

附加 surfacing 说明：

- **`review_path_not_confined`（写路径，`IMPORT_WRITE_FAILURE`，`details.reason`）**：confirm/stage/
  edit/review/run 在取 per-parent lock **之前**证明 parent job 路径 confined。rollback 对其**存储的**
  `parent_review_job_id` 先做 lexical 校验——存储 locator 为绝对/遍历/逃逸值时先返回既有
  `IMPORT_ID_INVALID`（lexical 失败，`details.reason` 为 `syntax` 等），lexical 合法但解析逃逸时返回
  `review_path_not_confined`。所有这些写路径都在创建 lock 文件之前失败。
- **`review_plan_path_not_confined`（读+写路径，`IMPORT_LEDGER_CORRUPT`，`details.reason`）**：写入侧
  （`_write_review_plan_atomic`）与读取侧（`read_review_plan`，被 status/queue/preview 以及 `plan` 的
  去重扫描调用）在 review-plan 路径逃逸时均 **raise `ImportLedgerCorruptError`**，CLI 统一映射为
  `IMPORT_LEDGER_CORRUPT`。读取侧**绝不**把逃逸当作"plan 缺失"返回 `None`（否则 reconciliation 会误
  abort 一个 pending intent、甚至 `jobs.pop(parent_id)` 这种由 containment 失败引起的破坏性 in-root
  改动）。真正 confined 但磁盘上不存在的 plan 仍返回 `None`（既有"缺失"行为不变）。status 路径在
  per-parent lock 之前用同一 probe 也会 raise，故 ledger 字节/SHA、jobs、proposal_states、intent 全不变。
- **`job_id_invalid`（读+写路径，`IMPORT_LEDGER_CORRUPT`，`details.reason`）**：`_read_ledger` 在既有结构
  校验之后，对**每个** `jobs` key 用 `validate_import_id(key, allow_child=True)` 做闭合词法校验——任一 key
  非词法 import id（path-like/遍历/非词法）即 raise `ImportLedgerCorruptError(ledger_path, "job_id_invalid")`，
  CLI 统一映射为 `IMPORT_LEDGER_CORRUPT`，退出码映射不变。这是 R1c 的 single-point 闭合：一个敌意的
  durable `jobs` key 对**所有** consumer（status/`run`/`reviews` 读路径、`_derive_child_batches`/
  `_child_batch_projection` 的 `batches` 投影、`_reconcile_parent` 的 settled 扫描）都不可达——在读时
  fail-closed，故无修复、无路径派生、无泄漏、重复调用逐字节一致。敌意 key 值**绝不**进入 error
  （仅 `reason = "job_id_invalid"`）。这同时也**强制**了 `batches` 投影的 locator-free 语义：派生它的
  每个 job key 都已通过词法门，绝无 locator 能从 `data.batches[].import_id` 泄漏。
- **`staging_path_not_confined`（`IMPORT_WRITE_FAILURE` 的 `message` 文本，**非** `details.reason`）**：
  batch 的 staging 派生路径逃逸时，`_stream_copy` / `_publish_text_create_only` 返回
  `(False, "staging_path_not_confined")`，该字符串作为 `RuntimeError` 信息冒泡进 `IMPORT_WRITE_FAILURE`
  的 `message` 文本（形如 `"... staging_path_not_confined"`），**不**进入 `error.details.reason`
  （`details` 仍为 `child_id`/`parent_id`/计数）。它与上表中的 `details.reason` 是不同的 surfacing，
  这里明确区分，不混为一谈。
- **Windows 瞬态 manifest replace 内部重试（1.6.2+，非错误码 surfacing）**：原子写在做
  `os.replace` 时，若 Windows 抛出瞬态 share/access lock（`winerror` 5 access-denied / 32
  sharing-violation），内部做有界重试（最多 3 次 `os.replace` 尝试，退避 0.01s / 0.05s，
  仅两次 sleep）。该重试**不改变任何错误码、success shape 或 exit code**：仅 `os.name == "nt"`
  且 `winerror in {5, 32}` 可重试；不符合该重试资格的错误、非 Windows（即便 `winerror` 32）、以及
  mkdir / mkstemp / json write / fsync / containment / 路径错误一律不重试、首次即抛出。重试耗尽
  仍原样抛出最后一个 `OSError`，走既有 `IMPORT_WRITE_FAILURE` / manifest-guarded 补偿；成功则
  继续既有 directory fsync。这是首跑吸收瞬时锁的内部行为，不产生新的 operator-visible 错误。

合法的 contained 路径（普通 data dir、嵌套 job 目录、data dir 自身含 symlink 组件——两侧都
resolve）继续正常工作，不被误拒。

### schema_version Policy

`import` top-level envelope 使用 `schema_version = "import_job.v1"`。
子对象使用独立 schema：`import_plan.v1`、`import_run.v1`、
`import_status.v1`、`import_rollback.v1`、`import_job_ledger.v1`、
`import_rollback_manifest.v1`。

Tranche A 将以下内容纳入兼容性承诺：

- 上述 schema version 字符串及其已记录字段名、字段类型、必填语义；
- 错误码字符串及其 fail-closed 语义；
- `proposal_fingerprint`、`plan_fingerprint`、`idempotency_key`、source
  fingerprint 的规范化输入和计算公式；
- fixed ledger / rollback manifest 路径语义；
- dry-run 不写真实用户数据，run/rollback 必须限制在 `LIFE_INDEX_DATA_DIR`
  内。

新增 additive 字段不升级版本，消费者必须忽略未知字段。删除、重命名、重设
类型、改变必填语义、改变错误码含义，或改变 fingerprint / idempotency 公式，
都属于破坏性变更，必须升级对应 schema 并补 contract tests。兼容扩展可以继续
使用现有 schema，但不得让旧消费者误判 import state 或 durable write boundary。

### Review queue & batch import（additive，M7 历史照片冷启动）

本节是 **additive** 扩展：它新增一个可恢复照片审阅队列、分批导入、批次回滚和
源不可变性能力，全部复用现有 import ledger / rollback manifest / fingerprint
权威。`import plan` / `import run --plan … --confirm …` / `import status` /
`import rollback` 的既有 Tranche A/B 行为保持不变；下列命令与字段均为新增，旧
消费者忽略未知字段即可。`media.photo_timeline` 的 source facts 不可变：adapter /
provenance、content SHA-256、size、source 相对路径、capture time value/source/
timezone authority、GPS、source relation 与 attachment relation 都是 source facts；
用户只能编辑 journal `title` / `date` / `topic` / `tags` / `content` 与 proposal /
attachment selection，用户编辑是最高事实但不能改写 source facts。

**Immutable attachment provenance**：一个 selected attachment 必须绑定到同一不可变
source fact —— `source_sha256`、`source_rel_path`、`source_ref`、`media_type`、
`size_bytes` 与确定的 `attachment_id`（`att_<source content prefix>`）都要与本
proposal 内绑定的 source fact 完全一致；`confirm` 做绑定交叉校验，任何篡改
（source_rel_path / source_ref / media_type / size / attachment_id / target 逃逸）
返回 `IMPORT_PLAN_INVALID` 并拒绝持久化。对非 frozen 可编辑 proposal，canonical
attachment target 与 journal target 在 `confirm` 时由 effective date + content **重新
派生 / 校验**，绝不信任 incoming GUI 编辑；journal target 必须落在 canonical date
路径 / sequence 内。attachment target / journal target 必须 lexical confined（拒绝
绝对路径与 `..` 段），并在 run 时再经 confinement 复核。部分取消选择 / 全部取消选择
的既有语义保持不变。

#### Proposal lifecycle

`media.photo_timeline` proposal 增加 additive 状态字段 `state`，取值：
`pending`（`import stage` 初始入队、plan 阶段、或日期未解析）、`confirmed`（日期可解析后
经 `import confirm` / 单 proposal `--edit` 持久化）、`skipped`（该 proposal 所有
attachment 被取消选择，不创建空 journal）、`stale`（批次准备时 source 内容/大小已变或源
文件被删除，从本批排除）、`batching`（已进入某个 active child batch）、`imported`
（child batch committed）。
`imported` / `batching` 是 frozen 状态：re-confirm / edit 时其内容权威且不变、绝不降级；
`pending` / `confirmed` / `skipped` 接受安全编辑（含 attachment selection）。
成功 rollback 一个 child batch 后，其 parent proposal 恢复为 `confirmed`。

每个 proposal 携带显式 `date_resolution`（日期权威，绝不来自文件 mtime）：

- `exif_authoritative`：可信 EXIF 提供日期（带 offset 用其本地 calendar date，
  无 offset 按相机本地日期，不猜时区；含 `authority` 来源）。proposal 的
  `journal.date` 与 journal / attachment `target_rel_path` 在 plan 阶段已派生。
  **EXIF offset trust**：offset 只取与所选 capture tag **配对** 的 offset tag
  （`OffsetTimeOriginal` ↔ `DateTimeOriginal`、`OffsetTimeDigitized` ↔ `CreateDate`、
  `OffsetTime` ↔ `DateTime`），绝不借用兄弟 tag（如不用 `OffsetTimeDigitized` 配
  `DateTimeOriginal`）。offset 必须有显式符号（`+`/`-`）、分钟合法（`00`–`59`）、且
  落在真实世界 UTC 范围内（最多 ±14:00，`14` 仅配 `:00`）；否则视为不可信，日期仍按
  相机本地 `exif_naive` 使用，**绝不换算**。`authority` 为 `exif_offset`（带可信
  offset）或 `exif_naive`（无 offset）。
- `user_confirmed`：用户在 `confirm` 时通过 `date_resolution.date` 显式给出
  `YYYY-MM-DD`。这是最高权威——可解析一条不可变的 EXIF capture-time 冲突，
  覆盖 EXIF 日期；`confirm` 校验日期合法性、派生 canonical journal target，然后
  才允许 `confirmed`。
- `unresolved`：缺日期或多日期冲突（`PHOTO_CAPTURE_TIME_MISSING` /
  `PHOTO_CAPTURE_TIME_AMBIGUOUS`）。**无 1970-01-01 sentinel**：这种 proposal 的
  `journal.date == ""`、`journal.target_rel_path == ""`、attachment
  `target_rel_path == ""`，停留在显式 `pending` 区域且不可运行，直到用户给出
  `user_confirmed` 解析；EXIF 冲突仍被如实记录。

`media.photo_timeline` 现支持 JPEG/`.jpg`/`.jpeg`，并在 `pillow-heif` 可注册时原生
支持 HEIC/HEIF/`.heic`/`.heif`（保留原始字节、原生扩展名、`image/heic` /
`image/heif` media type 与 EXIF capture time）；日期解析（unresolved proposal 的
`user_confirmed` / `import confirm --edit`）同样通过共享的 canonical extension 规则
保留 `.heic` / `.heif`，不会改名为 `.jpg`。明确不支持的相机 RAW（`.dng` / `.cr2` 等）
以及 `pillow-heif` 不可用时的 `.heic` / `.heif` 发出 `PHOTO_UNSUPPORTED_FORMAT`
warning（`runnable=false`、携带 `format` 与 `preview_available=false`），不静默跳过。
adapter 递归只读扫描源目录，跳过 symlink / junction / reparse
point、root escape 与目录循环；按精确字节哈希。精确 content SHA-256 去重：同名
不同内容保留为独立记录。rescan 的去重集合包含两类来源（read-only）：

1. 已 `committed` 的 child / legacy job 的 rollback manifest 中的 attachment
   `sha256_after`；
2. parent review job 中、authoritative state 为 `confirmed` / `batching` /
   `imported` 的 proposal 的 attachment `source_sha256`。

这使得「已排队但尚未导入」的照片在 rescan 时不被重复候选；被 rollback 恢复为
`confirmed` 的 proposal 仍留在去重集合内（保持排除）。可信日聚合为一个 editable
proposal（多附件）；缺日期/冲突的记录成为独立待处理 proposal（不自动归入某天）。
attachment 列表即 selected set；全部取消选择 ⇒ `skipped`（无 runnable proposal）。
Planning 阶段不复制任何正式附件字节。

#### `import confirm`

```bash
# 持久化/再确认完整 review plan（legacy / stage 之外的整盘再确认）
life-index import confirm --plan <review-plan.json> [--source-root <dir>] [--import-id <parent_id>] --json
# 单 proposal 原子 confirm/edit（package-3）：--plan 与 --edit 互斥
life-index import confirm --edit <review-edit.json> --import-id <parent_id> --expected-queue-revision <int> --json
```

把完整 review plan 原子持久化到固定路径
`.life-index/import-jobs/<parent_id>/review-plan.json`，并在同一 ledger 记录一个
parent review job（additive `kind: "review"`）。写入采用 temp 文件 + fsync +
atomic replace；并发安全由全局 import-ledger transaction lock + per-parent
single-writer lock 保证（均复用 repo 既有 `FileLock`，固定锁序为 ledger → parent）。
`confirm` 必须重新计算 / 校验 immutable fingerprints 与 selected
attachment ids；tamper（指纹/selected id 不匹配）返回 `IMPORT_PLAN_INVALID` 并
拒绝持久化。

`--edit` 走单 proposal 原子 confirm/edit 路径（见下「单 proposal edit」）：严格校验
`import_review_edit.v1` payload、用 `--expected-queue-revision` 做乐观并发令牌、
从持久化 immutable `source_facts` 重建选择、应用 journal 编辑与 decision。`--plan`
与 `--edit` 互斥（同时给出为 usage error，非零退出）。

`confirm` 在 per-parent lock 内先做 plan/ledger authority reconciliation（见下），
若有未结算 active child 则拒绝（`IMPORT_BATCH_ALREADY_ACTIVE`），随后合并 incoming
plan 到既有 review 状态：`imported` / `batching` proposal 冻结（内容权威不变、
state 以 ledger 权威为准、绝不降级），其余 proposal（re-）派生 `date_resolution` 与
canonical target。durable `next_batch_sequence` 在 re-confirm 时保留不变。

**Crash-safe plan↔ledger 更新协议**：为消除「新 plan 已落盘但 ledger 仍是旧投影」
的静默撕裂窗口，`confirm` 在 per-parent lock 内按 **intent → plan → finalize** 三步
顺序更新，且 ledger 是唯一权威（不引入第二个 store）。先在内存中合并出最终 plan 与
parent 投影，然后：

1. **(I1) durable intent**：在 parent job 上原子写入一个 `pending_review_update`
   intent（携带 `expected_plan_fingerprint` / `expected_plan_revision`、完整 finalize
   投影字段、以及 prior 投影快照），保留既有权威字段（含 `next_batch_sequence`）；
2. **(P) atomic plan replace**：temp + fsync + atomic replace 写入新 review-plan.json；
3. **(F) finalize**：从 intent 把 parent 投影落盘并清除 intent，递增 `plan_revision`。

confirm/status/run/rollback 都先做幂等 reconciliation 收敛三个 crash 窗口：intent
的 `expected_plan_fingerprint` 与持久化 plan 指纹匹配 →（crash after plan / before
finalize）幂等 finalize；intent 存在但 plan 仍是旧值/缺失 →（crash after intent /
before plan）abandon intent，恢复 prior 投影（首次 confirm 的空 shell 直接移除）；
**无 intent 但持久化 plan 指纹与 ledger `plan_fingerprint` 不一致** → fail closed
（`recovery_required` + `authority_status = "plan_ledger_mismatch"`），绝不静默二选
一。重复 status 收敛（幂等）。一次新的 `confirm` 用显式 incoming plan 重算指纹、可作
为修复手段并在 finalize 后清除 `authority_status`。

返回 `data.schema_version = "import_review.v1"`，含 `parent_id`、
`source_root_identity`、各 proposal `state`、derived queue counts（`confirmed` /
`skipped` / `pending` / `stale` 计数）、`plan_revision`、`queue_revision`。

固定路径：

```text
.life-index/import-jobs/ledger.lock              (cross-process ledger transaction lock)
.life-index/import-jobs/<parent_id>/review-plan.json
.life-index/import-jobs/<parent_id>/review.lock   (per-parent single-writer lock)
```

##### 两个 revision、各自一个权威（package-3）

parent review job 维护**两个**整数 revision，含义不同、绝不混用：

- `plan_revision` —— review-plan **内容**权威。整盘 `confirm` / `stage` / 单 proposal
  `--edit` 的 finalize 各递增一次；**state-only** 的 run（batching/stale 转移）、
  rollback、reconciliation **永不**改动 `plan_revision`。
- `queue_revision` —— parent-ledger 拥有的**客户端并发令牌**（初始 1）。每次「parent
  可见投影的原子变更」递增恰好一次：stage；edit 或 legacy reconfirm finalize；
  run 转移到 batching/stale；改变 proposal states/active child/recovery 的 child
  commit/rollback/failure reconciliation；rebind（仅当 identity/recovery 可见字段变
  化时）；plan-authority reconciliation（仅当可见复合投影变化时）。pending intent 携
  带 finalize 后的精确 `queue_revision`，故 crash replay 幂等、绝不二次递增。
  `updated_at` 等非权威字段单独变化**不**递增令牌。收敛后重复读为 no-write。

#### `import stage`

```bash
life-index import stage --plan <review-plan.json> --source-root <dir> [--import-id <parent_id>] --json
```

把一批照片 stage 为**初始 pending** review 队列：复用 `confirm` 的
validation / lock / review-plan / ledger / intent 协议，**不复制任何附件字节**。每个
selected proposal 保持 `pending`（可信日与缺日均留在待处理区，日期权威与 target 派
生推迟到后续 edit/confirm），空选择 ⇒ `skipped`。`queue_revision` 与 `plan_revision`
均初始化为 1。

**重复 source root 保护**：若同一 `source_root_identity` 已存在 actionable review job
（任一 proposal 为 `pending` / `confirmed` / `batching`，或有 active child），返回
non-retryable `IMPORT_REVIEW_ALREADY_STAGED`（带 `existing_import_id`），**不创建第二
个 job/plan、零写入**。proposals 全为 `skipped` / `imported` / `stale` 且无 active
child 的 job 视为已完成、**不**阻塞同一 root 的新 stage。

#### 单 proposal edit（`import confirm --edit`）

```bash
life-index import confirm --edit <review-edit.json> --import-id <parent_id> --expected-queue-revision <int> --json
```

`import_review_edit.v1` payload 严格白名单：顶层仅允许
`schema_version` / `proposal_id` / `decision` / `journal` / `selected_attachment_ids`；
任何 source/provenance/target/fingerprint 字段 ⇒ `IMPORT_REVIEW_EDIT_INVALID`（零写
入）。`journal` 仅允许 `title` / `date` / `topic` / `tags` / `content`（类型校验、
`topic` 必须属于既定 taxonomy）；`selected_attachment_ids` 必须是该 proposal 已持久化
`source_facts` 中的已知 attachment id。

处理顺序：schema/字段校验（零写入）→ 令牌校验（`expected_queue_revision` 必须等于当前
`queue_revision`，否则 retryable `IMPORT_REVIEW_REVISION_CONFLICT`，带
`current_queue_revision`，零写入）→ 冻结检查（`batching`/`imported` ⇒
`IMPORT_REVIEW_PROPOSAL_FROZEN`）→ 从 immutable `source_facts` 重建选择（保留全部
`source_facts`，被取消选择的附件日后可仅凭 attachment id 重新选择）→ 应用 journal
编辑与 decision。

decision 语义：`confirmed` 需要可解析日期（用户提供或无 capture 冲突的 EXIF 日），否则
保持 `pending` 并返回 soft reason code `IMPORT_REVIEW_DATE_REQUIRED`（编辑仍持久化、
revisions 各递增一次）；空选择 ⇒ `skipped` + `IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED`；
`pending` 保存编辑但不晋升。两次链式 edit 只需用上一次响应的 `queue_revision` 作令牌
（无需重新拉取 review）。`plan_revision` 与 `queue_revision` 各递增一次。

#### `import review`（bounded read）

```bash
life-index import review --import-id <parent_id> [--offset 0] [--limit 20] [--state <STATE> ...] --json
```

per-parent lock 内 reconcile + capture 后，按持久化 plan 顺序、以 **ledger 权威 state**
叠加（绝不取 plan 内 per-proposal `state` 字段）分页投影。`--limit` clamp 到 1..100
（默认 20），`--offset` 越界返回空页；`--state` 可重复过滤。每个 proposal 仅暴露稳定、
非定位字段 + `available_attachments`（`attachment_id` / `source_ref` / `media_type` /
`size` / `selected`）——**绝不**暴露 source 文件系统定位（无 `source_rel_path`、无绝
对路径）。recovery / mismatch ⇒ `IMPORT_REVIEW_RECOVERY_REQUIRED`。返回
`total_all` / `total_filtered` / `offset` / `limit` / `has_more` / `next_offset` /
`queue_revision`。收敛后重复读为稳定 no-write（ledger 不变）。

**Restart-safe 顶层 plan-warning 投影**：响应还携带 `warnings[]`——持久化 review-plan
顶层 scan-level warning（如不支持的相机 RAW `.dng`/`.cr2` 或无 `pillow-heif` 时的
`.heic`/`.heif` 所发出的 `PHOTO_UNSUPPORTED_FORMAT`，标记 photo unsupported 且 preview
unavailable）的投影。这些 warning 在 `import plan` 阶段由 adapter
产生、随 review-plan 落盘；GUI/CLI 重启后 `import review` 每次都从持久化 plan 重新读
回并如实披露，**绝不静默遗漏**受影响的照片。投影只走显式安全 allowlist：`code` /
`severity` / `runnable` / `format` / `preview_available`——**绝不**投影 adapter `message`
（其文本可能内嵌 source 相对路径定位符），也**绝不**盲目透传任意 adapter 扩展字段；
文件名 / 相对或绝对 source 路径 / 含定位符的 message 文本均不进入响应。重复读投影稳定
且为 no-write（同 `queue_revision`、ledger 不变）。

#### `import reviews`（discovery）

```bash
life-index import reviews [--after <import_id>] [--limit 20] --json
```

稳定读：除读取 ledger 外**不做** reconciliation。仅列出 parent review job（排除 child
batch job），按 `import_id` 排序、`--after` 为排他游标、`--limit` clamp 到 1..100。每个
条目携带 `plan_revision` / `queue_revision` / `queue_counts` / `state` /
`active_child_id` / `recovery_required` / `created_at` / `updated_at`——**不含**定位符或
proposal 内容；交错的 `updated_at` 变化不影响排序与 id 集合。

#### `import validate` / `import rebind`

```bash
life-index import validate --source-root <dir> --json
life-index import rebind --import-id <parent_id> --source-root <dir> --json
```

Directory path v1 不假装浏览器能 handle：定位是 explicit path + CLI
validate/rebind。`validate` 返回 canonical readable dir 与 root identity
fingerprint（基于目录规范化路径与稳定 filesystem identity 属性——device 与
inode——的确定性 SHA-256）。该 identity 是 **content-stable**：在 root 内新增、删除
或修改照片都不会改变它（故 POSIX 目录 `ctime` 不参与计算——它在每次目录项增删时
bump，会既拒绝合法 run 又绕过同一物理 root 的重复 stage 保护）；不同物理 root 仍由
device/inode 区分。parent 只存 root identity，不把绝对路径放进公开 plan/review-plan。
restart 后可用 `import-id` 恢复队列；但 `confirm` / `run` / `preview` 必须用当前
rebound locator（`rebind` 或 `--source-root`）重新验证同一 root identity，不匹配返回
`IMPORT_SOURCE_ROOT_IDENTITY_MISMATCH`。

#### `import preview`（read-only）

```bash
life-index import preview --import-id <parent_id> --attachment <attachment_id> [--proposal-id <proposal_id>] [--source-root <dir>] [--output -|<path>] [--metadata-output <path>] --json
```

只读：输入 parent / proposal / attachment + rebound source root，只读取已持久化
`review-plan.json` 引用的文件，复用既有 confinement / reparse checks；先校验
expected SHA-256 与 size，再输出可供 backend 流式传输的 bytes / metadata；绝不
修改源 hash / mtime。预览钉在 `import_id` + `proposal_id` + `attachment_id`，并从持久化
immutable `source_facts` 解析（非客户端提供），故**被取消选择的附件仍可预览**；给出
`--proposal-id` 时附件必须属于该 proposal，否则返回 `IMPORT_PREVIEW_UNAVAILABLE`。
`--source-root` 为瞬态定位符，按 `source_root_identity` 校验。`unsupported` / `stale` /
`missing` / invalid root / unreferenced / proposal 不匹配的 attachment 返回结构化
unavailable / error。`--output -` 时 stdout 为 raw bytes，metadata 经
`--metadata-output` 落盘。

#### Batch `import run`（single active child）

```bash
life-index import run --import-id <parent_id> [--source-root <dir>] --json
```

（与既有 `--plan/--confirm` 路径并存；带 `--import-id` 且该 id 是 parent review
job 时进入 batch 路径。）parent 同一时刻只允许一个 active child batch。batch run
在 per-parent lock 内：先做 plan/ledger authority reconciliation 与 prior active
child 的幂等 reconciliation，再记录 `active_child_id` / selected proposal ids /
transition intent（durable），并把 selected `confirmed` proposal 转为 `batching`；
之后创建 child batch job。

- 并发 / 重复 run（已有未结算 active child）返回 `IMPORT_BATCH_ALREADY_ACTIVE`。
- child id 单调：parent 存 durable `next_batch_sequence`（下一个可用序号），
  child id 形如 `<parent_id>#batch-<seq>`；每个 child job 记录其精确 `proposal_ids`
  ——后续 rollback / reconciliation 从 child 自身成员投影，绝不复用 parent 的上一次
  选择。
- child 是同一 ledger / manifest / fingerprint 权威下的普通 batch job
  （`kind: "batch"`，`parent_review_job_id` 指回 parent）。
- 既有 fixture `--plan/--confirm` plan/run 行为保持不变。

每次 parent status / new run / child rollback projection 都先在 parent lock 内做
幂等 reconciliation：

- 无 child 或无 durable evidence（无 ledger 条目 / 无 committed manifest）→ 清
  active_child_id 并把相关 proposal 恢复 `confirmed`；
- child `committed` → 投影 parent proposal 为 `imported`，清 active_child_id；
- child partial / failed 且有 created evidence → 用既有 checksum-guarded rollback
  补偿；补偿全成功才恢复 `confirmed`，否则保持 `batching` + `recovery_required`；
- child `rolled_back` → 恢复 `confirmed`；
- 未知证据 fail closed（保持 `batching` + `recovery_required`）。该 reconcile 覆盖
  crash-after-batching-before-child、child-before-manifest、commit-before-projection、
  重复 reconciliation 四个窗口。

除 child 投影外，reconciliation 还收敛 **confirm 的 plan↔ledger crash 窗口**（见
`import confirm` 的 intent→plan→finalize 协议）：pending intent 与持久化 plan 指纹匹配
→幂等 finalize；intent 存在但 plan 仍旧/缺失 → abandon intent、恢复 prior 投影（或移除
首次 confirm 的空 shell）；**无 intent 但持久化 plan 指纹与 ledger `plan_fingerprint`
不一致** → fail closed（`recovery_required` + `authority_status =
"plan_ledger_mismatch"`），`run` 此时返回 `IMPORT_RECOVERY_REQUIRED` 而不在不一致的
plan 上动作。

stale 默认确定：batch 准备阶段对 selected proposal 重新哈希 source，changed /
deleted 的 proposal 标 `stale` 并从本批排除，其余继续；全 stale / 无 runnable 则
不创建 child，返回结构化 `IMPORT_NO_RUNNABLE_PROPOSALS`。实际复制时再次关闭
TOCTOU：source 以只读流式复制到 create-only staging，同时计算 SHA-256 / size；
匹配后才 atomic 发布 final attachment；journal frontmatter 在发布前不得引用
staging；不匹配触发 child failure + manifest compensation。M7 staging 使用 child job
目录内的确定性名字。final path 出现前，rollback manifest 已 durable 记录 target
`kind` / `rel_path` / expected SHA-256 / size，以及 staging inode 的
`hardlink_identity` ownership proof；publish 只通过该 staging inode 的 create-only
hard link 完成。故进程在 final publish 后、下一次 manifest 更新前崩溃时，新进程仍能
证明并补偿 owned final；相同 bytes 但不同 identity 的预先存在/racing target 绝不删除。
commit 或成功 rollback 后不保留 staging 文件/目录。源 hash / mtime 保持不变。

**batching transition 之前的三道确定性闸门（F1b/F2b/F3，均在首次 durable write / publish
之前 fail-closed，绝不留半成品）。** 在 stale 检测选出 runnable 集合之后、confirmed→
batching 转换之前依次校验：(1) runnable 集合不得有两个 proposal 声称同一 canonical
journal/attachment `target_rel_path`——否则 `IMPORT_PLAN_INVALID` +
`reason=duplicate_runnable_target`（覆盖 legacy/crafted plan，无 partial publish）；(2)
从实际 source 文件 re-derive 不可变 metadata（至少 `metadata_hash`，含 `capture_time`
value/source_tag/timezone_authority）必须与 plan 存储的 `source_facts` 一致——否则
`IMPORT_PLAN_INVALID` + `reason=source_facts_drift`（plan 在 confirm 后被篡改、或
source 无法 re-parse 时不支持格式/不可读）；(3) mint 出的 child id
`<parent>#batch-<seq>` 经 `validate_import_id(..., allow_child=True)` 复验——失败返回既有
`IMPORT_ID_INVALID`（既有 `reason` 如 `child_sequence`；child 分支的 sequence 检查先于总长
检查且 parent≤128、seq≤9 位时总长必然 ≤144，故 child-`length` 不可达；`length` 仍适用于
parent-only 路径——覆盖 `next_batch_sequence`
超出 9 位后缀的退化情形）。合法 parent 因 child 分支独立长度预算必然 mint 合法 child，
故 (3) 正常流程不触发。三道闸门均在 reservation / child job write / publish 之前。

child batch journal 必须符合 canonical journal schema（`schema_version`、发布时
生成的持久条目 `id`（`docs/ARCHITECTURE.md` *Entry identity*）、合法
`topic`——photo 默认 `life`，不扩展 canonical topic 集合、`field_sources`、
provenance、frontmatter `attachments` 为 SSOT），只发布 selected attachments，尽
量复用现有 canonical helpers / authority。失败可返回明确 `recovery_required`，但
不得留下模糊半成品。

#### `import status`（additive）

对 parent review job，`status` 额外返回各 proposal `state`、derived queue counts、
`active_child_id`、`recovery_required`、`authority_status`（`null`，或 fail-closed 时
`"plan_ledger_mismatch"`，或存储的 child 权威损坏时投影为
`"invalid_child_authority"`）、`plan_fingerprint`、`plan_revision`、`queue_revision`、
`source_root_identity`，以及 `batches`：**ledger-derived、restart-safe、locator-free** 的
durable child batch 历史。`batches` 在每次读时从 ledger 中 `kind == "batch"` 且
`parent_review_job_id == <parent>` 的 job 派生——GUI 绝不缓存 child id 作为第二真相，这是 GUI
发现可回滚 batch 的**唯一来源**。稳定排序：oldest/lowest numeric `<parent>#batch-<seq>` 在前，
legacy/malformed id 走稳定 fallback（不依赖 dict 插入序）。`batches` 的 **locator-free** 语义现在由
`_read_ledger` 的 job-key 完整性门**强制**：任何 path-like/遍历/非词法的 durable `jobs` key 在派生
`batches` 之前就以 `IMPORT_LEDGER_CORRUPT`（`reason = "job_id_invalid"`）fail-closed，故 `import_id`
字段只能是闭合词法 id，绝无 locator 能经此泄漏；稳定 fallback 仅处理词法合法的 legacy plain id。
每个 batch 投影仅含安全字段：
`import_id`（child id，`#` 原样保留——GUI 之后放在 JSON rollback body 而非 URL path）、`state`、
`proposal_ids`（opaque ids）、`proposal_count`、`created_at`（legacy child 缺失时 fallback 到
`updated_at` 或 `null`）、`updated_at`、`rollback_available`；**绝不**暴露
`rollback_manifest_rel_path`、data-dir / source / journal 路径或 manifest 内容。`rollback_available`
为 true 仅当 child 与 rollback manifest **同时**满足：manifest 是 dict、`schema_version`
为 canonical rollback-manifest 版本、`import_id` 精确等于该 child id、
`parent_review_job_id` 精确等于该 parent id（显式传入、绝不从 child id 字符串推断）、`created_files`
为 list，且两处 state 同为 `committed`，或同为显式可恢复的 `rollback_in_progress` /
`rollback_failed` 并且两处 `rollback_retryable == true`。任一不满足即 fail closed 为 false——
`rolled_back`、non-retryable rollback failure、manifest 缺失、schema 错或缺失、state 不一致、
import_id 或 parent_review_job_id 错链、`created_files` 非 list、其他状态均为 false（status 不重新
实现 rollback、不 hash 用户文件、只读取既有 manifest 的结构 + 链接字段；真正 retry 仍执行完整
ownership / identity / hash / size revalidation）。
该投影在既有 authority reconciliation 之后**只读派生**：不改写
ledger、不递增 `queue_revision`、不重写文件；收敛后重复读为稳定 no-write。既有 job（fixture /
child batch）的 status 字段不变。

**损坏的存储 child 权威为只读（R1c）。** 当 parent job 存储的 `active_child_id` 损坏/恶意
（类型错误、非字符串、空/空白、path-like/词法非法、声称别的 parent 的 `#batch-<seq>` id、或
存在但否认属于本 parent 的 child 记录）时，`status`/`reviews` 这条**读路径**绝不自动修复、绝不
持久化、绝不由该敌意值派生路径、绝不 traceback、绝不泄漏该定位符。它在响应里确定性投影
`recovery_required = true` + `authority_status = "invalid_child_authority"` + `active_child_id = null`
（敌意值仍原样留在 ledger 上，仅不被外露），且重复调用逐字节一致——ledger bytes / SHA-256 /
size / mtime / `queue_revision` / `updated_at` / `proposal_states` 可证不变。判别在 reconciliation
与路径派生**之前**完成（词法校验先于 jobs dict 查找，故 unhashable/path-like 值既不逃逸也不崩溃）。
`None`/缺 key 是正常 settled 状态，**不**判为损坏（既有 no-op 行为不变）。各 mutation 路径
（`run`/`confirm`/`review`/`rollback`）对损坏权威确定地 fail closed：沿用各自既有 recovery 错误码
（`IMPORT_RECOVERY_REQUIRED` / `IMPORT_REVIEW_RECOVERY_REQUIRED`，退出码映射不变），仅加式带上
`authority_status = "invalid_child_authority"`，既不静默修复篡改、也不派生路径、也不泄漏。**有效**
权威（真实一致的 child，含崩溃窗口）的合法 crash-window 收敛行为完全不变。

**child 权威判别的精细区分（R1c rework）。** 一个无 child 记录的存储 `active_child_id` 现在按 id
形式二分：**正确前缀的 `<parent>#batch-<seq>` id**（`run_batch` 在写 child job entry **之前**就原子持久化
`active_child_id` + `selected_proposal_ids` + `batching`，故崩溃后该状态真实出现）仍判为 `"valid"`——
这是合法的 reservation-gap 崩溃窗口，读路径照常收敛（restore confirmed + clear，**允许**持久化）；
**任何其它**无记录 id（plain/legacy id、或已在上文判为 foreign 的 `#batch` id）均判为 `"invalid"` 损坏
权威——读路径只投影 recovery、绝不修复（candidate 曾把 plain unknown id 当 crash-window 静默
repair：restore + clear + persist，现已移除）。存在但不一致的 child 记录仍为 `"invalid"`（不变）。该
判别在路径派生与 jobs dict 查找之前完成。此外，一个**敌意的 durable `jobs` key**（path-like/遍历/非词法）
根本到不了判别这一步：`_read_ledger` 的 job-key 完整性门在上文 `job_id_invalid` 处对所有 consumer
single-point fail-closed——既不会进入 `batches` 投影（ locator-free 由该门**强制**），也不会被 settled
扫描提升为 `active_child_id`。

#### `import rollback`（additive）

`import rollback --import-id <parent_id>` 明确返回
`IMPORT_ROLLBACK_PARENT_NOT_ALLOWED`：parent review job 不可整体回滚，应回滚其
child batch job。child batch job 的 rollback **在 parent 的 per-parent lock 内**执行
（与 `run` 同一把锁，固定锁序为 ledger → parent → journals）：先做 plan/ledger authority
reconciliation，再把 child 自身精确 `proposal_ids` durable 投影为 `batching` +
`active_child_id=<child>` + `recovery_required=true`（一次 `queue_revision` 递增），之后才执行既有
checksum-guarded child rollback，然后用同一 membership 把对应 proposal 恢复 `confirmed`——
投影由本 child 实际成员驱动，绝不
复用 parent 的上一次选择。成功后 rescan 仍识别 `confirmed` / `imported`，被 rollback
恢复的 `confirmed` 不重复。无 parent 的 legacy / standalone batch job 使用
ledger → journals 锁序；不创建新 lock/store。删除前 manifest 与 child ledger 都先 durable
写入 `rollback_in_progress` + `rollback_retryable == true`；中途 unlink 失败返回 retryable
`IMPORT_ROLLBACK_INTERRUPTED`，parent 保持 `batching` + `recovery_required`，重试跳过已缺失的
owned target、重新验证仍存在目标后继续。仅所有删除完成且 manifest / ledger 收敛到
`rolled_back` 后，parent 才恢复 `confirmed`（再递增一次 `queue_revision`）。若在 child 开始前
中断，status 看到仍有效的 committed child 会恢复 `imported` 并清除 marker；若 child 已
`rolled_back`、但 final parent 投影前中断，status 会在确认 owned artifacts 已消失后恢复
`confirmed` 并清除 marker。首次 rollback 在任何删除 intent 前因 checksum 等 non-retryable
校验失败，会撤销本次 pending 投影并恢复 `imported`；parent pending 投影内部同时记录本次
rollback 开始时的 child state（不进入 status / GUI 投影，也不形成第二个 public state/store；
仅此内部 marker 改变时持久化但不递增 `queue_revision`）。若进程在同步撤销前中断，status 仅在
child 与正确链接 manifest **同时**为 non-retryable `rollback_failed` 且内部 origin 为
`committed` 时判定为 pre-delete refusal、恢复 `imported` 并清除 marker；从 durable
`rollback_in_progress` 开始的 retry 或缺失/不可信 origin 继续 fail closed 保持 recovery。

#### Review/batch additive 错误码

| code | 说明 |
|---|---|
| `IMPORT_ROLLBACK_PARENT_NOT_ALLOWED` | 对 parent review job 调用 rollback 被拒绝 |
| `IMPORT_ROLLBACK_INTERRUPTED` | owned target 顺序删除中断；retryable，durable rollback intent 保留并要求恢复 |
| `IMPORT_BATCH_ALREADY_ACTIVE` | parent 已有未结算 active child batch |
| `IMPORT_NO_RUNNABLE_PROPOSALS` | 本批无 runnable proposal（全 stale / 全 skipped） |
| `IMPORT_SOURCE_ROOT_UNREADABLE` | source root 不可读或非目录 |
| `IMPORT_SOURCE_ROOT_IDENTITY_MISMATCH` | 当前 locator 的 root identity 与 parent 记录不符 |
| `IMPORT_REVIEW_PLAN_MISSING` | 缺少持久化 review-plan.json |
| `IMPORT_PREVIEW_UNAVAILABLE` | preview 目标 unavailable（unsupported / stale / missing / unreferenced / proposal 不匹配） |
| `IMPORT_RECOVERY_REQUIRED` | parent 处于需要人工/补偿恢复的 `batching` 状态，或 plan/ledger 权威不一致（`authority_status = "plan_ledger_mismatch"`），或 `run` 命中损坏的存储 child 权威（`authority_status = "invalid_child_authority"`）——均拒绝 fail-closed，退出码映射不变 |
| `IMPORT_REVIEW_ALREADY_STAGED` | 同一 source root 已有 actionable review job 或 active child，拒绝创建第二个 job/plan（带 `existing_import_id`，non-retryable，零写入） |
| `IMPORT_REVIEW_EDIT_INVALID` | `import_review_edit.v1` payload 校验失败（未知字段/类型/topic/decision/未知 attachment id；零写入） |
| `IMPORT_REVIEW_PROPOSAL_FROZEN` | edit 目标 proposal 处于 `batching`/`imported` 冻结态，不可编辑 |
| `IMPORT_REVIEW_REVISION_CONFLICT` | edit 令牌过期（`expected_queue_revision` ≠ 当前值），retryable，带 `current_queue_revision`，零写入 |
| `IMPORT_REVIEW_RECOVERY_REQUIRED` | `import review` / edit / rollback 读到 recovery / plan-ledger mismatch 状态，或命中损坏的存储 child 权威（`authority_status = "invalid_child_authority"`），fail-closed，退出码映射不变 |
| `IMPORT_REVIEW_EMPTY_SELECTION_SKIPPED` | soft reason code：edit 空选择被强转为 `skipped`（成功响应，revisions 已递增） |
| `IMPORT_REVIEW_DATE_REQUIRED` | soft reason code：`confirmed` 但无可解析日期，保持 `pending`（成功响应，revisions 已递增） |

#### Review/batch additive schema versions

新增子对象 schema（additive，不改动既有 `import_*` 字符串）：
`import_review.v1`（confirm / stage / edit / review / reviews 响应）、
`import_review_plan.v1`（持久化 review-plan.json）、
`import_review_edit.v1`（单 proposal edit payload）、
`import_preview.v1`（preview metadata）。消费者必须忽略未知字段。

---

## search_journals

<!-- M16-CONTRACT: search -->

### M16 Public JSON Contract: search

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the search executed successfully |
| `schema_version` | string | yes | `"v1.1.1"` — top-level output schema version (replaces `m16.search.v0`) |
| `provenance` | object | yes | Provenance envelope；详见 [v1.1.1 Observability Contract](#v111-observability-contract) |
| `diagnostics` | object | no | 仅 `--explain` 时出现；详见 [v1.1.1 Observability Contract](#v111-observability-contract) |
| `query_params` | object | yes | Echo of all input parameters |
| `merged_results` | array | yes | Unified result list across all levels |
| `l1_results` | array | yes | Level-1 (index-only) results |
| `l2_results` | array | yes | Level-2 (metadata) results |
| `l3_results` | array | yes | Level-3 (full-text) results |
| `semantic_results` | array | yes | Semantic pipeline results (empty if unavailable) |
| `entity_hints` | array | yes | Entity graph match hints for the query |
| `entity_expansion` | object | yes | Attribution block for deterministic Entity Graph query expansion: `{applied, expansions}` |
| `total_found` | int | yes | Number of results in this response (after `--limit` applied) |
| `total_matches` | int | yes | Total results matched (complete candidate set before truncation); always present, includes zero. `total_matches >= total_found` always holds. |
| `total_available` | int | yes | Total results available (may exceed page); alias for `total_matches` (backward compatibility) |
| `has_more` | bool | yes | Whether more results exist beyond current page |
| `retrieval_coverage` | object | yes | `retrieval_coverage.v1` authority for retrieval completeness; see `retrieval_coverage` Authority below |
| `display_summary` | string | yes | Human-readable "Showing X of Y results" summary |
| `semantic_available` | bool | yes | Legacy compatibility field; current value is `false` because in-tool semantic/vector search is disabled |
| `performance` | object | yes | Timing breakdown (`total_time_ms`, etc.) |
| `warnings` | array | yes | Non-fatal warnings |
| `index_status` | object | yes | Index freshness or pending-writes observability |
| `search_plan` | object\|null | yes | Structured query understanding |
| `ambiguity` | object | yes | Ambiguity signal report |
| `hints` | array | yes | Invocation-time hints (≤5) |
| `semantic_policy` | string | no | Deprecated compatibility echo for accepted `--semantic-policy` input |
| `semantic_fallback_used` | bool | no | Deprecated compatibility field; current value is `false` |
| `semantic_effective_policy` | string | no | `"deprecated_noop"` when legacy semantic flags were requested, otherwise `"off"` |
| `entity_graph_status` | object | no | Entity graph resolution status |

#### Field Semantics

- `success`: retrieval execution success, not "Agent has answered the user". Empty results (`E0303`) are still `success: true`.
- `merged_results`: primary result list consumers should use; items have `path`, `rel_path`, `title`, `kind`, `display_label`, `date`, `rrf_score`. `title` is exactly what the file says (empty for an untitled fragment); show `display_label` then (rule: `docs/ARCHITECTURE.md`, *条目标签规则*) and read `kind` (e.g. `"fragment"`). A file with a notes region adds `matched_in` (`"original"`/`"note"`/`"both"`); `"note"` means the matching words are an annotation, not the user's own words. No notes region → no field; the snippet text is unchanged. Results are capped by `--limit` (default 20) at the presentation layer. The retrieval core always returns the complete ranked candidate set; use `--limit 0` to bypass truncation.
- `total_matches`: complete candidate set size before presentation-layer truncation. Invariant: `total_matches >= total_found` always holds. Per CHARTER §1.11, the retrieval/ranking layer must not silently hard-cap results.
- `retrieval_coverage` (`retrieval_coverage.v1`): single authority for retrieval completeness. `total_found` / `total_matches` / `total_available` / `has_more` are **projections** of it (`total_matches`/`total_available` = `observed_total`; `total_found` = `returned`; `has_more` = `next_offset is not None`). Full shape, complete/partial rules, the `partial_reasons` / `limits_applied` vocabulary, and the high-cardinality fail-closed behavior are documented in **`retrieval_coverage` Authority** below.
- `display_summary`: human-readable count such as "Showing 5 of 56 results" or "Showing all 20 results" (when `--limit 0` or no truncation applied).
- `query_params`: exact echo of all CLI inputs, including defaults filled in.
- `entity_expansion`: caller-facing attribution for Entity Graph query expansion. `applied` is true when at least one expansion was applied; `expansions[]` entries contain `from`, `to`, `via`, `entity_id`, and `primary_name`. S1 emits `via: "alias"`; relation attribution uses the same shape when relation-aware expansion is enabled. This field is a hint, not a gate, and is block-level attribution rather than per-result attribution.
- `performance.total_time_ms`: wall-clock time of the in-process retrieval pipeline, in milliseconds — from the search entry point to the finished response envelope. It is not the whole-process wall clock: interpreter start-up, module import and tokenizer (jieba) loading happen before the entry point and are not included. It also excludes post-retrieval presentation of the CLI process (e.g. the `events` block).
- `index_status`: two mutually exclusive paths — `freshness` (no pending writes) or `pending_before_search`/`auto_updated`/`pending_consumed` (writes in queue).
- `search_plan.intent_type`: `recall` / `count` / `compare` / `summarize` / `unknown`.
- `ambiguity.has_ambiguity`: signal only; Agent decides final interpretation.

#### Error Behavior / Error Codes

Errors use the structured unified format: `{success: false, error: {code, message, details, recovery_strategy}}`.

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E0300 | Index does not exist | continue |
| E0301 | Search failed | fail |
| E0302 | Query is empty | ask_user |
| E0303 | No results | continue_empty |

Note: `E0303` / empty results indicate successful execution with no matches; callers must not treat this as a search failure.

#### SLO / Performance Expectation

- **p95 latency ≤ 500ms** for a warm keyword-only `search` on archives with up to
  10,000 fragments. Reference measurement (synthetic fragments, one rare word,
  five runs): 10,000 fragments — pipeline median 359ms, max 386ms, whole-process
  wall clock median 1.35s. The same query on 100,000 fragments: pipeline median
  3.7s, whole-process wall clock median 5.9s.
- What dominates the pipeline is the per-fragment freshness check, not the result
  set: every search reconciles the FTS index and the metadata cache against the
  archive's `(mtime, size)` signatures (one stat-only directory walk each; see
  `docs/ARCHITECTURE.md`, *Metadata cache freshness* / *FTS index freshness*).
  The L2 metadata layer materialises only rows its SQL pre-filter admits — for a
  query-only search on a 100,000-fragment archive, none of them. A bigger archive
  therefore grows with those walks (and with answer size), not with the metadata
  cache row count.
- SLO is a monitoring target, not a unit-test gate.

#### schema_version Policy

`search` emits a top-level `schema_version` field set to `"v1.1.1"`. Schema versioning remains additive-only in sub-structures:
- `evidence_pack.schema_version = "1.0.0"` (when `--include-evidence` used on smart-search, which internally calls search).
- Top-level field names and types are stable; new fields may be added without a version bump.
- A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
python -m tools.search_journals [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| query | string | ❌ | - | 搜索关键词 |
| topic | string | ❌ | - | 按主题过滤：匹配条目自身 frontmatter 的 `topic` 字段（不读 `by-topic/` 派生页）；没有任何条目携带该 topic 时返回零结果 |
| project | string | ❌ | - | 按项目过滤：匹配条目自身 frontmatter 的 `project` 字段（不读派生页） |
| tags | string | ❌ | - | 按标签过滤（逗号分隔；匹配条目自身 frontmatter 的 `tags` 字段，不读派生页） |
| date_from | string | ❌ | - | 起始日期 (YYYY-MM-DD) |
| date_to | string | ❌ | - | 结束日期 (YYYY-MM-DD) |
| location | string | ❌ | - | 按地点过滤 |
| weather | string | ❌ | - | 按天气过滤 |
| mood | string | ❌ | - | 按心情过滤（逗号分隔） |
| people | string | ❌ | - | 按人物过滤（逗号分隔） |
| level | int | ❌ | 3 | 搜索层级: 1=索引, 2=元数据, 3=全文；`--level 1` 首先匹配 **live fragments**（按 frontmatter 的 `topic`/`project`/`tags`），仍存在 `by-topic/` 派生页时仅补充磁盘上不存在对应现役文件的兼容指针——写入侧已不再更新这些派生页，live fragments 永远是唯一保证新鲜的一层 |
| --no-index | flag | ❌ | false | 禁用 FTS 索引（默认启用 FTS） |
| --semantic | flag | ❌ | false | Deprecated compatibility no-op；接受但行为等同关键词 + Entity Graph |
| --no-semantic | flag | ❌ | false | Deprecated compatibility no-op；接受但行为等同关键词 + Entity Graph |
| --semantic-policy | enum | ❌ | fallback | Deprecated compatibility no-op；`fallback` / `hybrid` 均不触发向量检索 |
| --semantic-weight | float | ❌ | 1.0 | Deprecated compatibility no-op；不影响排序 |
| --fts-weight | float | ❌ | 1.0 | Deprecated compatibility no-op；不影响排序 |
| --limit | int | ❌ | 20 | 返回结果数量限制（默认 20）；传入 0 时返回全量结果（跳过呈现层截断） |
| --offset | int | ❌ | 0 | 结果偏移量（分页起始位置） |
| --read-top | int | ❌ | 0 | 读取前 N 条结果的完整正文（默认 0 不读取）；`full_content` 是**原文**，`notes` / `notes_malformed` 与 `journal get` 相同 |
| --explain | flag | ❌ | false | 输出搜索评分详情与 `diagnostics` 诊断块 |
| --diagnose | flag | ❌ | false | 输出最近搜索行为诊断摘要并退出 |
| --diagnose-days | int | ❌ | 7 | 诊断回看天数 |
| --enable-source-tier | flag | ❌ | false | 启用 source-tier 排名加权。开启后，搜索结果会按文档 frontmatter 丰富度（topic/people/tags/related_entries）进行额外加权；默认关闭以保持行为不变 |
| year | int | ❌ | - | L0 预过滤：限定年份（如 2026），先缩小候选集再进入搜索管道 |
| month | int | ❌ | - | L0 预过滤：限定月份（需配合 --year） |

### 返回值

```json
{
  "success": true,
  "query_params": {
    "query": "重构",
    "level": 3,
    "semantic": true
  },
  "merged_results": [
    {
      "path": "C:/Users/.../Documents/Life-Index/Journals/2026/03/life-index_2026-03-06_001.md",
      "rel_path": "Journals/2026/03/life-index_2026-03-06_001.md",
      "title": "搜索功能重构",
      "date": "2026-03-06",
      "rrf_score": 0.85
    }
  ],
  "entity_hints": [
    {
      "matched_term": "示例别名",
      "entity_id": "EXAMPLE-PERSON-001",
      "primary_name": "示例人物",
      "entity_type": "actor",
      "expansion_terms": ["示例人物", "示例别名"],
      "reason": "alias_match"
    }
  ],
  "entity_expansion": {
    "applied": true,
    "expansions": [
      {
        "from": "Ally",
        "to": ["Alice"],
        "via": "alias",
        "entity_id": "actor-alice",
        "primary_name": "Alice"
      }
    ]
  },
  "total_found": 5,
  "total_matches": 56,
  "total_available": 56,
  "has_more": true,
  "display_summary": "Showing 5 of 56 results",
  "semantic_available": false,
  "semantic_effective_policy": "deprecated_noop",
  "warnings": ["--semantic is deprecated and ignored; using keyword + Entity Graph search."],
  "performance": {"total_time_ms": 45}
}
```

### `retrieval_coverage` Authority (`retrieval_coverage.v1`)

`retrieval_coverage` is the single authority for retrieval completeness; the legacy `total_found` / `total_matches` / `total_available` / `has_more` fields are projections derived from it so they cannot drift (`total_matches`/`total_available` = `observed_total`; `total_found` = `returned`; `has_more` = `next_offset is not None`). `aggregate` (projected at `evidence_pack.retrieval_coverage`) and `index-tree` `discover`/`navigate` responses also carry a `retrieval_coverage.v1` object projected under this same authority vocabulary.

Shape:

```json
{
  "schema_version": "retrieval_coverage.v1",
  "status": "complete | partial",
  "observed_total": "<int, post-threshold admitted-set size>",
  "returned": "<int, items in THIS response window>",
  "next_offset": "<int | null>",
  "partial_reasons": ["unread_page", "threshold_excluded", "source_cap", "index_not_fresh"],
  "limits_applied": ["fts_threshold:<n>", "fts_min_hits:<n>", "result_limit:<n>", "l2_source_cap:<n>"]
}
```

- `status` is `"complete"` **iff** this single response carries the whole admitted set with no remainder: `returned == observed_total`, `next_offset` is null, and both `partial_reasons` and `limits_applied` are empty. A `partial` status **always** carries ≥1 entry in `partial_reasons` (there is no "partial without a reason"); each reason explains one honest defect. The `partial_reasons` vocabulary is closed and every entry has a real emission path; reasons without a reachable emission path were removed rather than advertised.
- `unread_page` is recorded whenever this response window does NOT carry the whole admitted set (`returned < observed_total`) — including a nonzero-offset final page where `next_offset` is already null. `next_offset` / `has_more` signal **only** whether the same deterministic query can mechanically continue to a next page; they do not imply completeness, and `next_offset` is emitted only when it strictly advances past the current offset (an empty window never yields `next_offset=0` or a cursor equal to the offset). (The tool holds no snapshot/cursor between pages; if the corpus changes between requests, each page recomputes against the current `observed_total` and stays honest — it never fabricates `complete`.)
- `index_not_fresh` is recorded when the index is not current at retrieval time: the search preflight's post-repair signature verdict is `false` (`index_status.signature_current: false`, even with `auto_updated: true` — a path whose read fails keeps the index not-current however often the repair retries), or no signature verdict exists and a stale/failed update is reported (`index_stale:` / `index_update_failed:` / `pending_index_update_failed:`).
- `result_limit:<n>` is recorded in `limits_applied` only when the presentation `limit` truly bound the result window (`offset + limit < observed_total`); a final page whose shortfall comes from the `offset` alone records no `result_limit`, and a `limit` that excluded nothing records nothing. `fts_min_hits:<n>` is recorded when the segmented-query min-hits post-filter dropped ≥1 candidate that no fallback recovered (a fully recovered exclusion records nothing). A candidate whose title or indexed text literally contains the whole query is never dropped by that min-hits floor. `l2_source_cap:<n>` (from the existing `l2_total_available` field, which preserves the upstream source total even when an L0 candidate filter narrows the returned window) is recorded only when the L2 metadata source was actually capped (`l2_truncated=true`).
- Default token-match relevance threshold is `0`: neither the FTS layer nor the merge/ranking layer drops low-relevance token-matches via a dynamic threshold. An explicit nonzero threshold marks `partial` with `threshold_excluded` + `fts_threshold:<n>` **only when it actually excludes ≥1 candidate**; a configured threshold that excludes 0 does not mark partial. `min_relevance=0` is the intentional Phase 1 recall-first default: search passes an explicit zero token-match threshold and thereby bypasses the legacy high-frequency dynamic threshold; this is by design, not an omission.
- Level 1/2 responses build `retrieval_coverage` from the level's own complete result array (`l1_results` / `l2_results`; `merged_results` stays empty). The presentation layer paginates that array — not the empty `merged_results` — and scopes `returned`/`offset`/`next_offset` to the page window, with the legacy totals projected from the coverage authority.
- **High-cardinality protection**: if the admitted candidate set exceeds the safety bound (`FTS_MAX_RETRIEVAL_BOUND`), the search **fails closed** rather than returning a truncated subset that could be mistaken for complete. It surfaces a machine-readable resource failure via the standard error envelope: `success:false`, `error.code=E0301`, `error.details.reason="retrieval_resource_bound"` (with `observed` and `bound`), no `merged_results`, and no `retrieval_coverage`. The CLI exits nonzero. Ordinary sets (at/below the bound) remain fully complete.

### Entity 命中与扩展返回字段

- `entity_hints`：search 对 query 中实体命中结果的结构化解释字段
- 每个 hint 包含：`matched_term` / `entity_id` / `primary_name` / `entity_type` / `expansion_terms` / `reason`
- `entity_hints[].reason` includes direct entity/alias reasons such as `alias_match`,
  plus `relation_match` when a controlled relationship term expands through confirmed
  graph edges.
- `entity_hints` 属于 read-only suggestion layer，不会修改 query 语义本身；它与 `query_params.expanded_query` 互补存在
- `entity_expansion`：search 对 Entity Graph 扩展的块级归因字段，形状为 `{applied, expansions}`；每个 expansion 包含 `from` / `to` / `via` / `entity_id` / `primary_name`
- `entity_expansion.applied=false` 时 `expansions=[]`；该字段只解释确定性扩展来源，不决定是否展示或过滤任何结果

### 查询理解与歧义信号返回字段

#### `search_plan` — 结构化查询理解

L2 Deterministic Preprocessing 的输出，描述 query 在进入检索之前被 CLI 如何结构化理解。**caller-facing field**，供 Agent / Web / 上层 orchestrator 消费。

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `raw_query` | string | 原始查询文本 |
| `normalized_query` | string | 标准化后查询（去标点、trim、全角转半角） |
| `intent_type` | string enum | 查询意图：`recall` / `count` / `compare` / `summarize` / `unknown` |
| `query_mode` | string enum | 查询模式：`keyword` / `natural_language` / `mixed` |
| `keywords` | string[] | 从 query 提取的关键词列表 |
| `date_range` | object \| null | 解析出的时间范围：`{since, until, source}` |
| `topic_hints` | string[] | 推断的主题映射（work/health/learn 等） |
| `entity_hints_used` | array | 使用的实体 hint 列表 |
| `expanded_query` | string | 扩展后的查询文本 |
| `pipelines` | object | 启用的管道：`{keyword: bool, semantic: bool}` |

> `search_plan` 不替用户下最终结论，只记录 query 被如何理解。

#### `ambiguity` — 歧义信号报告

CLI 对"存在多个合理解释 / 需要上层 judgment"的结构化声明。**报告 signal，不替 Agent 裁决**。

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `has_ambiguity` | boolean | 是否存在歧义信号 |
| `items` | array | 歧义信号列表 |
| `items[].type` | string | 歧义类型枚举（见下表） |
| `items[].severity` | string | `low` / `medium` / `high` |
| `items[].reason` | string | 为什么认为这里有歧义 |
| `items[].candidates` | string[] | 可选的多种解释 |

歧义类型枚举：

| type | severity | 说明 |
|------|----------|------|
| `aggregation_requires_agent_judgement` | high | count/compare/summarize 需要 Agent 判断最终答案 |
| `time_range_interpretation` | medium | 相对时间表达存在多种解释窗口 |
| `entity_resolution_multiple_candidates` | medium | 实体解析返回多个候选 |
| `query_too_broad` | low | query 过宽，结果可能不可信 |

#### `hints` — 调用时局部提示

L3 Invocation-Time Hints，提供与本次调用相关的局部提示。**不变成长篇 prescriptive prompt，不替代 SKILL.md**。

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `type` | string | 提示类型（如 `retrieval_boundary`、`refinement_suggestion`、`time_range_parsed`） |
| `severity` | string | `low` / `medium` / `high` |
| `message` | string | 提示内容（≤ 120 字符） |

> 单次调用 hints ≤ 5 条。

#### 三者边界

| 字段 | 所属层 | 作用 | 不做什么 |
|------|--------|------|----------|
| `search_plan` | L2 | 记录 query 被如何结构化理解 | 不替用户下最终结论 |
| `ambiguity` | L2→L4 边界 | 报告歧义信号 | 不替 Agent 裁决 |
| `hints` | L3 | 提供调用时局部提示 | 不变成长篇 prescriptive prompt |

> 当前搜索结果中的 `path` 经常是绝对路径；上层调用方不应直接把它拼进 Web 路由。

### `index_status` — 索引状态可观测性

搜索返回值包含 `index_status` 字段，提供索引更新状态的机读信号。存在两条互斥路径：

#### No-pending freshness 路径（无待消费写入）

当 pending 队列为空时，`index_status` 包含 `freshness` 子字段：

```json
{
  "index_status": {
    "freshness": {
      "fts_fresh": true,
      "vector_fresh": true,
      "overall_fresh": true,
      "issues": []
    }
  }
}
```

- `freshness`：`check_full_freshness()` 的完整报告。新鲜度由**每篇 live fragment 的
  `(mtime, size)` 签名**判定：一次只读目录扫描（`scan_journal_files()`）对比
  `fts_file_stats` 与 `journals` 表中的 path 集合；live fragment 必须同时有 FTS 行与匹配的
  签名行，且不得存在指向已消失文件的行/签名。该检查不打开任何日志文件；全部 current 时
  搜索 preflight 不写任何东西。manifest 只表示上一次 archive scan 是否完成（缺失/partial
  仍会触发一次构建），其行数不再参与新鲜度判定。
- `fts_fresh`：上述签名检查通过且 tokenizer/dictionary/schema 版本键匹配时为 `true`。
- `vector_fresh` 是 legacy compatibility 字段；当前始终为 `true`，不代表存在向量索引。
- `auto_updated`：若签名检查/版本检查判为 stale 触发了增量构建，为 `true`；否则为 `false`
  （仅 stale 时出现）。增量构建只读取新增/变更/待修复的文件，并删除已消失文件的 FTS 行。
- `signature_current`（additive）：搜索 preflight **修复之后**重新运行只读签名比较的结论，
  `true`/`false`。`false` 表示索引在检索时仍不 current（例如某个 fragment 的读取一直失败），
  此时即使 `auto_updated: true`，`retrieval_coverage` 也会报告 `index_not_fresh`。
  **没有真正运行签名检查时不出现该键**（例如注入的测试替身），此时 coverage 回退到既有
  判定（见 `retrieval_coverage` 一节）。

#### Pending-writes 路径（有待消费写入）

当 pending 队列非空时，`index_status` 包含 pending 可观测性字段：

```json
{
  "index_status": {
    "pending_before_search": true,
    "auto_updated": true,
    "pending_consumed": true
  },
  "pending_consumed": true
}
```

| 子字段 | 类型 | 成功值 | 失败值 | 说明 |
|--------|------|--------|--------|------|
| `pending_before_search` | bool | `true` | `true` | 搜索开始时 pending 队列非空。此字段仅在该路径存在，值**始终为 `true`**（成功/失败均不变） |
| `auto_updated` | bool | `true` | `false` | 增量索引构建是否成功执行 |
| `pending_consumed` | bool | `true` | `false` | 本次消费开始时在队列中的路径是否已全部处理并移除、且队列已空。构建期间新入队的路径会保留到下一次搜索，此字段为 `false` |

- 顶层 `pending_consumed`（bool）同时保留，作为向后兼容的快速判断字段
- 消费使用队列的 generation 快照（`ack_pending`）：只有“构建开始时读到的 generation 仍未被
  `mark_pending` 提升”且“该 path 实际被修复”时才移除。同一 path 在构建期间再次入队会保留，
  构建期间新入队的 path 也原样保留
- 队列中的 path 无论其 `(mtime, size)` 签名是否匹配都会被强制重读（签名无法证明写穿已成功）；
  不可解析（frontmatter 读不出 mapping root）的 live fragment 仍会按原始文本建行并记录签名，
  计入 `fts.unparsable`，不会留在队列中
- 队列为空时搜索先做只读签名检查；队列非空时 preflight 直接进入修复，并在修复后重新运行同一
  只读比较。L3 fallback 使用的 `index_signature_current` 结论只来自这次比较，不来自构建返回值；
  同一结论出现在 `index_status.signature_current` 中，并被 `retrieval_coverage` 消费
- 构建失败时，`warnings` 数组中追加 `pending_index_update_failed: {error}` 条目，pending 队列保留以供下次搜索重试

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0302 | 查询为空 | ask_user |
| E0303 | 无结果 | continue_empty |
| E0300 | 索引不存在 | continue |

### caller-facing 解释语义

- `search_journals` 返回结果列表表示 retrieval execution 成功，不等于 Agent 已完成最终用户答案
- `E0303` 或空结果应解释为“执行成功但没有匹配结果”，不应解释为执行失败
- 工具 failure 与空结果必须在调用方叙述中严格区分
- Web / Agent 调用方如需做自然语言总结，应基于**同一次 retrieval 返回的结果集**进行解释；不应在上层路由中再维护第二套并行检索 / merge / ranking 真相

---

## smart_search

<!-- M16-CONTRACT: smart-search -->

### M16 Public JSON Contract: smart-search

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the search executed successfully |
| `schema_version` | string | yes | `"m16.smart_search.v0"` — top-level output schema version |
| `query` | string | yes | User's original query |
| `rewritten_query` | string | yes | Search query used by deterministic scaffold; equals original unless deterministic routing expands it |
| `filtered_results` | array | yes | Primary bounded result list from deterministic retrieval |
| `summary` | string | yes | Empty in deterministic scaffold mode; host agents synthesize from returned evidence |
| `citations` | array | yes | Empty in deterministic scaffold mode; host agents cite returned evidence |
| `agent_decisions_summary` | string | conditional | Compatibility summary when `--explain` is absent; currently reports zero in-tool decisions |
| `agent_decisions` | array | conditional | Compatibility array retained by `--explain`; currently empty because orchestration decisions belong to the Host Agent |
| `agent_unavailable` | bool | yes | `true` for deterministic scaffold output; host agent synthesis happens outside the tool |
| `diagnostics` | object | no | 仅 `--explain` 时出现；确定性诊断块，详见 [v1.1.1 Observability Contract](#v111-observability-contract) |
| `performance` | object | yes | Timing breakdown (`total_time_ms`, conditional sub-fields) |
| `smart_search_mode` | string | yes | `deterministic_scaffold` or `deterministic_aggregate` |
| `agent_instructions` | object | yes | Provider-free guidance for the calling agent |
| `answer_scaffold` | object | yes | Suggested response shape and citation policy for the calling agent |
| `query_plan` | object | yes | Query decomposition and strategy metadata |
| `answer` | object | no | 当前产品 CLI 不输出；语言合成属于 Host Agent + Life Index Skill |
| `evidence_pack` | object | no | Additive: retrieval evidence (requires `--include-evidence`) |
| `aggregate_result` | object | no | Additive: deterministic aggregate output when aggregate intent detected |
| `retrieval_coverage` | object | yes (`deterministic_scaffold` path) | Additive: `retrieval_coverage.v1` completeness authority scoped to THIS response window; absent on the `deterministic_aggregate` short-circuit |
| `events` | array | no | Piggyback event notifications |

#### Field Semantics

- `success`: retrieval execution success. Evidence pack construction failure does not affect this.
- `filtered_results`: primary result list for consumers. Items have `title`, `kind`, `display_label`, `path`, `date`, `rrf_score`. `title` stays empty for an untitled fragment — show `display_label` instead and never write the label back as a title (rule: `docs/ARCHITECTURE.md`, *条目标签规则*); `kind` names the file-name kind of the entry.
- `smart_search_mode`: default is `deterministic_scaffold`; current explicit
  `--synthesize` is an accepted deterministic no-op/no-answer compatibility path.
- `agent_instructions` / `answer_scaffold`: the v1 agent-ready contract. Calling agents should synthesize from returned evidence and cite only returned results.
- `query_plan.strategy`: `keyword_only` for default search; deterministic
  strategy names may be added for bounded tool-side routing.
- In deterministic scaffold mode, natural-language queries reuse the shared
  `SearchPlan` keywords as bounded `query_plan.sub_queries` instead of sending
  only the whole sentence to keyword search. Each sub-query calls keyword +
  Entity Graph search. Legacy semantic fallback fields remain present as
  disabled/no-op compatibility fields.
- `agent_unavailable`: current product CLI returns `true`; the Host Agent owns synthesis.
- `performance`: non-stable; sub-fields may expand. Consumers should tolerate unknown keys.
- `answer.*`: not emitted by the product CLI; consumers synthesize from returned evidence in the Host Agent.
- `aggregate_result`: computed by `tools.aggregate.core.run_aggregate`; LLM never computes counts.
- `retrieval_coverage`: the additive completeness authority for this
  smart-search response. `filtered_results` is a bounded window of at most 15
  candidates (`ORCHESTRATOR_MAX_CANDIDATES`) — never treat it as the user's
  whole journal record set. `status` is `complete` **iff** this one response
  carries the whole admitted set with no remainder (`returned == observed_total`,
  `next_offset` null, empty `partial_reasons` / `limits_applied`); anything else
  is honestly `partial` with ≥1 reason. Full shape and continuation semantics:
  see **Honest Coverage & Continuation** below.

#### Error Behavior / Error Codes

Errors use the structured unified format: `{success: false, error: {code, message, details, recovery_strategy}}`.

Evidence pack uses best-effort failure: `success: true`, no `evidence_pack`, but `performance.evidence_build_ms` and `performance.evidence_error` present.

#### SLO / Performance Expectation

- **Default path p95 ≤ 8s**. Degraded mode p95 ≤ 500ms.
- SLO is a monitoring target, not a unit-test gate.

#### schema_version Policy

`smart-search` emits a top-level `schema_version` field set to `"m16.smart_search.v0"`. Schema versioning is additive-only:
- `evidence_pack.schema_version = "1.0.0"` (when `--include-evidence` is used).
- Top-level field names and types are stable; new fields may be added without a version bump.
- A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
life-index smart-search --query "..." [options]
python -m tools.smart_search --query "..." [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| query | string | ✅ | - | 自然语言搜索查询 |
| explain | flag | ❌ | false | 保留稳定兼容字段并输出确定性 `diagnostics` / provenance；不表示工具内 Agent 或 LLM 决策 |
| include-evidence | flag | ❌ | false | 在输出中包含 evidence pack |
| format-entity-annotated | flag | ❌ | false | 与 `--include-evidence` 同用时，增加人类可读的 `formatted_evidence` |
| synthesize | flag | ❌ | false | 至少保留两个主版本；不注入 LLM、不添加 `answer`、不改变 domain payload，并在 stderr 发出一次稳定弃用警告；见命名 transition block |
| offset | int | ❌ | 0 | 公开 continuation 参数：传入上一响应 `retrieval_coverage.next_offset` 获取下一窗口；必须 ≥ 0，非法值以 argparse 错误退出（code 2）。未传递时调用形状与既有契约逐字节一致 |

### 返回值

**默认输出**（无额外标志）：

```json
{
  "success": true,
  "query": "我和女儿之间有哪些珍贵的回忆？",
  "rewritten_query": "我和女儿之间有哪些珍贵的回忆？",
  "filtered_results": [
    {"title": "...", "kind": "fragment", "display_label": "...", "path": "...", "date": "...", "rrf_score": 0.85}
  ],
  "summary": "",
  "citations": [],
  "agent_decisions_summary": "0 decisions made",
  "agent_unavailable": true,
  "smart_search_mode": "deterministic_scaffold",
  "agent_instructions": {
    "schema_version": "smart_search.agent_instructions.v1",
    "role": "calling_agent",
    "mode": "deterministic_scaffold",
    "steps": [
      "Use filtered_results as bounded evidence; do not cite outside returned results."
    ]
  },
  "answer_scaffold": {
    "schema_version": "smart_search.answer_scaffold.v1",
    "query": "我和女儿之间有哪些珍贵的回忆？",
    "citation_policy": "cite_only_returned_results",
    "result_count": 3
  },
  "query_plan": {
    "schema_version": "v1.1.1",
    "raw_query": "我和女儿之间有哪些珍贵的回忆？",
    "expanded_query": "我和女儿之间有哪些珍贵的回忆？",
    "sub_queries": ["我和女儿之间有哪些珍贵的回忆？"],
    "strategy": "keyword_only",
    "fallback_decision": false
  },
  "retrieval_coverage": {
    "schema_version": "retrieval_coverage.v1",
    "status": "complete",
    "observed_total": 3,
    "returned": 3,
    "next_offset": null,
    "partial_reasons": [],
    "limits_applied": []
  },
  "performance": {
    "total_time_ms": 142.5,
    "rewrite_time_ms": 0,
    "filter_time_ms": 0,
    "search_time_ms": 45.0,
    "total_available": 3
  }
}
```

#### 默认输出字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `success` | bool | 搜索是否成功执行 |
| `query` | string | 用户原始查询 |
| `rewritten_query` | string | 确定性 scaffold 使用的检索查询；通常等于原始查询 |
| `filtered_results` | list[dict] | 主要结果列表，由确定性检索返回 |
| `summary` | string | 默认确定性模式为空；宿主 agent 负责总结 |
| `citations` | list[string] | 默认确定性模式为空；宿主 agent 负责引用返回证据 |
| `agent_decisions_summary` | string | CLI 默认输出的兼容性摘要；当前为零个工具内决策，传递 `--explain` 时替换为 `agent_decisions` |
| `agent_unavailable` | bool | `true` 表示工具只返回 scaffold，宿主 agent 负责合成 |
| `smart_search_mode` | string | `deterministic_scaffold` / `deterministic_aggregate` |
| `agent_instructions` | object | 给调用 Agent 的消费规则：只基于返回证据回答，不得外部补证 |
| `answer_scaffold` | object | 给调用 Agent 的答案结构建议与引用政策 |
| `query_plan` | object | 查询分解、检索策略与 fallback 判定 |
| `retrieval_coverage` | object | Additive：本响应窗口的 `retrieval_coverage.v1` 完整性权威；`deterministic_aggregate` 短路路径不携带 |
| `performance` | object | 性能指标（详见下方 `performance` 子字段表） |

#### `--explain` 输出变化

当传递 `--explain` 时，`agent_decisions_summary`（string）被替换为兼容性字段 `agent_decisions`（list[dict]）。当前工具内不拥有 LLM 决策阶段，因此该数组为空；确定性执行来源记录位于 evidence/planner 元数据。未传递 `--explain` 时，输出包含当前为 `"0 decisions made"` 的 `agent_decisions_summary`，不含 `agent_decisions`。

#### Honest Coverage & Continuation

`smart-search` 在 `deterministic_scaffold` 路径上始终输出顶层 `retrieval_coverage`（`retrieval_coverage.v1`），它是本响应窗口完整性的**唯一权威**。字段结构与 `search` 的 `retrieval_coverage` Authority 一节完全相同（`schema_version` / `status` / `observed_total` / `returned` / `next_offset` / `partial_reasons` / `limits_applied`）；区别仅在语义范围：

- **窗口语义**：`filtered_results` 交付的是同一确定性 ranked list 的 `[offset, offset+15)` 窗口（15 = `ORCHESTRATOR_MAX_CANDIDATES`）。`observed_total` 是 admitted set 全量大小（单查询为 search child 的 `observed_total`；多查询为融合去重后的唯一候选数——任一 child 不完整时它是观察下界）。窗口被截断时 `partial_reasons` 必含 `unread_page`，`limits_applied` 记录 `result_limit:15`（仅当窗口、而非 offset，真正约束了本响应）。
- **child 权威消费**：每个 search child 的 `retrieval_coverage.v1` 是唯一完整性输入。任一 child `partial`（无论其 legacy `has_more` / `total_*` 投影是否看起来完整、fused unique 是否 < 15），父级即 `partial` 并继承该 child 的 `partial_reasons` / `limits_applied`。全部 child `complete` 且融合唯一候选 ≤ 15 时父级才是 `complete`。
- **`partial_reasons` 封闭词表（Revision 4）**：smart-search 层与检索层共用同一封闭词表，集中在 `tools/search_journals/coverage.py`，共五个词条：`unread_page` / `source_cap` / `threshold_excluded` / `child_failed` / `index_not_fresh`。不发明、不发布其它词条。
  - `child_failed` — 任一 search child 返回失败 envelope，**或** child 响应没有/带有无效的 `retrieval_coverage.v1` 权威对象（旧 mock / 旧调用方兼容输入）。两种情况都无法证明完整性：响应保留已有安全结果（不伪造 success+complete），fail closed 为 `partial`，并发出**安全 warning**（失败 envelope 为 `subquery_failed: N sub-quer(y|ies) returned failure envelopes; ...`；权威缺失为 `subquery_coverage_missing: N sub-quer(y|ies) returned no valid retrieval_coverage.v1; ...`），这些 warning 只携带计数，不含子查询文本或任何用户内容。legacy `has_more` / `total_*` 只是兼容投影，`has_more=true` 或 `total > 已观察` 时额外记 `unread_page`。
- **Continuation（机械可执行）**：`next_offset` 是非空整数时，用同一 query（确定性 query/filter/date 语义不变）+ 公开 continuation 参数取下一页：
  - Python 入口：`SmartSearchOrchestrator().search(query, offset=next_offset)`
  - CLI 入口：`life-index smart-search --query "..." --offset <next_offset>`
  - 页间按稳定 journal `rel_path` 去重累计，直到 `next_offset` 为 null。最终页（非零 offset）仍是 `partial`（`unread_page`）——它不携带全集，只有累计后的消费方才能宣称看全。`status=complete` 的单响应才自带完整性证明。
  - 工具不持有 snapshot/cursor/session 状态：语料在页间变化时每页按当前 admitted set 重算并保持诚实。offset 传给声明了显式 `offset` 参数的检索后端；生产后端（`hierarchical_search`）返回全量 admitted set，窗口由 smart-search 层本地应用。多查询 continuation 不向 child 转发 offset——融合排序在本地开窗是唯一无重复/无遗漏且无需持久 authority 的方式。
  - 融合排序对同分（equal `rrf_score`）候选以稳定 journal identity（`rel_path`/`path`/`title`）作次序键，排序不依赖 child 迭代顺序，页边界可重复执行。
- **兼容投影同源（Revision 4）**：`total_matches` / `total_available` / `total_found` / `has_more`（含 `evidence_pack.has_more` 与内部 raw envelope）全部由 `project_legacy_from_coverage(retrieval_coverage)` 投影：`total_matches = total_available = observed_total`，`total_found = returned`，**`has_more` 仅表示存在机械下一页（`next_offset is not None`）**，不表示 partial 状态。不可续页的 `partial`（如 `child_failed`、权威缺失）诚实地 `has_more=false`；完整性只由 `retrieval_coverage.status` / `partial_reasons` 判定，`has_more=false` 与 `status=partial` 并存不矛盾。
- `deterministic_aggregate` 短路路径不执行检索、不携带 `retrieval_coverage`；其完整性契约由 `aggregate` 自身负责。

#### `performance` 子字段

| 子字段 | 类型 | 条件 | 说明 |
|--------|------|------|------|
| `total_time_ms` | float | 始终 | 总搜索耗时（毫秒） |
| `rewrite_time_ms` | float | 始终 | 当前确定性产品 CLI 路径固定为 `0` |
| `filter_time_ms` | float | 始终 | 当前确定性产品 CLI 路径固定为 `0` |
| `search_time_ms` | float | 始终 | 底层检索耗时 |
| `total_available` | int | 始终 | 单查询为 Core 报告的可用总数；多子查询为合并前已观察到的唯一候选数下界，不对可能已截断的子结果集合宣称未知的精确并集总数 |
| `evidence_build_ms` | float | 仅传递 `--include-evidence` 时 | Evidence pack 构建耗时；`--synthesize` 单独使用不触发构建 |
| `evidence_error` | string | evidence 构建失败且 `--include-evidence` 时 | 构建失败错误信息 |

> **稳定性说明**: `performance` 子字段集合可能在未来扩展。调用方应容忍未知键。

#### Consumer Guidance（字段消费指引）

| 字段 | Agent 消费者 | GUI 消费者 | 稳定性 |
|------|-------------|-----------|--------|
| `success` | 必须检查 | 必须检查 | **stable** |
| `query` | 引用 | 展示 | **stable** |
| `filtered_results` | 主要结果 | 展示 | **stable** |
| `agent_instructions` | 默认消费规则 | 不需要 | **stable** |
| `answer_scaffold` | 默认答案结构 | 不需要 | **stable** |
| `query_plan` | 检索策略诊断 | 可选（高级） | **stable additive** |
| `smart_search_mode` | 路径判断 | 可展示 | **stable** |
| `summary` | 默认空；宿主 agent 可忽略 | 展示 | **stable** |
| `citations` | 默认空；宿主 agent 应引用 evidence | 可点击链接 | **stable** |
| `answer` / `answer.*` | 当前产品 CLI 不输出；`--synthesize` 不注入 LLM、不添加 `answer`，并保持普通 deterministic domain payload；see the named `--synthesize` transition authority block | 当前无此字段；语言合成由 Host Agent + Skill 完成 | **stable** |
| `evidence_pack` | 按需 | 按需 | **stable** |
| `formatted_evidence` | 可展示 | 可展示 | **stable additive** — 仅 `--include-evidence --format-entity-annotated` 时出现 |
| `aggregate_result` | aggregate/count/bucketed-frequency queries | count/bucket/claim display | **stable additive** - deterministic `aggregate` result; LLM never computes counts |
| `retrieval_coverage` | 完整性判定与 `--offset` 续页的唯一权威；`partial` 时必须向用户披露 `partial_reasons` / `limits_applied` | 可展示完整性状态 | **stable additive** — `deterministic_scaffold` 路径始终存在 |
| `evidence_pack.items[].entity_matches` | 按需 | 按需 | **stable**，实体匹配溯源；消费者应容忍缺失字段 |
| `rewritten_query` | 不需要 | 不需要 | **internal** — 检索查询诊断，消费者应使用 `query` |
| `agent_unavailable` | 不需要 | 不需要 | **internal** — 诊断信号，UI 应从 `answer`/`summary` 存在性推断 |
| `agent_decisions_summary` | 不需要 | 不需要 | **internal** — 仅调试用 |
| `agent_decisions` | 不需要 | 不需要 | **internal** — 仅 `--explain` 时出现 |
| `performance.*` | 不需要 | 可选（高级） | **non-stable** — 性能分析用，子字段可能扩展 |

> **稳定性定义**: `stable` = 字段语义承诺不变；`internal` = 仅用于调试/诊断，可能在未来移除或改名；`non-stable` = 子字段集合可能扩展，消费者应容忍未知键。

### 说明

- `smart-search` 产品 CLI 不启用工具内嵌 LLM；宿主 agent / Skills 负责 query 改写、多轮检索策略、判断与总结。当前显式 `--synthesize` 是 accepted deterministic no-op/no-answer 兼容路径，见下方 transition block
- Clear aggregate/count/bucketed-frequency intents may short-circuit into deterministic `aggregate` and add top-level `aggregate_result`; existing smart-search fields remain present.
- `aggregate_result` is computed by `tools.aggregate.core.run_aggregate`; LLM must not compute the count.
- 默认模式下 `agent_unavailable: true`，表示工具只提供确定性检索 scaffold
- Data Minimization：工具返回 bounded evidence；后续读取由宿主 agent 显式调用
- 实现详见 `docs/ARCHITECTURE.md` §5.8

### Aggregate Result（`aggregate_result`）

当 `smart-search` 通过确定性路由检测到 aggregate/count/bucketed-frequency 意图时（如 "过去60天我有多少天晚睡" 或 "按月统计一下我今年写日志的频率"），返回值增加顶层 `aggregate_result` 字段。

> **确定性路由**: 路由使用正则模式匹配，不依赖 LLM。`tools.aggregate.core.run_aggregate` 是唯一的计算器。LLM 永远不计算计数。

`aggregate_result` 的值是 `run_aggregate` 的完整输出，包含 `command`、`unit`、`range`、`predicate`、`result`（含 `count`、`denominator`、`exactness`、`confidence`）、`buckets`、`matched_entries`、`excluded_entries`、`unknown_entries`、`evidence_paths`、`limitations`、`performance`、`claim_envelope`、`evidence_pack`。

#### 当前支持的自动路由模式

| 模式 | 匹配条件 | 路由到 |
|------|----------|--------|
| 晚睡计数 | "过去N天" + 聚合信号（多少/统计/count） + "晚睡" | `unit=day`, `predicate=entry_time_after=22:00`, `range=<anchor-N+1>..<anchor>` |
| 写日志频率趋势 | "今年" + 写日志关键词 + 聚合信号（频率/趋势/统计） | `unit=month`, `predicate=journal_count`, `range=<year-01-01>..<anchor>` |

> `LIFE_INDEX_TIME_ANCHOR=YYYY-MM-DD` 环境变量用于覆盖当前日期锚点（测试用）。未设置时使用 `date.today()`。

#### Additive 契约

- `aggregate_result` 是**纯增量的**：不存在时不影响现有字段
- 所有现有 smart-search 必需字段（`success`、`query`、`filtered_results` 等）始终保留
- 非 aggregate 意图的查询**不会**包含 `aggregate_result`
- `aggregate_result` 出现时，smart-search 短路到 deterministic aggregate；normal search 不执行，但既有输出字段仍以空列表/空字符串形式保留
- `aggregate_result.claim_envelope` 与 `aggregate_result.evidence_pack` 是 additive 子字段；它们不表示完整 Index Tree API 或 batch/cursor 平台已经实现

### Evidence Pack（`--include-evidence`）

默认行为（不传递 `--include-evidence`）下，返回值**不包含** `evidence_pack` 字段。

当传递 `--include-evidence` 时，返回值增加 `evidence_pack` 字段，结构如下：

| 字段 | 类型 | 说明 |
|------|------|------|
| `evidence_pack.query_context` | object | 查询上下文，含 `query`、`expanded_query`、`search_plan`、`entity_hints` |
| `evidence_pack.items` | array | 检索证据项列表，每项含 `document`（文档引用）、`scores`（评分明细）、`snippet`（片段）、`entity_matches`（实体匹配溯源，仅匹配时出现） |
| `evidence_pack.semantic_candidates` | array | Deprecated legacy 字段；当前恒为空列表 |
| `evidence_pack.total_available` | int | 与 `performance.total_available` 一致；多子查询时为已观察到的唯一候选数下界 |
| `evidence_pack.has_more` | bool | 仅表示存在机械下一页（由 `retrieval_coverage` 投影，`has_more = next_offset is not None`）。不可续页的 partial（如 `child_failed`）诚实地为 `false`；完整性只由 `retrieval_coverage.status` / `partial_reasons` 判定 |
| `evidence_pack.no_confident_match` | bool | **检索层级信号**：底层搜索管道是否未找到高置信度匹配。这是检索质量指标，不是答案质量信号。调用方不应将其等同于 `answer.confidence` 的判断依据 |
| `evidence_pack.diagnostics` | object | **确定性检索诊断**。不依赖 LLM，从已有搜索结果字段推导。详见下方 Diagnostics 子节 |
| `evidence_pack.schema_version` | string | 证据包 schema 版本。当前为 `"1.0.0"`。旧 payload 反序列化时默认 `"1.0.0"` |
| `performance.evidence_build_ms` | float | evidence pack 构建耗时（毫秒） |

> **Forward-compatibility**: Evidence pack 的每个对象可能包含未在本文档中列出的额外字段（来自内部 `extra` 字典）。调用方应容忍未知字段，不应做严格 schema 校验。所有 9 个内部 dataclass（`ScoreBreakdown`、`DocumentRef`、`EntityMatch`、`EvidenceItem`、`SemanticCandidate`、`QueryContext`、`PipelineComposition`、`EvidenceDiagnostics`、`EvidencePack`）均携带 `extra` 字典；`from_dict()` 将未知键保留到 `extra`，`to_dict()` 将其重新发出。这提供了零开销的前向兼容机制。

#### Validation Behavior

`tools/evidence/types.py` 提供可选的 `validate_evidence_pack(pack: EvidencePack) -> None` 校验函数。

- 调用方可选择在消费前调用，以拒绝无效域值。
- 无效值（如不在已知集合中的 `confidence`、`provenance`、`retrieval_outcome`、`primary_pipeline`）抛出 `ValueError`。
- 当前闭合集合：`confidence` = `high` / `medium` / `low`；`provenance` = `keyword`（legacy payload may contain `semantic` / `hybrid`）；`retrieval_outcome` = `ok` / `weak_results` / `no_confident_match` / `zero_results`；`primary_pipeline` = `none` / `fts`（legacy payload may contain `semantic` / `hybrid`）。
- 未知 `schema_version` 发出 `UserWarning`，**不**抛出异常，以保留前向兼容。
- `extra` 字典中的字段完全绕过校验，不检查、不丢弃、不修改。
- 校验不修改输入对象。

#### Diagnostics（`evidence_pack.diagnostics`）

当 `--include-evidence` 请求 evidence pack 时，`diagnostics` 字段始终存在。纯确定性推导，不调用 LLM、不访问文件系统、不触发额外搜索。

**字段结构：**

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `retrieval_outcome` | string enum | 检索质量分类（见下表） |
| `outcome_reason` | string | 当前分类的具体原因（见下表） |
| `notes` | string[] | 上下文观察（如置信度分布、截断信息）。为空时省略 |
| `suggestions` | string[] | 改善检索的可操作建议。为空时省略 |
| `pipeline_composition` | object | 参与本次检索的管道组成。见下方 Pipeline Composition 子节 |

**`retrieval_outcome` 枚举值：**

| 值 | 含义 | 触发条件 |
|----|------|----------|
| `ok` | 检索正常，有高或中置信度结果 | 至少一个 item confidence 为 `high` 或 `medium` |
| `weak_results` | 有结果但质量较弱 | 全部 low confidence 且 `no_confident_match` 为 false |
| `no_confident_match` | 搜索核心标记无高置信匹配 | `no_confident_match` 为 true |
| `zero_results` | 无任何检索结果 | `merged_results` 为空 |

**`outcome_reason` 枚举值：**

| 值 | 对应 outcome | 说明 |
|----|-------------|------|
| `confident_results_present` | `ok` | 存在 medium/high 置信度结果 |
| `all_items_low_confidence_full_recall` | `weak_results` | 全部 low，total 不超过 items 数且 `has_more=false`（已全量召回） |
| `low_confidence_with_potential_under_recall` | `weak_results` | 全部 low，且 total > items 数或 `has_more=true`（结果集不完整或可能还有更多未召回） |
| `all_items_low_confidence` | `no_confident_match` | `no_confident_match` flag 且全部 low |
| `search_core_flagged_no_confident` | `no_confident_match` | `no_confident_match` flag 但存在 medium/high |
| `no_matches_found` | `zero_results` | 无关键词 / Entity Graph 匹配结果 |
| `results_truncated_before_delivery` | `zero_results` | total_available > 0 但 items 为空 |

> `outcome_reason` 值为描述性文本，可能在不升级 `schema_version` 的情况下扩展。调用方不应将其视为闭合枚举进行严格校验。

**Legacy semantic diagnostics：**

旧 payload 可能包含 `semantic` / `hybrid` pipeline 字段；当前运行时不再生成 semantic-only 结果。诊断层按关键词 / Entity Graph 结果判定 `ok`、`weak_results`、`no_confident_match` 或 `zero_results`。

**Pipeline Composition（`pipeline_composition`）：**

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `primary_pipeline` | string enum | `none` / `fts`（legacy payload may contain `semantic` / `hybrid`） |

`primary_pipeline` 的判定规则（从 `merged_results` 的 `source` 字段确定性推导）：

| 值 | 条件 |
|----|------|
| `none` | `merged_results` 为空，或所有 item 的 `source` 均不含 `fts` |
| `fts` | 至少一个 item 的 `source` 含 `fts` |
| `semantic` | Legacy payload only；当前运行时不再生成 |
| `hybrid` | Legacy payload only；当前运行时不再生成 |

**Consumer Guidance（消费指引）：**

| `retrieval_outcome` | Agent 行为 | GUI 行为 |
|---------------------|-----------|----------|
| `ok` | 消费 `filtered_results` / evidence，由宿主 agent 合成 | 正常展示结果 |
| `weak_results` | 向用户说明结果置信度较低，建议调整查询；可参考 `suggestions` | 显示弱结果提示，提供 `suggestions` 给用户 |
| `no_confident_match` | 明确告知用户未找到高置信匹配；参考 `suggestions` 建议换词或加过滤 | 显示"未找到精确匹配"提示 |
| `zero_results` | 如实报告无结果；参考 `suggestions` 建议放宽条件 | 显示空结果页面和 `suggestions` |

> `notes` 是观察性描述，`suggestions` 是可操作建议。两者均为 `string[]`；为空时序列化输出可能省略该字段。

**诊断示例（`weak_results`）：**

```json
{
  "evidence_pack": {
    "diagnostics": {
      "retrieval_outcome": "weak_results",
      "outcome_reason": "all_items_low_confidence_full_recall",
      "notes": [
        "All 3 items have low confidence.",
        "total_available equals item count (full recall, weak quality)."
      ],
      "suggestions": [
        "Query may be too vague or match tangential content.",
        "Try adding time range or entity filters."
      ]
    }
  }
}
```

#### Entity Match Provenance（`evidence_pack.items[].entity_matches`）

当 `entity_hints` 中的实体匹配到某个 evidence item 的文本字段时，该 item 会包含 `entity_matches` 数组。未匹配到任何实体的 item 不包含此字段。

**字段结构：**

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `entity_id` | string | 实体唯一标识 |
| `primary_name` | string | 实体确定性显示名；旧 payload 可能为空字符串 |
| `entity_type` | string | 实体类型（如 `actor`、`place`、`project`、`event`、`artifact`、`concept`） |
| `matched_terms` | array\<string\> | 匹配到的实体术语（已去重）。来源包括 `entity_hints[].matched_term` 和 `entity_hints[].expansion_terms` 中的别名，仅包含在 item 文本中实际出现的术语 |
| `match_sources` | array\<string\> | 匹配来源字段（如 `title`、`snippet`、`metadata`、`abstract`，已排序去重） |
| `query_matched_term` | string | 可选，原始 query 中触发匹配的术语 |

**特性：**
- 纯确定性推导：从已有 `entity_hints`（含 `matched_term` 和 `expansion_terms`）和搜索结果字段（`title`、`snippet`、`abstract`、`metadata`）推导，不调用 LLM、不访问文件系统
- `matched_terms` 仅包含在 item 文本中实际出现的术语（来自 `matched_term` 或 `expansion_terms`），不会包含未出现的候选词
- `query_matched_term` 始终保留原始 `matched_term`，即使 item 中只匹配到了 `expansion_terms` 里的别名
- 当 `entity_matches` 为空数组时，序列化输出中省略此字段
- 旧 payload（无 `entity_matches`）仍可正常反序列化

**匹配语义（S1-C 实测确认）：**

- **大小写不敏感**：实体图谱查找（`resolve_via_runtime`）、确定性查询扩展（`expand_query_with_entity_graph`、`resolve_query_entities`）以及证据实体匹配溯源（`_build_entity_matches`）均使用大小写归一化进行匹配。`life index` 与 `Life Index` 和 `LIFE INDEX` 等效。原始实体名称/别名在输出（`matched_terms`、`primary_name`、`aliases`）中保留原始大小写
- **ASCII 边界匹配**：ASCII 实体名/别名使用大小写不敏感的字母数字边界匹配；短别名不会匹配到无关单词内部。例如 `LI` 不匹配 `life`，`Ali` 不匹配 `Alibaba` / `Align` / `Ali_note`
- **下划线语义**：`_` 被视为 ASCII word character，因此 `my_LI_project` 不匹配 `LI`。这是为了避免代码式标识符、文件名片段或标签中的短别名误报
- **非 ASCII 子串匹配**：中文等非 ASCII 术语保留子串匹配行为；系统当前不引入中文分词边界。调用方应将极短中文别名视为可能产生误报的高风险别名
- **路径隐私**：Evidence Pack 的 `document.path` 是相对文档引用或被省略；消费者不得依赖绝对文件系统路径，系统也不应通过 `evidence_pack.items[].document.path` 暴露本机绝对路径
- **abstract + metadata 双重归因**：`metadata.abstract`（或 `metadata.summary`）的文本同时出现在 `abstract` 和 `metadata` 两个来源字段中，导致 `match_sources` 可能包含 `["abstract", "metadata"]` 双重归因。这是确定性文本扫描的正常结果，不代表独立匹配
- **`metadata` 源聚合**：`metadata` 源字段由 frontmatter 中所有字符串值（含列表元素）拼接而成，覆盖 `location`、`weather`、`people`、`tags` 等全部元数据字段

#### 最佳努力失败行为

Evidence pack 采用**最佳努力（best-effort）**策略：

- 若 evidence 构建失败，搜索本身仍返回 `success: true`
- 返回值**不携带** `evidence_pack` 字段
- `performance` 中记录 `evidence_build_ms` 和 `evidence_error`（错误信息）
- 调用方不应将 `evidence_pack` 缺失等同于搜索失败

<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:START -->
### `--synthesize` transition authority

Current runtime: the product CLI accepts `--synthesize` for at least two major versions and constructs `SmartSearchOrchestrator()` with no injection surface. It emits no `answer` and preserves the ordinary deterministic domain payload.

Current warning: exactly one stderr line is emitted: `DEPRECATED: --synthesize is a compatibility no-op; synthesis belongs to the Host Agent + Life Index Skill.`

A3/A4 implementation: search/smart-search production packages contain no dormant/injectable LLM rewrite, filter, provider, prompt, trust-gate, or synthesis implementation. The Tier 1 no-LLM hard check enforces the documented static structural policy over these production roots. A5 extends the deterministic-only boundary and structural scan to product eval; #163 remains open pending review, so D1-A is not complete.

Intelligence owner: Host Agent + Skill remain responsible for planning, multi-hop reasoning, orchestration, interpretation, and synthesis.
<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:END -->

### `--synthesize` current compatibility behavior

The named transition block above is the sole authority for current versus target
status. The product CLI has no provider/client injection path and does not emit
`answer`, including when `--synthesize` is present. The flag emits the stable
warning above and then uses the same deterministic execution path. Only timing
metadata may vary between separate invocations; the domain payload is equivalent.

#### 组合标志语义

| 标志组合 | 行为 |
|----------|------|
| （无标志） | 确定性结果；不进行工具内 LLM rewrite/filter/summary |
| `--include-evidence` | 添加 evidence_pack |
| `--synthesize` | 当前接受至少两个主版本；stderr 发出一次稳定弃用警告；不注入 LLM、不添加 `answer`，domain payload 与普通调用等价 |
| `--include-evidence --synthesize` | 添加 evidence_pack；stderr 发出一次稳定弃用警告；`--synthesize` 不改变 JSON/domain 输出 |

### Aggregate Delegation（自动聚合路由）

当 smart-search 检测到明确的聚合/计数/趋势意图时，会自动委派给确定性 `aggregate` 原语计算，而非通过 LLM 自由计数。路由为纯确定性模式匹配（无 LLM），发生在正常检索管线之前。

**触发条件（确定性，无 LLM）**：

| 查询模式 | 路由参数 | 示例 |
|----------|----------|------|
| "过去N天" + 聚合信号 + "晚睡/late sleep" | `unit=day`, `predicate=entry_time_after=22:00` | "过去60天我有多少天晚睡" |
| "过去N天" + 聚合信号 + "多少篇/条日志/日记/记录" | `unit=entry`, `predicate=journal_count` | "过去90天有多少篇日志" |
| "过去N天" + 聚合信号 + "多少天写日志/有记录" | `unit=day`, `predicate=journal_count` | "过去90天有多少天写日志" |
| "past/last N days" + "how many/count" + "journal entries/logs" | `unit=entry`, `predicate=journal_count` | "past 30 days how many journal entries" |
| "今年" + "写日志" + 聚合/趋势信号 | `unit=month`, `predicate=journal_count` | "统计一下我今年写日志的频率趋势" |
| "过去N天" + 聚合信号 + 引号词 + "提到/mention" | `unit=entry`, `predicate=term_presence=TERM` | `过去60天有多少次提到"OpenClaw"` |
| "过去N天" + 聚合信号 + 引号词 + "多少天提到" | `unit=day`, `predicate=term_presence=TERM` | `过去60天有多少天提到"OpenClaw"` |
| "past/last N days" + "how many" + 引号词 + "mention" | `unit=entry`, `predicate=term_presence=TERM` | `past 60 days how many entries mention "OpenClaw"` |
| "past/last N days" + "how many days" + 引号词 + "mention" | `unit=day`, `predicate=term_presence=TERM` | `past 60 days how many days mention "OpenClaw"` |
| "今年/this year" + 聚合信号 + 引号词 + "提到/mention" | `unit=entry`, `predicate=term_presence=TERM` | `今年有多少次提到"OpenClaw"` |
| "过去N天" + 聚合信号 + `field=value` or `field:value` | `unit=entry`, `predicate=field_equals=FIELD:VALUE` | "过去60天有多少篇 topic=work 的日志" |
| "过去N天" + 聚合信号 + "多少天" + `field=value` or `field:value` | `unit=day`, `predicate=field_equals=FIELD:VALUE` | "过去60天有多少天 topic=work 的日记" |
| "今年/this year" + 聚合信号 + `field=value` or `field:value` | `unit=entry`, `predicate=field_equals=FIELD:VALUE` | "今年有多少篇 topic=health 的日志" |
| "past/last N days" + "how many/count" + `field=value` or `field:value` | `unit=entry`, `predicate=field_equals=FIELD:VALUE` | "past 30 days count journal entries where topic=work" |
| "past/last N days" + "how many days" + `field=value` or `field:value` | `unit=day`, `predicate=field_equals=FIELD:VALUE` | "past 30 days how many days topic=health journal" |

**委派行为**：

- 使用 `LIFE_INDEX_TIME_ANCHOR=YYYY-MM-DD` 环境变量（若存在）确定时间锚点；否则使用 `date.today()`
- 路由成功时，`aggregate` 为唯一计算器（`tools.aggregate.core.run_aggregate`），不经过 LLM rewrite/filter/synthesis 管线
- 正常检索字段（`filtered_results`、`summary` 等）保留但为空值
- `agent_unavailable` 在当前产品 CLI 中为 `true`；它不是 aggregate 路由是否执行的标志

**`field_equals` 自动路由限制**：

- 仅支持显式 `field=value` 或 `field:value` 语法（field 必须匹配 `[A-Za-z_][A-Za-z0-9_]*`）；不支持模糊自然语言字段提取
- value 可选地用单引号、双引号或弯引号包围，路由会自动去除引号；未加引号的 value 在第一个空白处结束，加引号的 value 可包含空格
- 不含时间范围（"过去N天" 或 "今年/this year"）的查询不触发 `field_equals` 路由
- 不含聚合信号（"多少"/"count"/"how many" 等）的查询不触发路由
- 单位（`entry` vs `day`）由 "篇/条/个" vs "天" 或英文 "entries" vs "days" 决定

#### `aggregate_result` 输出字段

仅在 smart-search 委派到 `aggregate` 时出现。结构与 `aggregate` 命令输出一致（见 aggregate 章节）。关键字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `aggregate_result.command` | string | 固定为 `"aggregate"` |
| `aggregate_result.range` | object | 解析后的日期范围 `{"since", "until"}` |
| `aggregate_result.predicate.type` | string | 谓词类型，如 `entry_time_after`、`journal_count` |
| `aggregate_result.result.count` | int | 计算结果计数 |
| `aggregate_result.result.exactness` | enum | `exact` / `approximate` / `partial` / `not_measurable` |
| `aggregate_result.limitations` | array | 局限性说明（如"日志写入时间不等于实际入睡时间"） |
| `aggregate_result.claim_envelope` | object | 证据化结论外壳；结构同 aggregate 命令 |
| `aggregate_result.evidence_pack` | object | aggregate 专用证据包；结构同 aggregate 命令 |

**示例**：

```json
{
  "success": true,
  "query": "过去60天我有多少天晚睡",
  "rewritten_query": "过去60天我有多少天晚睡",
  "filtered_results": [],
  "summary": "",
  "citations": [],
  "agent_decisions": [],
  "agent_unavailable": true,
  "aggregate_result": {
    "success": true,
    "command": "aggregate",
    "predicate": {"type": "entry_time_after", "threshold": "22:00", "definition": "..."},
    "range": {"since": "2026-03-15", "until": "2026-05-13"},
    "result": {
      "count": 7,
      "denominator": 60,
      "exactness": "partial",
      "confidence": "high",
      "min_count": 7,
      "max_count": 11,
      "unknown_count": 4,
      "unknown_bucket_count": 4,
      "count_semantics": "partial_lower_bound"
    },
    "limitations": ["No reliable time-of-day field was available for one or more journal entries."]
  },
  "performance": {"total_time_ms": 45.2}
}
```

**field_equals 路由示例**：

```json
{
  "success": true,
  "query": "过去60天有多少篇 topic=work 的日志",
  "rewritten_query": "过去60天有多少篇 topic=work 的日志",
  "filtered_results": [],
  "summary": "",
  "citations": [],
  "agent_decisions": [],
  "agent_unavailable": true,
  "aggregate_result": {
    "success": true,
    "command": "aggregate",
    "predicate": {"type": "field_equals", "field": "topic", "value": "work"},
    "range": {"since": "2026-03-17", "until": "2026-05-15"},
    "result": {
      "count": 12,
      "denominator": 60,
      "exactness": "exact",
      "confidence": "high"
    },
    "limitations": []
  },
  "performance": {"total_time_ms": 38.1}
}
```

**Consumer Guidance**：

- 非聚合查询不包含 `aggregate_result` 字段
- `aggregate_result` 为附加字段（additive），不影响现有字段语义
- `aggregate_result.claim_envelope` 和 `aggregate_result.evidence_pack` 位于 `aggregate_result` 内，不新增 smart-search 顶层字段
- `agent_unavailable` 在当前产品 CLI 中为 `true`；aggregate 路由本身不调用 LLM

### Aggregate Evaluation Coverage (Internal Developer Tooling)

`life-index eval` may consume operator-supplied evaluation data stored outside
public artifacts. Public source releases ship the deterministic harness, not
private corpus facts. When no local query set is present, data-dependent eval
runs return an explicit skipped state instead of inventing placeholder results.
Operator data may also contain companion sections for deterministic
aggregate/analyze checks:

- `aggregate_queries` exercises the aggregate primitive directly.
- `smart_aggregate_queries` exercises smart-search deterministic aggregate
  routing before normal retrieval.

The smart-aggregate companion set is a route-family coverage matrix, not a
product scenario registry. Each operator-supplied case must prove that a query
maps to an already documented generic deterministic primitive such as
`journal_count`, `entry_time_after`, `term_presence`, or `field_equals`. Public
authority does not pin private query text, IDs, thresholds, expected counts, or
corpus observations.

These cases do not participate in search MRR/Recall/Precision calculations;
they are reported under `aggregate_eval` and `smart_aggregate_eval` so
aggregate regressions and smart-search route regressions are visible without
polluting retrieval metrics.

`aggregate_eval` exposes numeric `total_queries`, `passed_queries`, and
`failed_queries`; a `metrics` object; category summaries; `per_query` records;
and `failures`. Per-query records carry an operator-supplied ID plus
`eval_mode`, `command`, `count`, `exactness`, and `pass`. Public documentation
defines field semantics but deliberately supplies no private case ID, expected
count, pass rate, title, query, or threshold.

`smart_aggregate_eval` uses the same high-level shape, with per-query entries
adding `eval_mode: "smart_aggregate"`, `route_present`, and predicate-detail
fields such as `predicate_term` or `predicate_threshold` when applicable. It
validates that a natural-language smart-search query produced a top-level
`aggregate_result` with the expected deterministic aggregate contract:

The same aggregate fields are present for smart-aggregate diagnostics.
Per-query records add `eval_mode`, `route_present`, predicate-detail fields,
`unit`, and exactness/pass facts. Private IDs, predicate values, thresholds,
expected counts, and measured pass rates remain outside public artifacts.

#### Diagnostic-Only Mode

When `run_evaluation()` is called without an explicit `data_dir` (default/live
eval against real user data), aggregate companion checks and smart aggregate
route companion checks run in **diagnostic-only** mode. In this mode:

- `diagnostic_only` is set to `true`.
- `failed_queries` is always `0` — count mismatches do not fail the gate.
- `failures` is an empty list.
- Mismatches are reported as `diagnostic_observations` with `id`, `query`,
  `reason`, `expected`, and `actual` fields.

When `data_dir` is explicitly provided for a synthetic or private evaluation,
aggregate and smart aggregate route checks retain deterministic mismatch
accounting, including `failed_queries`, but the evaluation remains advisory and
does not decide CI or merge success. Blocking authority belongs only to the
separately executed public synthetic deterministic contracts and Core sentinel.

This is an eval-system extension, not a second Gold Set. Real-log diagnostic
queries should be promoted into `aggregate_queries` or `smart_aggregate_queries`
only after their expected counts, route criteria, and evidence criteria are
stable.

---

## eval

> **Internal developer evaluation tooling.** `eval` reports advisory search
> quality observations against a local/private query set when one is configured. Public source
> releases ship the harness but not the eval data. It is not a user search
> endpoint and must not be used to write or mutate journal data.
>
> **M04 注**：以下文档描述内部开发者 eval 测量子系统的实现行为，不是公开的
> CLI/API 扩展。没有新增公共 CLI flag（如 `--export-ir` 或 `--export-trec`）。

### 端点

```bash
life-index eval [options]
python -m tools eval [options]
```

### 参数

| 名称 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| data-dir | path | temp fixture data | 使用指定数据目录运行 eval |
| save-baseline | path | - | 保存当前 eval 结果为 baseline JSON |
| compare-baseline | path | - | 与既有 baseline JSON 对比 |
| json | flag | false | 输出完整 JSON |
| semantic | flag | false | Deprecated compatibility no-op；eval 仍运行 keyword gate |
| no-semantic | flag | false | Deprecated compatibility no-op；eval 仍运行 keyword gate |
| semantic-report | flag | false | Deprecated compatibility no-op；返回禁用/无运行诊断，不执行第二次向量 pass |
| judge | enum | keyword | `keyword` 运行确定性评估；`llm` 作为兼容输入保留，但立即返回非成功结果 |
| live | flag | false | 使用真实 `~/Documents/Life-Index` 数据运行诊断 |
| no-overlay | flag | false | 禁用本地私有 eval overlay |
| overlay-path | path | - | 指定私有 eval overlay YAML |

### 本地 / 私有 Eval 数据

公开源码只包含 deterministic eval harness。私有查询、标题、路径、计数、指标、
阈值与 corpus facts 均由 operator 在公开制品之外提供和保存。缺失时，数据依赖
eval 返回显式 skipped 状态；存在时，其结果仍为 advisory，不能替代公开合成 Core
assertion，也不能覆盖 exact Core result。

### LLM 边界

- `judge=keyword` 是唯一执行路径；它不初始化 provider client、不读取 LLM key、不调用外部 LLM。
- `--judge llm` 为本版本保留的兼容输入。它在评估、配置读取或 provider 模块加载前立即返回退出码 `2` 和稳定错误 `EVAL_LLM_JUDGE_HOST_AGENT_REQUIRED`；不会静默退回 keyword，也不会声称已执行。
- 语言辅助评估属于 Host Agent + Life Index Skill，不属于产品 CLI。
- `--semantic` / `--semantic-report` 仅为兼容 no-op，不等同于 LLM judge，也不加载 embedding 模型。

<!-- PLATFORM-SSOT:EVAL-LLM-TRANSITION:START -->
### `eval --judge llm` compatibility boundary

`life-index eval --judge llm` remains recognizable for compatibility, but it
fails before evaluation or any provider/configuration import. The stable
non-success payload is:

```json
{
  "success": false,
  "error": {
    "code": "EVAL_LLM_JUDGE_HOST_AGENT_REQUIRED",
    "message": "Language-assisted evaluation belongs to the Host Agent + Life Index Skill."
  }
}
```

There is no fallback to keyword and no provider/model recommendation. The A5
candidate removes product eval provider selection, prompts, clients, and calls
while preserving deterministic C7 metrics. #163 remains open pending review;
this runtime fact does not close the Issue or complete D1-A.
<!-- PLATFORM-SSOT:EVAL-LLM-TRANSITION:END -->

### 返回值

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "eval",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "data": {
    "summary_lines": ["Deterministic evaluation completed"],
    "metrics": {},
    "judge_mode": "keyword",
    "semantic_enabled": false,
    "aggregate_eval": {},
    "smart_aggregate_eval": {}
  }
}
```

### 内部测量输出（M04 实现）

`run_evaluation()` 在 JSON 结果中附加以下内部开发者测量字段。这些字段由
`tools/eval/run_eval.py` 生成，供 baseline 保存、回归比较和 CI 门控使用。

#### `ir_eval` — IR 测量制品

`ir_eval` 是 Pack A 引入的纯增量内部测量节，基于现有的 `tools/eval/eval_qrels.py`、
`eval_run.py`、`eval_export.py` 等无依赖 helper 构建。

| 字段 | 类型 | 说明 |
|------|------|------|
| `ir_eval.qrel_coverage` | object | Qrel 覆盖分类报告，见下表 |
| `ir_eval.run_coverage` | object | Run 覆盖统计报告，见下表 |
| `ir_eval.artifacts.qrels` | dict | query ID → doc ID → int grade 的 qrels 字典 |
| `ir_eval.artifacts.run` | dict | query ID → doc ID → float score 的 run 字典 |

**隐私约束**：`artifacts.qrels` 和 `artifacts.run` 仅包含 query ID 和 doc ID；
不序列化原始 query 文本、日志标题或正文内容。该约束由
`tests/unit/test_eval_runner.py::test_eval_runner_includes_ir_eval_artifacts` 校验。

**`qrel_coverage` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `total_queries` | int | 总查询数 |
| `resolved` | int | 已解析到至少一个 doc ID 的查询数 |
| `ambiguous` | int | 存在多个可能 doc 匹配的查询数 |
| `unresolved` | int | 无法解析到 doc ID 的查询数 |
| `negative` | int | 负例查询数（预期无匹配结果） |
| `min_results_only` | int | 仅含 `min_results` 期望、无 title 期望的查询数 |
| `broad_eval` | int | 使用 broad_eval 谓词评估的查询数 |
| `broad_eval_with_titles` | int | 同时使用 broad_eval 和 must_contain_title 的查询数 |
| `unresolved_ids` | list[str] | 未解析查询 ID 列表 |
| `ambiguous_ids` | list[str] | 歧义查询 ID 列表 |
| `procedural_only_ids` | list[str] | 纯过程性查询 ID 列表 |
| `warnings` | list[str] | 构建过程中的警告信息 |

**`run_coverage` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `total_queries` | int | 总查询数 |
| `total_result_items` | int | 结果项总数 |
| `emitted_items` | int | 实际写入 run 的项数 |
| `skipped_empty_doc_ids` | int | 因 doc ID 为空而被跳过的项数 |
| `length_mismatch_query_ids` | list[str] | 结果长度与期望长度不匹配的查询 ID |
| `duplicate_doc_ids_query_ids` | list[str] | 存在重复 doc ID 的查询 ID |
| `queries_with_no_run_items` | list[str] | 没有任何 run 项的查询 ID |
| `warnings` | list[str] | 构建过程中的警告信息 |

#### Baseline 规范化策略（M04 Pack B）

Baseline 查找遵循确定性 local/private 路径偏好：

1. **Canonical 目录**：优先使用配置的私有 eval 目录中的 `baselines/`。
2. **Fallback 目录**：仅当调用方显式传入 fallback 目录时才使用。
3. **确定性排序**：在同一目录内，按 embedded `frozen_at` 或 `anchor_date` 降序、
   文件名降序排序；mtime 仅作为最终 tie-breaker。

`save-baseline` 写入时开发者自行指定路径；`compare-baseline` 读取调用方显式传入的
baseline 路径。`_find_latest_baseline()` 使用上述策略为未设置
`LIFE_INDEX_TIME_ANCHOR` 的 eval run 推断稳定时间锚点。

#### `compare_against_baseline()` diff 增量（M04 Pack C）

当使用 `compare-baseline` 时，`diff` 对象在保留原有字段（`metric_deltas`、
`regressions`、`new_failures`、`new_passes`、`recall_gap_changes`）的基础上，
新增以下内部比较节：

| 字段 | 类型 | 说明 |
|------|------|------|
| `diff.eval_comparison` | object | 基于 `EvalRun` 的 typed pass/fail 比较结果 |
| `diff.ir_run_comparison` | object | 基于 qrels/run 的 IR 指标比较结果 |
| `diff.companion_eval_deltas` | list[object] | aggregate / smart-aggregate / timeline 的 companion 比较增量 |

**`eval_comparison` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `baseline_commit` | str | baseline 的 git commit |
| `candidate_commit` | str | current 的 git commit |
| `baseline_anchor` | str | baseline 的锚定日期 |
| `candidate_anchor` | str | current 的锚定日期 |
| `total_shared_queries` | int | 两边共有的查询数 |
| `fixed_query_ids` | list[str] | 从失败变为修复的查询 ID |
| `regressed_query_ids` | list[str] | 从通过变为失败的查询 ID |
| `still_failing_ids` | list[str] | 两边均失败的查询 ID |
| `still_passing_ids` | list[str] | 两边均通过的查询 ID |
| `new_in_candidate` | list[str] | current 新增而 baseline 没有的查询 ID |
| `missing_from_candidate` | list[str] | baseline 有而 current 缺失的查询 ID |
| `failure_delta` | int | current 相对 baseline 的失败数变化（负值表示改善） |

**`ir_run_comparison` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `metric_deltas` | list[object] | 每项含 `metric_name`、`baseline_value`、`candidate_value`、`delta`、`direction` |
| `per_query_deltas` | list[object] | 每项含 `query_id`、`status`，以及可选 `baseline_score`、`candidate_score`、`delta`、`metric_deltas` |
| `queries_compared` | int | 实际参与比较的查询数 |
| `queries_skipped_no_qrel` | int | 因缺少 qrel 而跳过的查询数 |

> **降级行为**：当 baseline 为 legacy 格式（不含 `ir_eval` 节）时，
> `ir_run_comparison` 不会崩溃，而是显式报告 `queries_skipped_no_qrel` 并继续。

**`companion_eval_deltas` 字段**：

`companion_eval_deltas` 是一个列表，每项对应一个 companion eval 节
（`aggregate_eval`、`smart_aggregate_eval`、`timeline_eval`），结构如下：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `section` | str | 节名称 |
| `baseline_mode` | str \| null | baseline 的评估模式：`hard_gate` / `diagnostic` / `null` |
| `current_mode` | str \| null | current 的评估模式 |
| `passed_delta` | int | current 通过数 − baseline 通过数 |
| `failed_delta` | int | current 失败数 − baseline 失败数 |
| `pass_rate_delta` | float | current 通过率 − baseline 通过率 |
| `comparable` | bool | 两节是否可比较 |
| `reason` | str | 不可比较时的原因说明 |

> **隔离原则**：companion eval deltas 始终与搜索 MRR/Recall/P 指标分离，
> 不会合并到 `metric_deltas` 中。诊断模式与硬 gate 模式之间的结构差异会降级为
> 显式警告，不会导致崩溃。

## entity-graph-eval

> **Graph ablation evaluation.** Runs search across effective
> Entity Graph on/off combinations with legacy semantic/hybrid slots retained as
> no-op compatibility fields. Default path is fully deterministic —
> zero LLM calls. Output schema version: `gbrain-ablation.v1`.

### 端点

```bash
life-index entity-graph-eval --queries <fixture.json> [--output stdout|<path>] [--data-dir <dir>]
python -m tools.eval.ablation --queries <fixture.json> [--output stdout|<path>] [--data-dir <dir>]
```

### 参数

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| queries | path | (required) | JSON fixture path with ablation queries |
| output | string | `stdout` | `stdout` or a file path for JSON output |
| data-dir | path | — | Override data directory (sets `LIFE_INDEX_DATA_DIR`) |

### 返回值

```json
{
  "success": true,
  "schema_version": "gbrain-ablation.v1",
  "query_count": 25,
  "combinations": [
    {
      "entity_graph": false,
      "semantic": false,
      "hybrid": false,
      "precision_at_5": 0.12,
      "recall_at_5": 0.08,
      "mrr_at_5": 0.15,
      "query_count": 25
    }
  ]
}
```

**Output contains 4 effective entries** — one for each Entity Graph on/off
combination and legacy semantic/hybrid compatibility slots:

| Flag | Values | Effect |
|------|--------|--------|
| `entity_graph` | true/false | Entity Graph alias expansion on/off |
| `semantic` | true/false | Deprecated no-op; retained for historical comparison shape |
| `hybrid` | true/false | Deprecated no-op; retained for historical comparison shape |

### LLM 边界

- Default path: **zero LLM calls**. All search uses FTS keyword + deterministic ranking.
- `semantic=true` combinations are deprecated no-ops. They do not use `sentence-transformers`, do not download models, and make no API call.
- No `anthropic`, `openai`, or `llm_client` imports in the module.

### Fixture format

The queries fixture is a JSON array of objects:

```json
[
  {
    "id": "AQ01",
    "query": "search terms",
    "category": "entity_expansion",
    "expected_relevant_ids": ["life-index_2026-03-04_002.md"]
  }
]
```

---

## upgrade

### Endpoint

```bash
life-index upgrade --plan --json
life-index upgrade --apply --json
python -m tools upgrade --plan --json
python -m tools upgrade --apply --json
```

### Purpose

`upgrade` is a deterministic, read-only host-agent operations primitive. It
diagnoses whether the installed Life Index program is current or requires clean
replacement. It does not install, uninstall, fetch, pull, repair, deliver a
skill, modify an environment, touch user journals, or replace the developer
release workflow.

`--plan` reports installed package and bootstrap manifest versions, PyPI
release/yank status, optional checkout freshness plus a read-only remote probe,
health JSON parseability, sync-skill discovery status, `actions[]`, and
`recommended_next_step`.

`--apply` builds the same read-only plan. It never runs executable in-place
`git pull`, `git fetch`, `pip install --upgrade`, `pip install -e`, or
`sync-skill --install` operations.

### Replacement behavior

A known update or program inconsistency produces one human-required action:

```json
{
  "id": "reinstall_managed_environment",
  "description": "Leave the existing environment and checkout untouched; create a fresh dedicated install.",
  "side_effect": "write",
  "command": null,
  "reason": "Follow AGENT_ONBOARDING.md.",
  "safe_to_run": false,
  "requires_human": true
}
```

The host agent must follow `AGENT_ONBOARDING.md`, create a fresh dedicated
install, and leave shared/global Python environments plus existing developer-
or user-owned checkouts untouched. User data remains separate and must never be
deleted, moved, or overwritten.

Healthy/current apply returns a truthful successful no-op. Dirty, ahead,
diverged, unreachable, unknown, or otherwise human-risk states retain
fail-closed diagnostics and never authorize mutation.

### JSON contract

```json
{
  "success": false,
  "schema_version": "m36.upgrade.v0",
  "command": "upgrade",
  "mode": "apply",
  "error": {
    "code": "UPGRADE_REINSTALL_REQUIRED",
    "message": "The program environment must be replaced through the canonical onboarding path."
  },
  "data": {
    "installed": {
      "package_version": "1.5.1",
      "bootstrap_manifest_repo_version": "1.5.1",
      "install_type": "package|editable|unknown",
      "repo_path": null
    },
    "pypi": {
      "status": "ok|partial",
      "error": null,
      "latest_non_yanked": "1.5.2",
      "recommended_version": "1.5.2",
      "current_version_yanked": false,
      "current_yanked_reason": null
    },
    "git": null,
    "health": {},
    "sync_skill": {},
    "onboarding": "AGENT_ONBOARDING.md",
    "actions": [],
    "recommended_next_step": {},
    "partial": false,
    "reinstall_required": true,
    "applied_actions": []
  }
}
```

Every `actions[]` item contains:

| Field | Type | Description |
|---|---|---|
| `id` | string | Stable action id |
| `description` | string | Human-readable action summary |
| `side_effect` | string | `"read"` or `"write"` |
| `command` | string \| null | Displayable read command, or `null` when human replacement is required |
| `reason` | string | Why the action exists |
| `safe_to_run` | bool | Whether an automatic operation is allowed |
| `requires_human` | bool | Whether the host agent must stop and involve the user |

### Exit and error behavior

- Plan normally exits 0 with `success: true`, including partial advisory
  metadata.
- Reinstall-required apply exits 1 with
  `error.code = "UPGRADE_REINSTALL_REQUIRED"`,
  `data.reinstall_required = true`, and `data.applied_actions = []`.
- Healthy/current apply exits 0 with `success: true`,
  `data.reinstall_required = false`, and `data.applied_actions = []`.
- Existing human-risk states remain fail-closed. Common codes include
  `UPGRADE_DIRTY_WORKTREE`, `UPGRADE_GIT_REQUIRES_HUMAN`, and
  `UPGRADE_REQUIRES_HUMAN`.

### Freshness rules

Version equality is not sufficient for editable/source diagnostics. A checkout
behind its tracking ref, or a read-only remote probe that sees newer commits,
requires clean replacement. Dirty, ahead, and diverged states require human
review. Remote probe failure marks the report partial and freshness unknown.

PyPI metadata is advisory and non-fatal. Yanked releases are never recommended
as targets. Network failure does not authorize a write.

### schema_version Policy

`upgrade` retains top-level `schema_version = "m36.upgrade.v0"`. The
`reinstall_managed_environment.command` value is `null` and validates under
the current v0 output contract. Top-level envelope fields remain unchanged.
---

## bootstrap

### 端点

```bash
life-index bootstrap --json
python -m tools bootstrap --json
```

### 语义

`bootstrap` 是只读安装 / 数据状态检测命令，用于 Agent onboarding 前置判断。它不 clone、不 install、不 migrate、不 repair、不写入用户数据、不修改 `.venv`，也不删除任何 checkout。

`bootstrap` 会以有界、非致命、只读方式查询最新发布版本。网络不可用、超时或设置 `LIFE_INDEX_NO_NET=1` 时，`freshness` 返回 `"unknown"` 并继续使用本地检测。`install_in_sync` 仍只表示本机安装包版本是否与当前 checkout manifest 版本一致。

`journal_count` 使用共享 canonical journal-file 计数口径，只统计文件名匹配 `life-index_YYYY-MM-DD_NNN.md` 的日志文件；standard `health` 与 `migrate --dry-run` 使用同一口径。

### 参数

| 参数 | 必填 | 说明 |
|---|---:|---|
| `--json` | yes | 输出 JSON contract |
| `--data-dir <path>` | no | 覆盖 Life Index 数据目录；仅影响本次检测 |
| `--checkout-path <path>` | no | 要评估的本地 checkout 路径 |
| `--checkout-origin discovered\|host_managed\|user_designated` | no | `--checkout-path` 的来源；默认 `discovered` |

### checkout origin 规则

`safe_to_adopt: true` 只会在以下条件同时满足时出现：

1. checkout 含 `SKILL.md`、`pyproject.toml`、`bootstrap-manifest.json`;
2. 未发现强 development-directory 信号；
3. `--checkout-origin` 是 `host_managed` 或 `user_designated`。

随机发现的 checkout 即使结构完整，也返回 `verdict: "ambiguous"`，并通过 `needs_human` 要求 Agent 让用户或 host platform 明确安装目标。

### 返回值

```json
{
  "success": true,
  "schema_version": "m34.bootstrap.v0",
  "command": "bootstrap",
  "detected_state": {
    "has_user_data": true,
    "journal_count": 12,
    "data_dir": "<data-dir>",
    "installed_version": "1.3.0",
    "manifest_version": "1.3.0",
    "install_in_sync": true,
    "install_type": "editable",
    "freshness": "current",
    "latest_release": "1.3.0",
    "update_available": null,
    "update_reasons": [],
    "freshness_error": null,
    "suggested_refresh_step": null,
    "git_freshness": "current",
    "git_upstream": "origin/main",
    "git_behind_count": 0,
    "git_ahead_count": 0,
    "git_error": null,
    "migration_needed": 0,
    "migration_check_error": null,
    "checkout_assessment": null
  },
  "route": "upgrade",
  "route_reason": "Existing journal data detected in <data-dir>",
  "execution_policy": {
    "needs_human": "relay_items_and_stop",
    "safe_next_steps": "run_in_order_without_additions",
    "uncertain_or_failed_step": "stop_and_report_exact_output",
    "data_safety": "never_delete_or_overwrite_user_data",
    "default_recovery": "refresh_or_reinstall_code_only_then_rerun_bootstrap"
  },
  "needs_human": [],
  "safe_next_steps": [
    "life-index migrate --dry-run",
    "life-index index --rebuild",
    "life-index index-tree materialize --json",
    "life-index generate-index --all-months",
    "life-index sync-skill",
    "life-index health"
  ]
}
```

If `update_available` is set or `install_in_sync` is `false`, both
`suggested_refresh_step` and the first inserted `safe_next_steps` item are the
read-only canonical pointer `life-index upgrade --plan --json`, regardless of
whether `install_type` is `editable` or `package`. The returned upgrade plan
then points replacement cases to `AGENT_ONBOARDING.md`; bootstrap never exposes
an executable git, pip, or skill-install refresh command.

For editable/git checkouts, bootstrap uses local read commands plus
`git ls-remote` and never fetches or updates refs. It reports `git_freshness`,
`git_upstream`, `git_behind_count`, and `git_ahead_count`. Exact ahead/behind
counts are reported only when the remote tip matches the local tracking ref.
If they differ, freshness is `"unknown"`, counts are `null`, and `git_error`
routes the caller to `life-index upgrade --plan --json` rather than claiming a
stale tracking ref is current.

If release freshness cannot be checked, `freshness` is `"unknown"` and
`freshness_error` explains why. This is diagnostic only; bootstrap remains
read-only.

### route 值

| route | 说明 |
|---|---|
| `fresh_install` | 未发现既有 journal 数据 |
| `upgrade` | 已发现既有 journal 数据 |

### needs_human codes

| code | 说明 |
|---|---|
| `AMBIGUOUS_CHECKOUT` | checkout 结构完整但缺少 host/user 正向采纳授权 |
| `DEV_DIR_FOUND` | checkout 有 development-directory 强信号 |
| `INVALID_CHECKOUT` | checkout 缺少必要文件；保持原路径不动，在新空目标创建 dedicated install，后续 cleanup 须按 onboarding 证明 ownership |
| `INSTALL_REFRESH_UNKNOWN` | 需要刷新安装但 bootstrap 无法识别安装类型；Agent 应停止并转达 |
| `MIGRATION_CHECK_FAILED` | in-process migration scan 失败；不得当作无需迁移 |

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
| `orphan_related_entries` | Fragments and day digests with broken or invalid `related_entries` target paths | Read-only shared relation audit (`audit_related_entries`) |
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
      "issue_id": "layout.missing_generated_index:INDEX.md",
      "domain": "layout",
      "type": "missing_generated_index",
      "severity": "warning",
      "risk": "low",
      "repair_class": "derived",
      "repairable": true,
      "message": "Generated root index is missing.",
      "evidence": [
        {
          "path": "INDEX.md",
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

- generated Markdown indexes via `generate-index --rebuild`;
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
whose manifest status is `restored`.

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

## aggregate

<!-- M16-CONTRACT: aggregate -->

### M16 Public JSON Contract: aggregate

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Command execution success (`not_measurable` is still success) |
| `schema_version` | string | yes | `"m16.aggregate.v0"` — top-level output schema version |
| `query` | string | yes | Caller-provided natural language query (may be empty string) |
| `command` | string | yes | Fixed `"aggregate"` |
| `metric` | string | yes | Computed metric name (e.g., `journal_count`, `entry_count`) |
| `unit` | string | yes | Aggregation unit: `day` / `week` / `month` / `entry` |
| `range` | object | yes | Parsed date range `{since, until}` |
| `predicate` | object | yes | Parsed predicate with `type`, `definition`, and type-specific fields |
| `result` | object | yes | `{count, denominator, exactness, confidence}` plus additive partial fields |
| `buckets` | array | yes | Per-unit group stats (empty for `entry` unit) |
| `matched_entries` | array | yes | Relative paths of entries matching the predicate |
| `excluded_entries` | array | yes | Relative paths of entries not matching |
| `unknown_entries` | array | yes | Entries that could not be evaluated (`{path, reason}`) |
| `evidence_paths` | array | yes | All participating relative paths (matched + excluded + unknown) |
| `limitations` | array | yes | Human-readable limitation notes |
| `performance` | object | yes | `{total_time_ms}` |
| `claim_envelope` | object | yes | M02/A+ evidence-based claim wrapper |
| `evidence_pack` | object | yes | M02/A+ aggregate-specific evidence pack |

#### Field Semantics

- `success`: execution success. `result.exactness = not_measurable` is still `success: true`.
- `command`: always `"aggregate"` even when invoked via the `analyze` alias.
- `result.exactness`: `exact` / `approximate` / `partial` / `not_measurable`.
- `result.confidence`: data quality signal (`high`/`medium`/`low`), not LLM opinion.
- `claim_envelope.schema_version`: `m02a.claim_envelope.v0`.
- `evidence_pack.schema_version`: `m02a.aggregate_evidence_pack.v0`.
- All output paths are relative; no absolute filesystem paths.

#### Error Behavior / Error Codes

Errors use the structured unified format with `command="aggregate"`:

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E0001 | Invalid input (bad format, unknown predicate, illegal unit) | ask_user |

For both `aggregate` and its `analyze` alias, invalid range, unit, and predicate inputs return `success: false`, `command: "aggregate"`, `error.code: "E0001"`.

#### schema_version Policy

`aggregate` emits a top-level `schema_version` field set to `"m16.aggregate.v0"`. Versioning in additive sub-structures is unchanged:
- `claim_envelope.schema_version = "m02a.claim_envelope.v0"` — stable; changes require a new version string.
- `evidence_pack.schema_version = "m02a.aggregate_evidence_pack.v0"` — stable; changes require a new version string.
- Top-level field names and types are stable; new fields may be added without a version bump.
- A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

> **Boundary SSOT.** `aggregate` owns deterministic counts, buckets, and claim
> envelopes over structured journal predicates. It does **not** own typed
> observation time series; use `trajectory` for field-value observations over
> time. It also does **not** replace `search` or `smart-search`; use those for
> retrieval and synthesis. Use `aggregate` only when the user question can be
> settled by a whitelisted predicate over a date range.

### 端点

```bash
life-index aggregate --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
python -m tools aggregate --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
life-index analyze --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
python -m tools analyze --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
```

`analyze` is an alias for `aggregate`. It does not add a separate reasoning
engine; JSON output still uses `"command": "aggregate"` and the same
claim/evidence contract.

<!-- M16-CONTRACT: analyze -->

### M16 Public JSON Contract: analyze

#### JSON Shape / Top-Level Fields

`analyze` produces the **identical** JSON output shape as `aggregate`. The `command` field is always `"aggregate"`. See the `aggregate` M16 contract block for the full field table.

#### Field Semantics

All field semantics are identical to `aggregate`. The alias exists for user convenience; no separate processing pipeline or additional fields are involved.

#### Error Behavior / Error Codes

Error behavior is identical to `aggregate`: invalid inputs return `success: false`, `command: "aggregate"`, `error.code: "E0001"`. Error payloads always use `command: "aggregate"` even when invoked via the `analyze` alias.

#### schema_version Policy

Identical to `aggregate`: emits top-level `schema_version = "m16.aggregate.v0"`. Additive sub-structures carry their own version stamps (`m02a.claim_envelope.v0`, `m02a.aggregate_evidence_pack.v0`).

<!-- /M16-CONTRACT -->

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--range` | string | ✅ | — | 日期范围，格式 `YYYY-MM-DD..YYYY-MM-DD`（两端均包含） |
| `--unit` | enum | ✅ | — | 聚合单位：`day`、`week`、`month`、`entry` |
| `--predicate` | string | ✅ | — | 白名单谓词表达式（见下方） |
| `--query` | string | ❌ | `""` | 原始自然语言查询（仅存入输出，不参与计算） |
| `--explain` | flag | ❌ | false | 在输出中包含人类可读的谓词解释与局限性说明 |
| `--json` | flag | ❌ | false | 输出完整 JSON 契约 |

### 支持的聚合单位

| 单位 | 行为 |
|------|------|
| `day` | 按日历日聚合；同一日多条日志去重 |
| `week` | 按 ISO 周聚合（`YYYY-WNN`） |
| `month` | 按月聚合（`YYYY-MM`） |
| `entry` | 按单条日志文件计数，不做去重 |

### 支持的谓词

| 谓词 | 语法 | 数据要求 | 精确度 | 说明 |
|------|------|----------|--------|------|
| `journal_count` | `journal_count` | 仅需日期范围和日志路径 | `exact` | 统计每个聚合单位内的日志数量 |
| `entry_time_after` | `entry_time_after=HH:MM` | Frontmatter `date` 含时间部分或独立 `time` 字段 | `exact`（全部有时间字段）或 `partial`（部分缺失） | 日志时间戳晚于指定时间 |
| `term_presence` | `term_presence=TERM` | 全文检索覆盖标题、正文、摘要 | `approximate` | 日志内容中出现指定词项 |
| `entity_presence` | `entity_presence=ENTITY_ID` | Entity Graph 别名扩展 + 文本匹配 | `approximate` | 日志中出现指定实体（主名 + 别名） |
| `field_equals` | `field_equals=FIELD:VALUE` | Frontmatter 标量或列表字段 | `exact` | Frontmatter 字段值等于指定值（大小写不敏感）；列表字段匹配任一元素 |

> **⚠️ 重要**：`entry_time_after=22:00` 表示**日志写入/记录时间晚于 22:00**，不是实际入睡时间的证明。系统优先读取 frontmatter `date` 中的 ISO 8601 时间部分；若不存在，则回退到独立的 `time` 字段。若两者均缺失，对应条目进入 `unknown_entries`，精确度降为 `partial`，`count` 为确认下限而非完整计数。

### 返回值

```json
{
  "success": true,
  "query": "过去2天我有多少次晚睡",
  "command": "aggregate",
  "metric": "entry_count",
  "unit": "day",
  "range": {"since": "2026-03-14", "until": "2026-03-15"},
  "predicate": {
    "type": "entry_time_after",
    "threshold": "22:00",
    "definition": "journal timestamp later than 22:00; not proof of actual sleep time"
  },
  "result": {
    "count": 1,
    "denominator": 2,
    "exactness": "partial",
    "confidence": "high",
    "min_count": 1,
    "max_count": 2,
    "unknown_count": 1,
    "unknown_bucket_count": 1,
    "count_semantics": "partial_lower_bound"
  },
  "buckets": [],
  "matched_entries": ["Journals/2026/03/life-index_2026-03-14_001.md"],
  "excluded_entries": [],
  "unknown_entries": [
    {"path": "Journals/2026/03/life-index_2026-03-15_001.md", "reason": "no_time_field_available"}
  ],
  "evidence_paths": [
    "Journals/2026/03/life-index_2026-03-14_001.md",
    "Journals/2026/03/life-index_2026-03-15_001.md"
  ],
  "limitations": [
    "No reliable time-of-day field was available for one or more journal entries."
  ],
  "performance": {"total_time_ms": 45.2}
}
```

### 输出字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `success` | bool | 命令执行是否成功（`not_measurable` 仍视为成功） |
| `query` | string | 调用方传入的原始自然语言查询 |
| `command` | string | 固定为 `"aggregate"` |
| `metric` | string | 计算出的指标名，如 `journal_count`、`entry_count`、`term_presence_count`、`entity_presence_count`、`field_equals_count` |
| `unit` | string | 聚合单位 |
| `range` | object | 解析后的日期范围 `{"since", "until"}` |
| `predicate` | object | 解析后的谓词，含 `type`、`threshold`/`term`/`entity_id`/`field`/`value`（如适用）及 `definition` |
| `result.count` | int | 计算结果计数 |
| `result.denominator` | int | 范围内总候选单位数（如总天数） |
| `result.exactness` | enum | `exact` / `approximate` / `partial` / `not_measurable` |
| `result.confidence` | enum | `high` / `medium` / `low`；反映数据质量，非 LLM 意见 |
| `result.min_count` | int | additive；`exactness=partial` 时确认的下限计数 |
| `result.max_count` | int | additive；`exactness=partial` 时可能的上限计数（含未知条目） |
| `result.unknown_count` | int | additive；`exactness=partial` 时缺失数据字段的条目总数 |
| `result.unknown_bucket_count` | int | additive；`exactness=partial` 时仅含未知条目（无确认匹配）的桶数 |
| `result.count_semantics` | string | additive；`exactness=partial` 时为 `"partial_lower_bound"` |
| `buckets` | array | 非 `entry` 单位时的分组统计；每项含 `key`、`count`、`total`、`evidence_paths` |
| `matched_entries` | array | 谓词判定为 true 的日志相对路径 |
| `excluded_entries` | array | 谓词判定为 false 的日志相对路径 |
| `unknown_entries` | array | 无法评估的日志，每项含 `path` 和 `reason` |
| `evidence_paths` | array | 参与结果的所有相对路径（`matched` + `excluded` + `unknown`） |
| `limitations` | array | 人类可读的局限性说明 |
| `performance.total_time_ms` | float | 执行耗时 |
| `claim_envelope` | object | M02/A+ 证据化结论外壳，见下方 Claim Envelope 子节 |
| `evidence_pack` | object | M02/A+ aggregate 专用证据包，见下方 Aggregate Evidence Pack 子节 |

### Claim Envelope（`claim_envelope`）

`claim_envelope` 是 aggregate 结果的 additive 机器可读结论外壳。它不改变 `result` 字段语义，只把已有计数、精确度、谓词和局限性组织成未来 L3/L4 模块可组合的 claim。

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `m02a.claim_envelope.v0` |
| `claim_type` | enum | `measurable_exact` / `measurable_approximate` / `measurable_partial` / `not_measurable`，由 `result.exactness` 映射 |
| `source_command` | string | 固定为 `aggregate` |
| `query` | string | 原始自然语言查询（若调用方提供） |
| `metric` | string | aggregate 指标名 |
| `unit` | string | aggregate 单位 |
| `time_range` | object | 与 `range` 相同的日期范围 |
| `predicate` | object | 解析后的谓词 |
| `value` | int | 与 `result.count` 相同 |
| `denominator` | int | 与 `result.denominator` 相同 |
| `exactness` | enum | 与 `result.exactness` 相同 |
| `confidence` | enum | 与 `result.confidence` 相同 |
| `limitations` | array | 与 aggregate 局限性说明相同 |
| `evidence_pack_ref` | string | 固定为 `aggregate.evidence_pack` |
| `min_count` | int | additive；`exactness=partial` 时与 `result.min_count` 相同 |
| `max_count` | int | additive；`exactness=partial` 时与 `result.max_count` 相同 |
| `unknown_count` | int | additive；`exactness=partial` 时与 `result.unknown_count` 相同 |
| `unknown_bucket_count` | int | additive；`exactness=partial` 时与 `result.unknown_bucket_count` 相同 |
| `count_semantics` | string | additive；`exactness=partial` 时与 `result.count_semantics` 相同 |

### Aggregate Evidence Pack（`evidence_pack`）

aggregate 专用 `evidence_pack` 是 deterministic source map，不是 smart-search `--include-evidence` 的检索证据包。它列出本次 aggregate 判定涉及的日志路径、日期、角色和最小未来兼容钩子。

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `m02a.aggregate_evidence_pack.v0` |
| `source_command` | string | 固定为 `aggregate` |
| `query` | string | 原始自然语言查询（若调用方提供） |
| `time_range` | object | 与 `range` 相同的日期范围 |
| `predicate` | object | 解析后的谓词 |
| `items` | array | 证据项列表 |
| `index_scope` | object | 月度 Index Tree 导航锚点范围，见下方 `index_scope` 子节 |
| `retrieval_coverage` | object | additive：`retrieval_coverage.v1` 完整性权威对象，位于 evidence pack 内；投影规则见下 |
| `page_info` | object | 最小未来钩子，当前固定 `has_more=false`, `cursor=null`, `cursor_hint=null` |

投影规则：`status="complete"` 当且仅当（本次扫描为全树回退扫描，或导航索引月份目录与范围内实际存在的月份目录一致）**且**无可解析失败候选；否则为 `"partial"`，`partial_reasons` 仅使用闭集码（月份核对不一致 → `index_not_fresh`），可解析失败候选经既有 `limitations` 通道披露计数、不新造闭集码。`observed_total` 为本次观察到的候选路径数（`partial` 时为下界）；`returned` 为本次携带的 evidence 条数；`next_offset` 恒为 `null`。D2 注记：`page_info.has_more` 恒为 `false` 属真实性修复——aggregate 无分页，`has_more` 是 `next_offset` 的投影。

`items[]` 字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `path` | string | 日志相对路径，使用 `/`，不得为绝对路径 |
| `date` | string | 日志日期 |
| `role` | enum | `matched` / `excluded` / `unknown` |
| `bucket` | string | aggregate bucket key |
| `reason` | string | `unknown` 等状态的原因（如适用） |
| `index_node_ref` | object | 可选未来钩子，当前为月度 Index Tree 引用；不是完整 Index Tree API |

`index_node_ref` 字段（additive，月度引用）：

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | string | 固定为 `"month"` |
| `node_id` | string | 逻辑节点标识，格式 `month:YYYY-MM`（如 `"month:2026-03"`） |
| `id` | string | 物理月路径，格式 `Journals/YYYY/MM`（如 `"Journals/2026/03"`） |
| `path` | string | 月度索引文件相对路径（如 `"Journals/2026/03/index_2026-03.md"`） |

> `node_id` 与 `id` 构成月度节点的**双身份**：`node_id` 是逻辑标识（用于导航/分组/比较），`id` 是既有物理路径引用（用于文件系统定位）。`node_id` 为 additive 字段，现有消费者可忽略。

`index_scope` 字段（additive，范围级月度锚点）：

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | string | 固定为 `"month_range"` |
| `refs` | array | `since..until` 范围内所有月份的 `index_node_ref` 列表，按时间顺序排列 |
| `note` | string | 固定为 `"navigation anchors only; evidence items remain authoritative"` |

> `index_scope` 是导航辅助信息，不替代 `items[]` 中的证据路径。`refs` 列表由 `since`/`until` 日期范围确定性生成，不读取或写入文件系统，不包含 cursor/page 行为，不过滤证据。

### 精确度标签语义

| 标签 | 含义 |
|------|------|
| `exact` | 所有单元均使用可靠结构化数据完成布尔判定，无推断或启发式 |
| `approximate` | 谓词依赖检索召回（词项/实体存在），可能存在假阳性或假阴性 |
| `partial` | 部分条目有所需数据字段，部分缺失；`count` 为确认下限，附加 `min_count`/`max_count`/`unknown_count`/`unknown_bucket_count`/`count_semantics` 字段提供完整范围 |
| `not_measurable` | 所需数据字段缺失或不可靠；`count` 按惯例为 `0`，不得当作统计意义上的零 |

### 行为约束

- **只读**：`aggregate` 不创建、修改或删除任何日志、索引、Entity Graph 文件。
- **本地执行**：所有计算在用户本地完成，无内容上传。
- **沙盒兼容**：正确响应 `LIFE_INDEX_DATA_DIR` 指向临时目录的场景。
- **路径隐私**：输出路径均为相对路径，不含绝对文件系统路径。

### 限制与已知问题

- `analyze` is an alias for `aggregate`; JSON output still uses `"command": "aggregate"`。
- 复合谓词（如 `AND` / `OR`）在 MVP 中**不支持**。
- `term_presence` 和 `entity_presence` 使用大小写不敏感的简单子串匹配（`casefold()`），不做分词或语义扩展；计数为召回支撑，非现实世界行为的证明。
- `field_equals` 的 `FIELD` 限制为 `[A-Za-z_][A-Za-z0-9_]*` 模式；值为大小写不敏感的精确字符串匹配。列表字段匹配任一元素。不含目标字段的条目归入 `excluded_entries`。
- 性能目标：典型范围（< 5 年数据）< 2 秒；未针对 > 10,000 条日志做过专项优化。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0001 | 无效输入（格式错误、未知谓词、非法单位等） | ask_user |

For both `aggregate` and its `analyze` alias, invalid range, unit, and
predicate inputs are returned as JSON error payloads with `success=false`,
`command="aggregate"`, and `error.code="E0001"`.

---

## edit_journal

### 端点

```bash
life-index edit --journal "<path>" [options]
python -m tools.edit_journal --journal "<path>" [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| journal | string | ✅ | - | 日志文件路径 |
| set-title | string | ❌ | - | 设置标题 |
| set-date | string | ❌ | - | 设置日期 |
| set-location | string | ❌ | - | 设置地点 |
| set-weather | string | ❌ | - | 设置天气 |
| set-mood | string | ❌ | - | 设置心情（逗号分隔） |
| set-people | string | ❌ | - | 设置人物（逗号分隔） |
| set-tags | string | ❌ | - | 设置标签（逗号分隔） |
| set-project | string | ❌ | - | 设置项目 |
| set-topic | string | ❌ | - | 设置主题（逗号分隔） |
| set-abstract | string | ❌ | - | 设置摘要 |
| set-links | string | ❌ | - | 设置外部链接（逗号分隔） |
| set-related-entries | string | ❌ | - | 设置关联日志相对路径（逗号分隔） |
| add-attachment | string（可重复） | ❌ | - | 追加本地附件：复制/归档到 `attachments/YYYY/MM/` 并追加到结构化日志的 `attachments` frontmatter；源文件已在目标目录内则原地复用；同名冲突在 `--dry-run` 与真实写入中预测一致（可重复；仅结构化日志支持，原始碎片以 `E0505` 拒绝） |
| remove-attachment | string（可重复） | ❌ | - | 从结构化日志的 `attachments` frontmatter 移除附件引用（只改引用、绝不删除磁盘文件；支持旧式字符串路径与字典条目的 `rel_path` / `path` / 唯一 `filename`；仅结构化日志支持，原始碎片以 `E0505` 拒绝；目标缺失或有歧义以 `E0001` 拒绝） |
| append-content | string | ❌ | - | 追加内容到正文 |
| replace-content | string | ❌ | - | 替换整个正文 |
| dry-run | flag | ❌ | false | 模拟运行 |

`life-index edit --append-content` receives a literal string and does not expand `@file` arguments.

### 编辑规则

- 目标必须是 fragment：文件名按碎片规则分类（`life-index_YYYY-MM-DD_NNN.md`）且不在
  `.revisions/` 等点开头目录下。digest、派生索引与其他文件一律拒绝（`E0001`，
  `details.kind` 指明种类），文件字节不变、不创建 revision、不写任何派生状态。
- 只要修改 `location`，就必须同时提交新的 `weather`；**新形态 fragment 例外**（见下文
  *碎片原话与身份字段*）：文件名按碎片规则分类、且锁内读到的 frontmatter 带
  `kind: fragment` 与非空 `id` 的文件，`location` 修改不再要求同步 `weather`
- 推荐顺序：先调用 `query_weather` 获取天气；如果失败且当前未处于显式离线模式（未设置 `LIFE_INDEX_NO_NET=1` 且 CLI 未返回 `error.details.reason == "offline"`），允许 Agent 手动联网查询天气后再继续编辑；显式离线时不得联网兜底
- 如果最终拿不到新的天气，本次地点修改不得成功写入
- 调用前必须先解决 target selection 与 mutation intent；`edit_journal` 不负责替调用方猜测编辑目标或变更类型

### 重写的字节保证（lossless rewrite）

重写机制（锁内单次字节快照、临时文件、原子替换）在 `docs/ARCHITECTURE.md` 的
*Rewrite of an existing journal* 一处描述；这里只列调用方可观察的结果：

- **仅改元数据**（`--set-*` / confirm 的字段更新）：frontmatter 区块之后的所有字节
  **逐字节不变** —— 分隔空行、缩进、混合行尾（CRLF）、行首尾空白、有无最后换行，全部
  原样保留；`content_modified` 为 `false`
- **改正文**（legacy journal 的 `--replace-content` / `--append-content`）：写出的正文
  区域不含任何 CR —— 携带的旧正文与调用方提供的文本里的 CRLF、孤立 CR 都归一为 LF；
  `content_modified` 恰好在正文字节实际变化时为 `true`。带碎片更正 note 的 legacy
  文件：正文修改只作用于**原文**，note 区字节原样接回其后（提交前读回核验同样要求
  note 区前后逐字节一致）；调用方提供的正文包含该文件的 `notes_boundary` 值时以
  `E0001` 拒绝（note 区不可伪造）
- 失败时机不同，结果不同：**替换之前**的任何失败（含当前用户无权写入该文件、或该路径
  是符号链接，返回 `E0200`）原文件字节不变、目录里没有残留的临时文件、也没有新 revision；
  **替换之后**（或本次编辑本来就不需要重写文件）编辑已经提交：其后的派生步骤各自独立
  守护，一个步骤失败既不中止后续步骤，也不把这次编辑变成失败——结果是 `success: true`
  的**降级成功**，携带与 `write` 相同的 side-effect 词表（`write_outcome: "success_degraded"`、
  `index_status`、`side_effects_status`、`side_effects`；字段值、状态集合与投影规则见
  *write_outcome 值定义* 与 *写入结果解读*，此处不重复）。`side_effects` 中的
  `journal_commit: complete` 是编辑已提交的执行事实；失败记录带 `error` 与
  `recovery_strategy`，给出修复该派生步骤的命令（搜索索引用 `life-index index`，具体条目
  以记录为准），绝不建议重试编辑；文件不回滚。`topic`/`project`/`tags`
  变更不再重建 `by-topic/*.md` 人类可读索引：`indices_updated` 恒为 `[]`，`legacy_indices`
  记录为 `skipped`（`reason: "legacy_markdown_on_demand"`），需要时显式运行
  `life-index generate-index`；Index B 与 SQLite 投影照常刷新。
- 每次提交前，重写结果会先用公共 reader 读回核验（frontmatter 与意图一致、仅改元数据时
  后缀与读到的正文不变、改正文时正文与计算结果一致）；核验不过即拒绝（`E0202`
  `not_round_trippable`），字节不变
- 保存 revision 时，revision 副本与被替换前的文件**逐字节一致**；revision 保存失败则
  日志不被替换
- 没有任何字段值变化（类型敏感比较）、也没有正文操作时：返回 `success`，不重写文件、
  不保存 revision（`revision_path` 为 `null`，`content_modified` 为 `false`）

### 碎片原话与身份字段（new-form fragment）

文件名按碎片规则分类（`life-index_YYYY-MM-DD_NNN.md`）、且锁内读到的 frontmatter 带
`kind: fragment` 与非空 `id` 的文件是**新形态 fragment**：它的正文是用户本人的原话，不可
通过 `edit` 修改。身份判定用锁内读到的 frontmatter，同一次调用里改 `kind` / `id` 也绕不过。

- `--replace-content` / `--append-content` 被拒绝，`error.code` 为 `E0505`
  （`FRAGMENT_WORDS_IMMUTABLE`），message 说明碎片原话不编辑、更正以 `fragment note`
  补记
- `frontmatter_updates` 对新形态 fragment 采用**封闭白名单**：只有三个事实字段
  **`location`、`date`、`links`** 可编辑（恰为 CLI 对新形态碎片暴露的
  `--set-location` / `--set-date` / `--set-links`；`location` 修改不要求同步
  `weather`）。**任何其他键——包括 `attachments`、`add_attachments`、`remove_attachments`、`id`、`kind`、`notes_boundary`、
  `content`、`expressed_at`、`ingested_at`、`source`、`reply_to`、`schema_version`，
  `title`、`topic`、`mood`、`tags`、`abstract`、`project`、`people`、`weather`，
  以及 `place`、`occurred` 或任何未知键——都以 `E0505` 拒绝**（`details.field`
  指明字段；解释性/天气键的 message 指向 `digest`，其余指向 `fragment note`）。
  白名单是封闭的而非黑名单：CLI 与 Python `edit_journal()` 的判定完全一致。
  白名单内的**值**同样在锁内、任何重写之前校验：`date` 是碎片的唯一必需字段，
  不能清空/删除（`null` / 空串 / 纯空白）也不能写成非真实日历日期
  （`2026-02-30`、`"not-a-date"`、非字符串都以 `E0001` 拒绝）；`location`
  仅空值可删（纯空白字符串按空值删除处理），非空值必须是单行字符串；
  `links` 仅空值（`null` / 空串 / 空数组）可删，非空时必须是逗号分隔字符串
  （与 `--set-links` 相同）或单行字符串列表——违反一律 `E0001`
  （`details.field` 指明字段），文件字节不变。畸形值（如 `place={"lat": 200}`）
  在锁内被当场拒绝，绝不落到 frontmatter 里
- 解释性元数据（`title`、`topic`、`mood`、`tags`、`abstract`、`project`、`people`）
  与 `weather` 回填被拒绝（`E0505`，`details.field` 指明字段）：原始碎片只保存
  用户本人的原话与事实——对原话的更正用 `fragment note` 补记，解释与当日天气属于
  当天的 `digest`
- legacy journal（不满足上述身份判定）保持既有规则：`location` 必须同步 `weather`，
  正文可经 `--replace-content` / `--append-content` 修改
- **`id` 在任何文件上都不能经 `edit` 修改**：设置、替换、清空或删除存储的条目 id
  （含设为原值）在 legacy journal 等非新形态 fragment 文件上得到与 `content` 键同款
  的 `E0001` 拒绝（`details.field` 为 `id`），在新形态 fragment 上是上面的 `E0505`。
  CLI 没有 `--set-id`；confirm 路径也不会构造该字段。id 规则见
  `docs/ARCHITECTURE.md` 的 *Entry identity* 一节。

### 追加附件（`--add-attachment`，仅结构化日志）

`--add-attachment <本地文件路径>` 可重复传入，把本地文件/PDF/图片复制归档到数据目录的
`attachments/YYYY/MM/`（目标日期取 `frontmatter_updates.date`，否则日志自身的 `date`，
否则今天，截断为 `YYYY-MM-DD`），并把处理后的附件条目（`filename` / `rel_path` /
`description` / `original_name` / `content_type` / `size` 等）追加到结构化日志
frontmatter 的 `attachments`。日志已有的 `attachments` 条目（字符串或字典形式）按原顺序
逐项原样保留，新条目追加在其后；同名文件不覆盖已有归档文件，自动加 `_001` 这类后缀
（`--dry-run` 与真实写入共用同一命名规则，同一批内重复 basename 也会按 `a.jpg` +
`a_001.jpg` 预测一致）。

**原地复用（仅限目标目录）**：若源文件本身已位于目标归档目录
`attachments/YYYY/MM/`（解析后的父目录等于最终目标目录），则原地复用该文件：
`filename` 保持原文件名，不复制、不暂存、不加 `_001` 后缀；提交失败时的附件补偿只回滚
本次新发布的文件，绝不会删除原地复用的既有文件。不做跨目录/跨日志的 SHA-256 去重。

失败一律 fail-closed（零文件复制、零 `attachments/` 发布、零 `.write-stage-*` 残留、零
`.revisions/`、日志字节不变）：

- `add_attachments` 必须是至少一项的非空单行字符串列表；空列表、空/纯空白字符串、多行字符串、
  `http://` / `https://` URL 或目录路径以 `E0001`（`INVALID_INPUT`）拒绝，不静默跳过目录
- 任一源路径（按与 `write_journal` 相同的平台路径转换与解析逻辑）不是已存在的常规文件时以
  `E0100`（`FILE_NOT_FOUND`）拒绝，`error.details.missing_paths` 列出缺失路径；同一调用里
  有效路径与缺失路径混用时也整次拒绝、零复制
- 原始碎片（`kind: fragment`）拒绝 `--add-attachment`，`error.code` 为 `E0505`
  （`FRAGMENT_WORDS_IMMUTABLE`，`details.field` 为 `add_attachments`）：碎片原话与身份不可
  编辑，附件按原话另记一条带 `reply_to` 的碎片归档

事务与 `--dry-run`：

- `--dry-run`：只做 `process_attachments(..., dry_run=True)` 预演，不复制任何文件、不创建
  `attachments/` 目录、不写 `.revisions/`、日志不变；返回 `attachments_processed`、
  `attachments_added`（新条目的 `rel_path` 列表）与 `changes.attachments`
- 非 dry-run：先检查日志可替换（符号链接/只读日志以 `E0200` 拒绝，发生在暂存附件之前，
  零发布、零暂存目录），再把附件字节复制进同文件系统的 `.write-stage-*` 暂存目录；
  合并 `attachments` 并用公共 reader 对写出的日志做提交前读回核验（不过则丢弃暂存并以
  `E0202` / `not_round_trippable` 拒绝）；随后按崩溃安全顺序发布附件 → 保存 revision →
  原子替换日志，最后清理暂存目录。发布后任一步失败都会补偿删除本次已发布的附件文件
  （不留孤儿附件），日志保持原字节
- 成功返回 `success: true`、`attachments_processed`（本次新增附件数量）、
  `attachments_added`（本次新增附件的 `rel_path` 列表）与
  `changes.attachments`（`{"old": 旧值, "new": 合并后的完整列表}`）；既有 Python API
  的 `frontmatter_updates["attachments"]` 路径保持兼容

### 移除附件引用（`--remove-attachment`，仅结构化日志）

`--remove-attachment <引用>` 可重复传入，仅从结构化日志 frontmatter 的 `attachments`
移除匹配条目，**只改引用，绝不删除或修改磁盘上的附件文件**；其余条目按原顺序逐项保留，
若全部移除则保留为空列表（`attachments: []`）。匹配支持：

- 旧式字符串条目（如 `attachments/2026/03/foo.png`）与字典条目的 `rel_path` / `path`
  （路径分隔符、`..` 前缀归一化后比较，`../../../attachments/...` 与
  `attachments/...` 等价）
- 字典条目的精确 `filename`（仅当唯一命中一条路径时；同一 filename 对应多个不同路径即
  视为有歧义）

失败一律 fail-closed（日志字节不变、零 `.revisions/`、零附件磁盘变更）：

- `remove_attachments` 必须是至少一项的非空单行字符串列表；空列表、空/纯空白字符串、
  多行字符串以 `E0001`（`INVALID_INPUT`，`details.field` 为 `remove_attachments`）拒绝
- 任一目标匹配 0 条现有条目，或匹配到多个不同存储路径（有歧义）时，整次请求以
  `E0001`（`details.field` 为 `remove_attachments`）拒绝并保持文件原样
- 原始碎片（`kind: fragment` + 非空 `id`，新形态 fragment）拒绝 `--remove-attachment`，
  `error.code` 为 `E0505`（`FRAGMENT_WORDS_IMMUTABLE`，`details.field` 为
  `remove_attachments`）

行为与事务：遵守 `--dry-run`（只预览，不写文件/不建 revision/不触碰磁盘附件）、
`frontmatter_rewrite_blocker`（无法无损重写时以 `E0202` 拒绝）与 `.revisions/` 备份；
成功时仅在请求含 `remove_attachments` 时额外返回 `attachments_removed`（被移除条目的
存储路径列表），并通过 `changes.attachments`（`{"old": 旧值, "new": 剩余列表}`）体现变化；
普通编辑 JSON 输出形状不变。

### 不可重写 frontmatter 的拒绝

在计算或写入任何变更之前，`edit` 先检查目标文件的 frontmatter 能否在不丢失内容的前提下
重写（规则见 `docs/ARCHITECTURE.md` 的 *Frontmatter 重写边界*）。若不能，返回标准错误
envelope：

- `error.code` 为 `E0202`（`FRONTMATTER_INVALID`）
- `error.message` 与 `error.details.reason` 指明原因：`unreadable`（frontmatter 区块读不出
  mapping root）、`content_key_in_frontmatter`（区块里物理存在 `content:` 键且存储值为字符串
  ——含可恢复的 malformed `content:` 形态——重写解析结果会丢掉该键存储的文本）、
  `not_round_trippable`（区块可读，但序列化器写不回去，例如非字符串键、`_` 开头的键、
  `!!set`、`!!pairs`；提交前的读回核验不过也是这个 reason）或 `no_frontmatter_block`
  （文件没有字节级 frontmatter 区块——把整份文件包进新区块会改掉正文的每一个字节）
- 文件字节保持不变；不创建 revision，不更新索引/缓存，不入 pending queue，不留锁

该拒绝适用于所有编辑类型（仅修改 frontmatter、追加正文、替换正文）以及 `--dry-run`。
调用方不得自行重试或改用其它方式修复该文件；应把文件与原因告知用户。

另外的请求级拒绝（同样保持文件字节不变）：

- `frontmatter_updates` 试图更新 `content` 键：普通 journal 以 `E0001`（`INVALID_INPUT`）
  拒绝——正文只能经 `--replace-content` / `--append-content` 修改，不能从 frontmatter
  更新里夹带（新形态 fragment 对该键的拒绝码为 `E0505`）；`notes_boundary`、`id`
  与 `kind` 键在任何非新形态 fragment 的文件上得到同一 `E0001` 拒绝（`details.field`
  指明键名）。`kind` 在**任何** journal（legacy 与新形态）上都不能经 `edit` 设置、
  替换、清空或删除——它是文件种类的存储声明，与文件名判定（§4.2）互为表里
- `frontmatter_updates` 的键本身不可写入（非字符串、空串、带首尾空白、含换行或 `:`）：
  以 `E0001` 拒绝——键会被原样写进 frontmatter，这样的键可以伪造文件内容

### 地点 / 天气耦合语义

- `edit_journal` 是**确定性修改工具**，不负责自动刷新天气
- `query_weather` 负责天气能力查询，不负责 journal mutation
- 因此只修改 `location` 时，Agent / caller 必须显式承担“先查天气、再同时提交 location + weather”的 orchestration
- 如果天气刷新失败，Agent 必须诚实区分“journal edit 状态”和“weather refresh 状态”，不能暗示天气已经同步正确

### caller-facing 成功 / 失败语义

- `edit_journal` success 应理解为请求的 deterministic mutation 已成功应用
- 如果 edit 前置条件尚未满足（例如 coupled-field prerequisite 未解决），正确行为是先澄清或补齐，再调用工具
- 对于 location/weather 这类耦合修改，调用方必须区分“编辑失败”与“语义对齐尚未完成”

### 返回值

```json
{
  "success": true,
  "journal_path": "C:/Users/.../Documents/Life-Index/Journals/2026/03/life-index_2026-03-10_001.md",
  "changes": {
    "location": {"old": "Chongqing, China", "new": "Beijing, China"},
    "weather": {"old": "Sunny", "new": "Cloudy"}
  },
  "content_modified": false,
  "indices_updated": [],
  "fts_row_updated": true,
  "pending_marked": false,
  "fts_row": {
    "status": "complete",
    "reason": null,
    "recovery": null
  },
  "metadata_cache_updated": true,
  "error": null
}
```

普通成功没有 `write_outcome` / `index_status` / `side_effects_status` / `side_effects`
（与既有字段形状一致）；提交后派生步骤失败时是 *重写的字节保证* 描述的降级成功，结果
在此基础上叠加这四个字段（`write_outcome` 为 `"success_degraded"`）。

`fts_row_updated` 表示编辑提交后已即时写穿该日志的 FTS 行（additive，布尔值；行由提交后
的文件经与全量重建同一条 "file → FTS row" 路径重建，旧词即刻不再命中、新词即刻可检索）。
`false` 不必然表示失败：它也可能是该 path 不是 journals 树的 live fragment 而被正常跳过。
调用方应读取 additive 的 `fts_row` 对象判断派生步骤真实结果：

| 字段 | 值 | 含义 |
|------|----|------|
| `fts_row.status` | `complete` / `skipped` / `failed` | 写穿结果 |
| `fts_row.reason` | string / null | `skipped` 时为 `not_a_live_fragment`；`complete` 时为 null，若 frontmatter 读不出 mapping root 而按原始文本建行则为 `unparsable_frontmatter_indexed_as_text`；`failed` 时为写穿错误（若队列写入也失败，reason 追加 `pending_queue_failed: ...`） |
| `fts_row.recovery` | string / null | 需要修复时给调用方的命令：写穿失败且已入队为 `life-index index`；写穿失败且入队也失败为 `life-index index --rebuild`；`skipped`/`complete` 为 null |

只有 `fts_row.status == "failed"` 且 `pending_marked == true` 时，该 path 才已进入 pending
queue，由下次搜索 preflight 或 `life-index index` 修复；`skipped` 不入队。
`metadata_cache_updated` 始终出现在编辑结果中（布尔值；只对 journals 树的 live fragment
生效）：`false` 表示该派生步骤失败或被跳过（编辑本身成功），下次搜索的 reconcile 或
`life-index index --rebuild` 会恢复。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0500 | 日志不存在 | ask_user |
| E0502 | 字段不识别 | ask_user |
| E0503 | 无变更 | ask_user |
| E0504 | 修改地点时缺少天气（legacy journal；新形态 fragment 不适用） | ask_user |
| E0505 | 碎片原话不可编辑：新形态 fragment 采用封闭白名单，只有 `location` / `date` / `links` 可改；`--replace-content` / `--append-content` 与**任何其他键**（身份字段 `id` / `kind` / `notes_boundary` / `content` / `expressed_at` / `ingested_at` / `source` / `reply_to` / `schema_version`，解释性字段 `title` / `topic` / `mood` / `tags` / `abstract` / `project` / `people`，`weather` 回填，以及 `place` / `occurred` 等任何未知键）都以 `E0505` 拒绝；更正以 `fragment note` 补记，解释与当日天气属 `digest` | ask_user |
| E0202 | frontmatter 无法在不丢失内容的前提下重写（`details.reason` 为 `unreadable` / `content_key_in_frontmatter` / `not_round_trippable` / `no_frontmatter_block`） | fail |
| E0200 | **文件被替换之前**的写入失败（文件不可替换：符号链接、当前用户无权写入，或替换过程中的 IO 错误），`details.path` 为日志路径；替换之后的派生步骤失败不再返回此码，而是降级成功（见 *重写的字节保证*） | fail |
| E0001 | 目标不是 fragment（`details.kind` 为 `digest` / `derived_index` / `unknown`，含 `.revisions/` 内的文件；字节不变、无 revision）；`frontmatter_updates` 尝试更新 `content` 键（普通 journal）；`notes_boundary` / `id` / `kind` 键在任何非新形态 fragment 的文件上同款拒绝；`remove_attachments` 参数非法、目标缺失或有歧义（`details.field` 为 `remove_attachments`） | ask_user |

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
是本次实际修复的队列 path。全量重建（`--rebuild`）读取全部 live fragment，并清空签名表；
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
  该规则由 [`CHARTER.md` §1.1](../CHARTER.md) 拥有。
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

## timeline

<!-- M16-CONTRACT: timeline -->

### M16 Public JSON Contract: timeline

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the timeline was generated |
| `schema_version` | string | yes | `"m16.timeline.v0"` — top-level output schema version |
| `range` | array | yes | `[start_month, end_month]` as `"YYYY-MM"` strings |
| `entries` | array | yes | Timeline entry objects |
| `entries[].date` | string | yes | Entry date `"YYYY-MM-DD"` |
| `entries[].title` | string | yes | Entry title, exactly what the file says (empty for an untitled fragment) |
| `entries[].kind` | string | yes | File-name kind of the entry, e.g. `"fragment"` |
| `entries[].display_label` | string | yes | One display label (rule: `docs/ARCHITECTURE.md`, *条目标签规则*); show it when `title` is empty |
| `entries[].mood` | array | yes | Mood tags |
| `entries[].abstract` | string | yes | Entry abstract/summary |
| `entries[].path` | string | yes | Relative journal path |
| `total` | int | yes | Total number of entries |

#### Field Semantics

- `success`: whether the timeline was generated successfully.
- `range`: two-element array of the requested time range (YYYY-MM format, inclusive).
- `entries`: sorted by date ascending.
- `entries[].date`: the shared fragment date rule — frontmatter `date` text whose first
  10 characters have the shape `YYYY-MM-DD`, otherwise the date carried by the canonical
  fragment filename, otherwise `""`. A fragment whose frontmatter has no readable mapping
  root is still listed with empty metadata fields and its filename date. The rule itself
  lives in `docs/ARCHITECTURE.md` (*Metadata cache freshness*).
- `entries[].path`: relative path to the journal file.
- `total`: total count of entries in the response.

#### Error Behavior / Error Codes

**Known deviation**: `timeline` error handling is inconsistent with the unified error format.

- Invalid date format returns `{success: false, error: "Invalid date format..."}` where `error` is a **plain string**, not a structured `{code, message, details, recovery_strategy}` object.
- The `success` and `error` keys are present, but `error` does not conform to the unified error object format documented in the 通用规范.
- Runtime alignment to the structured error format is deferred to a post-M16 milestone.

#### schema_version Policy

`timeline` emits a top-level `schema_version` field set to `"m16.timeline.v0"`. Top-level field names and types are stable; new fields may be added without a version bump. A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
life-index timeline --range <START> <END> [--topic <topic>]
python -m tools timeline --range <START> <END> [--topic <topic>]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--range` | string×2 | ✅ | — | 时间范围，两个 `YYYY-MM` 参数（起止月份，均包含） |
| `--topic` | string | ❌ | — | 按主题过滤 |

### 返回值

```json
{
  "success": true,
  "range": ["2026-01", "2026-03"],
  "entries": [
    {
      "date": "2026-01-15",
      "title": "项目启动",
      "kind": "fragment",
      "display_label": "项目启动",
      "mood": ["focused"],
      "abstract": "开始了新项目的开发...",
      "path": "Journals/2026/01/life-index_2026-01-15_001.md"
    }
  ],
  "total": 25
}
```

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- `entries` 按日期升序排列。
- `--topic` 过滤匹配 frontmatter `topic` 字段（列表中任一元素）。
- 日期格式错误时返回 `success: false`，`error` 字段含描述。

---

## on-this-day

<!-- M24-CONTRACT: on-this-day -->

### M24 Public JSON Contract: on-this-day

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the command succeeded |
| `command` | string | yes | Fixed `"on-this-day"` |
| `schema_version` | string | yes | `"m24.on_this_day.v0"` |
| `query` | object | yes | Echo of resolved query/date parameters |
| `query.date` | string | yes | Target date `"YYYY-MM-DD"` (defaults to today) |
| `query.month_day` | string | yes | Target month/day `"MM-DD"` used for matching |
| `query.years_back` | int | yes | Years lookback range used |
| `query.since_year` | int | yes | First prior year scanned |
| `query.until_year` | int | yes | Last prior year scanned; excludes target year |
| `matches` | array | yes | Array of match objects (may be empty) |
| `matches[].date` | string | yes | Entry date `"YYYY-MM-DD"` |
| `matches[].year` | int | yes | Entry year |
| `matches[].years_ago` | int | yes | How many years before target |
| `matches[].title` | string | yes | Entry title, exactly what the file says (empty for an untitled fragment) |
| `matches[].kind` | string | yes | File-name kind of the entry, e.g. `"fragment"` |
| `matches[].display_label` | string | yes | One display label (rule: `docs/ARCHITECTURE.md`, *条目标签规则*); show it when `title` is empty |
| `matches[].abstract` | string | yes | Entry abstract |
| `matches[].mood` | array | yes | Mood tags from the timeline entry |
| `matches[].path` | string | yes | Relative journal path (forward slashes only) |
| `matches[].source_command` | string | yes | Fixed `"timeline"` |
| `total` | int | yes | Count of returned matches |
| `evidence_paths` | array | yes | Array of relative paths |
| `source_contracts` | array | yes | `[{command: "timeline", contract: "M16 Public JSON Contract"}]` |
| `limitations` | array | yes | Human-readable limitation notes |
| `performance` | object | yes | `{timeline_calls, total_time_ms}` |
| `error` | object\|null | yes | Structured error on failure; `null` on success |

#### Field Semantics

- `success`: execution success. No matches is still `success: true` with `total: 0` and `matches: []`.
- `command`: always `"on-this-day"`.
- `schema_version`: `"m24.on_this_day.v0"`.
- `query.date`: the resolved target date in YYYY-MM-DD format (defaults to today).
- `query.month_day`: the same-month/day key used to filter timeline entries.
- `query.years_back`: the lookback range in years (`target_year - years_back` through `target_year - 1`).
- `query.since_year` / `query.until_year`: inclusive prior-year scan bounds.
- `matches`: sorted newest-first by date; excludes the target year.
- `matches[].path`: relative path with forward slashes only; no backslashes.
- `total`: count of matches actually returned (after `--limit` applied).
- `source_contracts`: identifies the upstream data source contract.
- `performance.timeline_calls`: number of timeline subprocess invocations.

#### Error Behavior / Error Codes

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E2401 | Invalid `--date` format | ask_user |
| E2402 | Invalid numeric bounds (`--years-back` or `--limit`) | ask_user |
| E2403 | Timeline subprocess/contract failure | retry |

#### schema_version Policy

`on-this-day` emits `schema_version = "m24.on_this_day.v0"`. Top-level field names and types are stable; new fields may be added without a version bump. A version bump will accompany any backward-incompatible change.

<!-- /M24-CONTRACT -->

### 端点

```bash
life-index on-this-day [--date YYYY-MM-DD] [--years-back N] [--limit N] [--json]
python -m tools on-this-day [--date YYYY-MM-DD] [--years-back N] [--limit N] [--json]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--date` | string | ❌ | today | 目标日期 (YYYY-MM-DD) |
| `--years-back` | int | ❌ | 10 | 向前回溯年数 |
| `--limit` | int | ❌ | 20 | 最大返回条数 |
| `--json` | flag | ❌ | true | 输出 JSON（唯一格式） |

### 返回值

```json
{
  "success": true,
  "command": "on-this-day",
  "schema_version": "m24.on_this_day.v0",
  "query": {
    "date": "2026-05-19",
    "month_day": "05-19",
    "years_back": 10,
    "since_year": 2016,
    "until_year": 2025
  },
  "matches": [
    {
      "date": "2025-05-19",
      "year": 2025,
      "years_ago": 1,
      "title": "Example title",
      "abstract": "Example abstract",
      "mood": ["calm"],
      "path": "Journals/2025/05/life-index_2025-05-19_001.md",
      "source_command": "timeline"
    }
  ],
  "total": 1,
  "evidence_paths": [
    "Journals/2025/05/life-index_2025-05-19_001.md"
  ],
  "source_contracts": [
    {"command": "timeline", "contract": "M16 Public JSON Contract"}
  ],
  "limitations": [
    "Deterministic same-month/day recall aid; not narrative synthesis.",
    "Relies on timeline CLI subprocess for journal discovery."
  ],
  "performance": {
    "timeline_calls": 10,
    "total_time_ms": 500
  },
  "error": null
}
```

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- 通过 `timeline` CLI 子进程发现日志条目；不直接扫描 `Journals/**`。
- 排除目标年份的条目。
- `matches` 按日期降序排列（newest-first）。
- 所有路径为相对路径，仅使用正斜杠。

---

## recall

> **Deprecated compatibility wrapper**: `recall` is retained for existing
> integrations for one compatibility window. New host-agent flows should call
> `life-index search` directly. Use `life-index search --query "..." --no-semantic`
> for strict FTS-only retrieval, and `life-index search --query "..."` for the
> default deterministic search path.

<!-- GBRAIN-E-CONTRACT: recall -->

### recall Public JSON Contract

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the recall search succeeded |
| `schema_version` | string | yes | `"gbrain.recall.v1"` |
| `mode` | string | yes | Requested mode: `default` / `recall` / `deep` |
| `effective_mode` | string | yes | Actual mode used (may differ from `mode` on degradation) |
| `query` | string | yes | Search query string |
| `results` | array | yes | Array of search result objects from L2 (may be empty) |
| `source_command` | string | yes | L2 command used: `search --no-semantic` / `search` |
| `deprecated` | bool | yes | Always `true`; marks `recall` as a compatibility wrapper |
| `deprecation` | object | yes | Replacement guidance for new callers |
| `performance` | object | yes | `{total_time_ms}` |
| `error` | object\|null | yes | Structured error on failure; `null` on success |

#### Field Semantics

- `success`: search execution success. Empty results is still `success: true` with `results: []`.
- `mode`: the mode requested by the caller.
- `effective_mode`: the mode actually executed. `mode=deep` is retained as a compatibility alias and executes deterministic `recall`.
- `source_command`: identifies which L2 command was used — confirms subprocess boundary.
- `results`: extracted from L2 output (`merged_results` from `search`; `filtered_results` is tolerated for old internal compatibility).
- `deprecated`: marks this command as compatibility-only.
- `deprecation.replacement_command`: direct `search` command new callers should use.

#### Mode Behavior

| Mode | L2 Command | LLM? | Notes |
|------|-----------|------|-------|
| `default` | `search --no-semantic` | No | Compatibility alias for pure FTS keyword search. Use `search --no-semantic` directly in new flows. |
| `recall` | `search` | No | Compatibility alias for the default search path. Use `search` directly in new flows. |
| `deep` | `search` | No | Compatibility alias for deterministic recall. Stderr warning emitted. `effective_mode=recall`. Use `search` directly in new flows. |

#### Error Behavior / Error Codes

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E2501 | Invalid mode value | ask_user |
| E2502 | Empty query | ask_user |
| E2503 | L2 subprocess failure | retry |

#### schema_version Policy

`recall` emits `schema_version = "gbrain.recall.v1"`. Top-level field names and types are stable; new fields may be added without a version bump.

<!-- /GBRAIN-E-CONTRACT -->

### 端点

```bash
life-index recall --mode {default|recall|deep} --query "..."
python -m tools recall --mode {default|recall|deep} --query "..."
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--mode` | enum | ✅ | - | 兼容模式：`default`（`search --no-semantic`）、`recall`（`search`）、`deep`（`search`，`effective_mode=recall`） |
| `--query` | string | ✅ | - | 搜索查询字符串 |

### 返回值

```json
{
  "success": true,
  "schema_version": "gbrain.recall.v1",
  "mode": "default",
  "effective_mode": "default",
  "query": "python",
  "results": [
    {
      "path": "C:/Users/.../Journals/2026/03/life-index_2026-03-01_001.md",
      "rel_path": "Journals/2026/03/life-index_2026-03-01_001.md",
      "title": "Python Learning",
      "date": "2026-03-01",
      "rrf_score": 0.85
    }
  ],
  "source_command": "search --no-semantic",
  "deprecated": true,
  "deprecation": {
    "message": "recall is a deprecated compatibility wrapper over search; new host-agent flows should call search directly.",
    "replacement_command": "life-index search --query ... --no-semantic",
    "compatibility_window": "command retained for existing integrations"
  },
  "performance": {
    "total_time_ms": 50
  },
  "error": null
}
```

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- 通过 subprocess 调用 L2 `search`；不直接 import L2 内部模块。
- `recall` 是兼容壳，不是独立检索能力。新调用方应直接使用 `search`。
- `default` 和 `recall` 模式：零 LLM 调用。
- `deep` 模式：作为确定性 `recall` 兼容别名执行，stderr 输出警告。
- `--use-llm` 已退役；传入该 flag 会被 CLI 参数解析拒绝。
- 保留 `LIFE_INDEX_DATA_DIR` 环境变量传递给子进程。

---

## entity

<!-- M16-CONTRACT: entity -->

### M16 Public JSON Contract: entity

#### JSON Shape / Top-Level Fields

`entity` has multiple subcommand shapes. All share a common envelope pattern but with known deviations:

**Standard envelope** (used by `build --from-batch`, `audit --json`, `maintain --normalize`, `maintain --delete`, `maintain --add-relationship`, `--audit`, `--stats`, `--check`, `--review`, `--list`, `--propose`, `--apply-batch`):

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the subcommand succeeded |
| `schema_version` | string | yes | `"v1.1.1"` — top-level output schema版本（取代 `m16.entity.v0`） |
| `provenance` | object | yes | Provenance envelope；详见 [v1.1.1 Observability Contract](#v111-observability-contract) |
| `data` | object\|array | yes | Subcommand-specific result payload |
| `error` | null\|string | yes | `null` on success; string on some error paths |

**action deviations** (`--unmerge`, `--review --action ...`; flat envelope, no `data` wrapper):

| Field | Type | Description |
|-------|------|-------------|
| `success` | bool | Whether the action succeeded |
| `action` | string | `"merge_as_alias"`, `"add_relationship"`, `"unmerge"`, etc. |
| `source_id` | string | Source entity ID when applicable |
| `target_id` | string | Target entity ID when applicable |
| `transferred_names` | array | Names/aliases transferred from source to target for merge |

**`--resolve` envelope:**

| Field | Type | Description |
|-------|------|-------------|
| `success` | bool | Whether resolution succeeded |
| `data` | object\|null | Resolved entity or null |
| `error` | null\|string | `null` on success; plain string (e.g., `"Entity not found"`) on failure |

#### Field Semantics

- `success`: subcommand execution success.
- `data`: subcommand-specific payload. Shape varies by subcommand (see per-subcommand examples below).
- `error`: on most subcommands, `null` for success. Known deviations:
  - `--resolve` returns a plain string error message on failure (not a structured error object).
  - `--unmerge` and `--review --action ...` return flat action objects without `data` wrapper.
- `--audit` data contains: `audit_date`, `total_entities`, `issues[]`, `summary{}`, and neutral `facts{}`.
- `build --from-journals --preview --json` previews journal-frontmatter seed candidates without mutating `entity_graph.yaml`; `data` contains `preview`, `source`, `new_entities`, `added[]`, `skipped_existing[]`, and `skipped_low_frequency[]`.
- `build --from-batch FILE --preview/--apply --json` delegates to `--apply-batch` and preserves its `data` shape: `preview`, `new_entities`, `new_relationships`, `conflicts`, `duplicates_skipped`, and `conflict_items`.
- `profile --id ENTITY_ID --json` and `profile --name NAME --json` assemble a confirmed entity profile from `entity_graph.yaml` plus the FTS index; `data` contains `identity`, `relationships`, `mentions`, `evidence`, `stats` (computed over the full deduplicated FTS match set before the 20-item display cap, with `mentions_shown`/`mentions_truncated`/`mentions_omitted`), and for `is_self: true` entities a live runtime-derived `user_profile` signpost (`{rel_path, exists, hint}`). Candidate entities fail closed and point to `entity --review`.
- `audit --json` data is a read-only workflow facade containing `workflow: "audit"`, `traffic_light`, `pending_count`, `structural_issue_count`, `quality_issue_count`, `duplicate_count`, `next_step{}`, and `components{check,audit,stats}`.
- `maintain --normalize --preview/--apply --backup --json` data contains `workflow: "maintain.normalize"`, `preview`, `applied`, `summary{entity_count,change_count,review_question_count}`, `changes[]`, `review_questions[]`, and `backup_path`.
- `maintain --delete --id ENTITY_ID --preview/--apply --backup --json` data contains `workflow: "maintain.delete"`, `preview`, `applied`, `backup_path`, `deleted_id`, `deleted_name`, and `cleaned_refs[]`.
- `maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --preview/--apply --json` data contains `workflow: "maintain.add_relationship"`, `preview`, `applied`, `source_id`, `source_name`, `target_id`, `target_name`, `relation`, `input_relation`, `operation`, and `changed`. Applies only to confirmed source and target entities. It writes `source: user,status: confirmed,evidence: []`; existing candidate edges are promoted instead of duplicated.
- `--stats` data contains: `total_entities`, `by_type{}`, `total_aliases`, `total_relationships`, `top_referenced[]`, `top_cooccurrence[]`.
- `--check` data contains: `total_entities`, `issues[]`, `summary{}`.

#### Error Behavior / Error Codes

**Known deviations**: `entity` error handling is inconsistent across subcommands.

- Most read subcommands (`--audit`, `--stats`, `--check`, `--review`) use the standard `{success, data, error}` envelope with `error: null` on success.
- `--unmerge` and `--review --action ...` return a **flat shape** without a `data` wrapper — this is a documented deviation from the standard envelope.
- `--resolve` returns `error` as a **plain string** (e.g., `"Entity not found"`) instead of a structured error object with `code`/`message`/`recovery_strategy`.
- Parser errors (missing required flags) raise `SystemExit` with a plain text message, not a JSON error envelope.
- Runtime alignment to the unified error format is deferred to a post-M16 milestone.

#### schema_version Policy

`entity` emits a top-level `schema_version` field set to `"v1.1.1"`. Subcommand output shapes are stable; new fields in `data` objects may be added without a version bump. A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
python -m tools.entity [options]
python -m tools.entity build --from-journals --preview --json
python -m tools.entity build --from-batch batch.yaml --preview --json
python -m tools.entity build --from-batch batch.yaml --apply --json
python -m tools.entity profile --id ENTITY_ID --json
python -m tools.entity profile --name NAME --json
python -m tools.entity audit --json
python -m tools.entity maintain --normalize --preview --json
python -m tools.entity maintain --normalize --apply --backup --json
python -m tools.entity maintain --delete --id ENTITY_ID --preview --json
python -m tools.entity maintain --delete --id ENTITY_ID --apply --backup --json
python -m tools.entity maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --preview --json
python -m tools.entity maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --apply --json
python -m tools.entity --set-self --id ENTITY_ID --json
python -m tools.entity --unset-self --json
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `build --from-journals --preview --json` | subcommand | ❌ | - | 预览 journal frontmatter 冷启动候选，零写入 |
| `build --from-batch FILE --preview --json` | subcommand | ❌ | - | 预览用户确认批量实体/关系导入，零写入 |
| `build --from-batch FILE --apply --json` | subcommand | ❌ | - | 应用用户确认批量实体/关系导入；委托 `--apply-batch` |
| `profile --id ENTITY_ID --json` | subcommand | ❌ | - | 装配 confirmed 实体档案，按稳定 ID 选择 |
| `profile --name NAME --json` | subcommand | ❌ | - | 装配 confirmed 实体档案；名称必须唯一，否则 fail-closed 返回候选 |
| `audit --json` | subcommand | ❌ | - | 聚合 `--check` / `--audit` / `--stats` 的只读健康 facade |
| `maintain --normalize --preview --json` | subcommand | ❌ | - | 预览旧实体类型到 `type` + `attributes.kind` 的迁移计划，零写入 |
| `maintain --normalize --apply --backup --json` | subcommand | ❌ | - | 应用 deterministic normalize plan；必须创建 `entity_graph.yaml.backup_*` |
| `maintain --delete --id ENTITY_ID --preview --json` | subcommand | ❌ | - | 预览实体删除影响，零写入 |
| `maintain --delete --id ENTITY_ID --apply --backup --json` | subcommand | ❌ | - | 删除实体并清理引用；必须创建 `entity_graph.yaml.backup_*` |
| `--list` | flag | ❌ | false | 列出实体图谱中的所有实体 |
| `--type` | string | ❌ | - | 按当前类型过滤（`actor`, `artifact`, `place`, `project`, `event`, `concept`） |
| `--add` | string | ❌ | - | 添加新实体（JSON 格式） |
| `--resolve` | string | ❌ | - | 解析实体名称歧义 |
| `--audit` | flag | ❌ | false | 执行实体质量审计 |
| `--stats` | flag | ❌ | false | 输出图谱统计 |
| `--check` | flag | ❌ | false | 执行图谱完整性检查 |
| `--review` | flag | ❌ | false | 打开 Review Hub（风险优先审订队列） |
| `--unmerge` | flag | ❌ | false | 按 merge 墓碑复原实体（需 `--id` 和 `--target-id`） |
| `--propose` | string | ❌ | - | 宿主 agent 提交实体/关系假设（JSON），只写 `status=candidate` |
| `--apply-batch` | string | ❌ | - | 应用用户确认后的 JSON/YAML 批量实体/关系文件 |
| `--set-self` | flag | ❌ | false | 将 `--id` 指定的 confirmed 实体设为唯一 self 锚点；显式用户判决写路径 |
| `--unset-self` | flag | ❌ | false | 撤销当前 self 锚点，不删除实体 |
| `--preview` | flag | ❌ | false | 仅预览影响，不修改图谱（配合 `maintain --delete` / `maintain --add-relationship` / `--apply-batch` / `--review --action preview`） |
| `--id` | string | 条件必填 | - | 源实体 ID |
| `--target-id` | string | 条件必填 | - | 目标实体 ID（用于 merge） |
| `--relation` | string | 条件必填 | - | `maintain --add-relationship` 或 `--review --action add_relationship` 的关系类型 |
| `--add-alias` | string | ❌ | - | 为实体添加别名（需 `--id`） |
| `--action` | enum | ❌ | - | `merge_as_alias` / `add_relationship` / `confirm_candidate` / `reject_candidate` / `keep_separate` / `undo_keep_separate` / `skip` / `preview` |
| `--export` | enum | ❌ | - | 导出格式：`csv` / `xlsx`（配合 `--review`） |
| `--import` | string | ❌ | - | 从文件导入审订结果（配合 `--review`） |
| `--output` | string | ❌ | - | 指定输出文件路径（配合 `--review --export`） |

#### Retired top-level primitives

Owner decision on 2026-07-05: Life Index has no historical install base that
depends on these top-level flags, so the compatibility-demotion plan was
replaced by a clean cutover. Calls return `ENTITY_PRIMITIVE_REMOVED` with a
replacement command.

| Retired flag | Replacement |
|---|---|
| `--seed` | `entity build --from-journals --preview --json`, then user-authorized batch/review apply |
| `--update` | `entity --add-alias ALIAS --id ENTITY_ID` |
| `--merge` | `entity --review --action preview`, then `entity --review --action merge_as_alias` |
| `--delete` | `entity maintain --delete --id ENTITY_ID --preview --json`, then `entity maintain --delete --id ENTITY_ID --apply --backup --json` |

### 主要操作模式

#### `entity profile`

只读装配 confirmed 实体档案，用于回答“关于某人/某项目/某实体”的问题时先取
结构化上下文，再按 `mentions` 指针下钻日志。输入可用稳定 ID，或唯一名称/alias。
名称歧义时不会猜测；candidate 实体不会生成 confirmed profile。

```bash
life-index entity profile --id actor-alice --json
life-index entity profile --name Alice --json
```

若需要给宿主 agent 一个可直接阅读的持久档案目录，运行：

```bash
life-index generate-index --entities --json
```

该命令将 `entity profile` 的 confirmed-only 装配结果确定性渲染到
`Entities/index.md` 和 `Entities/<entity_id>.md`，并在根 `INDEX.md` 加入口。
这些文件是派生视图；编辑它们不会回流到 `entity_graph.yaml`。

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.x",
    "generated_at": "2026-07-06T10:00:00+00:00",
    "generator": "entity",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "data": {
    "identity": {
      "entity_id": "actor-alice",
      "primary_name": "Alice",
      "aliases": ["Ally"],
      "type": "actor",
      "kind": "human",
      "status": "confirmed",
      "is_self": true
    },
    "relationships": [
      {
        "target": "actor-bob",
        "target_name": "Bob",
        "target_aliases": [],
        "relation": "friend_of",
        "source": "user",
        "created_at": "2026-07-01T00:00:00+00:00",
        "status": "confirmed",
        "evidence": ["Journals/2026/03/life-index_2026-03-15_001.md"]
      }
    ],
    "mentions": [
      {
        "rel_path": "Journals/2026/03/life-index_2026-03-15_001.md",
        "date": "2026-03-15",
        "title": "Primary Mention"
      }
    ],
    "evidence": ["Journals/2026/03/life-index_2026-03-15_001.md"],
    "stats": {
      "first_mention": "2026-03-15",
      "latest_mention": "2026-03-15",
      "mention_count": 1,
      "relationship_count": 1,
      "mentions_shown": 1,
      "mentions_truncated": false,
      "mentions_omitted": 0
    },
    "user_profile": {
      "rel_path": "user_profile.md",
      "exists": false,
      "hint": "如需了解用户的个人画像与长期背景，可运行 life-index user-profile show --view session（文件：user_profile.md）。"
    }
  },
  "error": null
}
```

`mentions` scans the full FTS match set for the entity primary name and aliases
without a 200-entry truncation cap, computes `stats` (`mention_count`,
`first_mention`, `latest_mention`, `mentions_shown`, `mentions_truncated`,
`mentions_omitted`) over all deduplicated matches, and slices `mentions` to at
most 20 newest-first journal pointers for display. `user_profile` is included
only when `identity.is_self` is `true` (runtime-derived, zero L1 storage).
`relationships` includes confirmed outgoing edges whose target entity is also
confirmed (with `target_aliases` projecting the target entity's confirmed alias
list); candidate entities or candidate edges are excluded.

#### `entity audit --json`

聚合结构检查、质量审计与统计信息，给宿主 agent 一个低认知负担的只读健康入口：

```bash
life-index entity audit --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "workflow": "audit",
    "traffic_light": "yellow",
    "pending_count": 1,
    "structural_issue_count": 0,
    "quality_issue_count": 1,
    "duplicate_count": 0,
    "next_step": {
      "command": "life-index entity --review",
      "reason": "pending entity review items"
    },
    "components": {
      "check": {"total_entities": 2, "issues": [], "summary": {}},
      "audit": {"audit_date": "2026-07-05", "summary": {}, "issues": [], "facts": {}},
      "stats": {"total_entities": 2, "by_type": {"actor": 2}}
    },
    "component_errors": {}
  },
  "error": null
}
```

`traffic_light` is `green` when no pending or structural item needs attention,
`yellow` when there are pending review/quality items, and `red` when structural
or duplicate confirmed-entity issues require review. If the graph is malformed,
the facade still returns a red payload from `--check`; failing subcomponents are
reported in `component_errors` instead of crashing.

#### `entity build --from-batch`

用户已确认的结构化实体/关系批量录入 workflow facade。该入口复用
`entity --apply-batch` 原语；返回 shape 与 `--apply-batch` 保持一致。

```bash
life-index entity build --from-batch batch.yaml --preview --json
life-index entity build --from-batch batch.yaml --apply --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "preview": true,
    "new_entities": 2,
    "new_relationships": 1,
    "conflicts": 0,
    "duplicates_skipped": 0,
    "conflict_items": []
  },
  "error": null
}
```

`--preview` is read-only. `--apply` writes the same confirmed graph changes as
`entity --apply-batch FILE`. Exactly one of `--preview` or `--apply` is required.
Name conflicts are not merged automatically; they are routed into the review
queue by the underlying batch primitive.

#### `entity build --from-journals`

从 journal frontmatter 生成冷启动候选计划。该 facade 当前只支持
`--preview`，用于替代旧的直接冷启动写盘入口。

```bash
life-index entity build --from-journals --preview --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "preview": true,
    "source": "journals",
    "new_entities": 3,
    "added": [
      {"id": "seed_actor_alice", "primary_name": "Alice", "type": "actor", "attributes": {"kind": "human"}, "frequency": 2}
    ],
    "skipped_existing": [],
    "skipped_low_frequency": []
  },
  "error": null
}
```

`--preview` is read-only. `--apply` is intentionally unsupported for
`--from-journals`; confirmed graph writes still require user judgment through
batch authorization, review actions, or explicit advanced primitives.

#### `entity maintain --normalize`

预览或应用实体类型归一化计划。该 facade 用于从旧的
旧 `person` 图谱迁移到稳定 L1 `type` + 开放 `attributes.kind`。
普通图谱加载会对 `type: person` fail-closed 并指向本命令；该 facade 的
专用 loader 会容忍旧类型以便生成迁移计划。它不重建图谱、不改 entity ID；关系、
alias、证据、source/status/created_at、merge tombstone 与
`not_duplicate_of` 记录必须保留。

```bash
life-index entity maintain --normalize --preview --json
life-index entity maintain --normalize --apply --backup --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "workflow": "maintain.normalize",
    "preview": true,
    "applied": false,
    "summary": {
      "entity_count": 4,
      "change_count": 3,
      "review_question_count": 0
    },
    "changes": [
      {
        "entity_id": "person-alice",
        "primary_name": "Alice",
        "from": {"type": "person", "kind": null},
        "to": {"type": "actor", "kind": "human"},
        "reason": "person entity maps to actor/human"
      }
    ],
    "review_questions": [],
    "backup_path": null
  },
  "error": null
}
```

`--preview` is read-only. `--apply` requires `--backup`; the backup is written
next to `entity_graph.yaml` as `entity_graph.yaml.backup_*` before the atomic
replacement. Ambiguous mappings are reported in `review_questions` instead of
being rewritten.

#### `entity --audit`

执行实体质量审计：

```bash
life-index entity --audit --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "audit_date": "2026-04-09",
    "total_entities": 42,
    "issues": [
      {
        "type": "possible_duplicate",
        "severity": "high",
        "entities": ["Morgan A", "Morgan"],
        "entity_ids": ["p001", "p002"],
        "entity_refs": [
          {"entity_id": "p001", "primary_name": "Morgan A"},
          {"entity_id": "p002", "primary_name": "Morgan"}
        ],
        "confidence": 0.9,
        "evidence": "alias overlap: ...",
        "suggested_action": "merge"
      },
      {
        "type": "candidate_entity",
        "severity": "low",
        "entity_id": "p003",
        "entity_ids": ["p003"],
        "entity_refs": [{"entity_id": "p003", "primary_name": "Morgan"}],
        "primary_name": "Morgan",
        "message": "Candidate entity 'Morgan' awaits human review",
        "why": "human review required before confirmation: repeated unknown person mention",
        "evidence_paths": ["Journals/2026/07/life-index_2026-07-02_001.md"],
        "suggested_action": "review"
      }
    ],
    "summary": {"high": 1, "medium": 0, "low": 1},
    "facts": {
      "zero_journal_reference_entities": [
        {"entity_id": "p004", "primary_name": "Alice"}
      ]
    },
    "fact_annotations": {
      "zero_journal_reference_entities": {
        "classification": "neutral_fact",
        "is_issue": false,
        "message": "Zero journal references are neutral facts for observability, not an issue and not an action recommendation."
      }
    }
  },
  "workflow_hint": {
    "workflow": "audit",
    "preferred_command": "life-index entity audit --json",
    "reason": "Use the audit workflow facade for graph health; --audit is a low-level quality component."
  },
  "error": null
}
```

`zero_journal_reference_entities` is a neutral fact for observability. A
`source=user,status=confirmed` entity or relationship with `evidence=[]` is
healthy and is not an action recommendation. Questions enter review as
`candidate_entity` or `candidate_relationship` with `suggested_action: "review"`.
Pairs marked with `not_duplicate_of[]` by `keep_separate` are user judgments
and are not reported again as `possible_duplicate` unless that mark is undone.

#### `entity --stats`

输出图谱统计：

```bash
life-index entity --stats
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "total_entities": 42,
    "by_type": {"person": 15, "place": 8, "concept": 19},
    "total_aliases": 23,
    "total_relationships": 56,
    "top_referenced": [
      {"entity_id": "p001", "primary_name": "Alice", "incoming_count": 12}
    ],
    "top_cooccurrence": [
      {
        "entities": [
          {"entity_id": "p001", "primary_name": "Alice"},
          {"entity_id": "p002", "primary_name": "Bob"}
        ],
        "cooccurrence": 5
      }
    ]
  },
  "error": null
}
```

#### `entity --check`

执行图谱完整性检查：

```bash
life-index entity --check
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "total_entities": 42,
    "issues": [
      {
        "type": "dangling_relationship",
        "severity": "high",
        "entity_id": "p001",
        "target": "p999",
        "relation": "friend",
        "description": "Entity p001 references non-existent target p999"
      },
      {
        "type": "duplicate_lookup",
        "severity": "medium",
        "name": "小明",
        "entity_ids": ["p001", "p002"],
        "description": "Name '小明' resolves to multiple entities: ['p001', 'p002']"
      }
    ],
    "summary": {
      "dangling_relationships": 1,
      "duplicate_lookups": 1,
      "schema_issues": 0
    }
  },
  "error": null
}
```

#### `entity --review`

打开 Review Hub，返回风险优先审订队列：

```bash
life-index entity --review
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "queue": [
      {
        "item_id": "review-1",
        "risk_level": "high",
        "category": "possible_duplicate",
        "description": "alias overlap: ...",
        "action_choices": [
          {
            "action": "merge_as_alias",
            "source_id": "p001",
            "target_id": "p002",
            "relation": null,
            "evidence": [],
            "preview_required": true,
            "label": "Same",
            "description": "Preview merging the source entity into the target entity as aliases."
          },
          {
            "action": "keep_separate",
            "source_id": "p001",
            "target_id": "p002",
            "relation": null,
            "evidence": [],
            "preview_required": true,
            "label": "Different",
            "description": "Persist a user-confirmed non-duplicate decision."
          },
          {
            "action": "skip",
            "source_id": "p001",
            "target_id": "p002",
            "relation": null,
            "evidence": [],
            "preview_required": false,
            "label": "Not-sure",
            "description": "Leave the item unchanged for later review."
          }
        ],
        "action_names": ["merge_as_alias", "keep_separate", "skip"],
        "source_id": "p001",
        "target_id": "p002",
        "entity_ids": ["p001", "p002"],
        "why": "alias overlap: ...",
        "evidence": [],
        "suggested_action": "merge"
      }
    ],
    "total": 1
  },
  "error": null
}
```

Queue items include `why`, `evidence`, and structured `action_choices`.
Each action choice is the GUI/host-agent payload: `action`, `source_id`,
`target_id`, `relation`, `evidence`, and `preview_required`. `action_names`
is a compatibility summary only; consumers that preview/apply should use the
structured `action_choices[]` payload.

Preview a specific review action with the queue item id and action payload:

```bash
life-index entity --review --action preview --review-action merge_as_alias --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action preview --review-action keep_separate --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action preview --review-action add_relationship --id review-2 --source-id p001 --target-id p002 --relation friend_of --json
```

Apply only after user judgment:

```bash
life-index entity --review --action merge_as_alias --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action keep_separate --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action confirm_candidate --id review-3 --source-id person-morgan --json
life-index entity --review --action reject_candidate --id review-3 --source-id person-morgan --json
life-index entity --review --action confirm_candidate --id review-4 --source-id person-alice --target-id person-bob --relation friend_of --json
life-index entity --review --action undo_keep_separate --id review-5 --source-id person-alan --target-id person-alen --json
```

For backwards compatibility, older calls that pass the source entity through
`--id` without `--source-id` still work. New GUI and host-agent integrations
should treat `--id` as the review item id and pass `--source-id` explicitly.

Confirming an entity candidate changes it to `status: confirmed`; confirming a
relationship candidate changes that edge to `status: confirmed`. Rejecting
removes only the candidate entity or edge. `keep_separate` writes symmetric
`not_duplicate_of[]` records with `source: user` and `created_at` so audit
respects the user's non-duplicate decision. `undo_keep_separate` removes that
mark and lets future audit runs report the pair again if it still matches a
duplicate heuristic.

#### `entity --propose`

Host agents can persist a hypothesis as a candidate. This is the agent lane of
the candidate pool and never writes confirmed graph state:

```bash
life-index entity --propose '{"kind":"entity","id":"actor-morgan","entity_type":"actor","primary_name":"Morgan","attributes":{"kind":"human"},"reason":"Host agent saw repeated evidence.","evidence":["Journals/2026/07/life-index_2026-07-02_001.md"]}'
life-index entity --propose '{"kind":"relationship","source_id":"person-alice","target_id":"person-bob","relation":"friend_of","reason":"Host agent hypothesis.","evidence":["Journals/2026/07/life-index_2026-07-03_001.md"]}'
```

Candidates are persisted with `source: agent,status: candidate` and appear in
`entity --review`; the candidate-pool principles are owned by
[`docs/ENTITY_GRAPH.md`](./ENTITY_GRAPH.md) §9.

The deterministic write lane also promotes repeated unknown
actor/place/project frontmatter values into `source: seed,status: candidate`
after `LIFE_INDEX_ENTITY_CANDIDATE_THRESHOLD` occurrences (default `2`).

#### `entity --apply-batch`

Applies a user-confirmed JSON/YAML batch file with entities and relationships.
Run preview first, then apply:

```bash
life-index entity --apply-batch batch.json --preview
life-index entity --apply-batch batch.json
```

Input shape:

```json
{
  "entities": [
    {"id": "person-alice", "type": "actor", "primary_name": "Alice", "aliases": [], "attributes": {"kind": "human"}},
    {"id": "person-bob", "type": "actor", "primary_name": "Bob", "aliases": [], "attributes": {"kind": "human"}}
  ],
  "relationships": [
    {"source": "person-alice", "target": "person-bob", "relation": "friend_of"}
  ]
}
```

Preview/apply data reports `new_entities`, `new_relationships`, `conflicts`,
and `duplicates_skipped`. Clean batch assertions write
`source: user,status: confirmed,evidence: []`. Name conflicts are never merged
automatically; they become `status: candidate` review items while clean rows
still apply. Invalid batches fail atomically without changing the graph. Reusing
the same batch is idempotent.

#### `entity --review --action merge_as_alias`

用户确认两实体是同一对象后，通过 review action 合并。合并前应先 preview：

```bash
life-index entity --review --action preview --id p001 --target-id p002
life-index entity --review --action merge_as_alias --id p001 --target-id p002
```

返回：

```json
{
  "success": true,
  "action": "merge_as_alias",
  "source_id": "p001",
  "target_id": "p002",
  "transferred_names": ["旧名字", "别名A"]
}
```

合并是可逆的：目标实体保存完整合并墓碑，`entity --unmerge` 依墓碑复原并移除合并产生的
alias / 转移关系；墓碑内容与可逆合并规则由 [`docs/ENTITY_GRAPH.md`](./ENTITY_GRAPH.md) §6.4 独占定义。

#### `entity --unmerge`

按 merge 墓碑恢复被吸收实体，并移除合并产生的 alias / 转移关系：

```bash
life-index entity --unmerge --id p001 --target-id p002
```

返回：

```json
{
  "success": true,
  "action": "unmerge",
  "restored_id": "p001",
  "target_id": "p002"
}
```

#### `entity maintain --add-relationship`

用户口头或书面确认一条自由关系事实后，使用 maintain 关系原语两段式写入 confirmed 边：

```bash
life-index entity maintain --add-relationship --id actor-alice --target-id actor-bob --relation friend_of --preview --json
life-index entity maintain --add-relationship --id actor-alice --target-id actor-bob --relation friend_of --apply --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "data": {
    "workflow": "maintain.add_relationship",
    "preview": false,
    "applied": true,
    "source_id": "actor-alice",
    "source_name": "Alice",
    "target_id": "actor-bob",
    "target_name": "Bob",
    "relation": "friend_of",
    "input_relation": "friend_of",
    "operation": "add",
    "changed": true
  },
  "error": null
}
```

规则：

- `--preview` 只读，不修改 `entity_graph.yaml`。
- `--apply` 写入 `source: user,status: confirmed,created_at,evidence: []`。
- 已存在同一 `(source_id,target_id,relation)` confirmed 边时幂等，不重复写入。
- 已存在同一 candidate 边时提升为 `source: user,status: confirmed`，保留并去重既有 `evidence`。
- source/target 必须存在且是 confirmed 实体；candidate 实体 fail-closed 并指向 `entity --review`。
- `relation` 必须在受控关系词表内（词表与暂缓关系由 [`docs/ENTITY_GRAPH.md`](./ENTITY_GRAPH.md) §4.1 独占定义）。已知别名会归一到 canonical relation；未知关系不落盘。

#### `entity --review --action add_relationship`

Review 队列中已有关系候选时，Agent 可用 review action 写入 confirmed 边；工具只执行确定性写入，不判断关系真伪。用户直接确认的自由关系事实应使用 `entity maintain --add-relationship`：

```bash
life-index entity --review --action preview --id p001 --target-id p002 --relation friend_of
life-index entity --review --action add_relationship --id p001 --target-id p002 --relation friend_of
```

写入的边会带 `source: review`、`status: confirmed`、`created_at` 和 `evidence` 字段。

#### `entity maintain --delete`

删除实体必须通过 maintain facade，两段式执行：先 preview，用户确认后 apply，
并强制创建 `entity_graph.yaml.backup_*`。

```bash
life-index entity maintain --delete --id p003 --preview --json
life-index entity maintain --delete --id p003 --apply --backup --json
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "workflow": "maintain.delete",
    "preview": true,
    "applied": false,
    "backup_path": null,
    "deleted_id": "p003",
    "deleted_name": "Old Contact A",
    "cleaned_refs": [
      {"entity_id": "p001", "primary_name": "Alice", "relation": "colleague"}
    ]
  },
  "error": null
}
```

#### `entity --candidate-edges`

生成候选关系边报告（只读，零生产图谱写入）。扫描 journal 中的 `people` co-occurrence、`related_entries`、wikilinks `[[X]]` 与正文共现，输出去重后的候选边 JSON。

```bash
life-index entity --candidate-edges --output=json
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "candidates": [
    {
      "type": "people_cooccurrence",
      "source": "Alice",
      "target": "Bob",
      "evidence_paths": ["2026/05/life-index_2026-05-10_001.md"],
      "confidence": 0.2,
      "suggested_action": "review-required-low-confidence"
    }
  ],
  "total": 1,
  "error": null
}
```

**Candidate 字段说明**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | string | 提取器类型：`people_cooccurrence` / `related_entry` / `wikilink` / `body_cooccurrence` |
| `source` | string | 源节点名称 |
| `target` | string | 目标节点名称 |
| `evidence_paths` | array | 支撑该候选的 journal 相对路径列表（至少 1 条） |
| `confidence` | float | 置信度 0.0–1.0，基于 evidence 数量线性计算 |
| `suggested_action` | string | 建议操作：`auto-confirm-recommended`（≥3 evidence）、`review-recommended`（2 evidence）、`review-required-low-confidence`（<2 evidence） |

**行为约束**：
- **只读**：不创建、修改或删除 `entity_graph.yaml` 或任何 journal 文件
- **确定性**：不调用 LLM，纯本地确定性扫描
- **路径隐私**：`evidence_paths` 均为相对路径，使用 `/` 分隔符

### Agent 使用约束

- `--check` 应在 `--audit` 之前运行，作为快速健康检查
- `--audit` 结果中的 `suggested_action` 仅为建议，最终合并/删除决策需用户确认

生产写入确认铁律、冷启动 preview-first、删除回滚等操作与治理规则由
[`docs/ENTITY_GRAPH.md`](./ENTITY_GRAPH.md)（§6 生产写入规则、§10 回滚策略）独占定义；
本文档只拥有 CLI 参数、返回值与错误码。

---

## Topic 分类定义

| Topic | 含义 | 示例场景 |
|-------|------|----------|
| `work` | 工作/职业 | 项目进展、会议、职业发展 |
| `learn` | 学习/成长 | 读书笔记、课程学习、技能提升 |
| `health` | 健康/身体 | 运动、饮食、体检、医疗 |
| `relation` | 关系/社交 | 家人、朋友、社交活动 |
| `think` | 思考/反思 | 人生感悟、决策思考、复盘 |
| `create` | 创作/产出 | 文章、代码、设计作品 |
| `life` | 生活/日常 | 日常琐事、娱乐、购物 |

---

## 配置文件

配置文件位置：`~/Documents/Life-Index/.life-index/config.yaml`

详见 [config.example.yaml](../config.example.yaml)

### 当前与安装后个性化相关的配置说明

- 用户可在 `config.yaml` 中记录 `defaults.location`
- 安装完成后，agent 仅可在用户明确要求时写入该偏好
- 但是否被当前运行时写入链路自动消费，应以实际验证结果为准；Agent 不得在未验证时声称其已生效

### `digest.day_boundary`

**本键已退役（不再读取）。** 日界固定为自然日 `"00:00"`：一天从 `00:00` 墙钟开始，
没有任何时段仍算作前一天。`tools/lib/config.py` 的 `get_day_boundary()` 恒返回
`"00:00"`——配置里遗留的 `digest.day_boundary` 键（哪怕值非法）或整个 `digest`
段被忽略，digest 命令**绝不**再因它报 `E0003`。

仍然有效的校验只有两处，都用 `canonical_day_boundary()`：

- **已存 digest 自己的 `day_boundary`**（`HH:MM`）：每个 digest 命令都在**该值**
  下评估那一天——遗留 `"04:00"` digest 的 stale 判定、幂等重放、历史修订引用
  校验都按它自己的日界进行（三态契约见 `docs/ARCHITECTURE.md` 的
  *Day attribution and ordering*）；首写的新 digest 恒存 `"00:00"`，重写沿用
  既有存储值。
- **write 回传的 `snapshot.day_boundary`**（`HH:MM`）：形状非法以 `E0001` 拒绝；
  与写入实际用的日界不同以 `E0901`（`day_boundary_changed`）拒绝。

规则本身（日界如何移动归属日）在 `docs/ARCHITECTURE.md` 的 *Day attribution and
ordering* 一节。

---

## sync-skill

### Endpoint

```bash
life-index sync-skill [--json] [--host-skill-dir <path>] [--host-home <path>] [--install] [--uninstall] [--list] [--dry-run] [--source-root <path>]
```

### Purpose

- Synchronize the current `SKILL.md` and `references/` artifacts into an existing host agent skill directory.
- Preserve custom trigger phrases already present in the target `SKILL.md`.
- Write a `LAUNCHER.json` locator into the delivered skill directory so the host
  agent can find and call the exact `life-index` console command that performed
  the delivery (the full file contract is below).
- Report a missing or ambiguous host skill directory as a loud, non-fatal `skipped` diagnostic with `data.delivered=false`.
- Support explicit first delivery with `--install` when the caller provides a known host target.
- List and remove Life Index-managed host agent skill artifacts without touching user data.
- Surface playbook freshness (`playbook_status`) and `CHANGELOG.md` pointer so
  upgrade agents can distinguish code changes from unchanged playbook content.

### Behavior

- Bare `sync-skill` never creates or guesses a new host skill directory.
- The command does not read, write, move, or delete journal data.
- `--host-skill-dir` must resolve to the canonical Life Index skill leaf
  `<host-home>/skills/life-index`. With `--install`, if the provided path is
  the host `skills/` parent, the command normalizes it to
  `<host-home>/skills/life-index` and emits
  `HOST_SKILL_DIR_PARENT_NORMALIZED`.
- `--install --host-home <path>` creates and syncs
  `<host-home>/skills/life-index`.
- `--install --dry-run --host-home <path>` reports the planned install and any
  nested duplicate cleanup without creating, copying, or deleting files.
- During `--install`, if a prior broken install left managed Life Index
  artifacts at `<host-home>/skills/SKILL.md` and
  `<host-home>/skills/references/`, the command installs the canonical slot
  first, then removes only those parent-level artifacts and emits
  `HOST_SKILL_DIR_PARENT_STRAY_CLEANED`. If the parent artifacts contain
  non-Life Index content or cannot be proven managed, they are preserved and
  reported with `HOST_SKILL_DIR_PARENT_STRAY_PRESERVED`.
- If `--install` is run without `--host-skill-dir` or `--host-home`, the
  command may select a missing canonical slot only when a default host home has
  provably managed 1.4.2 parent-level Life Index artifacts to recover. It does
  not guess a new host target from unmanaged parent files.
- During `--install`, if the legacy double slot
  `<host-home>/skills/life-index/life-index` contains a managed Life Index
  skill tree, the command merges its custom triggers into the canonical
  `<host-home>/skills/life-index/SKILL.md` and removes the duplicate only after
  the canonical playbook is written. Symlinks, non-directories, missing
  `SKILL.md`, or trees with extra top-level files are reported in
  `data.dedupe.skipped` and are not removed.
- If `--install` is run without `--host-skill-dir` or `--host-home`, and the
  only discovery ambiguity is the canonical slot plus its managed nested
  duplicate (`skills/life-index` and `skills/life-index/life-index`), the
  command auto-selects the canonical slot, emits
  `HOST_SKILL_DIR_NESTED_DUPLICATE_AUTOCONVERGED`, and then applies the same
  safe dedupe behavior above.
- `--list` is read-only. It enumerates discovered Life Index skill directories
  under the documented host homes (`.codex`, `.agents`, `.hermes`, `.claude`)
  and matching host-home environment variables.
- `--uninstall --host-home <path>` removes only managed Life Index skill
  directories under that explicit host home: `<host-home>/skills/life-index`
  and one-level nested `<host-home>/skills/<category>/life-index` variants.
- `--uninstall --dry-run --host-home <path>` reports matching targets without
  deleting them.
- `--uninstall` without explicit `--host-home` is refused. The command never
  deletes the host home, parent `skills/` directory, source checkouts, pip
  packages, data directories, journals, or non-matching paths.
- If `--host-skill-dir` is omitted, the command checks the documented host skill
  directory environment and default locations, including flat
  `skills/life-index` and one-level nested `skills/<category>/life-index`
  layouts.
- If multiple unrelated host skill directories are found, or if the nested
  duplicate contains unmanaged top-level content, the command does not guess;
  it reports all matches and requires `--host-skill-dir`.
- `--source-root` defaults to the current installed checkout root, falling back
  to packaged wheel skill artifacts when no checkout root is present.

#### `LAUNCHER.json` contract

Every real delivery — `--install`, or a sync whose `data.delivered` is `true` —
writes `LAUNCHER.json` into the delivered skill directory:

```json
{
  "schema_version": 1,
  "launcher": "/abs/path/to/.venv/bin/life-index",
  "version": "1.6.2",
  "commit": "<full-40-char-git-commit-or-null>",
  "written_at": "2026-12-12T10:00:00+01:00"
}
```

- `launcher` is the absolute path of the `life-index` console command beside the
  interpreter that performed the delivery (`life-index.exe` on Windows). When
  that file does not exist, `launcher` is `null` and the delivery diagnostics
  contain `LAUNCHER_NOT_FOUND`; no other location is guessed and PATH is never
  searched.
- `version` is the package version. `commit` is the full git commit of the
  program checkout (local `git rev-parse HEAD` only; `null` outside a checkout
  or when unavailable). `written_at` is the local ISO 8601 write time.
- The file is written atomically (same-directory temp + replace) as UTF-8 with
  LF line endings and a trailing newline.
- Re-delivery does not rewrite the file when its content differs only in
  `written_at`, so repeated syncs keep the original write time.
- `--dry-run` never writes it; `--uninstall` removes it together with the whole
  managed skill directory. `SKILL.md` itself stays byte-identical to the
  repository copy; no path is ever filled into it.

### JSON contract

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "synced",
    "delivered": true,
    "target_dir": "<host-skill-dir>",
    "copied": [
      "SKILL.md",
      "references/GROUNDED_QUERY_PLAYBOOK.md",
      "references/WEATHER_FLOW.md",
      "LAUNCHER.json"
    ],
    "launcher": "<absolute-console-path-or-null>",
    "playbook_status": "updated",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "not_applicable",
      "nested_dir": null,
      "removed": [],
      "skipped": []
    },
    "diagnostics": []
  }
}
```

When `--install` creates the target skill directory, `data.status` is
`"installed"` and `data.delivered` is `true`:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "installed",
    "delivered": true,
    "target_dir": "<host-home>/skills/life-index",
    "copied": [
      "SKILL.md",
      "references/GROUNDED_QUERY_PLAYBOOK.md",
      "references/WEATHER_FLOW.md",
      "LAUNCHER.json"
    ],
    "launcher": "<absolute-console-path-or-null>",
    "playbook_status": "installed",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "not_applicable",
      "nested_dir": null,
      "removed": [],
      "skipped": []
    },
    "diagnostics": []
  }
}
```

When no `life-index` console command exists beside the interpreter that performs
the delivery, `data.launcher` is `null` and `data.diagnostics` contains
`LAUNCHER_NOT_FOUND`.

When `--install --dry-run` previews an install or nested cleanup, no files are
created, copied, or removed:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "dry_run",
    "delivered": false,
    "target_dir": "<host-home>/skills/life-index",
    "copied": [],
    "playbook_status": "would_install",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "would_remove",
      "nested_dir": "<host-home>/skills/life-index/life-index",
      "removed": [],
      "skipped": []
    },
    "diagnostics": []
  }
}
```

When `--install` auto-converges a managed nested duplicate discovered without
an explicit target, `data.target_dir` is the canonical single-level slot and
`data.diagnostics` records the convergence:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "synced",
    "delivered": true,
    "target_dir": "<host-home>/skills/life-index",
    "copied": [
      "SKILL.md",
      "references/GROUNDED_QUERY_PLAYBOOK.md",
      "references/WEATHER_FLOW.md",
      "LAUNCHER.json"
    ],
    "launcher": "<absolute-console-path-or-null>",
    "playbook_status": "updated",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "removed",
      "nested_dir": "<host-home>/skills/life-index/life-index",
      "removed": ["<host-home>/skills/life-index/life-index"],
      "skipped": []
    },
    "diagnostics": [
      {
        "code": "HOST_SKILL_DIR_NESTED_DUPLICATE_AUTOCONVERGED",
        "message": "Managed nested Life Index skill duplicate found; using canonical host skill directory <host-home>/skills/life-index and converging nested duplicate <host-home>/skills/life-index/life-index."
      }
    ]
  }
}
```

When no host skill directory is available:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "skipped",
    "delivered": false,
    "target_dir": null,
    "copied": [],
    "playbook_status": "not_delivered",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "not_applicable",
      "nested_dir": null,
      "removed": [],
      "skipped": []
    },
    "diagnostics": [
      {
        "code": "HOST_SKILL_DIR_NOT_FOUND",
        "message": "No existing host skill directory was found; skill artifact sync was not delivered. Checked: <candidate-list>"
      }
    ]
  }
}
```

`success=true` with `data.delivered=false` means the command completed but the
host agent playbook was not updated. Onboarding and upgrade chains must surface
that diagnostic instead of treating it as a completed delivery.

Listing discovered agent skill artifacts:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "listed",
    "action": "list",
    "discovered": ["<host-home>/skills/life-index"],
    "removed": [],
    "skipped": [],
    "diagnostics": []
  }
}
```

Uninstalling managed agent skill artifacts:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "uninstalled",
    "action": "uninstall",
    "host_home": "<host-home>",
    "dry_run": false,
    "removed": ["<host-home>/skills/life-index"],
    "skipped": [],
    "diagnostics": []
  }
}
```

If no explicit host home is supplied for uninstall, the command fails closed:

```json
{
  "success": false,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "refused",
    "action": "uninstall",
    "host_home": null,
    "dry_run": false,
    "removed": [],
    "skipped": [],
    "diagnostics": [
      {
        "code": "UNINSTALL_REQUIRES_HOST_HOME",
        "message": "--uninstall requires explicit --host-home; no data, clone, or package paths are inferred."
      }
    ]
  }
}
```

---

## CLI version / bootstrap authority

### 端点

```bash
life-index --version
life-index version
```

### 用途

- 暴露当前已安装 package version
- 暴露程序所在检出的 git commit（与技能目录 `LAUNCHER.json` 的 `commit` 同源，可互相印证）
- 暴露当前 checkout 所携带的 `bootstrap-manifest.json`
- 供 onboarding / upgrade / repair 流程做 freshness gate 使用

### 返回值

```json
{
  "package_version": "<package-version-from-pyproject>",
  "commit": "<full-40-char-git-commit-or-null>",
  "bootstrap_manifest": {
    "repo_version": "<repo-version-from-bootstrap-manifest>",
    "onboarding_schema_version": "2.0",
    "manifest_schema": 1,
    "requires_checkout_sync": true,
    "target_ref": "main",
    "release_channel": "stable",
    "required_authority_docs": [
      "bootstrap-manifest.json",
      "CHARTER.md",
      "AGENT_ONBOARDING.md",
      "SKILL.md",
      "docs/API.md",
      "docs/ARCHITECTURE.md",
      "docs/ENTITY_GRAPH.md",
      "docs/VERSIONING.md",
      "tools/lib/AGENTS.md",
      "README.md"
    ],
    "skill_artifacts": [
      "SKILL.md",
      "references/"
    ]
  }
}
```

### 说明

- `package_version` mirrors `pyproject.toml` `[project].version`
- `commit` comes from a local `git rev-parse HEAD` in the program checkout
  (bounded timeout, no network); wheel installs or other non-checkouts report
  `null`
- `bootstrap_manifest.repo_version` mirrors `bootstrap-manifest.json`
- Formal releases require those two values to match
- `life-index health` 会在 `data.upgrade_freshness` 暴露会话可见的本地
  freshness 信号（installed/manifest mismatch、checkout vs upstream ref）。
- `life-index --version` 仍用于 authority/version 校验；`bootstrap --json`
  仍是安装、升级、repair route 的权威状态机。
- onboarding agent 不得用 `health` 替代 `bootstrap --json` / manifest
  freshness gate；health 信号只用于提醒宿主 agent 先刷新代码/playbook。

---

## Web runtime freshness fields

### `/api/health`

- `status`
- `version`
- `bootstrap_manifest`
- `runtime`

### `/api/runtime`

- `package_version`
- `bootstrap_manifest`
- `user_data_dir`
- `journals_dir`
- `life_index_data_dir_override`
- `readonly_simulation`

### 说明

- `/api/health` 与 `/api/runtime` 现在都可用于 Web onboarding / acceptance 时确认运行实例对应的 package version 与 bootstrap authority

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

## trajectory

> **Boundary SSOT.** `trajectory` owns deterministic typed observation series:
> dated field values such as weight, sleep, mood, location, or project with
> evidence paths. It does **not** own counts, buckets, denominators, lower-bound
> semantics, or claim envelopes; use `aggregate` for those. A host agent may use
> trajectory output to interpret a trend, but the interpretation belongs to the
> host agent, not this tool.

### 端点

```bash
life-index trajectory --field {weight|sleep|mood|location|project} --range YYYY-MM..YYYY-MM
python -m tools trajectory --field weight --range 2025-01..2025-12
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| field | enum | ✅ | - | 提取字段: `weight`, `sleep`, `mood`, `location`, `project` |
| range | string | ✅ | - | 月份范围 `YYYY-MM..YYYY-MM` (含起止) |

### 返回值

```json
{
  "success": true,
  "command": "trajectory",
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "trajectory",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "field": "weight",
  "range": ["2025-01", "2025-12"],
  "observations": [
    {
      "type": "weight",
      "value": 72.5,
      "time": "2025-01-15",
      "evidence_paths": ["Journals/2025/01/life-index_2025-01-15_001.md"]
    }
  ],
  "total": 1,
  "performance": {
    "files_scanned": 12,
    "total_time_ms": 15
  },
  "error": null
}
```

### 字段语义

- `observations`: 按时间升序排列的 typed observation 列表。
- `observations[].type`: 与 `--field` 一致。
- `observations[].value`: 提取值。`weight`/`sleep` 为数值; `mood`/`location`/`project` 为字符串。
- `observations[].time`: 来源日志的 `date` 字段 (YYYY-MM-DD)。
- `observations[].evidence_paths`: 指向来源日志文件的路径数组（相对 `LIFE_INDEX_DATA_DIR`）。
- `performance.files_scanned`: L2 `search` 返回并被 trajectory 处理的候选日志条目数；不是 trajectory 直接文件系统扫描计数。
- **只读语义**: 本命令不写入、不修改任何 L1 frontmatter 或 journal 文件。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E2601 | 无效 field | ask_user |
| E2602 | 无效 range 格式 | ask_user |

### 说明

- `trajectory` 是确定性的 typed-observation extractor，通过 L2 `search` CLI 子进程读取候选日志内容；不直接扫描 `Journals/**`，不直接读写 L1 文件。
- 各 field 的提取策略：
  - `weight`: frontmatter `weight_kg` + 正文 `体重: XX.X kg` / `weight XX.X kg` 模式。
  - `sleep`: frontmatter `sleep_hours` + 正文 `睡了 X 小时` / `slept X hours` 模式。
  - `mood`: frontmatter `mood` 列表 + 正文 emoji 与描述词。
  - `location`: frontmatter `location` + 正文 `在 XX` / `in/at XX` 模式。
  - `project`: frontmatter `project` + tags + 正文项目名模式。
- 默认路径无 LLM 调用，全部确定性提取。
- 支持 `LIFE_INDEX_DATA_DIR` 环境变量覆盖数据目录。

---

## ACP Env Allowlist (agent bridge)

`LIFE_INDEX_ACP_ENV_ALLOWLIST` 控制哪些父进程环境变量会被传递到 ACP 子进程中。

### 安全姿态

**零配置已知 provider key 穿透**：11 个主流 LLM provider 的标准 API key 环境变量（`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`DEEPSEEK_API_KEY`、`KIMI_API_KEY`、`GEMINI_API_KEY`、`AZURE_OPENAI_API_KEY`、`COHERE_API_KEY`、`MISTRAL_API_KEY`、`GROQ_API_KEY`、`TOGETHER_API_KEY`、`REPLICATE_API_KEY`）默认穿透到 ACP 子进程，**无需**设置 `LIFE_INDEX_ACP_ENV_ALLOWLIST`。

**Life Index 自身密钥永不外泄**：`LIFE_INDEX_LLM_API_KEY` 属于 Life Index 自身，不属于任何 runtime provider。该密钥**始终**被剥离，即使用户尝试将其放入 allowlist。ACP 运行时不应依赖 Life Index 的密钥。

**非已知 provider 凭据默认剥离**：所有凭据样式的环境变量（名称以 `_API_KEY` / `_TOKEN` 结尾，或包含 `SECRET` / `PASSWORD`）默认被剥离，除非该变量属于已知 runtime provider 集合或通过 allowlist 显式放行。

**显式 allowlist 作为 fallback**：对于不在已知 provider 集合中的新 provider key（如 `FOO_API_KEY`），可通过 `LIFE_INDEX_ACP_ENV_ALLOWLIST` 显式放行。

### 配置方式

**零配置**（推荐）：已知 provider key 自动穿透，无需任何配置。

**显式 allowlist**（新 provider 场景）：设置 `LIFE_INDEX_ACP_ENV_ALLOWLIST` 环境变量。

#### 对象格式（兼容旧版本）

```json
{"MY_VAR": "value", "ANOTHER": "other"}
```

直接指定 key-value 对，值由调用方提供。

#### 列表格式（新增）

```json
["FOO_API_KEY", "CUSTOM_VAR"]
```

每个 key 的值从当前进程环境（`os.environ`）中自动解析。若 key 在当前环境中不存在，则静默跳过。**不会在日志中输出解析后的值。**

### 行为契约

| 场景 | 结果 |
|------|------|
| 已知 provider key（如 `DEEPSEEK_API_KEY`）存在 | 默认穿透到 ACP 子进程（零配置） |
| `LIFE_INDEX_LLM_API_KEY` 存在 | **始终剥离**（即使被 allowlist） |
| 已知 provider key（如 `OPENAI_API_KEY`）从 allowlist 中排除 | 仍然穿透（已知 provider 不受 allowlist 影响） |
| 新 provider key（如 `FOO_API_KEY`）未 allowlist | 剥离（非已知 provider，无 allowlist） |
| 新 provider key（如 `FOO_API_KEY`）被 allowlist | 穿透（显式放行生效） |
| 非凭据变量（如 `CUSTOM_CONFIG`）被 allowlist | 正常传递 |
| 凭据样式变量（如 `FAKE_TOKEN`、`MY_SECRET`） | 始终剥离（除非是已知 provider 或被 allowlist） |

---

### Response: `events` 字段

所有 CLI 命令的 JSON 响应均可包含 `events` 字段（搭便车事件通知）。

| 事件类型 | 触发条件 | 严重级 |
|---------|---------|--------|
| `no_journal_streak` | 最新 fragment 文件名中的日历日期（`life-index_YYYY-MM-DD_NNN.md`，经日历校验）距今 7+ 天。新鲜度只看文件名日期，不看文件 mtime：`edit`、`fragment note`、`migrate` 或备份/恢复改动 mtime 都不会重置该事件。事件 `data` 携带 `days` 与 `last_journal_date`。**扫描不完整时绝不发出**：读不出/列不出的路径里可能藏着真正最新的日志，从不基于残缺扫描发出自信的"多少天没写"事件 | info |
| `entity_audit_due` | entity_graph.yaml 30+ 天未修改 | low |
| `entity_profiles_stale` | `Entities/index.md` 缺失或其 `source_hash` 与当前 `entity_graph.yaml` 不一致；事件给出 `life-index generate-index --entities` | info |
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
