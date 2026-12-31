# Life Index API — 写入与归档

[← 返回 API 总目录](../API.md)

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
| topic | array | ❌ | 调用方补齐 | 主题分类，取值见 [Topic 分类定义](ops-and-platform.md#topic-分类定义)；词表外的值照常保存并返回警告，见*主题词表警告*一节；LLM 提炼需显式 opt-in |
| project | string | ❌ | "" | 关联项目 |
| tags | array | ❌ | [] | 标签 |
| summary | string | ❌ | 调用方补齐 | 摘要（≤100字，**Agent生成**）；`abstract` 为向后兼容别名 |
| links | array | ❌ | [] | 相关链接 |
| related_entries | array | ❌ | [] | 关联日志相对路径（如 `Journals/2026/03/xxx.md`） |
| attachments | array | ❌ | [] | 附件列表；输入阶段支持本地路径自动检测，也支持显式对象输入；写入后以 frontmatter `attachments` 作为结构化写入唯一 SSOT（检索与读取侧另提供 `attachment_count` 统计 frontmatter 与正文原话区本地附件引用去重总数，旧正文贴图或 `--remove-attachment` 后该计数可能大于 `len(attachments)`） |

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

### 主题词表警告（`warnings`，`write` 与 `edit` 共用）

`topic` 含词表外的值（大小写不同也算，如 `Work`）时，日志照常按原样保存，返回值附加
`warnings`。没有此类值、或 `edit` 没有修改 `topic` 时，不出现 `warnings` 键；归档里
已有的词表外主题不受影响。

```json
"warnings": [
  {
    "code": "topic_not_in_vocabulary",
    "field": "topic",
    "invalid_values": ["nonsense"],
    "valid_values": ["create", "health", "learn", "life", "relation", "think", "work"],
    "message": "topic values outside the vocabulary: nonsense; ...",
    "suggested_command": "life-index edit --journal \"<journal_path>\" --set-topic \"<topic>[,<topic>]\""
  }
]
```

- 调用方从 `valid_values` 选定主题，替换 `suggested_command` 里的占位符后执行，即原地改正；
  **不要重新 `write`**。`--set-topic` 会整体替换，需要保留的主题要一并写上
- `--dry-run` 没有可改的文件，`suggested_command` 为 `null`；直接改 payload 即可
- `write --compact` 保持精简，但保留 `warnings`
- `write_outcome` 与 `needs_confirmation` 不因此改变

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
| set-topic | string | ❌ | - | 设置主题（逗号分隔，整体替换）；词表外的值见*主题词表警告*一节 |
| set-abstract | string | ❌ | - | 设置摘要 |
| set-links | string | ❌ | - | 设置外部链接（逗号分隔） |
| set-related-entries | string | ❌ | - | 设置关联日志相对路径（逗号分隔） |
| add-attachment | string（可重复） | ❌ | - | 追加本地附件：复制/归档到 `attachments/YYYY/MM/` 并追加到 frontmatter 的 `attachments`（结构化日志与原始碎片均支持，碎片原话正文与批注区逐字节不变；可读图片自动提取紧凑 EXIF）；源文件已在目标目录内则原地复用；同名冲突在 `--dry-run` 与真实写入中预测一致（可重复） |
| remove-attachment | string（可重复） | ❌ | - | 从 frontmatter 的 `attachments` 移除附件引用（结构化日志与原始碎片均支持；只改引用、绝不删除磁盘文件，也绝不改碎片正文中的行内链接；支持旧式字符串路径与字典条目的 `rel_path` / `path` / 唯一 `filename`；目标缺失或有歧义以 `E0001` 拒绝） |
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
  **`location`、`date`、`links`** 与两项增量附件操作 **`add_attachments`、
  `remove_attachments`** 可编辑（恰为 CLI 对新形态碎片暴露的 `--set-location` /
  `--set-date` / `--set-links` / `--add-attachment` / `--remove-attachment`；
  `location` 修改不要求同步 `weather`；增删附件仅改 frontmatter，碎片原话正文与
  `fragment note` 批注区逐字节不变）。**任何其他键——包括整表覆盖 `attachments`、`id`、`kind`、`notes_boundary`、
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

### 追加附件（`--add-attachment`，结构化日志与原始碎片均支持）

`--add-attachment <本地文件路径>` 可重复传入，把本地文件/PDF/图片复制归档到数据目录的
`attachments/YYYY/MM/`（目标日期取 `frontmatter_updates.date`，否则日志自身的 `date`，
否则今天，截断为 `YYYY-MM-DD`），并把处理后的附件条目（`filename` / `rel_path` /
`description` / `original_name` / `content_type` / `size` / 可读图片自动提取的紧凑
`exif` 等）追加到日志或原始碎片 frontmatter 的 `attachments`。已有 `attachments` 条目
（字符串或字典形式）按原顺序逐项原样保留，新条目追加在其后；碎片原话正文与 `fragment note`
批注区逐字节不变（`content_modified: false`）；同名文件不覆盖已有归档文件，自动加 `_001` 这类后缀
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
- 原始碎片（`kind: fragment`）支持 `--add-attachment`（仅改 frontmatter、正文原话与批注区逐字节不变），
  但仍拒绝整表覆盖 `frontmatter_updates["attachments"]`（`E0505`，`details.field` 为 `attachments`）

事务与 `--dry-run`：

- `--dry-run`：只做 `process_attachments(..., dry_run=True)` 预演，不复制任何文件、不创建
  `attachments/` 目录、不写 `.revisions/`、日志不变；返回 `attachments_processed`、
  `attachments_added`（新条目的 `rel_path` 列表）与 `changes.attachments`
- 非 dry-run：先检查日志可替换（符号链接/只读日志以 `E0200` 拒绝，发生在暂存附件之前，
  零发布、零暂存目录），再把附件字节复制进同文件系统的 `.write-stage-*` 暂存目录（可读图片
  在暂存/复用字节上做只读 EXIF 提取并写入 `attachments[].exif`，并在非空时通过顶层
  `attachment_exif` 返回）；合并 `attachments` 并用公共 reader 对写出的日志做提交前读回核验
  （不过则丢弃暂存并以 `E0202` / `not_round_trippable` 拒绝）；随后按崩溃安全顺序发布附件 →
  保存 revision → 原子替换日志，最后清理暂存目录。发布后任一步失败都会补偿删除本次已发布的附件文件
  （不留孤儿附件），日志保持原字节
- 成功返回 `success: true`、`attachments_processed`（本次新增附件数量）、
  `attachments_added`（本次新增附件的 `rel_path` 列表）、`attachment_exif`（新增图片带可读 EXIF 时）与
  `changes.attachments`（`{"old": 旧值, "new": 合并后的完整列表}`）；既有 Python API
  对结构化日志的 `frontmatter_updates["attachments"]` 路径保持兼容

### 移除附件引用（`--remove-attachment`，结构化日志与原始碎片均支持）

`--remove-attachment <引用>` 可重复传入，仅从日志或原始碎片 frontmatter 的 `attachments`
移除匹配条目，**只改引用，绝不删除或修改磁盘上的附件文件，也绝不改写碎片原文正文中的行内链接**；其余条目按原顺序逐项保留，
若全部移除则保留为空列表（`attachments: []`）。匹配支持：

- 旧式字符串条目（如 `attachments/2026/03/foo.png`）与字典条目的 `rel_path` / `path`
  （路径分隔符、`..` 前缀归一化后比较，`../../../attachments/...` 与
  `attachments/...` 等价）
- 字典条目的精确 `filename`（仅当唯一命中一条路径时；同一 filename 对应多个不同路径即
  视为有歧义）

失败一律 fail-closed（日志字节不变、零 `.revisions/`、零附件磁盘变更）：

- `remove_attachments` 必须是至少一项的非空单行字符串列表；空列表、空/纯空白字符串、
  多行字符串以 `E0001`（`INVALID_INPUT`，`details.field` 为 `remove_attachments`）拒绝
- 任一目标匹配 0 条现有条目（含仅出现在正文行内而不在 frontmatter `attachments` 的链接），
  或匹配到多个不同存储路径（有歧义）时，整次请求以
  `E0001`（`details.field` 为 `remove_attachments`）拒绝并保持文件原样
- 原始碎片（`kind: fragment`）支持 `--remove-attachment`（仅改 frontmatter、正文原话与批注区逐字节不变），
  但仍拒绝整表覆盖 `frontmatter_updates["attachments"]`（`E0505`，`details.field` 为 `attachments`）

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
- 匹配的碎片已被 `journal delete` 删除：迟到的重试不会把它写回来。正文相同时返回成功，
  `deduplicated: true`、`deleted: true`（`--compact` 同样携带），`rel_path` 是它原来的
  路径，不写任何文件，也不报未应用附件；正文不同仍是 E0206。未删除的匹配优先。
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
  碎片数）；`backlog_pending_count` 为严格早于昨天的全部待写天数，
  `backlog_pending_dates` 为其中降序前 20 条预览；`stale_dates` 为全部过期
  整理稿日期（降序）；`recently_touched` 为 `pending ∪ stale` 中、在
  `[锚定日−1, 锚定日]` 墙钟日历窗内有原始碎片录入（`ingested_at`）或更正
  批注（`noted_at`）的日期列表（严格排除晚于锚定日的活动，每项含
  `{date, status: "pending"|"stale", latest_activity_date}`，按 `date` 降序）；
  `ingested_today_count` 为全库原始碎片中在锚定日当天录入或批注的条目数
  （无论归属日期或是否已整理）；`scan_complete: false` 时如实给出
  `scan_problems` / `unreadable_paths`，绝不把读不到的日期当作空日期。
  `digest pending` 自身的 `pending[]` 与 `stale[]` 也相应附带只读
  `latest_ingested_date` / `latest_activity_date` 字段。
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
life-index digest list [--limit N] [--offset M] [--date-from YYYY-MM-DD] [--date-to YYYY-MM-DD]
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

七个子命令都只在 stdout 打印**一个** JSON 对象并以 `0`（成功）/`1`（拒绝）退出；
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

`--dry-run`（物理只读预览）：跳过 `ensure_dirs()` 与文件锁，按上述顺序跑完 `expected_sha256` 前置条件、语法、条目完整性、`withdrawn` 对账、来源引用核验与渲染自检，零写盘、零建目录、不写 `.revisions/`；验证通过时返回 `dry_run: true`、`write_outcome: "preview"`、预测 `file_sha256`、`previous_sha256` 与结构化 `diff`（`added` / `changed` / `withdrawn` 明细，重放时 `deduplicated: true` 且 `diff` 三项为空数组）。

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
- `digest.deleted_related_entries` — 其中已被用户删除、当前打不开的条目（见 `journal delete`）。
- `backlinked_by` / `backlinked_by_items` / `backlinked_by_scope` / `relation_index_status` — 严格只读查询 `entry_relations` 得到的当前现役反链来源列表（`backlinked_by_scope: "current_live_sources"`，含日志与日整理稿）；`backlinked_by_items` 与 `backlinked_by` 严格同序、同基数、同三态，每项固定 4 字段 `{rel_path, display_label, date, entry_kind}`（摘要反链来源仅从文件名派生 `entry_kind: "digest"` 与 `date`、`display_label: null`，绝不入 `metadata_cache`）。当关系索引不存在或不可读时两者均为 `null` 并返回 `relation_index_status: "missing" | "unavailable"`，绝不创建目录或数据库。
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

### `digest list`

严格物理只读分页列出已收录的现役日整理稿（不加锁、不建目录、不碰 SQLite / FTS5 / `metadata_cache`，直接复用 `scan_digest_admission()` 扫描 `Journals/YYYY/MM/digest_YYYY-MM-DD.md`）。

- 参数：`--limit N`（默认 `20`，范围 `1..200`）、`--offset M`（默认 `0`，`>= 0`）、可选闭区间 `--date-from YYYY-MM-DD` / `--date-to YYYY-MM-DD`（非法日期、越界参数或 `date_from > date_to` 返回 `E0001` 并以退出码 `1` 拒绝）。
- 排序与分页：按 `date` 降序（同日按 `rel_path` 升序）；先按日期过滤并计算 `total`，再切 `offset`/`limit` 并给出 `has_more`。
- 每项紧凑卡片字段：`{digest_id, rel_path, date, display_label, excerpt, abstract}`，顶层附带 `scan: {complete, skipped, unreadable_paths}`。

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

## journal

### 端点

```bash
life-index journal get --path <rel-path>
life-index journal get --id <journal-id>
life-index journal batch-get --path <rel-path> [--path <rel-path> ...]
life-index journal list --recent [--limit <n>] [--offset <n>]
life-index journal list --deleted [--limit <n>] [--offset <n>]
life-index journal delete --path <rel-path> --dry-run
life-index journal delete --path <rel-path> --apply --expected-sha256 <hex>
life-index journal restore --path <rel-path> (--dry-run | --apply)
python -m tools journal get --path <rel-path>
python -m tools journal batch-get --path <rel-path> --path <rel-path>
python -m tools journal list --recent
```

`journal` 是面向 GUI / 高级模块消费者的条目读取、删除与恢复契约。`get` / `batch-get` /
`list` 以及所有 `--dry-run` 只读，不修改 `Journals/`、索引、附件或 entity graph；
只有 `delete --apply` 与 `restore --apply` 会移动文件，见下方*删除与恢复*。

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

#### `journal list`

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--recent` | flag | 与 `--deleted` 二选一 | - | 按日期 + 序号倒序返回真实 journal 文件 |
| `--deleted` | flag | 与 `--recent` 二选一 | - | 返回已删除、可恢复的条目，最近删除的在前 |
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
| `data.display_label` | string | 与 `journal list` 同口径的轻量可读展示标签（优先规范化标题，无标题时取正文首句摘录）；`journal get` 与 `batch-get` 均返回，绝不修改 `content` 原文 |
| `data.backlinked_by` | string[] \| null | 严格只读反链来源列表；索引缺失/不可读时为 `null` |
| `data.backlinked_by_items` | object[] \| null | 仅单条 `journal get` 返回（`batch-get` 严格不含该字段以防 50×N 载荷膨胀）；与 `backlinked_by` 严格同序、同基数、同三态，每项固定 4 字段 `{rel_path, display_label, date, entry_kind}`（摘要反链来源 `entry_kind: "digest"`、`display_label: null`，绝不触碰 `metadata_cache`） |
| `data.metadata` | object | frontmatter 解析结果 |
| `data.content` | string | journal 正文，不含 frontmatter；带碎片更正 note 的文件这里始终是**原文**（note 区被剥离） |
| `data.notes` | array | 碎片更正 note 列表（additive），每项 `id` / `noted_at` / `by` / `text` / `based_on`；无 note 的文件为空数组。语法见 `docs/ARCHITECTURE.md` 的*碎片更正 note 存储形态*；其 `notes_boundary` 是 note 机制的内部 frontmatter 键，只有 `fragment note` 写它，任何命令都不接受它作为输入（`write` 以 `E0001` 拒绝并点名该字段） |
| `data.notes_malformed` | boolean | 仅在 note 区损坏时出现（additive，为 true）：`content` 仍是原文，`notes` 只含损坏点之前成功解析的 note |
| `data.deleted_related_entries` | string[] | `related_entries` 中已被用户删除的条目（additive）；链接本身保留在文件里，条目恢复后自动离开此列表 |
| `data.attachments` | array | 从 frontmatter `attachments` 规范化后的附件元数据 |
| `data.attachment_count` | int | 与 `search` 同源的唯一本地归档附件引用总数（frontmatter `attachments` 与原话区正文局部附件引用去重，排除外链与 note 区；不改 `attachments[]` 语义） |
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

### 删除与恢复

`journal delete` 一次处理一篇日志或碎片（不含整理稿）。**不抹掉任何内容**：条目和只有它
在用的附件被移到数据目录的 `.trash/maintenance/deleted-entries/`，保持原相对路径；
`journal restore` 把它们逐字节移回。`backup --full` 会带上这个位置。是否该删由用户决定，
命令只报告影响并执行。

- **先看后删**：`--dry-run` 零写入，返回下表字段；`--apply` 必须带它给出的
  `file_sha256`。条目在此期间有任何改动即以 `JOURNAL_CONTENT_CHANGED` 拒绝。
- **附件**：只有该条目在用的附件随它移走（`attachments.moves`）；留在原处的列在
  `attachments.kept`，`reason` 为 `shared`（`used_by` 点名谁在用）、`missing`、
  `not_a_regular_file`、`scan_incomplete`（有文件读不出，无法证明没人用）或 `busy`
  （执行时没能移动）。恢复时按条目自己的引用取回附件。
- **关联它的日志与整理稿**：内容一律不改，`referenced_by` 只是告知。之后读取它们时，
  `deleted_related_entries` 标明哪些链接指向已删除的条目；`verify` 不把这类链接当作问题；
  整理稿引用的碎片按既有规则显示为缺失。条目恢复后这些自动复原。
- **编号不重用**：删除过的序号与附件文件名一直被占用，旧链接不会指到另一篇。
- **索引**：删除或恢复后立即更新。更新失败不影响已完成的移动：`success` 仍为 `true`，
  由 `index_status: "degraded"` 与 `side_effects[]` 单独报告，运行 `life-index index` 修复。
- **重复删除**：以 `JOURNAL_ALREADY_DELETED` 告知，`details` 带 `deleted_at` 与
  `restore_command`；对已删除的路径执行 `journal get` 仍是 `JOURNAL_NOT_FOUND`，
  但 `details.deleted` 为 `true`。

`delete` 的 `data` 字段：

| 字段 | 说明 |
|------|------|
| `rel_path` / `id` / `title` / `display_label` / `date` / `entry_kind` | 供用户辨认是哪一篇 |
| `file_sha256` | 传给 `--expected-sha256` |
| `attachments.moves` / `attachments.kept` | 见上 |
| `referenced_by` | 提到它的日志、碎片、整理稿与常设文件：`{rel_path, entry_kind}`，常设文件为 `"document"` |
| `unreadable_paths` | 查找引用时没读出来的路径；非空表示 `referenced_by` 可能不全 |
| `recoverable` / `restore_command` | 可恢复，以及恢复用的命令 |
| `dry_run` / `applied` | 本次是否真的执行 |
| `deleted_at` / `write_outcome` / `index_status` / `side_effects_status` / `side_effects` | 仅 `--apply` |

`restore` 返回同样的辨认字段，外加 `attachments`（移回的附件路径）与
`missing_attachments`（条目引用、但两处都找不到的附件）；恢复前检查全部目标，绝不覆盖
现有文件。`list --deleted` 的条目与 `list --recent` 同形，多一个 `deleted_at`，
`sort` 为 `"deleted_at_desc"`。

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
| `JOURNAL_KIND_UNSUPPORTED` | `delete` / `restore` 的目标是整理稿 |
| `JOURNAL_CONTENT_CHANGED` | 条目与预览时不同，未删除；重新 `--dry-run` |
| `JOURNAL_ALREADY_DELETED` | 条目此前已删除；`details` 带 `deleted_at` 与 `restore_command` |
| `JOURNAL_FILE_BUSY` | 文件被其他程序占用或不可写，条目未移动 |
| `JOURNAL_LOCK_TIMEOUT` | 另一项写入正在进行；稍后重试 |
| `JOURNAL_NOT_DELETED` | `restore` 的条目本来就在原处 |
| `JOURNAL_RESTORE_TARGET_EXISTS` | 条目的附件路径上已有另一个不同的文件，未移动任何文件；`details.attachment` 点名 |
| `JOURNAL_DELETE_FAILED` / `JOURNAL_RESTORE_FAILED` | 其他文件系统错误，或归档记录与文件不符；条目未移动 |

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

## steward

字段与错误码以命令自己的 `--help` 为准（`life-index steward show --help` /
`life-index steward write --help`，随程序同一版本下发）；本节是对同一契约的
展开说明。

### 端点

```bash
life-index steward show
life-index steward write --data '<json>' [--dry-run]
life-index steward write --data-file <path> [--dry-run]
life-index steward write --data -            # JSON on stdin
life-index steward write --data @file        # '@' 前缀，与 fragment 相同的加载器
python -m tools steward show
```

`alfred.md` 是一份**用户拥有的常设文档**（数据目录根，C8）：五段固定结构
（`persona` / `about` / `watch` / `rules` / `open`），装着人格设定、长期背景、要
留意的事、长期吩咐与未完事项。用户拥有内容并可以手改；工具守护**形状与引用**，
从不评判内容、从不修复、从不替用户解释它。存储形态与条目行语法只由
`docs/ARCHITECTURE.md` §4.13 描述，本节只写命令契约；宿主 agent 的使用手册是
[STEWARD_PLAYBOOK.md](../../references/STEWARD_PLAYBOOK.md)。

两个命令都只在 stdout 打印**一个** JSON 对象并以 `0`（成功）/`1`（拒绝）退出；
envelope 都带 `schema_version: "m16.steward.v1"`。控制台编码无法表示输出时
（例如 Windows 的 GBK 无法表示 `⤷` 或中文），JSON 以 `ensure_ascii=True` 重新
序列化，stdout 因此始终可直接解析。`--data -` 读 stdin **字节**并按 UTF-8 解码，
不是合法 UTF-8 时以 `E0001` 拒绝，绝不按控制台代码页猜。

`show` 是**只读**命令：不取锁、不写文件、不创建任何目录——文件缺失是正常的
首写前状态，`show` 如实报告 `exists: false`，什么都不创建。

会话开头运行 `life-index steward show --view session`。此视图仅读取当前文档，
返回 persona、精简条目、当前 `file_sha256`（缺失时为 `null`，供 O(1) 变更校验而不受 `current_time` 影响）、手写行及结构问题（仍省略全文 `text` 与历史 `revisions`）。写入前运行默认的完整 `steward show`，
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

`--dry-run`（物理只读预览）：跳过 `ensure_dirs()` 与文件锁，按上述顺序跑完 `expected_sha256` 前置条件、语法、条目完整性、`withdrawn` 对账、来源引用核验与渲染自检，零写盘、零建目录、不写 `.revisions/`；验证通过时返回 `dry_run: true`、`write_outcome: "preview"`、预测 `file_sha256`、`previous_sha256` 与结构化 `diff`（`added` / `changed` / `withdrawn` 明细，重放时 `deduplicated: true` 且 `diff` 三项为空数组）。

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
响应版本为 `m16.user_profile.v1`。会话开头用 session：返回当前时间、路径、修订与写入时间、`file_sha256`（缺失时为 `null`）、
条目总数、long、long_reference、结构状态、problems、bare_lines 以及精简条目
（id、section、text、date、source_kind，指针另有 target_id）。它跳过碎片与旧版扫描。
两种视图都从 entity_graph.yaml 读取 self_entity_id 并给出 entity_graph_hint；
缺失、旧格式或读不出的图返回 null。实体关系可通过 `life-index entity profile` 查询。

`life-index user-profile write (--data DATA | --data-file DATA_FILE) [--dry-run]` 使用与 steward 相同的整档替换与 `--dry-run` 预览契约。
写入前用默认 full show 读取 text、file_sha256。提交 text、expected_sha256
（首写 null，否则用 file_sha256）与 withdrawn（精确列出删除的 id）。四段依次为
identity、preferences、wellbeing、focus。每条文本后插入日期槽，再接碎片引用、
inferred、指针或 hand 来源（存储语法见 ARCHITECTURE §4.1）。新条目、移动或改动条目
必须用 `-` 请求工具盖本地当天日期，具体日期仅可原样回传，否则 E1002，原因 date_must_be_pending。
以 `-` 回传既有条目可刷新日期；采用手写行用新 id、`-` 和 hand。写入不读取实体图或管家档案。
手工修改的合法日期按原样读取，非法日期列入 problems。超过 80 个条目与手写行仅提示 long。
画像及其 .revisions/user_profile.rev* 旧版参与备份和清单恢复。
