# Life Index GUI 2.0 集成契约（GUI 2.0 Integration Contract）

> **本文档职责**：面向独立 GUI 2.0 客户端仓库的工程交接契约。GUI 是
> Life Index CLI 的 **L4 消费者**（`CHARTER.md §1.3` / `§1.4` / `§2.1`）：GUI 只做呈现，
> 不做规划、推理或编排；一切数据访问必须经 CLI 的稳定 JSON 契约。
> **契约钉死（test-pinned）**：本契约的每条可执行声明都由
> [tests/contract/test_gui_2_0_integration_contract.py](../tests/contract/test_gui_2_0_integration_contract.py)
> 在真实 CLI 上端到端验证；命令、参数、schema 版本、字段名或错误码漂移时该测试失败。
> **交叉引用**：[API.md](./API.md)（命令语义与错误码 SSOT）、
> [ARCHITECTURE.md](./ARCHITECTURE.md)（实现架构）、[CHARTER.md](../CHARTER.md)（宪法不变量）。

---

## 1. 架构边界与启动版本握手

### 1.1 数据边界（L4 → L2 调用，绝不直写）

GUI 进程对 Life Index 数据目录只拥有**经 CLI 的间接访问**。以下路径 GUI 一律不得
直接创建、写入、移动或删除（它们要么是用户数据真相源，要么是 CLI 拥有的派生态）：

| 路径 | 归属 | GUI 访问方式 |
|---|---|---|
| `Journals/` | 用户数据真相源 | `fragment add` / `write` / `edit`（写）、`journal delete` / `journal restore`（删除与恢复）、`journal get` / `digest show` / `search`（读） |
| `attachments/` | 用户数据真相源 | `fragment add` 的 `attachments[].source_path`、`edit --add-attachment` / `--remove-attachment`（入账与移除引用，结构化日志与原始碎片均支持）、`attachment media` / `--info` / `--export`（读） |
| `entity_graph.yaml` | 用户数据真相源 | `entity` 命令族 |
| `.index/`（SQLite 派生态） | CLI 拥有 | 由 CLI 在写入热路径自动刷新；GUI 只经 `search` / `journal get` 读取投影 |
| `.life-index/index-b/`（Index B 派生态） | CLI 拥有 | 由 CLI 写入热路径自动刷新；GUI 只经 `index-tree` / `journal list` 读取投影 |

### 1.2 启动检查：版本握手

GUI 启动时、发起任何数据访问之前，依次运行两条只读命令：

```bash
life-index version --json
life-index health --json
```

`version` 输出（顶层字段）：

```json
{
  "package_version": "2.0.0",
  "commit": "<git commit 或空>",
  "bootstrap_manifest": {
    "repo_version": "2.0.0",
    "onboarding_schema_version": "2.0",
    "manifest_schema": 1
  }
}
```

**两个版本号语义不同，GUI 必须分开解读**：

- **产品版本**：`package_version` 与 `bootstrap_manifest.repo_version`（门禁保证两者一致）。
  这是 CLI 本身的发布版本。GUI 2.0 要求 `repo_version >= 2.0.0`（语义化版本比较）。
- **`bootstrap_manifest.onboarding_schema_version`**：**onboarding 流程的 schema 版本**
  （当前 `"2.0"`），描述 bootstrap/onboarding 产物结构，**不是 CLI 的发布版本号**。
  不得拿它做产品版本比较。

`health` 输出 `schema_version` 为 `m16.health.v0` 的信封：`success: true`，
`data.status` 为 `healthy` / `degraded` / `unhealthy`。空数据目录不是错误
（`data_directory` 检查为 `info`，首次写入时自动创建）；GUI 应把 `data.checks[]`
里带 `suggested_command` 的告警呈现为可点击的维护动作，而不是启动失败。

### 1.3 Reader-first 守门（fail closed）

GUI 在**读取**任何数据前先判定已安装 CLI 是否具备所需能力；能力不足时**拒绝继续**，
展示可执行的 CLI 升级指引。动机：

- JSON 输出按 additive-only 演进（`docs/API.md` v1.1.1 可观测性契约），新 CLI 会新增
  字段——GUI 必须容忍未知字段（`unexpected_fields` 场景），而不是拒绝整份响应；
- 反向更危险：旧 CLI 读到新结构的数据会**拒绝读取**。典型如 day digest 文件不是
  可读的 day digest 时，`digest show` / `digest write` 以 **`E0905`**（`fail`）拒绝，
  绝不自动修复；同样地，旧 CLI 没有 `attachment media` / `attachment inspect` 子命令、
  读不到 `related_entries` 或缺失 `brief` 能力。GUI 的正确动作是升级横幅 + 停止，
  而不是带着旧二进制继续跑。

能力判定以响应信封的 `schema_version` 为准（读路径全部携带）：

| 能力 | 判定 | schema 版本 |
|---|---|---|
| 阅读条目 | `journal get` / `journal list` 成功信封 | `m16.journal.v1` |
| 日摘要 | `digest show` 成功信封 | `m16.digest.v1` |
| 面板速览 | `brief` 成功信封 | `brief.v1` |
| 媒体派生 | `attachment media` 成功信封 | `m17.attachment-media.v1` |
| EXIF 探针 | `attachment inspect` 成功信封 | `m18.attachment-inspect.v1`（批量 `m18.attachment-inspect-batch.v1`） |
| 附件元数据/导出 | `attachment --info` / `--export` 成功信封 | `m16.attachment.v0` |

写路径（`fragment add`）信封不带 `schema_version`；其能力以第 3 节列出的
`dedupe_check` / `unapplied_attachments` 字段存在性判定。

---

## 2. 移动端速记与无损照片上传（`fragment add`）

### 2.1 调用形态

```bash
life-index fragment add --data-file capture.json --compact --json
```

- **必须用 `--data-file <utf8-no-bom.json>`** 传 UTF-8 JSON 文件（GUI 先把 payload
  写成无 BOM 的 UTF-8 临时文件）。不要依赖未做编码防护的 Windows PowerShell 管道
  stdin——管道文本流按控制台代码页解码会把中文存成乱码；CLI 自己的 stdin 路径
  只在保证 UTF-8 管道时使用（`--data -`）。
- 热路径**总是带 `--compact --json`**：健康提交返回精简确认信封；任何错误或降级
  自动展开为完整诊断信封（见 3.4），批量采集可以放心每次都带。
- 成功退出码 0，失败 1；每次调用恰好在 stdout 输出一个 JSON 对象。

### 2.2 payload 字段（移动端速记必需项）

| 字段 | 类型 | GUI 契约 |
|---|---|---|
| `text` | string，必填 | 用户原话；LF 结尾、边界空白去除，其余原样存储 |
| `expressed_at` | string，GUI 必填 | ISO 8601 **带显式 UTC 偏移**，取手机当时的实时时区偏移，如 `2026-09-06T13:28:45+08:00`。CLI 缺省会用服务器时区的“现在”，那不是用户说话的时刻 |
| `date` | string，GUI 必填 | 显式归档日历日 `YYYY-MM-DD`；决定 `Journals/YYYY/MM/` 与 `attachments/YYYY/MM/` 的归档目录。补录历史消息时必须传，否则归到 `expressed_at` 的墙钟日 |
| `place` | object，可选 | **说话/拍摄地**的手机实时坐标：`{"lat": <number>, "lon": <number>, "from": "device", "observed_at": "<带偏移的 date-time>"}`。`from` 取值 `device` / `stated` / `carried`；`lat` ∈ [-90,90]，`lon` ∈ [-180,180] |
| `source` | object，可选 | `{"channel": "wechat", "message_id": "<消息唯一 id>"}`；两者同时给出才启用去重（第 3 节） |
| `attachments` | array，可选 | `[{"source_path": "<本地文件绝对路径>", "description": "<可选图注>"}]`；`source_url` 会被拒绝（CLI 绝不联网） |
| `occurred` / `location` / `weather` / `reply_to` | 可选 | 语义见 [capture-and-archive](./api/capture-and-archive.md) |

### 2.3 严格出处分离：`place` 与照片 EXIF 是两个独立事实

- **`place`** 只放手机实时坐标（用户说话/拍摄那一刻设备所在位置，`from: "device"`）。
- **每张照片自己的 EXIF GPS 与拍摄时间**由 CLI 在 `fragment add` 时**自动提取**并独立
  存入该附件的 frontmatter `attachments[].exif`（紧凑事实：`capture_time`、
  `gps{lat, lon, altitude?}`、`camera`；只有 EXIF 可读且含拍摄时间或 GPS 时才产生）。
  照片 GPS **绝不**提升为条目的 `place` / `location`，`place` 也绝不覆盖照片 EXIF。
- 归档后可随时只读复探：`life-index attachment inspect "<path>" --json`
  （`m18.attachment-inspect.v1`，返回 `data.file` / `data.image` / `data.exif` 完整事实；
  支持归档引用、本地文件、目录批量 `m18.attachment-inspect-batch.v1`）。探针从不写盘。

### 2.4 无损照片上传时序（GUI 负责的暂存生命周期）

1. GUI 把照片原始字节（JPG/PNG/HEIC/HEIF，**不做任何转码/压缩**）写入自己的临时上传文件；
2. payload 传 `attachments: [{"source_path": "<临时文件绝对路径>", "description": "..."}]`；
3. CLI 提交成功后字节**原样**归档到 `attachments/YYYY/MM/`（响应 `attachments[]` 给出归档
   `rel_path`，顶层 `attachment_exif[]` 给出 `{rel_path, exif}` 摘要）；
4. **仅在收到 `success: true` 后**，GUI 才删除自己的临时上传文件；失败（退出码 1）时
   保留临时文件并把错误信封呈现给用户，允许修复后重试。

`fragment add` 的错误码（`error.code`）：`E0001`（payload 非 JSON/非 UTF-8/字段错误，
`details` 点名字段）、`E0100`（payload 文件不存在）、`E0205`（附件无法入账；未提交任何
内容）、`E0206`（同 channel+message_id 已存不同正文）、`E0207`（create-only 发布冲突；
重试即可，未覆盖任何文件）、`E0200`（文件系统写入失败）、`E0005`（日志锁超时）。

---

## 3. 幂等重试与零丢照片契约

移动网络下重试是常态。**重试必须复用与原请求完全相同的
`source.channel` + `source.message_id` 与归档 `date`**——去重的窗口按归档日的当月及
相邻两个月扫描，键是 `source.channel + source.message_id`，正文比对以已存文件为准。
换 `message_id` 等于放弃幂等性，会产生重复条目。

### 3.1 `deduplicated: true`（幂等重放）

同键同文重试返回 `success: true`、`deduplicated: true`，`id` / `rel_path` / `date` 是
**已存碎片**的值，`side_effects` 中 `journal_commit` 为 `skipped`（未写任何内容）。
GUI 应把它当作“已入账”确认，而不是错误。若响应另带 `deleted: true`，说明这条碎片已被
用户删除，重试没有把它写回；GUI 应清掉待发队列里的这一条，不再重试。

### 3.2 `unapplied_attachments_count > 0` + `unapplied_attachments[]`（零丢照片）

同键同文但带了**新的/不同的**附件字节重试时：去重**绝不改写已存碎片**，同时 CLI
绝不静默丢弃这些照片——响应携带：

- `unapplied_attachments_count`（未应用的来件附件数）；
- `unapplied_attachments[]`（未应用附件的来件 `source_path` 列表；按已存归档字节的
  SHA-256 判定，一个恰好同名的不同文件会被如实上报）；
- `dedupe_warning`（人读说明：已去重，来件附件未加入已存碎片）。

**GUI 不得静默丢弃这些照片**：必须呈现后续动作（把照片补挂到已存条目，或以新的
`message_id` 发一条带照片的新碎片）。`success` 仍为 `true`（文字部分已幂等入账）。

### 3.3 `dedupe_check` 三态

| 值 | 含义 | GUI 解读 |
|---|---|---|
| `"complete"` | 去重窗口内全部可读，比对结论完备 | 正常信任 |
| `"incomplete"` | 窗口内有文件读不出（`dedupe_unreadable_count` 给出数量），无法证明“无重复” | `success: true` 只表示“已写入且未发现重复”；必须把“扫描不完整”的告警一并呈现 |
| `"not_requested"` | 未提供 `source.channel`/`message_id`，去重未启用 | 无幂等保护；GUI 对移动端采集必须总是提供 `source` |

### 3.4 `--compact` 自动展开规则

`--compact` 只在**全部健康**时输出精简信封（`success` / `id` / `rel_path` / `date` /
`expressed_at` / `ingested_at` / `deduplicated` / `write_outcome` / `index_status` /
`stored_text`（原样回显存储正文）/ `attachments` / `attachment_exif`（非空时））。
出现下列任一情况自动展开为完整诊断信封（含 `side_effects`、恢复指引），绝不掩盖：

1. 任何错误（`success: false`）；
2. 降级写入（`write_outcome != "success"`，如 `success_degraded`）；
3. `dedupe_check == "incomplete"`；
4. `unapplied_attachments_count > 0`。

同键不同文的冲突以 `E0206` 拒绝（`details.existing` 给出已存条目）；GUI 的动作是
复用已存碎片或改用新的 `message_id`，绝不重试同一 payload。

---

## 4. 杂志式阅读、日摘要与逻辑反链

### 4.1 `entry_kind` 路由

列表与检索结果的条目携带 `entry_kind`（`"fragment"` / `"journal"` / `"digest"` /
`"derived_index"`）。GUI 按下表路由打开详情：

| `entry_kind` | 打开命令 |
|---|---|
| `"fragment"` / `"journal"` | `life-index journal get --path <rel_path> --json` 或 `journal get --id <32-hex id> --json`；批量 `journal batch-get --path ... --id ...`（单次最多 50 条，`max_items` 给出上限） |
| `"digest"` | `life-index digest show --date YYYY-MM-DD --json`（或 `--id <digest id> [--revision N]`） |

`journal get` 对 digest/派生索引路径返回 `JOURNAL_PATH_INVALID`（零泄漏：绝不把摘要
正文当条目原话返回）。`journal get` / `batch-get` 条目字段：`id`、`rel_path`、
`entry_kind`、`metadata`（存储的 frontmatter 原文事实，含 `place`、`attachments[].exif`）、
`related_entries`、`content`、`notes`、`attachments`、`word_count`、`backlinked_by`、
`relation_index_status`。`journal list --recent --limit N --offset M --json` 返回
`total_matches` / `total_found` / `has_more` / `sort: "date_desc"`。

### 4.2 `backlinked_by` 三态 UI 契约（严格只读，零建库）

`journal get` / `batch-get` 的反链查询是**严格只读**的（SQLite `mode=ro`）——查询
**从不创建** `.index/metadata_cache.db` 或任何表。GUI 不得自己实现反链查询，也不得
为了“让反链可用”而触发建库；三态渲染如下：

| 响应形态 | 含义 | UI 行为 |
|---|---|---|
| `backlinked_by: null` 且 `relation_index_status` 为 `"missing"` / `"unavailable"` | 关系索引尚未建立（或不可读） | 显示“关系索引尚未建立”，附 CTA：`life-index index` |
| `backlinked_by: []`（`relation_index_status: "ok"`） | 已建索引，0 条入链 | 渲染“暂无反链” |
| `backlinked_by: [<rel_path>, ...]` 非空 | 有入链 | 渲染可点击反链，按 `entry_kind` 路由（`digest_YYYY-MM-DD.md` → `digest show`；`life-index_*.md` → `journal get`） |

### 4.3 摘要的结构关联：`digest write` 三态 `related_entries` 与 `digest link` 乐观并发

`digest write` payload 的 `related_entries` 是三态的：

| 传法 | 语义 |
|---|---|
| 键省略 | 重写时**保留**已存摘要的既有链接 |
| 非空列表 | **替换**为该列表 |
| `[]` | **显式清空** |

`digest link` 是对已存摘要 `related_entries` 的元数据-only 编辑（正文与快照不变）。
两个入口都拒绝把**当天已被摘要覆盖的原始碎片**设为关联目标（`E0001`，避免同一文件
被双重计数）；指向其他日期的条目不受此限：

```bash
life-index digest link --date 2026-03-07 --add <rel_path> --expected-revision 2 --expected-file-sha256 <sha>
```

- `--add` 目标必须是磁盘上存在的规范活条目；当天已被摘要覆盖的原始碎片不可自链
  （`E0001`）；`--remove` 不做校验（坏链/历史链接可清理）。
- 乐观并发：`--expected-revision` / `--expected-file-sha256` 与已存摘要不符时以
  **`E0903`** 拒绝且不写任何内容；GUI 的动作是重新 `digest show` 取最新值再试。
- 成功响应携带 `added` / `removed` / `related_entries`（最终列表）与
  `revision_change_kind`（`"relation_only"` 真实更新；`"none"` 幂等无操作）。

### 4.4 快速面板与发现端点

| 端点 | 用途 | 关键字段 |
|---|---|---|
| `life-index brief --view session [--json]` / `--view day [--date YYYY-MM-DD] --json` | 面板速览；`brief.v1`，**纯只读事实**（无调度/节奏策略字段） | `calendar`、`standing_ages`、`digest_status`、`recent_7_days`、`archive_activity`、`on_this_day`；`recent_7_days` / `archive_activity` / `digest_status` 各自携带 `scan_complete`（`false` = 该节答案不完整，`unreadable_paths` 点名） |
| `life-index search [--query "<词>"] [--has-attachments] --compact --json` | 关键词与附件确定性检索的紧凑单数组投影（每项含 `attachment_count`；`--has-attachments` 支持不带 `--query` 枚举全部带附件条目；MCP 通道 `has_attachments: true \| null` 同源） | `compact: true`、`attachment_count`；完整投影与排序见 [retrieval-and-navigation](./api/retrieval-and-navigation.md) |
| `life-index journal list --recent --limit N --offset M --json` | 最近条目分页 | `items[]`（含 `entry_kind` / `display_label` / `attachment_count`）、`total_matches`、`has_more` |
| `life-index index-tree discover [--facet ...] --json` / `index-tree navigate [--filter FACET=VALUE ...] --json` | Index B 确定性导航：取值菜单 / 结构化过滤 | 时间范围 `--from YYYY-MM` / `--to YYYY-MM` |

### 4.5 两投影模型与 legacy Markdown 的边界

写热路径（`fragment add` / `write` / `edit` / `digest write` / `link`）**自动刷新**
两个派生投影：SQLite `.index/`（FTS + metadata cache + 关系表）与 Index B
`.life-index/index-b/`。GUI 永不需要触发“先建索引再读”。legacy Markdown 索引
（`INDEX.md`、`index_YYYY-MM.md`、`by-topic/`）是 `life-index generate-index` 的
**按需产物**，GUI 不读取、不依赖、不生成它们。

### 4.6 删除与恢复一篇日志或碎片

```bash
life-index journal delete --path <rel_path> --dry-run --json
life-index journal delete --path <rel_path> --apply --expected-sha256 <file_sha256> --json
life-index journal restore --path <rel_path> --apply --json
life-index journal list --deleted --limit N --offset M --json
```

- 时序：先 `--dry-run`，把标题、日期、随走与留下的附件、`referenced_by` 展示给用户；用户
  确认后带上同一次返回的 `file_sha256` 执行。整理稿没有删除入口。
- 删除可恢复；关联它的日志与摘要不被改写，读取时由 `deleted_related_entries` 标明，GUI 把
  这些链接显示为“已删除”而不是坏链。
- `JOURNAL_CONTENT_CHANGED`：重新预览再请用户确认，不得自动重试；`JOURNAL_ALREADY_DELETED`：
  按已完成处理；`JOURNAL_FILE_BUSY` / `JOURNAL_LOCK_TIMEOUT`：条目没动，可稍后重试。
- `index_status: "degraded"` 时条目**已经删除**，只提示索引待修复（`life-index index`）。
- 能力判定：`life-index journal --help` 的子命令中有 `delete`；没有时不显示删除入口。

字段与错误码全表见 [capture-and-archive](./api/capture-and-archive.md) 的*删除与恢复*。

### 4.7 给既有日志或原始碎片增删附件（`edit --add-attachment` / `--remove-attachment`）

```bash
life-index edit --journal <rel_path> --add-attachment <local_file_path> [--dry-run] --json
life-index edit --journal <rel_path> --remove-attachment <attachment_ref_or_filename> [--dry-run] --json
```

- **同时适用于结构化日志（`entry_kind == "journal"`）与原始碎片（`entry_kind == "fragment"`）**：
  碎片原话正文与 `fragment note` 批注区**逐字节不可变**（`content_modified: false`）；
  `--append-content` / `--replace-content`、解释性字段、`weather` 与整表覆盖 `attachments`
  在原始碎片上仍以 `E0505` 拒绝。
- `--add-attachment` 可重复，先做崩溃安全暂存再原子替换 frontmatter，保存 `.revisions/`
  原字节快照，可读图片自动写入紧凑 `attachments[].exif`（响应非空时附 `attachment_exif[]`），
  并同步刷新 SQLite `metadata_cache.attachment_count` 与 Index B。
- `--remove-attachment` 可重复，**只移除 frontmatter `attachments` 中的引用，绝不删除磁盘附件文件，
  也绝不改写碎片正文中的行内链接**；目标缺失或有歧义报 `E0001`、零改动。

---

## 5. 无损媒体与派生流（`attachment media` / `inspect`）

### 5.1 `attachment media`

```bash
life-index attachment media <rel_path> --variant thumbnail|preview|original \
  [--max-px N] [--output <file>|-] [--metadata-output <file>] [--range bytes=A-B] [--chunk-size N]
```

- `<rel_path>` 是 `attachments/` 下的归档引用（`attachments/2026/09/photo.jpg` 或
  省略前缀的 `2026/09/photo.jpg`）。
- **变体**：`original`（存储字节原样；唯一支持 `--range` 的变体，默认值）、
  `thumbnail`（默认最长边 160px）、`preview`（默认 1400px）；`--max-px` 仅对
  thumbnail/preview 生效且必须为正整数。派生是确定性图像变换（LANCZOS 缩放，按
  来源格式输出 JPEG/PNG/WEBP；**HEIC/HEIF 原生支持**，派生为 JPEG；解码依赖
  `pillow-heif`，缺失时报 `ATTACHMENT_DECODE_FAILED`）。派生结果按
  （rel_path, size, mtime, variant, max_px, format）缓存，`data.cache` 如实报告命中。
- **三种输出模式**（`schema_version` 均为 `m17.attachment-media.v1`）：
  1. 默认 `--output -`：原始字节直接写 stdout，**stdout 上没有 JSON**；配
     `--metadata-output <file>` 可同时把 JSON 头（含 headers）写到 sidecar 文件；
  2. `--output <file>`：字节写文件，stdout 输出完整 JSON 信封；
  3. 错误：紧凑 JSON 信封写 **stderr**，退出码 1。
- 成功信封 `data` 关键字段：`rel_path`、`variant`、`max_px`、`content_type`、`size`、
  `sha256`（带 range 时为 `null`）、`source{size, sha256, mtime_ns}`、
  `stream{status_code, range{start, end, total_size}}`（range 语义：整文件 `200`，
  单段 `206`）、`headers`（`Content-Type` / `Content-Length` / `ETag`
  `sha256-<source sha>` / `Content-Range` / `Accept-Ranges` / `Content-Disposition`）。
- **错误码**（stderr JSON 的 `error.code`）：`ATTACHMENT_PATH_INVALID`、
  `ATTACHMENT_NOT_FOUND`、`ATTACHMENT_NOT_FILE`、`ATTACHMENT_MEDIA_INVALID`
  （`--max-px`/`--chunk-size` 非正）、**`ATTACHMENT_RANGE_INVALID`**（range 只配
  `original`；空文件、多段、越界同样报此码）、**`ATTACHMENT_UNSUPPORTED_MEDIA`**
  （thumbnail/preview 只支持图像附件）、`ATTACHMENT_DECODE_FAILED`。

### 5.2 `attachment --info` / `--export` / `inspect`

```bash
life-index attachment --info "attachments/2026/03/photo.jpg"     # m16.attachment.v0 元数据（无字节）
life-index attachment --export "attachments/2026/03/photo.jpg"   # m16.attachment.v0 元数据 + content_base64 + sha256
life-index attachment inspect "<archive-or-local-or-dir>" [--limit 50]   # m18.attachment-inspect.v1（单文件）
                                                                  # m18.attachment-inspect-batch.v1（目录/多路径）
```

`inspect` 是只读 EXIF/元数据探针：单文件返回精确的 `m18.attachment-inspect.v1`
信封（`data.file` / `data.image` / `data.exif` / `conflicts` / `warnings`，`exif` 含
`has_exif`、`capture_time_iso`、`timezone_authority`、`offset`、`gps{latitude,
longitude, altitude}`、`camera_make`、`camera_model`、`orientation` 等）；目录或多路径
返回 `m18.attachment-inspect-batch.v1`（非递归、逐项 `ok: false` 隔离坏路径、
`summary` 汇总、`--limit` 截断）。JSON 恒在 stdout；`--json` 是兼容 no-op 标志。

---

## 6. 交叉引用与验证

| 文档 | 内容 |
|---|---|
| [API.md](./API.md) | 全部命令的参数、返回值、错误码 SSOT（本文件只引用不重复定义） |
| [capture-and-archive](./api/capture-and-archive.md) | `fragment` / `digest` / `attachment` / `journal` / `brief` 域契约 |
| [retrieval-and-navigation](./api/retrieval-and-navigation.md) | `search` / `index-tree` 等检索导航契约 |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | 分层、写入事务、两投影模型的实现架构 |
| [CHARTER.md](../CHARTER.md) | L4/L2 边界与 APEX 不变量（§1.3 / §1.4 / §2.1） |

**门禁钉死**：本文件已纳入 `.github/scripts/check_doc_sync.py` 的 `core_docs`
（内部链接全部被门禁校验），`scripts/gate.py` 的 `DOCS_TEST_TARGETS` 已包含
`tests/contract/test_gui_2_0_integration_contract.py`——对本文件的纯文档修改也会
自动运行其契约测试，命令、字段或错误码漂移会在门禁失败。
