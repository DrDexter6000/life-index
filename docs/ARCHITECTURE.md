# Life Index Architecture

> **本文档职责**: 架构实现细节、参数快照、基础设施演进记录
> **目标读者**: 开发者、架构师、贡献者
> **权威层级**: 本文档从属于 [`CHARTER.md`](../CHARTER.md)。若本文档与宪章冲突，以宪章为准。

---

## 0. 读前必读：宪章关系

**本文档不再重复以下不变量** — 请直接读 [`CHARTER.md`](../CHARTER.md)：

| 原则 | 归属位置 |
|------|----------|
| Agent-Native、CLI 作为 SSOT | CHARTER §1.3、§2.3 |
| 数据主权（100% 本地） | CHARTER §1.1 |
| 纯文本永久性（Markdown + YAML） | CHARTER §1.2 |
| 层级隔离（L1-L4 四层模型） | CHARTER §1.4、第二章 |
| 确定性 vs 智能边界（L2 不得调 LLM） | CHARTER §1.5 |
| 向后兼容性（50 年数据读取保证） | CHARTER §1.6 |
| 召回优先检索真实模型（L2 default keyword-only） | CHARTER §1.11 |
| 设计三底线（简单/人工/可靠） | CHARTER §1.7 |
| 交互范式（人-Agent-CLI 三层信息流） | CHARTER §1.3 + §2 |
| 系统边界（做什么 / 不做什么） | CHARTER §1.7 + 第四章反模式黑名单 |
| 数据隔离（用户数据 vs 代码） | CHARTER §1.1 |
| 运行时/平台可移植性（换 runtime/OS 只改配置不改代码） | CHARTER §1.12 |

**本文档聚焦可演化的实现细节** — 索引树结构、分层搜索参数、ADR-003/004/005 等可演化决策、目录快照、基础设施增量记录。这些随实现版本迭代，不属于宪章不变量。

<!-- PLATFORM-SSOT:CURRENT-TARGET-STATUS:START -->
### Platform runtime status

Direct CLI/Core is the canonical public route. An optional, lazily loaded
generic MCP projection exposes exactly `health`, `journal.get`, `search`,
`attachment.inspect`, `fragment.add`, and `brief`;
it is generated from the closed registry, remains removable and
non-authoritative, and never replaces the direct CLI/Core route. The current
bridge is non-Core and GUI-owned.

The active closed Core admission domains live in `CHARTER.md §1.10`; Host
Agent + Skill own provider selection and intelligence. Release and maturity
semantics live in [`docs/VERSIONING.md`](./VERSIONING.md) and
[`CHANGELOG.md`](../CHANGELOG.md).
<!-- PLATFORM-SSOT:CURRENT-TARGET-STATUS:END -->

<!-- PLATFORM-SSOT:PLATFORM-ROLE-BOUNDARY:START -->
### Platform role boundary

| Role | Authority boundary |
|---|---|
| Core | Deterministic tools; no planning, reasoning, orchestration, interpretation, or synthesis. |
| Host Agent + Skill | Owns planning, multi-hop reasoning, orchestration, interpretation, and synthesis. |
| GUI | Presentation only; no intelligence; strict adapter stays GUI-owned. |
| Current bridge | Non-Core and GUI-owned. |
| Core Capability Gateway | Optional implemented generic typed 1:1 projection under #164; not a second semantic API; no intelligence. |

The table above is the sole normative role-assignment surface in this block.
The optional Core Capability Gateway is only a contract-equivalent transport of
Core operations. It cannot create a parallel semantic contract, and direct Core
use does not depend on it. The active closed admission-domain catalog belongs
only to `CHARTER.md §1.10`; this document references the Charter's closed Core
admission domains without duplicating their domain descriptions.
<!-- PLATFORM-SSOT:PLATFORM-ROLE-BOUNDARY:END -->

GUI 2.0 consumer contract (startup handshake, mobile capture, reading/backlinks, media streaming):
[docs/GUI_2_0_CONTRACT.md](./GUI_2_0_CONTRACT.md).

Structured write-input projection: `CHARTER.md §2.3` is the sole authority.
Host Agents translate natural language and GUI collection/edit surfaces emit the
same structured arguments; Core deterministically honors non-empty trimmed
`location` / `weather`, applies defaults only to missing fields, and leaves
marker-like journal body lines uninterpreted and verbatim.

<!-- PLATFORM-SSOT:ADVANCED-ADDON-DUAL-CHANNEL:START -->
### Future advanced Addon dual-channel boundary

This is normative guidance for future advanced Addons, not an implemented Addon
contract, SDK, runtime, schema, or UI. An advanced Addon is composed of a
presentation layer, a Domain Skill, and, only when needed, an optional
deterministic helper.

```text
User <-> Addon presentation
           |-- deterministic data/view/atomic operation
           |     -> Core Capability Contract
           |        -> direct local CLI or optional Core Capability Gateway projection
           |           -> Core -> L1
           |-- semantic understanding/multi-step retrieval/orchestration/interpretation/synthesis
                 -> shared Host Agent Handoff
                    -> Host Agent + Life Index Skill + Domain Skill
                       -> Core Capability Contract for deterministic evidence/operations
```

#### Access paths

| Need | Required path | Boundary |
|---|---|---|
| Deterministic data, view, or atomic operation | Addon presentation/helper -> Core Capability Contract | May call the local CLI directly or use a contract-equivalent Core Capability Gateway projection; no Host Agent round trip is required. |
| Semantic understanding, multi-step retrieval or orchestration, interpretation, or synthesis | Addon presentation -> shared Host Agent Handoff -> Host Agent + Life Index Skill/Domain Skill | The Host Agent owns intelligence and uses the Core Capability Contract for deterministic evidence and operations. |

#### State ownership

| State | Owner | Rule |
|---|---|---|
| Canonical durable journal, frontmatter, entity, index, and metric state | L1/L2 through Core | Addons and Host Agents never create a second truth source or bypass Core. |
| Reasoning, orchestration, and agent-session state | Host Agent/runtime | It remains outside Core and is not owned by the Addon presentation or helper. |
| Presentation and user-visible draft state | Addon | It is non-canonical, replaceable, and cannot become a Core correctness dependency. |
| Optional deterministic-helper state | Addon unless admitted to Core | It remains local, non-canonical, clearable, and cannot read or write L1 directly. |

#### Optional deterministic-helper admission

| Candidate | Decision |
|---|---|
| Already covered by the Charter's closed Core admission domains (`CHARTER.md §1.10`) | Consume the canonical Core capability; do not duplicate it in the Addon. |
| Satisfies every already-ratified admission constraint and belongs within the closed Core admission domains, or receives new Human Owner substantive approval for the required authority expansion | Propose Core admission through the existing RFC/substantive-gate process; determinism and all non-waivable constraints still apply. |
| Does not satisfy those conditions | Keep it Addon-local and non-canonical. |
| Performs semantic understanding, orchestration, interpretation, or synthesis | It is not a deterministic helper; route it through the shared Host Agent Handoff and Host Agent + Skills. |

#### Prohibitions and gateway distinction

- An Addon must not own an LLM, provider selection, API-key handling, or an agent runtime.
- An Addon and its helper must not bypass Core to read or write L1, duplicate a canonical Core capability, or duplicate runtime adapters.
- A Core Capability Gateway is only a typed transport projection of the canonical Core Capability Contract. It is not an Agent Runtime Gateway, Host Agent, Life Index brain, reasoning or session owner, or provider boundary.
- The local CLI remains a canonical direct Core consumer surface. A Core Capability Gateway is optional and cannot become mandatory for direct Core use or replace the CLI.

Advanced Addon implementation, its SDK and schemas, placeholder UI, and later
program phases remain deferred. This boundary does not claim that any such runtime
surface exists.
<!-- PLATFORM-SSOT:ADVANCED-ADDON-DUAL-CHANNEL:END -->

<!-- PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION:START -->
### Public command constitutional ownership/admission mapping

| Command | Classification | Authority refs |
|---|---|---|
| abstract | Core | C3 |
| aggregate | Core | C4 |
| analyze | Core | C4 |
| attachment | Core | C3 |
| backup | Core | C6 |
| brief | Core | C3, C8 |
| bootstrap | Non-Core — Distribution/Host Operations | Distribution/Host Operations |
| confirm | Core | C1, C2 |
| digest | Core | C1, C2 |
| edit | Core | C1, C2 |
| entity | Core | C5 |
| entity-graph-eval | Core | C5, C7 |
| eval | Core | C7 |
| fragment | Core | C1, C2 |
| generate-index | Core | C3 |
| health | Core | C6 |
| import | Core | C1, C2 |
| index | Core | C3 |
| index-tree | Core | C3 |
| journal | Core | C3 |
| maintenance | Core | C2, C6 |
| migrate | Core | C2 |
| on-this-day | Core | C3 |
| recall | Core | C3 |
| search | Core | C3 |
| smart-search | Core | C3 |
| steward | Core | C2, C8 |
| user-profile | Core | C2, C8 |
| sync-skill | Non-Core — Distribution/Host Operations | Distribution/Host Operations |
| timeline | Core | C3 |
| trajectory | Core | C4 |
| upgrade | Non-Core — Distribution/Host Operations | Distribution/Host Operations |
| verify | Core | C6 |
| version | Non-Core — Distribution/Host Operations | Distribution/Host Operations |
| weather | Legacy External Adapter | #166 |
| write | Core | C1, C2 |

This table is the exhaustive current route mapping under the Charter-owned
closed Core admission domains and stable non-Core classification rules in
`CHARTER.md §1.10`.
It maps current routes only; it does not own or duplicate those stable rules.
<!-- PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION:END -->

`sync-skill` deliveries also write a `LAUNCHER.json` locator into the delivered
host skill directory so the host agent can call the exact `life-index` console
command that performed the delivery; the file contract and the `version`
command's matching `commit` field are owned by [`docs/API.md`](API.md)
(`sync-skill` and `CLI version / bootstrap authority`).

<!-- PLATFORM-SSOT:EVAL-LLM-DEVIATION:START -->
### Eval language-judge compatibility boundary

`eval` remains Core under C7. The public command classification is a
constitutional ownership/admission map, not a certification that every current
route or option complies.

Production `tools/eval` contains only deterministic C7 measurement and
serialization behavior; language-assisted evaluation belongs to Host Agent +
Life Index Skill. The exact `life-index eval --judge llm` compatibility and
error contract is owned solely by [`docs/API.md`](./API.md)
(`PLATFORM-SSOT:EVAL-LLM-TRANSITION`).
<!-- PLATFORM-SSOT:EVAL-LLM-DEVIATION:END -->

---

## 1. 分布式索引树架构

### 1.1 索引树结构

索引文件与数据物理共存。Canonical agent navigation 使用
`.life-index/index-b/`；旧的 `INDEX.md`、`index_YYYY.md`、`index_YYYY-MM.md`
和 `by-topic/` 文件保留为兼容生成物，不再是 host-agent 主导航面：

```
~/Documents/Life-Index/
├── .life-index/
│   └── index-b/                          ← canonical deterministic navigation
│       ├── INDEX.md
│       ├── Journals/2026/index.md
│       ├── Journals/2026/03/index.md
│       └── manifest.json
├── INDEX.md                              ← legacy generated root index
├── Journals/
│   ├── 2026/
│   │   ├── index_2026.md                 ← 年度索引：全量元数据聚合 + 月份指针
│   │   ├── 01/
│   │   │   ├── index_2026-01.md          ← 月度索引：逐条全量元数据 + 回顾 placeholder
│   │   │   └── life-index_2026-01-05_001.md
│   │   └── 03/
│   │       ├── index_2026-03.md          ← `life-index generate-index --month 2026-03`
│   │       └── life-index_2026-03-04_001.md
│   └── 2025/
│       └── index_2025.md
├── by-topic/                             ← legacy compatibility indexes
│   ├── 主题_work.md
│   └── ...
└── .index/                               ← 机器检索层（FTS5 + 元数据缓存）
```

### 1.2 确定性边界线

| 内容类型 | 归属工具 | 所在层级 |
|---------|---------|---------|
| 条目表格行 + frontmatter 聚合 | `generate_index`（确定性） | CLI Core |
| 年度/月度回顾段 | `generate_report`（Agent 驱动） | Intelligence Layer |
| legacy by-topic 摘要文字 | `generate_index`（确定性） | CLI Core |

`generate_index` 生成的文件中，叙事区域留 placeholder。`generate_report` 是 Agent 编排任务，不是 Python CLI 工具。此划分对应 CHARTER §1.5 的「确定性 vs 智能」硬线。

日、月、年整理稿是叙事层的权威载体：由 Host Agent 撰写并署名，Core 原样保存、核对结构、列出所覆盖的碎片并保留版本（CHARTER §1.10 C1 范围说明）。**day digest 已实现**（§4.8–§4.12）；月/年整理稿尚未实现。

### 1.3 渐进式元数据披露

.life-index/index-b/INDEX.md < .life-index/index-b/Journals/YYYY/index.md < .life-index/index-b/Journals/YYYY/MM/index.md

每层 Index B 文档是其覆盖时间段的确定性 facet 聚合体，Agent 可先读根/年/月导航文档，
再用 `discover` / `navigate` 取得有界候选集。旧 generated index 仍可读，但不作为
agent playbook 的结构化导航入口。

### 1.4 未来兼容性基线（ADR-026）

Index Tree 的长期定位不只是浏览辅助，而是面向 10/20/50 年日志的导航基座：它应支持 long-running L3 模块做候选缩小、层级下钻、进度定位、checkpoint/resume 锚定与证据包组织。

该方向不要求立即实现人格分析、数字家书、数字人格等高级模块；这些是终局压力测试，不是当前路线图承诺。L1/L2 需要优先固化的是稳定 CLI contract、Evidence Pack / Claim Envelope、可导航 Index Tree、batch/cursor/pagination、addressable intermediate artifacts 与 eval contract。

Index B 的 facet navigation 是确定性执行器。`topic` 与 `weather` 直接来自 journal
frontmatter；`project`、`people`、`location` 与 `tag` 可用用户数据目录内
`entity_graph.yaml` 的显式 `primary_name` / `aliases` 规范化到 canonical value。该规范化
不做语义推断、不调用 LLM、不猜测未登记同义词；歧义 label fail-closed，图谱加载失败则
降级 no-op 并报告诊断。Index B manifest 记录规范化后的 alias-map hash，alias-map 变化会让
相关 scope stale，以便重建后的导航文档与 runtime discover/navigate 保持一致。
同一进程内 `load_entity_graph(path)` 以 resolved path + 文件 `(mtime_ns, size)` 记忆已验证的
解析结果；文件变化或消失即重新解析，返回给调用方的是独立深拷贝，调用方原地修改不会污染
memo。`save_entity_graph` 写入后同步更新该 memo。

L2 仍不得调用 LLM，也不得实现或存储 ADR-026 所列 persona interpretation、emotion interpretation、relationship judgment、narrative synthesis、digital letters、creative emulation、cross-journal LLM reasoning 等解释性能力或结论。L3/L4 模块若消费 L2 输出做解释或创作，必须保留证据、限制与 provenance。本条禁止的是 Core 自己形成解读，或把解读当作自己的结论保存。原样保存 Host Agent 提交并署名的整理稿（CHARTER §1.10 C1 范围说明）不在此列；整理稿在任何消费面上都不得被当作用户本人的原文。

### 1.5 模块-基础层契约边界（CHARTER §1.10 实现镜像）

CHARTER §1.10 将「模块-基础层契约边界」提升为不变量。本节记录实现侧对应原则，不重复宪章全文：

**模块消费面**：L3/L4 模块应通过以下方式消费 L2 基元，不直接读写 L1 文件：
- CLI JSON-in/JSON-out（`python -m tools.{tool_name}`）
- Python import of `tools.*` 公开 API（以模块方式调用，不假设内部实现细节）

> **受控用户授权代操例外（Delegated Human Edit / Break-Glass SOP）**：日常与高频读写、以及任何 CLI 报错场景，L3/L4 仍必须经 Core/L2 访问 L1，不得创建便利旁路或并行写入路径。仅现有 CLI 明确未覆盖的低频长尾 L1 数据修复/批改，且用户于当次对话明确点名或确认授权时，宿主 Agent 方可充当用户双手按 `references/DIRECT_EDIT_SOP.md` 机械执行：先全量快照备份至 `.trash/direct-edit/<timestamp>/`、严禁任何物理删除、严禁直改 `alfred.md` / `user_profile.md` / `.index/` / `.life-index/index-b/`、改后强制运行 `life-index index` 与 `life-index verify --json`，出现任何新增异常立即从快照字节级回滚。规则权威见 `CHARTER.md` §1.3 / §1.5 / §2.2 / §4.1（修订 20）；该例外不构成 CLI 扩权或新写入路径先例。

**稳定契约维度**（模块可信赖的四维契约）：
- **JSON shape**：返回结构的顶层字段名称与类型。错误返回统一包含 `success`/`error`；成功返回采用工具自定义顶层字段 + `error: null`，不假设 universal `data` wrapper
- **字段语义**：每个字段的精确含义（如 `result.exactness` 的 `exact`/`approximate`/`not_measurable` 枚举）
- **错误码**：`E{module}{type}` 分类与 `recovery_strategy` 语义
- **关键 SLO**：`search` p95 ≤ 500ms；`smart-search` 默认路径 p95 ≤ 8s；公开合成 Core assertion 必须执行并通过，本地 / 私有 eval 始终 advisory

**模块状态目录原则**：
- 模块-local 过程状态（cursor、checkpoint、run_id 索引、模块自有 wiki/router/tree）应存放在模块安装目录下
- **不得**在 `~/Documents/Life-Index/` 下创建可写模块路径（CHARTER §1.1）
- 模块-local 状态属于「机器副产物」类别，与 `.index/` 同级概念：可清除、可重建、不进入 L1 真相源

**基元升格回流**（防止 over-stuffing vs over-delegation）：
- 当多个模块在生产路径上重复需要某项基元、某项基元明显具备跨模块复用价值，或开发者/用户明确判定其具备长期基础价值时，可通过 RFC 流程提议将其升格为 L2 CLI 原语；升格候选仍必须满足确定性、低 LLM 含量与 50 年语义稳定性
- 不满足四条任一项 → 留在模块本地
- CLI core 不得提前实现尚无真实消费者的工作流原语（YAGNI）

**热插拔的工程含义**：
- 模块可以是独立仓库、独立目录、独立 Python 包
- 不引入 plugin loader / dynamic discovery / entry-point registry（CHARTER §1.10 明确禁止）
- 模块与 CLI core 的耦合面仅限于上述「稳定契约四维」

> **实现状态**：当前尚无正式的高级模块（Memoir Engine、心潮地图等仅存在于路线图/远景）。本节作为架构契约占位，供未来模块开发时引用。可导航 Index Tree 与 addressable intermediate artifacts 是 §1.10 的具体实现 anchor。面向模块作者的具体消费/状态/升格契约以本文档与 `docs/API.md` 的公开契约为准。

---

## 2. 分层搜索架构

> **§1.11 收紧后的对齐说明**：CHARTER §1.11 把 L2 检索收紧为 keyword + Entity Graph，Entity Graph 必须参与 retrieval/ranking 与 query expansion。`--semantic*` flags 保留为 deprecated compatibility no-op；L2 不构建向量索引、不加载 embedding 模型、不执行 semantic fallback。

**搜索架构共识**：早期文档中的“关键词 + 语义双管道”已经废弃。当前搜索系统应理解为四层 stack：

| Stack | 所在层 | 责任 | 当前状态 |
|:---:|:---:|:---|:---|
| **S0 记录与索引基座** | L1/L2 | Markdown + YAML、FTS5、metadata cache、`entity_graph.yaml`；全部可由本地数据重建 | 已落地 |
| **S1 确定性检索与排序** | L2 | `life-index search`；关键词精确匹配、时间/主题过滤、Entity Graph 确定性扩展/加权；`--semantic*` 兼容 no-op | 官方质量门 |
| **S2 智能搜索编排** | L3 | `life-index smart-search` 默认路径输出 agent-ready 确定性检索 scaffold；意图识别、query expansion、有界多轮 search 调用、结果精筛/摘要由宿主 agent 与 Skills 完成 | v1 contract；显式 `--synthesize` 兼容例外见下方命名块 |
| **S3 高级应用模块** | L3/L4 | 心理诊断、人格判断、数字人格、数字家书、家训提炼等领域编排 | 远景模块 |

<!-- PLATFORM-SSOT:SMART-SEARCH-CURRENT-CONTRACT:START -->
### Smart-search current contract

- Default/no-flag `life-index smart-search` returns a deterministic scaffold: the product CLI constructs `SmartSearchOrchestrator()` with no LLM/provider injection surface, emits no `answer`, and preserves the ordinary deterministic domain payload.
- Search/smart-search production packages contain no LLM implementation; the Tier 1 no-LLM hard check enforces the documented static structural policy over these production roots.
- Host Agent + Skill own the intelligence: planning, multi-hop reasoning, orchestration, interpretation, and synthesis.
- The exact `--synthesize` compatibility and deprecation-warning contract is owned solely by [`docs/API.md`](./API.md) (`PLATFORM-SSOT:SYNTHESIZE-TRANSITION`).
<!-- PLATFORM-SSOT:SMART-SEARCH-CURRENT-CONTRACT:END -->

> S3 高级模块示例是终局压力测试，不是当前路线图承诺；其 L1/L2 地基要求见 ADR-026。

**核心原则**：
- 关键词检索的首要目标是精确、少噪音，是当前 eval gate 的官方口径（keyword/default）。
- 向量/语义检索已从 L2 原子工具移除。仓库外 operator eval 未证实可验证的 recall 增益；私有查询、计数、指标与失败样本不进入公开权威。继续维护模型下载、索引和 fallback 会增加复杂度但不增加质量。
- Entity Graph 是 S1 的 active serving layer，必须参与 retrieval/ranking、query expansion 与关系短语解析，不只是可视化数据源。
- LLM 的合法位置是宿主 agent / Skills：进入检索前做搜索编排，检索后做过滤/摘要/解释；`smart-search` 默认路径输出确定性检索 scaffold、`agent_instructions`、`answer_scaffold` 与 `query_plan`，显式 `--synthesize` 兼容契约见上方 `SMART-SEARCH-CURRENT-CONTRACT` 命名块与 `docs/API.md`。LLM 不得绕过 CLI Core 直接读写 L1 数据。
- 高级模块必须建立在稳定记录格式、结构化检索、Entity Graph 增强与宿主 agent 编排之上。

以下图示仅描述 S1 的 CLI Core 检索基座内部结构。

**核心目的**: 逐层缩小候选集以节省 Agent 上下文 token 消耗。

```
                    用户查询
                      │
              L0: 索引树预过滤（可选）
              --year / --month / --topic
              缩小候选集为布尔集（不产生分数）
                      │
              ┌───────▼───────┐
              │ Pipeline A    │
              │ 关键词+结构化  │
              │ L1 filter     │
              │ L2 filter     │
              │ L3 FTS5       │
              └───────┬───────┘
                      │
                 排序结果返回
```

旧 `--semantic-policy` / `--semantic-weight` 参数仅作为兼容 no-op 接受，不改变上述执行路径。

level 3 的合并结果**不**读取 `by-topic/` 等索引页：每个条目都必须通过 L0 候选集与查询/
元数据过滤，索引页不能把条目加进 `merged_results`；`--level 1` 首先匹配 **live
fragments**（写入侧不再更新 `by-topic/` 派生页，live 树是唯一保证新鲜的
一层），`by-topic/` 目录仍存在时合并其中未重复的指针行（见 `docs/API.md`）。

`--topic` / `--project` / `--tags` 的 L0 候选集来自条目自身的 frontmatter 字段（与 L2 元数据
过滤同一条规则），**不**读 `by-topic/` 等派生页：派生页缺失、过期或被手工编辑都不会让过滤
静默失效；没有任何条目携带的 topic 会得到空候选集（零结果），而不是未过滤的列表。

| 层级 | 数据来源 | 返回内容 | 设计意图 |
|:---:|:---:|:---:|:---|
| **L1 导航层** | `.life-index/index-b/` facet docs + manifest | facet 计数、raw values、entry pointers | 按 topic/project/tag/location/people/weather 快速缩小候选集 |
| **L2 元数据层** | YAML Frontmatter（SQLite 缓存） | 全部元数据（~500字节/篇） | 按日期、心情、人物等多维度过滤 |
| **L3 内容层** | FTS5 全文索引 | 匹配片段+上下文（~300字节/条） | 关键词精确匹配，返回段落而非全文 |
| **Entity Graph 层** | `entity_graph.yaml` 显式 primary/alias/relationship | expansion terms、entity hints、确定性加权 | 用用户登记的稳定别名和关系增强关键词检索，不做同义词猜测 |

**核心原则**：每一层是过滤器，不是数据源。关键词+结构化检索内部执行递进过滤：L1 导航层快速预筛（Index B facet docs + manifest），L2 元数据层多维度过滤（YAML Frontmatter + SQLite 缓存），L3 FTS5 内容层精确匹配，并通过 Entity Graph 使用显式别名/关系增强召回与排序。Paraphrase、概念扩展和综合解释由宿主 agent 通过多次确定性调用完成。

> 以上检索基座是 **S1 确定性检索原语**，零 LLM 依赖。Agent 编排层（query understanding、multi-pass search、result filtering）仅可在 `tools/search_journals/orchestrator.py` 内出现，并属于 S2 智能搜索编排 —— 详见 CHARTER §1.5 与 §3。

---

## 3. 关键架构决策（可演化）

> Agent-Native 架构原则已提升为宪章 §1.3 不变量（见 CHARTER.md）。本节仅保留**可演化的**架构决策 ADR。

### ADR-003: YAML Frontmatter 格式选择

**决策**: 采用 YAML + JSON 数组混合格式。

```yaml
mood: ["专注", "充实"]
tags: ["重构", "优化"]
```

**原因**: 兼顾人类可读性和紧凑性。

**收益**:
- YAML 基础格式人可读性好
- JSON 数组格式紧凑
- 兼容 Jekyll/Obsidian 等工具

### ADR-004: MCP 迁移评估

> **编号说明（2026-05-25）**：本节是历史内联决策记录。历史 ADR/RFC 文件不再作为公开仓的活跃文档面；未来引用应限定为 `ARCHITECTURE.md inline ADR-004 (MCP migration)`。

**决策**: 不迁移到 MCP，保持当前 CLI + SKILL.md 架构。

**原因**:

1. **上下文经济性**：MCP 要求在连接建立时一次性向 Agent 暴露所有 tool schema（tool listing），这意味着即使 Agent 只想写一篇日记，也必须加载全部 12 个工具的完整参数定义。相比之下，当前 SKILL.md 方案支持**渐进式披露**——Agent 按需阅读对应 workflow 段落，仅加载当前任务所需的工具签名和约束，大幅降低上下文和 token 负载。
2. **私人日志系统的场景适配**：Life Index 是单用户、低频调用的个人系统，MCP 的多客户端连接管理、工具发现协议等能力属于"大炮打蚊子"。当前 CLI JSON-in/JSON-out 的原子操作模式完全胜任。
3. **收益/成本比低**：~10 小时工作量换取的体验提升对单用户不显著。
4. **协议稳定性**：MCP 协议仍处于快速发展期，过早绑定可能引入不必要的迁移成本。

**与 MCP 方案的对比**:

| 维度 | MCP | 当前 CLI + SKILL.md |
|------|-----|---------------------|
| 工具发现 | 连接时全量暴露 | Agent 按需阅读，渐进披露 |
| 上下文开销 | 高（全部 schema 常驻） | 低（仅加载当前 workflow） |
| 适用场景 | 多客户端、高频、工具市场 | 单用户、低频、深度集成 |
| 维护成本 | 需维护 MCP Server 进程 | 零额外进程 |

**结论**: 对 Life Index 而言，渐进式披露的 token 节约 > MCP 的协议便利。除非出现强制要求 MCP 的 Agent 宿主（且无 CLI fallback），否则不迁移。

**2026-07-02 解释性补充（thin MCP projection boundary）**:

ADR-004 禁止的是“把 MCP 当作新的产品接口或并行数据路径来迁移”，不是禁止所有 MCP 形态。一个薄 MCP 投影只有同时满足以下条件才是合宪的：

1. It is a **1:1 projection** of existing CLI commands and documented JSON envelopes.
2. It preserves the **CLI JSON contract** exactly: field names, schema-version policy, error behavior, and compatibility fields remain owned by `docs/API.md` and the CLI implementation.
3. It adds **zero new capability**: no new retrieval mode, no ranking change, no hidden planning/orchestration, no LLM/provider/client initialization.
4. It adds **zero new write path**: writes must pass through the same CLI command, lock, validation, audit, and data-boundary logic as direct CLI use.
5. **CLI remains the authority**: MCP may describe or invoke CLI tools, but must not become the contract owner for schemas, behavior, or persistence.

The implemented optional `tools.mcp_projection` stdio transport derives its exact `health`, `journal.get`, `search`, `attachment.inspect`, `fragment.add`, and `brief` surface from `CAPABILITY_REGISTRY` — exposing host-compatible underscore wire names (`health`, `journal_get`, `search`, `attachment_inspect`, `fragment_add`, `brief`) with collision-checked 1:1 resolution back to canonical IDs and compact single-line JSON `TextContent` output — calls the canonical Core application functions, and has no independent schema or semantic authority. `search` is read authority with only the rebuildable `.index` derived-state allowance. `attachment.inspect` is physically read-only EXIF/metadata probing with no derived-state write. `fragment.add` passes through the canonical fragment write/lock/staging/index path, including create-only publication and best-effort write-through to the rebuildable `.index` and `.life-index/index-b` derived state, with zero parallel write semantics. `brief` is physically read-only deterministic fact serving (session/day briefing snapshot) with no derived-state write and no scheduling or cadence policy. No D5 hand-written newline JSON-RPC server is present; the optional official SDK owns stdio lifecycle. Any MCP implementation that diverges from CLI behavior, owns schemas independently, directly reads/writes the journal data directory, or adds in-tool reasoning/orchestration falls under CHARTER §4.1 “parallel interface” risk.

### ADR-005: AGPL-3.0-only distribution

> **Scope**: non-constitutional distribution rationale. This ADR does not amend
> the Charter, assign Core/non-Core ownership, or modify license terms.

**Decision**: Life Index is distributed as `AGPL-3.0-only`. The current
[`LICENSE`](../LICENSE) is legally controlling.

**Rationale**:

1. The local-first architecture keeps user data under user ownership rather
   than making an external service the data authority.
2. AGPL-3.0-only aligns modified network services and distributed versions with
   reciprocal source-availability obligations under the license's actual terms.
3. The same public license designation across the CLI, GUI, and curated GUI
   public export keeps the two-repository product surface aligned.

This is factual engineering and product rationale, not legal advice. It does
not alter, interpret beyond, or replace the license text.

**Authority boundary**: [`CONTRIBUTING.md`](../CONTRIBUTING.md) records that a
contributor grants the project owner a separate right to relicense that
contribution. That provenance reserves any separate-license or relicensing
decision to the Owner and applicable copyright holders; it gives agents and
contributors no relicensing authority.

---

## 4. 目录结构

```
~/Documents/Life-Index/           # 用户数据目录
├── .life-index/index-b/          # canonical deterministic navigation docs
├── INDEX.md                      # legacy generated root index
├── alfred.md                     # 用户的常设文档：管家契约与待办（C8，steward 命令，见 §4.13）
├── user_profile.md               # 用户的常设文档：个人画像（C8，user-profile 命令）
├── .revisions/                   # 数据根修订目录：C8 常设文档旧版（alfred.rev<N>[.<sha12>].md 等）
├── Journals/                     # 日志文件存储
│   └── YYYY/                     # 按年分层
│       ├── index_YYYY.md         # 年度索引
│       └── MM/                   # 按月分层
│           ├── index_YYYY-MM.md  # 月度索引
│           ├── life-index_*.md   # 日志原文
│           └── digest_*.md       # 日/月/年整理稿（day digest 已实现，见 §4.8；月/年待实现）
├── by-topic/                     # legacy compatibility indexes
│   ├── 主题_work.md
│   ├── 项目_Life-Index.md
│   └── 标签_重构.md
├── attachments/                  # 附件存储
│   └── YYYY/MM/
└── .index/                       # 机器检索层（FTS5 + 元数据缓存）
```

> 数据隔离（用户数据 vs 项目代码物理隔离）已提升为宪章 §1.1 不变量，见 CHARTER.md。

### 4.1 C8 文档清单（用户拥有的常设文档）

CHARTER §1.10 C8 管辖的文档逐份列在这里；新增一份须经 §5.2 实质门槛。

| 文件 | 内容 | 状态 |
|---|---|---|
| `alfred.md`（用户数据目录根） | 档案馆管理员 Alfred 的契约与工作台：人格设定、服务背景、管家留意触发、长期吩咐与待办；每条引用用户原话并指回所在碎片 | 已实现（`steward show` / `steward write`，存储形态见 §4.13） |
| `user_profile.md`（用户数据目录根） | 用户的独立个人画像文档：四段固定条目结构（`identity` / `preferences` / `wellbeing` / `focus`）、统一工具盖章日期与来源核验、参考上限 80 条；与 `entity_graph.yaml` 通过运行时双向指针与直白提示互相感知（不在 L1 落盘跨文件指针副本） | 已实现（`user-profile show` / `user-profile write`） |

Alfred 是档案馆管理员这个角色的名字。用户可以为它另设人格与称呼，文件名不变。两份文档按主语分工：说的是管家如何服务与当前待办，进 `alfred.md`；说的是用户本人的背景、脾性、状态与关注重心，进 `user_profile.md`。

画像正文依次使用四个二级标题 identity、preferences、wellbeing、focus，每段都只含条目或手写列表行。
条目的日期槽紧随文本、先于来源。下列为四种存储形态（尖括号表示字段）：

~~~text
- <id> <text> ⤷ <YYYY-MM-DD> ⤷ <fragment_id> ⤷ <sha256> ⤷ <quote>
- <id> <text> ⤷ <YYYY-MM-DD> ⤷ inferred
- <id> <text> ⤷ <YYYY-MM-DD> ⤷ →<target_id>
- <id> <text> ⤷ <YYYY-MM-DD> ⤷ hand
~~~

共享引擎使用同一组四个 frontmatter 字段、写锁、引用核验与原子发布流程。
画像旧版位于 .revisions/user_profile.rev<N>[.<sha12>].md。备份与恢复覆盖两份文档及旧版。
verify 检查文档结构；Data Doctor 识别已注册的旧版名并报告两种文档的遗留临时文件。
条目加手写行超过 80 条时返回 long 提示。管家 about 记录服务背景，watch 记录服务触发条件。


### 4.2 Journals/ 文件种类判定（journal file kinds）

`Journals/` 树下的每个文件由唯一的共享规则判定种类，实现于
`tools/lib/journal_files.py`（纯路径判定，不打开文件）：

| 种类 | 判定 | 说明 |
|---|---|---|
| `fragment` | `life-index_YYYY-MM-DD_<序号>.md` | 用户本人的日志原文（碎片） |
| `digest` | `digest_*.md` | 整理稿（Host-Agent 撰写并署名）；唯一合法的 day digest 文件名是 `digest_YYYY-MM-DD.md`，存储形态见 §4.8 |
| `derived_index` | `index_` / `monthly_` / `yearly_` 前缀 | 可重建的派生索引（与 backup 的 generated-artifact 规则同源） |
| `unknown` | 其他一切 | 不当作日志处理 |

规则要点：

- 点开头的目录（如 `.revisions/`）内的文件**绝不是**任何种类的 live 文件，
  枚举一律跳过；旧版本只经 `tools/lib/revisions.py` 读取。
- 所有遍历 `Journals/` 的工具**必须**使用 `journal_files.py` 的枚举助手；
  默认只返回 fragment，需要其他种类必须按名请求，顺序稳定。
- `tests/contract/test_journal_file_kinds_contract.py` 以源码扫描守护此规则：
  共享助手之外不允许出现可触及 Journals 树的 `*.md` 通配扫描
  （白名单精确到 文件 + 模式，仅限扫描其他目录的站点）。

### 4.3 Frontmatter 重写边界（frontmatter rewrite boundary）

**规则：任何工具在重写已有 frontmatter 之前，必须先证明它能把它原样写回。** 实现是
`tools/lib/frontmatter.py` 的 `frontmatter_rewrite_blocker(content)`：它用同一个
`parse_frontmatter()` 读出 mapping，再经 `format_frontmatter()` 序列化并重新解析；
只有重新解析得到的值（连同类型）与“序列化器本来就该写出的形态”一致才返回 `None`。
这个形态只允许序列化器有意做的三处规范化，它们都不丢失任何值：总是写出
`schema_version`；已知字段的值为 `null` 时不写这个字段；列表字段里的字符串写成按逗号
拆开的列表。否则返回一个 reason code：

- `unreadable`：带 `---` 区块但读不出 mapping root（list/scalar root、无法恢复的 YAML、
  递归结构）——重写会删掉用户写下的 YAML 文本。
- `content_key_in_frontmatter`：区块里物理存在 `content:` 键且存储值为字符串（含可恢复
  的 malformed `content:` 形态）——读取侧会
  把该值并进正文并从 mapping 里删掉它，重写解析结果会静默丢掉这段存储的文本。
- `not_round_trippable`：区块可读，但序列化器无法复现解析结果（非字符串键、`_` 开头的
  键、`!!set`、`!!pairs` 等）——重写会改写或丢失值。

这个检查偏向拒绝：序列化器与上述形态一旦不一致，结果是拒绝重写，而不是有损重写。

空区块，以及只是排版会变化的 YAML 都可重写；比较的是解析后的值，不是
文本。重写既有文件的工具（`edit`、`migrate`）在计算或
写入前调用这个 guard：被拒绝时文件字节不变，不创建 revision，不更新索引/缓存，不入
pending queue。这些工具的整条重写路径（读取快照、guard、fragment 身份判定、revision、
替换）都在 journals 锁内的一次字节快照上执行，共用 `tools/lib/journal_rewrite.py` 的
原语（见 §5.7 *Rewrite of an existing journal*）；一个连字节级 frontmatter 区块都没有
的文件（无/残缺分隔线、BOM 开头、带前导空白的开栏线）同样以 `E0202`（`details.reason`
为 `no_frontmatter_block`）拒绝——把整份文件包进新区块会改掉正文的每一个字节。`migrate`
只在文件确实需要迁移时才问这个 guard，被拒绝的文件列入 `failed_files`（读不出的文件
连版本都不知道，dry-run 计入 `unparseable`）。写新文件的工具（`write`、`import`）
不经过这个 guard。

### 4.4 每种类的必需字段（per-kind required fields）

`tools/lib/schema.py` 的 `get_required_fields(kind)` / `validate_metadata(metadata,
kind)` 按文件种类给出必需字段；**读取分类由文件名决定**（§4.2），但 frontmatter
里声明的 `kind` 决定一个 fragment 受到哪种**写入保护**：`tools/lib/journal_files.py`
的 `is_new_form_fragment(path, frontmatter)`（文件名判定为 fragment、frontmatter
`kind: fragment`、`id` 为非空字符串，三者同时成立）认定这是**新形态原始碎片**，
`edit` 对它采用**封闭白名单**：只有事实字段 `location` / `date` / `links` 与增量附件操作
`add_attachments` / `remove_attachments`（恰为 CLI 为新形态碎片暴露的
`--set-location` / `--set-date` / `--set-links` / `--add-attachment` /
`--remove-attachment`；仅改 frontmatter，原话正文与 `fragment note` 批注区逐字节不变）
可改，正文、身份字段、解释性字段、`weather` 回填、整表覆盖 `attachments` 与任何未知键
一律 `E0505` 拒绝（契约在
`docs/API.md` 的 edit_journal 一节）；白名单内的值也在锁内、任何重写之前校验：
`date` 是 fragment 唯一必需字段，不能清空/删除，也不能改成非真实日历日期
（`tools/lib/schema.py` 的 `fragment_date_problem` 是这条值规则的唯一实现），
`location` 只能经空值（`null` / 空串 / 纯空白）删除且非空时必须是单行字符串，
`links` 只能经空值（`null` / 空串 / 空数组）删除且非空时必须是逗号分隔字符串或
单行字符串列表——违反一律 `E0001`（`details.field` 指明字段），文件字节不变；
`write` 一律拒绝 payload 里出现 `kind`
（`write` 写出的 journal 永远不带 `kind`），也不接受 `id` / `notes_boundary`。
完整规则只在本节描述，其他文档指向本节：

- **fragment**：唯一必需字段是 `date`。标题、topic 等是解释，不是 fragment 的
  必需字段；`verify` 与 Data Doctor 审计的 frontmatter 检查都取自这一条规则。
  新形态原始碎片（`kind: fragment` + 非空 `id`）额外受上述身份与解释保护；
  legacy `write` journal（无 `kind`）保持 `edit` 的既有可编辑语义，但 `kind`
  同样被冻结（任何 journal 都不允许经 `edit` 设置、替换、清空或删除 `kind`）。
- **digest**：必需字段是 `schema_version`、`kind`、`level`、`id`、`revision`、
  `date`、`day_boundary`、`inputs`、`written_at`；可选字段是 `written_by` 与 9 个
  宿主署名日级描述字段（修订 19 批准，M3 Slice A 落地）。键集是**封闭**的（多出任何键
  即问题），逐字段的形状规则只在本节与 §4.8 描述，实现是
  `schema.validate_digest_metadata()`（唯一实现，`verify` 与 digest 命令共用）。
  `kind` 必须恰为 `"digest"`、`level` 恰为 `"day"`、`id` 是 32 位小写十六进制、
  `revision` 是整数 ≥ 1、`date` 恰为 `YYYY-MM-DD` 且等于文件名日期、`day_boundary`
  是规范 `HH:MM`、`inputs` 的每项恰好 `{id, path, sha256}`、`written_at` 是带
  offset 的 ISO 8601 日期时间、`written_by` 是 `persona`/`harness`/`model` 中 1–3
  个单行非空字符串。`date` 与文件名日期都必须是**真实日历日期**（`date.fromisoformat`）：
  `digest_2026-02-30.md` 无论 frontmatter 写什么，都是一个被点名的问题文件，
  绝不是任何工具会匹配的 digest。9 个描述字段（CHARTER §1.10 C1 范围说明 / 修订 19）
  是 `title`/`abstract`/`location`/`weather`/`project`（各自必须是单行非空字符串）
  与 `topic`/`mood`/`tags`/`people`（各自必须是非空列表，每项是单行非空字符串；
  `topic` 的每项还必须属于 topic 词表 `tools/lib/topics.py` 的 `VALID_TOPICS`）。
  **携带任一描述字段时 `written_by` 必填且必须有效**——署名让这些字段始终是宿主
  agent 的话，而不是用户原话；不携带任何描述字段的历史 10 键 digest 仍允许省略
  `written_by`，读、校验、改写都无需迁移。Core 只校验形状并原样存读这些字段
  （旧值保存在 `.revisions/`），绝不推断、编辑或拥有其中的解释。
- **derived_index / unknown**：本包未定义规则，询问即抛 `ValueError`。
- 不传 kind 时按 fragment 处理（既有调用方的默认）。
- fragment 的 `date` 形状检查（警告级，不做日历校验）接受：`YYYY-MM-DD`，或其后
  以 `T`/一个空格连接 `HH:MM` 或 `HH:MM:SS`（秒可带小数），可再带 `Z` /
  `±HH:MM` 时区。digest 的 `date` 没有这个宽松形状：它必须是纯日期。

### 4.5 条目标签规则（entry display label）

`tools/lib/journal_files.py` 的 `display_label(title, body, path)` 是唯一的展示
标签规则，确定且纯（无 I/O）。完整规则只在本节描述，其他文档指向本节：

1. `title` 去首尾空白后非空：返回该文本，原样。
2. 否则取 `body` 第一条带文字的行（空行，以及只由 Markdown 结构符号组成的行，如
   `##`、`***`、正文中途的 `---`，都不算），去掉行首 `#` 记号与首尾空白，在第一个
   前面已有文字的 `。！？!?`（终止符保留）或第 30 个字符处截断，以先到者为准；因
   长度截断且该行还有剩余文字时追加 `…`。以终止符开头的行（如 `![图](a.jpg)`）不在
   开头处截断。
3. 否则返回不带扩展名的文件名。`body` 的第一条非空行是 `---` 时也返回文件名：那是
   一个读不出的 frontmatter 区块被当作原文保留，开头几行是 YAML，不是用户说的话。

标签只是呈现辅助：它永不取代 `title`——`title` 保持文件所写（没有即为空）。
宿主 agent 展示结果时，`title` 为空就用 `display_label`，且绝不能把标签写回
文件当标题。结果的 `kind` 字段（文件名种类，如 `"fragment"`）告诉调用方这是
哪一类条目。metadata cache 以 `display_label` 列存标签（写行时计算，读取方
不再为标签打开文件；`CACHE_VERSION_SCHEMA_VERSION` 升至 v2.2.0，存量安装重建
一次）；FTS 表不加列，来自 FTS 的结果按路径查 cache 取标签，无行时用文件名。

### 4.6 碎片更正 note 存储形态（fragment notes stored form）

碎片存的是用户本人的原话，永远不被编辑（`edit` 拒绝）。用户确认碎片里某句话说错
时，宿主 agent 用 `fragment note` 把更正作为 **note** 记在原话旁边。带 note 的文件
比不带 note 的文件多两样东西；语法只在本节描述（实现是 `tools/lib/fragment_notes.py`
的唯一语法模块，其他文档指向这里）：

- 一个 frontmatter 键 `notes_boundary`：32 位小写十六进制，随机生成（首条 note 时），
  生成时校验不出现在文件任何字节中。它作为一行文本插入在区块关闭分隔线之前，行尾
  与该分隔线一致；区块其余部分一个字节都不动（不重新序列化）。
- 文件末尾的 note 区：从第一行以 `<!-- life-index:note <boundary> ` 开头的行起，到
  文件结束。每条 note 是：

```
<!-- life-index:note <boundary> {"id":"<32 hex>","noted_at":"<ISO 8601 with offset>","by":"...","based_on":[{"path":"...","id":"..."|null,"quote":"...","sha256":"<64 hex>"}]} -->
<note text, LF, one or more lines>
<!-- /life-index:note <boundary> -->
```

  头部是单行 JSON（`ensure_ascii=False`、紧凑分隔符、键序如上），JSON 内所有 `<`
  与 `>` 写成 JSON unicode 转义（`<` / `>`），因此头部永远不可能包含
  `-->`。块与块之间恰好一个空行；note 区只含 LF，以单个 LF 结尾。
- 区之前的全部内容是用户原文。boundary 在生成时已校验不出现于原文，因此原文可以
  包含任何文字——包括长得和 note 块一模一样的文字——也永远不会因此被拒绝或误读。
  反过来，文件带合法 `notes_boundary` 而 boundary 值出现在本应是原文的行里（首条
  marker 行被改坏、或 boundary 被粘进原文）即 note 区损坏：`malformed` 为真、
  `verify` 记 issue、`fragment note` 拒绝追加（E0209）；此时的原文取**第一个包含
  boundary 值的行之前**的全部内容（其后的一切不再可信）。带 boundary 而完全没有
  note 区（boundary 既无 marker 行也未泄漏）不算损坏：整篇正文都是原文。note 区在
  解析前把行尾归一为 LF（CRLF / 孤立 CR → LF），文本读者（`read_text` 的通用换行）
  与字节读者因此读到同一份 note；追加的新 note 仍以 LF 写入。
- 存储区块若无法在不改变语义的前提下多收一行，首条 note 即被拒绝（`E0202`
  `not_round_trippable`，字节不变）：末字段为块标量（`key: |`）、根为流映射
  （`{...}`）、区块内带 `...` 文档结束标记等序列化器自己永远不会写出的形态。
  关闭分隔线就是文件最后几个字节、其后连行尾都没有的文件同样被拒绝。
- 新文件字节 = 旧文件字节，仅追加 (a) 首条 note 时插入的那一行 frontmatter 与
  (b) 分隔符与 note 块。分隔符：旧字节以 LF 结尾则一个 LF，否则两个 LF。替换前在
  `journal_rewrite.py`、`verify_outgoing_journal` 旁边用同一拒绝
  （`OutgoingJournalRefused`，零写入）核验：老后缀是新后缀的字节前缀；新区块至多
  比老区块多插入的那一行；reader 读回的元数据恰好多出 `notes_boundary`（类型敏感，
  `_same_value`）；reader 读回的原文与旧文件一致；读回的 note 恰好是旧 note 加上
  新的那条。note 不保存 revision：没有任何内容被移除。
- frontmatter 没有合法 `notes_boundary` 的文件没有 note：整个正文都是原文，无论其
  内容是什么。`notes_boundary` 不能经 `edit` 设置、修改或删除（新形态 fragment 上
  是身份字段 E0505；其他文件与 `content` 键同款 E0001 拒绝）。

**读者**：共享解析路径默认给每个读者**原文**——`parse_journal_file` 的 `_body`
（及其派生 `_title` / `_abstract`）与直接使用 `parse_frontmatter` 正文的读者都经
`split_fragment_notes` 分离；要读 note 的读者向同一函数索取。标签与字数
（`journal list`、timeline、on-this-day、生成索引、metadata cache）只取原文；FTS、
L3 内容搜索、index-tree content terms、`aggregate` 词条谓词索引原文 + 各 note 的
`text`（头、标记、`by`、id、quote 一律不入）；`fragment add` 去重只比较原文；
entity 候选提取、`verify` 附件扫描、maintenance 链接审计只扫原文；`journal get` /
`batch-get` / `search --read-top` 的正文是原文、note 单独返回（note 区损坏时
`notes_malformed: true`，`verify` 记为一条 issue）；`backup` 保持字节复制不变。
`search` 对带 note 区的结果用同一份分离结果给出 `matched_in`（`"original"` / `"note"` /
`"both"`，字段语义见 `docs/API.md`）。
note 区损坏的文件：`fragment note` 拒绝在其后追加（E0209），原文照常可读。

### 4.7 条目身份（entry identity）

每个 entry 文件在自己的 frontmatter 里携带一个持久 `id`。规则只在本节描述（实现是
`tools/lib/entry_id.py` 的唯一 id 模块，其他文档指向这里）：

- **生成**：新建条目由创建它的命令生成一个 `new_entry_id()`（`uuid4().hex`）并存
  进 frontmatter——`write`（每次调用生成一次，该调用内的序号重试复用同一个 id），
  `fragment add`，以及两条 import 发布路径（每次发布的日志生成一次，识别到"已发
  布"的恢复保留该文件里已存的 id）。id 生成绝不进入共享序列化器
  （`format_frontmatter` / `format_journal_content`）——那些是重写共用的序列化器。
- **有效性规则**：存储的 id 合法当且仅当它是恰好 32 个小写十六进制字符的字符串。
  这是存储 id 处处适用的唯一有效性规则。
- **旧条目的 id 由文件原样推导，一次定终身**：
  `sha256("life-index/legacy-id/v1" + NUL + rel_path 的 UTF-8 字节 + NUL + 迁移前
  该文件的字节)` 的小写十六进制前 32 个字符。`rel_path` 是相对数据目录的路径
  （以 `Journals/` 开头、用 `/`、保留大小写、不做任何其他归一；POSIX 上反斜杠是
  目录名里的合法字符，因此路径就用 `relative_to(数据目录).as_posix()` 计算，不经
  任何会改写反斜杠的助手）；字节是锁内读取的快照，先于任何链式步骤或重新渲染，
  不做行尾或其他归一。`migrate` 用这个配方给缺 id 的文件补 id，与 schema 链在同一
  次重写里完成（一个文件绝不重写两次——两次之间崩溃会改变配方哈希的输入）。
  **确切的承诺**：两份档案副本在同一 `rel_path`
  持有逐字节相同的文件时，分别迁移会得到同一个 id；副本一旦不同（一次编辑、一次
  行尾转换、一次移动）则不同——那时让副本保持一致的办法是迁移其中一份，再复制迁移
  后的文件。
- **一旦写入，id 就是不透明的存储值**：没有任何代码重算存储 id，或拿它对照配方
  检查。`edit` 不能设置、替换、清空或删除任何文件上的 `id`（新形态 fragment 上是
  身份字段 E0505；其他文件与 `content` 键同款 E0001 拒绝）；`write` 拒绝调用方
  传入的 `id`（E0001，与 `notes_boundary` 同一保留键检查）。其他元数据编辑、正文
  编辑、`fragment note` 与 `migrate` 都保持存储 id 值不变。
- **`migrate` 的两遍次序**：先做一遍 census——每个可读的 live entry 文件的存储 id
  状态，只保留 id 字符串，且无论文件还有什么别的毛病（`schema_version` 非数字、
  有 rewrite blocker）都计入，所以跨文件重复的存储 id 在这一遍之后已知。然后逐个
  文件：读取、规划，`--apply` 时**立即替换，然后才读下一个文件**——迁移中途被普通
  编辑器改动的文件不会被陈旧快照覆盖；每次迭代之后只有该文件的小报告存活。
- **补 id 的碰撞规则**：一个将要被分配的 id 若已出现在 census 的存储合法 id 里，
  或已在本轮中被分配过，该文件以 `duplicate_id` 拒绝并点名，字节不变——绝不让
  两个文件落得同一个 id。一个只需要补 id（无 schema 步骤）的文件，重写后的
  metadata 除 `id` 外必须与旧文件读出的完全一致（类型敏感）：否则序列化器会把
  别的存储值归一掉（列表字段里的字符串被拆开、`null` 的已知字段被删除），该文件
  以 `would_change_metadata` 拒绝并点名会变的字段，字节不变；需要 schema 步骤的
  文件保持链式迁移与序列化器归一化的既有行为。
- **缺失 / 畸形 / 重复的政策**：`id` 缺失（无、null 或空白字符串）时 `migrate` 补
  一个（schema 已是当前版本的文件也会被补）；畸形值（非字符串，或不是 32 个小写
  十六进制字符的字符串）绝不替换——文件原样保留并被报告；跨文件重复的合法 id 同样
  绝不修改——每个携带它的文件路径都被报告。`verify` 的 `entry_ids` 检查（只看
  live entry 文件）把缺失记为计数与提示（`without_id` / `note`，修复命令是 `migrate`；不算 issue，
  不使 `verify` 失败——档案只是还没迁移）、畸形与重复各报 issue 并点名文件。`SCHEMA_VERSION` 不因 id 而递增：补 id 是与 schema
  链并列的第二个独立重写理由。
- **`write` 的 id 写入保障**：payload 里会成为 frontmatter 键的键（除 `content` 与
  `_` 前缀键外全部）遵守与 `edit` 更新键相同的唯一键规则
  （`frontmatter.unwritable_frontmatter_key`：非空字符串、等于自身 strip、不含换行
  或 `:`），违者以 E0001 点名拒绝、零写入——跨 `---` 行的键再也不能把生成的 id 挤
  进正文。发布前把最终渲染的日志用公共 reader 读回：存储 `id` 必须就是生成的 id，
  否则拒绝、零发布。结果里的 `id` 在日志文件提交的那一刻写入结果，此后的一切结果
  （含降级 envelope）都带着它；调用方的字典永远不会被加上 `id`。
- **按 id 读取（lookup）**：`journal get --id`（及 `batch-get` 的 id 选择器）由
  `tools/lib/entry_id_lookup.py` 的唯一查找函数解析：**文件是唯一权威**——一次
  只读扫描，候选文件与 `get --path` 会服务的文件完全一致（共享
  `tools/lib/journal_ref.py` 的 canonical 路径形状与"解析后仍在数据目录内"判
  定；更深嵌套的条目与指向数据目录外的符号链接不是候选），每个候选文件只读
  一次并解析 frontmatter；无缓存、无索引、无锁、不建目录。匹配条目的响应由该
  次扫描读到的字节构建，不重开文件。扫描是严格的：列不出的目录、读不出（含
  UTF-8 解码失败）的候选文件计入未读数。每个被请求 id 的结局：
  恰好一个文件携带→返回（扫描不完整时响应附 `data.lookup.unread_paths`）；
  多个文件携带→`JOURNAL_ID_AMBIGUOUS` 点名每个 `rel_path`，绝不静默任选；无人
  携带且扫描完整→`JOURNAL_NOT_FOUND`；无人携带且扫描不完整→
  `JOURNAL_LOOKUP_INCOMPLETE`（带未读数），绝不报 `JOURNAL_NOT_FOUND`。读取
  契约（`m16.journal.v1`）的 `id` 字段返回该存储 id（无合法 id 时为 `null`），
  `rel_path` 仍是路径。

**已删除的条目**：`journal delete` 不抹掉文件，只把条目与它独用的附件移到
`.trash/maintenance/deleted-entries/<原相对路径>`，旁边附归档 manifest。“已删除”没有另外的
登记：该位置有文件而原位置没有，就是已删除（`tools/lib/deleted_entries.py`，唯一判定处）。
编号分配、附件命名、碎片重试去重与关联检查都查这一处，所以删除过的编号不重用、迟到的重试
不会写回、指向它的链接不算损坏。

### 4.8 Day digest 存储形态（digest stored form）

一条 **day digest** 是 Host-Agent 为某个归属日撰写的叙事稿。形状规则只在本节描述
（实现是 `tools/digest/files.py`；`docs/API.md` 的 `digest` 一节只写命令契约）：

- **位置**：`Journals/<YYYY>/<MM>/digest_<YYYY-MM-DD>.md`，年/月取 digest 自己的
  归属日（不是碎片所在月）。唯一合法文件名规则是
  `journal_files.DIGEST_FILENAME_RE`（`digest_YYYY-MM-DD.md`）；其他 `digest_*.md`
  名字在种类判定上仍算 `digest`，但四个 `digest` 命令完全忽略它们。
- **每一条一个文件**：首次发布是 create-only（`os.link`），重写走修订前置条件，
  因此工具永远不会给同一天写第二个文件；同一天的并发写者由 journals 锁串行化。
  `digest pending` 把"放错位置"（不在自己归属日的
  `Journals/YYYY/MM/` 目录）或"一天多份"的 `digest_YYYY-MM-DD.md` 列进
  `digest_problems`（`misplaced_digest` / `duplicate_day_digest`），绝不静默
  覆盖或取舍。两个守卫共用同一个判定函数
  （`tools/digest/prepare.py` 的 `find_day_digest_conflicts`）：
  `digest prepare` 经 `existing_digest_report` 把这两个问题放进 `existing.problems`
  与顶层 `problems`（该日有 digest 文件时 `existing` **绝不为 `null`**），
  `digest write` 在锁内、先于重放判定以 `E0905` 拒绝——日状态不可判定时连幂等
  重放也不进行，绝不为一个日生成或移动第二份 digest 文件。文件名日期不是真实
  日历日的 `digest_YYYY-MM-DD.md`（如 `digest_2026-02-30.md`）无法归属到任何
  一天：`digest pending` 以 `invalid_digest_filename_date` 单独报告并继续扫描
  其余各日，绝不因它抛错中断。
- **字节**：UTF-8、无 BOM、只用 LF、恰好一个结尾换行。正文来自调用方（LF、去首
  尾空白），重写不重新换行、不折叠空格、不做 entity 解码。
- **frontmatter 是封闭键集**，只写这些键：
  `schema_version`（`SCHEMA_VERSION` 整数）、`kind`（恒为 `"digest"`）、`level`
  （恒为 `"day"`）、`id`（32 位小写十六进制；首次写入生成，重写与重放永不重新
  生成）、`revision`（整数 ≥ 1，首次为 1，此后每次 +1）、`date`（归属日，必须等
  于文件名日期）、`day_boundary`（本修订写入当天所用的日界，`HH:MM`：首次写入
  恒为自然日 `"00:00"`；重写沿用既有 digest 自己的存储日界，因此幂等重放永远
  成立——配置里的 `digest.day_boundary` 已退役，不再有任何命令读取它）、`inputs`
  （每个当日碎
  片一项，键恰好 `id` / `path` / `sha256`，顺序见 §4.10；`sha256` 是碎片**原始字
  节**的 sha256）、`written_by`（可选，`persona` / `harness` / `model` 中 1–3 个
  键，自报，除形状外不再校验）、`written_at`（带 offset 的 ISO 8601 日期时间，秒精
  度，本机时区），以及 9 个可选的日级描述字段（形状见 §4.4：`title`/`abstract`/
  `location`/`weather`/`project` 单行非空字符串，`topic`/`mood`/`tags`/`people`
  非空单行字符串列表，`topic` 每项属于 `VALID_TOPICS`；**携带任一字段时
  `written_by` 必填**），以及 1 个独立的可选结构关系字段 `related_entries`
  （修订 21，已落地：规范 `Journals/YYYY/MM/(life-index_...|digest_...).md`
  单向出链列表，最多 10 项，禁自链、禁重复、禁指向 `.revisions/` 或已被覆盖的当日原始碎片，
  不强制要求 `written_by`；`digest write` 省略时保留既有链接、显式列表替换、显式 `[]` 清空并
  省略键，并可通过确定性仅改关系的 `digest link` 生成新修订）。上述 9 个描述字段是宿主署名的描述元数据，按存储原样作为**平铺的顶层键**
  写入 frontmatter（请求里给了哪些键就写哪些键，没有就不写）；写请求对这些字段是
  **全量替换**：重写时省略某个描述字段，即从新修订中移除它。文件字面上多出任何其他键
  即拒绝重写，而不是静默丢掉它。
- **序列化顺序**由共享序列化器决定（`schema_version` 最前，然后 `FIELD_ORDER` 中
  出现的键按其表序——9 个描述字段按 `title`、`location`、`weather`、`mood`、
  `people`、`tags`、`project`、`topic`、`abstract` 的相对顺序排在 `date` 与
  `kind`/`level`/`id` 之间（`title` 在 `date` 之前）——最后其余键按写入顺序）：
  `schema_version`、`title?`、`date`、`location?`、`weather?`、`mood?`、`people?`、
  `tags?`、`project?`、`topic?`、`abstract?`、`kind`、`level`、`id`、`revision`、
  `day_boundary`、`inputs`、`written_by?`、`written_at`（带 `?` 的键只在有值时
  出现）；`date` 不加引号，其余字符串加双引号，`inputs` 是每项一行的 flow 风格
  列表。
- **写前自检**（任何发布动作之前）：既有文件的 frontmatter 必须能被
  `frontmatter_rewrite_blocker` 无损写回（否则 `E0202`）；渲染出的字节必须能被
  `split_journal_bytes` 切开、切出的区块与重新渲染的区块逐字节相同、重新解析得到
  的 mapping 与目标 mapping 类型敏感地相等。失败即 `E0202`
  `not_round_trippable`，零写入。
- **上一修订的存储**：`Journals/<YYYY>/<MM>/.revisions/digest_<D>.rev<N>.md` 保存
  被替换文件的**原字节**（它自己的 frontmatter 里 `revision: N`）。名字只给
  create-only 发布一个目标；**发现**按文件 frontmatter 里的 `revision` 值，绝不按
  文件名时间或名字里的数字。`.rev<N>.md` 与 `edit` 的时间戳形态
  （`<stem>_*.md`）不可能混淆，`.revisions/` 又是点目录，任何共享 journals 枚举器
  都看不到它（§4.2）。发布顺序固定：先把新字节落到同目录独占临时文件并 fsync、
  读回比对；再把上一修订 create-only 发布并 fsync；最后 `os.replace` 正文文件。
  目标已存在且字节相同（发布后、替换前崩溃）视为已发布并复用；字节不同则
  `E0903 revision_sidecar_conflict`。因此不存在"正文已是 N+1 而 rev N 缺失或残缺"
  的状态。
- **读优先于写**：`digest write` 先读既有文件并判定它是不是可读的 day digest
  （`E0905`），然后才做重放与前置条件判定，最后才轮到 §4.3 的重写屏障。一个读不出
  frontmatter 的既有 digest 因此报 `E0905`，而不是 `E0202`。
- **不入派生存储**：digest 不产生 FTS 行、metadata cache 行、生成索引条目、entity
  候选或 `pending_writes` 条目；它不被搜索（`journal_files` 的 kinds 规则与
  `is_live_fragment_path()` 准入谓词）。digest 的派生投影仅限 C3 现役日稿投影
  （下条）以及修订 21 批准的确定性关系图投影（`entry_relations` / `backlinked_by` 与跨种类共享
  `related_candidates` 池，已落地）；FTS5、per-fragment metadata cache 行、`content_term` 词表、entity 候选/
  邻居、C8 原话与 `journal get/batch-get` 目标准入保持严格 fragment-only（零 digest 泄漏）；
  digest 的读取入口是 `digest show`，宿主绝不用 `journal get/batch-get` 读 digest。
- **C3 现役日稿投影（修订 19，M3 Slice B 已落地）**：现役、结构有效的 day digest
  的署名描述元数据被确定性投影进可重建的 Index B 与月/年索引，作为与条目分开计数
  的 digest 指针。准入规则只有一个实现（`tools/digest/admission.py` 的
  `scan_digest_admission`，`tools/index_tree` 与 `tools/generate_index` 共同消费）：
  文件名匹配 `DIGEST_FILENAME_RE` 且日期是真实日历日、恰好位于自己的 canonical
  `Journals/<YYYY>/<MM>/` 目录、同一天全档没有第二份 `digest_<day>.md`、且
  `read_digest_file().problems` 为空（遗留 10 字段 digest 与带元数据 digest 同样
  准入）。任何未准入的 digest 文件（放错位置、一天多份、文件名日期非法、读不出、
  或 `problems` 非空）不参与投影，并以 `digest_skipped`
  （`{"path", "reason"}`）单独列出——绝不混进碎片扫描的 `exhaustive_reasons`。
  §4.12 的读时过期规则高于投影：**过期的 digest 在被重写前继续投影**，任何投影都
  不物化 `stale` 标记、也不隐藏过期 digest。投影形态：
  - **Index B**（`m31.index_tree.index_b.v1`）：root/year/month 三层 frontmatter
    带三个显式计数——`entry_count`（仅用户 journal/fragment 文件，绝不被 digest
    膨胀）、`digest_count`（范围内准入 digest 数）、`day_count`（用户条目日期与
    准入 digest 日期并集的去重日历日数）。`_source_hash` 覆盖范围内条目文件字节、
    准入 digest 文件字节与 skip ledger，因此 digest 创建、纯元数据重写或删除都会
    使相关 scope 陈旧并触发重建；物化器重算时使用与渲染 Markdown/manifest 同一份
    读取快照。月文档新增 `## Digest Pointers`（日期、展示标签、相对路径、覆盖输入
    数）与 `## Digest Facets`（6 个 facet 按 digest 计数，每个 canonical 值每个
    digest 至多计 1），与条目 facet 表完全分开。`discover`/`navigate` 新增
    `scope_counts` / `match_counts`、顶层 `digest_count` / `day_count` /
    `digest_skipped`、各 facet 的 `digest_values`，`navigate` 另有
    `digest_pointers` / `digests[]`（`kind: "digest"` 的匹配 digest 对象）。多
    facet AND 过滤**按记录**执行（同一天的 write journal 与 digest 绝不合并字段凑
    条件）；`content_term` 词表与过滤、entity 操作永不匹配 digest。
  - **月/年索引**（`generate_index`）：`index_YYYY-MM.md` frontmatter 新增
    `digests`（月内准入 digest 数）与确定性 `source_signature`（覆盖月内用户文件
    与准入 digest 的字节，快速路径据此校验缓存，杜绝同计数重写/编辑读到陈旧汇
    总）；`topics`/`moods`/`locations`/`people`/`notable_tags` 聚合结构化 `write`
    journal 与准入 digest（每个文档每个值至多贡献一次；新形态原始碎片进入紧凑的
    `## 原始碎片` 段，不再渲染空六列墙）；主表含 `[整理稿]` digest 行（覆盖 N 条）；
    仅含 digest 的月/年照常生成。`by-topic/` 保持 fragment-only。
  - **`digest write` 非阻断 post_commit 刷新**（仅在真实首写或重写提交后，幂等
    重放零写入零刷新）：`legacy_indices` 恒为 `skipped`
    （`reason: "legacy_markdown_on_demand"`）——默认 digest write/link 不再重建
    人类可读 Markdown 月/年/根索引，它们是 `life-index generate-index` 的按需
    产物；仍活跃的刷新是 `refresh_index_b()`（Index B 增量）。Index B 刷新成功时
    `write_outcome: "success"` 且 `index_b` 记录 `status: "complete"`
    （`phase: "post_commit"`，`blocking: false`）；失败时提交仍返回
    `success: true` 但 `write_outcome: "success_degraded"`，失败记录带显式
    `recovery_strategy`（`life-index index-tree ensure --json`）。

### 4.9 Digest 引用语法（digest quote grammar）

正文里声明"这句话来自哪条碎片"的唯一方式是**块引用**，语法只在本节描述（实现是
`tools/digest/quotes.py`；引用是否逐字存在的唯一规则在
`tools/lib/quote_check.py`）：

- **先归一**：正文按 LF 归一（CRLF/CR → LF）再解析，整份文件的字节与原样无关。
- **行分类，按序判定**：① 顶层 fenced code block 内的一切都是不透明文本——块引用语
  法在里面不生效；块引用里的 `> ``` ` 不算围栏。围栏规则按 CommonMark：开栏行最多
  3 个前导空格 + ≥ 3 个反引号或波浪号，**反引号围栏的 info string 不得含反引号**
  （含反引号的行是普通段落，`~` 围栏的 info string 可以含反引号）；闭栏行最多 3 个
  前导空格、同一种字符、长度**不短于**开栏行，且其后只允许空格/制表符（后跟文字或
  缩进 4 格都不算闭栏）。② `^ {0,3}>` 开头的行是块引用行：去掉一个 `>`，再去掉至多
  一个空格**或制表符**（`>\tfoo` 引用的是 `foo`），行尾空格/制表符去掉，得到该行内
  容。③ 其他行是普通文本，结束当前块。
- **块是一段极大的连续块引用行**：空行、非块引用行都结束它；只去掉一层标记，因此
  `> > inner` 引用的是 `> inner`。块文本 = 各内容行用 `\n` 连接，再对整个文本去首尾
  空白（因此“标记单独占最后一行”能引用上面的正文），内部逐字节保留。
- **来源标记**：只看块的**最后一条内容行**。该行以 `〕` 结尾、从行内**最后一个**
  `〔` 到结尾的片段内部不含其他 `〔` / `〕`、且方括号内的文本**正好**匹配
  `^[0-9a-f]{8,32}$` 时，这个块是**声明了来源的引用**；标记及紧邻其前的空格从引文
  中移除。其余一切都**不是**声明：方括号里太短、太长、含大写、被空格填充或写着文
  字（如 `〔see appendix〕`），这个块就是普通 Markdown——不检查、永不拒绝，只在结
  果的 `unchecked_blockquotes` 里按 `body_line`（块首行的 1 基行号）列出，供作者
  自查。
- **标记在声明之外**：一条非围栏行以合法标记结尾、又不是某个已识别声明的最后一行
  时，它不会静默消失：
  - 读者会把它看成引用而工具无法检查的位置——列表项里的块引用（`- > …`、`1. > …`
    等）或紧跟在块引用行后的续行（lazy continuation）——写入被拒绝：`E0904
    marker_outside_quote`（`body_line`、`marker`）；
  - 其余（普通正文里的标记，例如指路用的引用）被接受，并列进响应的
    `unchecked_markers`（`body_line`、`marker`），告诉作者它没有被当成引用检查。
  无效的“标记形状”（规则 6–9）仍然只是普通 Markdown，不拒绝也不列入。
- **解析与检查**（`digest write`）：前缀只在**本次写入的 `inputs` id 集合**里解析；
  恰好一个匹配才继续，无人匹配 → `E0904 source_unknown`（`details.input_ids` 列出
  全部 id），多个匹配 → `E0904 source_ambiguous`（`details.candidates` 列出完整
  id，提示用更长前缀）。引文为空 → `E0904 quote_empty`。最后，引文（LF 归一）必须
  是碎片**原文**（`split_fragment_notes(...).original_text`，note 区已剔除）逐字
  的子串：不做空白折叠、不做大小写折叠、不做 Unicode 归一、不做模糊匹配。只存在于
  note 里的文字永远不可能被引用。任何一次拒绝都零落盘：没有修订副本、没有临时文
  件、没有替换。
- 当天没有任何引用声明的碎片在结果 `fragments_not_quoted` 里按日序列出——只是信
  息，永不构成拒绝。

规则表（正文片段按 LF）：

| # | 输入 | 解析结果 |
|---|---|---|
| 1 | `> some words 〔5bad8594〕` | 声明，前缀 `5bad8594`，引文 `some words` |
| 2 | `> first line`⏎`> second line 〔5bad8594〕` | 声明，引文 `first line\nsecond line` |
| 3 | `>no space 〔5bad8594〕` | 声明，引文 `no space` |
| 4 | `> said 〔5bad8594〕 〔5bad8594〕` | 声明一次，引文 `said 〔5bad8594〕` |
| 5 | `> 〔5bad8594〕` | 声明，引文为空 → 写入时拒绝 `quote_empty` |
| 6 | `> said 〔5BAD8594〕` | 不是声明；普通 Markdown，列入 `unchecked_blockquotes` |
| 7 | `> said 〔5bad85〕` | 不是声明；同上 |
| 8 | `> said 〔see appendix〕` | 不是声明；同上 |
| 9 | `> said 〔 5bad8594〕` | 不是声明；同上 |
| 10 | `> line one`⏎``⏎`> line two 〔5bad8594〕` | 两块：第一块不是声明，第二块声明 |
| 11 | `> > inner 〔5bad8594〕` | 声明，引文 `> inner`（只去一层标记） |
| 12 | ` ```text`⏎`> x 〔5bad8594〕`⏎` ``` ` | 在围栏内：不是块引用，没有声明 |
| 13 | `    > x 〔5bad8594〕` | 4 个前导空格：不是块引用，没有声明 |
| 14 | `> x 〔5bad8594〕  ` | 声明，引文 `x`（行尾空白先去掉） |
| 15 | `> a`⏎`> b 〔5bad8594〕`⏎`plain continuation` | 声明，引文 `a\nb`；普通行结束该块 |
| 16 | CRLF：`> a\r\n> b 〔5bad8594〕\r\n` | 先归一为 LF，结果同 #2 |
| 17 | `> 跑了五公里`⏎`> 〔5bad8594〕` | 声明，引文 `跑了五公里`（标记单独占最后一行） |
| 18 | 开栏行「三个反引号 + 空格 + `` a`b ``」⏎`> x 〔5bad8594〕` | info string 含反引号 → **不是围栏**；第 2 行是声明，引文 `x` |
| 19 | 开栏行「三个 `~` + 空格 + `` a`b ``」⏎`> x 〔5bad8594〕`⏎三个 `~` | `~` 围栏的 info string 可含反引号 → 在围栏内，没有声明 |
| 20 | 三个反引号开栏⏎`> x 〔5bad8594〕`⏎五个反引号闭栏⏎`> y 〔5bad8594〕` | 更长闭栏合法；`> y …` 是声明 |
| 21 | 五个反引号开栏⏎`> x 〔5bad8594〕`⏎三个反引号闭栏 | 更短闭栏不闭栏 → `> x …` 在围栏内，没有声明 |
| 22 | 三个反引号开栏⏎`> x 〔5bad8594〕`⏎缩进 4 格的反引号行 | 缩进超 3 格不闭栏 → 没有声明 |
| 23 | `>\tfoo`⏎`>\tbar 〔5bad8594〕` | 声明，引文 `foo\nbar`（`>` 后一个是容器语法） |
| 24 | `- > x 〔5bad8594〕` | 不是块引用；标记在列表项里的块引用上 → 写入拒绝 `marker_outside_quote` |
| 25 | `> a 〔5bad8594〕`⏎`and more 〔5bad8594〕` | 第 2 行是续行 → 拒绝 `marker_outside_quote` |
| 26 | `see the note 〔5bad8594〕` | 普通正文：接受，列入 `unchecked_markers` |

### 4.10 日归属与日内排序（day attribution and ordering）

一条碎片属于哪一天、在这天里排第几，只由它的 frontmatter、文件名和设置里的日界
决定（实现是 `tools/digest/attribution.py`；日界设置在
`docs/API.md` 的 `digest.day_boundary`）：

- **日界** `b` 是 `HH:MM`，**恒为自然日 `"00:00"`**（M1A 起 `digest.day_boundary`
  配置退役：`tools/lib/config.py` 的 `get_day_boundary()` 固定返回 `"00:00"`，
  遗留的非法配置键被忽略、绝不报 `E0003`；`canonical_day_boundary()` 只用于
  校验**已存 digest 的** `day_boundary` 与 write 回传的 `snapshot.day_boundary`）。
  "墙钟"是表达时间**去掉 UTC offset** 后的本地读数，绝不换算时区。规则 1–3 的
  归属日是 `(墙钟 − b).date()`；规则 4–5 直接用日期本身，**不**减日界。`"00:00"`
  时三条减法规则都等于墙钟日期本身。
- **优先级**（按序尝试，解析不了就落到下一条，永不因此拒绝 digest）：

  | # | `rule` | 来源字段 | 条件 | 归属日 |
  |---|---|---|---|---|
  | 0 | `date_time` / `date_plus_time` / `date_only` | 显式 `date` | `date` 可解析（date-time 或纯日期）**且** `expressed_at` 也可解析，且 `date` 的日历日 **不等于** `expressed_at` 墙钟日历日（显式历史补录：归档日≠说话日） | 规则 2/3/4 的同款归属（date-time 减日界；纯日期不减） |
  | 1 | `expressed_at` | `expressed_at` | 可解析为 ISO 8601 日期时间（offset 可选，`Z`/`z` 视为 `+00:00`） | `(墙钟 − b).date()` |
  | 2 | `date_time` | `date` | `YYYY-MM-DD` + `T`/空格 + `HH:MM[:SS[.fff]]`（offset 可选） | `(墙钟 − b).date()` |
  | 3 | `date_plus_time` | `date`（纯日期）+ `time` | `time` 是 `HH:MM[:SS]` 字符串或整数（≤ 1439 为分钟，否则秒）；读取规则由 `tools/lib/legacy_time.py` 唯一实现，`aggregate` 与 digest 共用 | `(墙钟 − b).date()` |
  | 4 | `date_only` | `date` | 纯 `YYYY-MM-DD` 且没有可用的 `time` | 该日期，不减日界 |
  | 5 | `filename_date` | 文件名 | 没有任何可用日期字段 | 文件名日期（`journal_files.fragment_date_from_filename`），不减日界 |

  规则 0 是**显式归档 `date` 与 `expressed_at` 分歧时的唯一例外**：`fragment add`
  新增可选顶层 `date` 后，历史补录可以让 `date`（归档日）不同于 `expressed_at`
  （真实说话时刻）——两者日历日不同时，归属日与日内排序瞬间均跟随显式 `date`
  （`date` 为纯日期时排序瞬间为该日午夜 `"day_start"`，`date` 为 date-time 时取
  其自身墙钟/offset；碎片物理存放于归档日的月份目录，`prepare` / `write` 的单月
  窗口因此能直接读到它）。两者日历日**相同**时（既有全部碎片与同日显式 `date`），
  规则 0 不触发，规则 1 原样生效（`rule="expressed_at"`、`has_offset`、真实 UTC
  `instant` 与日界平移全部保留）。`date` 解析不了时不触发规则 0，照旧落到规则 1–5。

- **日内排序** = `(排序瞬间, rel_path)` 升序。排序瞬间：来源带 offset 时是真实
  UTC 瞬间（`instant_source: "offset"`）；否则把墙钟当作 UTC（`"wall_clock"`——
  没有 offset 时真实瞬间不可知，这样至少让顺序确定且可解释）；`date_only` /
  `filename_date` 取该日 `00:00:00`（`"day_start"`），因此只有日期的旧条目排在当
  日的定时条目之前。这个顺序同时是 `snapshot.inputs`、写入的 `inputs` 数组与
  `fragments_not_quoted` 的顺序。
- **当天扫描窗口**：碎片由 `fragment add` 按其**归档日**（显式 `date` 优先，缺省
  为 `expressed_at` 墙钟）的月份归档、文件名也取该归档日，而归属于 `(墙钟 − b).date()`
  （纯日期不减日界）。`digest prepare` / `digest write` 只扫**当天
  的窗口**（`tools/digest/prepare.py` 的 `day_month_keys(day, day_boundary)`）：
  日界 `"00:00"` 时归属日就是墙钟日期，窗口是**单个月份目录** `{YYYY/MM}`；遗留
  digest 存储的非 `"00:00"` 日界会把凌晨碎片挪到前一天，窗口是 `{D, D+1}` 的月份
  目录（含跨月、跨年）。窗口按**直接父目录**计：只有**直接**放在月份目录里的碎片
  才是这一天的材料；嵌套子目录（如 `Journals/2026/04/import/`）里的碎片不进
  `scan_day` / `snapshot.inputs`，`digest pending` 用同一条直接父目录规则把它列为
  `misfiled`——`prepare` 与 `pending` 对"这一天有什么"永远一致。扫描用共享枚举器
  （`iter_journal_files_of_kind(..., unreadable=[...])`）并在无法列举、无法读取
  时**报告**而不是当成"没有"。
- **三态日界契约**（一份 digest 的"哪一天"由它自己决定）：
  1. **新写入 / 无既有 digest**（`prepare` 无可读既有 digest 时、`write` 首写、
     `pending` 的 pending 日判定与 `current_day`）：固定 `"00:00"` 自然日。
  2. **既有有效 digest**（`prepare` 对已有有效 digest 的日、`write` 的重写与
     幂等重放、`pending` 的 stale 判定、`show` 现役文件）：用**该 digest 自己
     存储的** `day_boundary` 评估输入——遗留 `"04:00"` digest 因此不会因配置
     退役而假性过期（`day_boundary_changed` / `source_missing`），其幂等重放
     仍然成立；重写记录的 `day_boundary` 沿用既有值。
  3. **`show --revision N`**：用**被选修订自己存储的** `day_boundary` 校验引用
     与输入。
  归属函数是纯函数：已经全档扫描过一次的读者（`pending` / `show`）用
  `day_records_for_boundary(archive, day, boundary)` 从内存里的 frontmatter
  重算归属，不重读文件。
- **已知边界与它的报告**：单目录（`"00:00"`）窗口有一个盲点——碎片的日期字段在
  写完之后被人改过，于是它归属的日与它**物理所在**的月份对不上，不在它的归属日
  自己的月份目录里；落在月份目录**嵌套子目录**里的碎片同样不在它的直接父目录
  窗口里。`digest prepare` / `digest write` 的窗口扫描**看不到**它们
  （这是窗口定义本身，不是遗漏）；发现它们的责任在 `digest pending` 的全档扫描：
  归属函数返回 `attribution.folder_month`（碎片物理所在月份，按直接父目录计），
  `pending` 用它和归属日自己的月份目录窗口比对，不等就列为 `misfiled`（`path` /
  `attributed_day` / `folder_month`），并用 `covered_by_legacy_digest` 区分两种
  情形：真放错（`null`）与被遗留非 `"00:00"` digest 的跨月窗口合法覆盖（给出
  覆盖它的 digest 的 `date` / `day_boundary` / `rel_path`）。只报告，绝不移动或
  改写任何碎片；重新归档是用户的事。
- **pending 的触发与遗留覆盖**：`digest pending` 的 pending 判定与 `scan_day` /
  `snapshot.inputs` 解耦——一个无 digest 的日只有含**至少一条未覆盖的新形态原始
  碎片**（`is_new_form_fragment`）才进 pending；只含结构化 `write` journal 的日
  不进 pending（对它显式 `digest prepare` / `digest write` 仍然可用）。某条原始
  碎片已被一个**有效且位置正确**的遗留非 `"00:00"` digest 覆盖时，不得在
  `"00:00"` 归属日上再触发一个重复的 pending 条目（例如遗留
  `digest_2026-03-31`（`"04:00"`）已覆盖 `2026-04-01T02:00:00+08:00` 的碎片，则
  `2026-04-01` 不因此进 pending）。覆盖是**严格**判定，一条不少：
  1. 该 digest 的存储 `inputs` 必须以 **path 和 id 一起**点名这条碎片——只按
     path 匹配会把"改了 id 的同一路径"误判成仍被覆盖；
  2. 把这条碎片按该 digest 自己存储的日界**重新归属**，必须仍落在该 digest 的
     归属日，且处于该日的目录窗口内——`02:00` 的碎片被改到 `08:00` 后不再被
     `"04:00"` digest 覆盖，会在它的自然归属日上重新触发 pending。
  有结构问题、放错位置或重复的 digest 一律**不参与**覆盖判定（它们已在
  `digest_problems` 里点名，无权决定别的工作是否存在）。反向的漏报也有守卫：
  一条原始碎片按自然日归属到 D、D 自己的有效 digest 用遗留日界且不含它、又没有
  任何其他有效 digest 的评估窗口覆盖它时，它既不进 pending（D 有 digest）、也不进
  任何 stale（各 digest 的日界都不含它）——`digest pending` 把它列为
  `scan.problems` 里的一条 `orphaned_by_legacy_boundary`（`path` / `date` /
  `legacy_digest_date`），并使 `scan.complete` 为 `false`，绝不让任何碎片在
  "一切照旧"的报告里无声消失。

### 4.11 Digest 快照问题（digest snapshot problems）

`digest prepare`、`digest write` 与 `digest pending` 共用同一份问题列表；
只要有任一条问题，这一天就**不可写**，且碎片绝不会被静默丢弃：

| `kind` | 含义 | 字段 |
|---|---|---|
| `missing_id` | 碎片没有可用 `id`（`classify_stored_entry_id` 判为 `missing`；读不出 frontmatter 也一样） | `path` |
| `malformed_id` | 存储的 `id` 不是 32 位小写十六进制 | `path`、`id` |
| `duplicate_id` | 同一天两条或更多碎片共用一个合法 `id` | `id`、`paths` |
| `unreadable` | 字节读不出或不是 UTF-8 | `path`、`detail` ∈ `os_error` \| `not_utf8` |
| `unreadable_directory` | 该日的月份目录无法列举，因此当天集合未知 | `path` |
| `unattributable` | 文件读得出、但归属不到任何一天（文件名日期不是真实日历日，且没有可用 `date` / `expressed_at`） | `path` |

排序：先按 `path`、再按 `kind`。`snapshot.complete` 在有问题时为 `false`，`digest
write` 以 `E0900` 拒绝。`unattributable` 同时出现在响应的 `scan.problems` 里：它不是
任何一天的材料，但一天的窗口目录里出现它时，那一天同样不可写——`prepare` 与
`pending` 用同一个窗口规则（`day_folder_problems`）得出这份问题，因此两者的
`writable` / `complete` 不会互相矛盾。既有 digest **文件本身**的结构问题不在这份列表里，而是
`prepare` 的 `existing.problems`（形状见 `docs/API.md` 的 `E0905` 一行）：一个是
"这一天能不能写"，一个是"那一个文件能不能读"。

### 4.12 Digest 读时过期（digest staleness on read）

digest **不记录**"我是不是还新鲜"：没有任何字段、缓存或后台任务维护这个状态。过期
只在读取时算一次——`digest show` 对现役文件算，`digest pending` 对全档每一个 digest
算。计算方式是同一个比较函数（`tools/digest/prepare.py` 的 `day_differences`），
`digest write` 拒绝过期快照（`E0901`）用的也是它，因此三处的差异集合永远一致：

| `kind` | 含义 | 字段 |
|---|---|---|
| `added` | 现在归属该日、但不在修订的 `inputs` 里的碎片 | `path`、`id`、`sha256` |
| `missing` | 修订的 `inputs` 里、现在归属不到该日的碎片 | `path`、`expected`（存储的 sha256） |
| `content_changed` | 同一路径、同一 id，但原始字节的 sha256 变了 | `path`、`expected`、`actual` |
| `id_changed` | 同一路径，但存储 id 变了 | `path`、`expected`、`actual` |
| `day_boundary_changed` | 写入回传的 `snapshot.day_boundary` 与写入当天实际评估用的日界不同（首写恒 `00:00`、重写为既有 digest 的存储值；配置来源已退役） | `expected`、`actual` |

规则要点：

- 比较按 `path` 配对，`inputs` 的顺序不参与；`day_boundary_changed` 永远排在最后。
- **一天只有一份碎片集合**：当天窗口（§4.10）之外、但归属该日的碎片（`misfiled`）
  不属于这一天——`prepare` / `write` 看不到它，`show` 与 `pending` 也不把它算进差异，
  否则会出现“永远过期、任何重写都修不好”的一天。三个命令因此给出同一个差异集合。
- **不能完整扫描的一天不算“已过期”，也不算“没问题”**：该日窗口目录里有读不出/无法
  归属的候选文件（或目录无法列举）时，`show` 报 `scan.sources.complete: false`，
  `pending` 在该日的条目里给出同样的 `problems`（`reasons` 可能为空）。一个 digest
  只有在 `reasons` 与 `problems` 都为空时才算 `up_to_date`。
- 过期**不是**完整性问题：它不写文件、不进 `verify`、不删除也不重指向任何东西。
  一个所有来源都消失的 digest 照样服务，每个输入各一条 `missing`。
- 历史修订（`digest show --revision N`）不做这个判定：历史是对当时那一天的记录，
  不是对今天的断言（响应里 `stale` 为 `null`）。
- 过期只说明"材料变了"，不说明 digest 写得对不对：是否重写由宿主 agent 判断。
- 读取成本：`show` 的“当天输入”与“回复”来自**一次**全档遍历（同一份已读记录，用
  §4.10 的同一个窗口规则筛出当天），每个碎片文件与每个存储修订最多读一次；
  `pending` 同样是一遍碎片、一遍 digest。

### 4.13 Steward 存储形态（steward stored form）

**alfred.md** 是一份用户拥有的常设文档（§4.1，C8）：五段固定结构，装着人格设定、
长期背景、要留意的事、长期吩咐与未完事项。用户拥有内容并可以**手改**；工具守护
形状与引用，从不评判、从不修复、从不揣测内容。形状规则只在本节描述（实现是
`tools/steward/files.py`；`docs/API.md` 的 `steward` 一节只写命令契约）：

- **位置**：数据目录根的 `alfred.md`，全档恰一份；没有按月/按日放置。
- **字节**：UTF-8、无 BOM、只用 LF、恰好一个结尾换行、行尾无空白。
- **frontmatter 是封闭四键集，全部由工具写入、调用方给的值一律忽略**：
  `schema_version`（恒为 `1`）、`revision`（整数 ≥ 1，首次为 1）、`written_at`
  （带 offset 的 ISO 8601 日期时间，秒精度，本机时区）、`body_sha256`——**本次
  写入的 body 区字节**（闭合 `---` 分隔行之后的一切，含结尾换行）的 sha256。它是
  文件自带的唯一完整性事实：`show` 每次读取重算（`written_bytes_verified`），
  `write` 也重算；不成立即"这些字节不是上一次工具写下的"（手改过）。没有额外的
  状态文件要备份、恢复或丢失，状态随每一份拷贝与每一次恢复走。
- **结构**：区块 + 空行 + 五段固定顺序 `## persona`、`## about`、`## watch`、
  `## rules`、`## open`（标题行必须逐字是这个形状，多字、换级、乱序、缺失、重复
  都是命名问题）。
- **`persona` 段**是自由散文（0 行或多行，逐字保留）；这一段里 `- ` 开头的行是
  普通散文，**永不**解析成条目。
- **四个条目段**（`about` / `watch` / `rules` / `open`）：每行一个条目；空行忽略；
  其余任何行（散文、标题、非条目 Markdown）都是命名问题（`stray_line`，带 1 基
  行号）——读照样返回原文，写拒绝，工具绝不修复。
- **条目行**（一行一个条目，diff 可读）：`- <8位小写hex id> <text> ⤷ <source>`。
  分隔符是 ` ⤷ `（U+2937，两侧各一个空格；选它如 digest 选 〔〕一样只为罕见）。
  text 逐字保留（双空格、内嵌标点都保留），可以为空（纯指针条目），但**不得含
  ⤷ 字符**（含即 `separator_in_text`，fail-closed，绝不重切分）；id 由调用方
  （宿主 agent）新造（`uuid4().hex[:8]` 式随机 8 位小写十六进制）。工具检查的
  只有两条：同一请求内一个 id 不得出现两次；`withdrawn` 点名的 id 不得出现在
  同一请求里。工具不追踪历史，因此**不**承诺 id 跨请求不复用；指针检查对
  请求里的每一条指针生效（见下），所以一次写入不可能留下悬空指针。
  source 按序匹配：
  1. **碎片来源（存储形态）**：`<32位hex> ⤷ <64位hex> ⤷ <quote>`——碎片 id、该
     碎片**被工具核验当时**全文件字节的 sha256、用户原话逐字。quote 是**行剩余
     部分**，没有闭合符：可以含 ` ⤷ `、`→`、`〔`、`〕` 与除换行外的一切字符
     （一行一个条目，多行引用因而不可能）。
  2. **碎片来源（仅请求的 pending 形态）**：`<32位hex> ⤷ - ⤷ <quote>`——sha 槽
     是字面 `-`，只在 `steward write` 请求里合法：工具解析碎片、核验逐字后把当前
     文件 sha256 盖进去再存储。**存储文件**里出现 `-` 即命名问题（`pending_sha`）。
  3. **`inferred`**：固定字面。管家自己形成的条目，用户没有直说过；它绝不声称来源。
  4. **`hand`**：固定字面。无碎片出处的条目（通常是手改引入）。命令可以**带过**
     已有的 `hand` 条目，但**拒绝凭空新建**（E1002 `hand_created`）：命令不能诚实地
     "声称"一条手写条目。唯一的入口是**收养**——新 `hand` 条目的 text 恰等于存储
     文件里某条 bare line 的文本（右去空白后精确相等），或同一 id 此前就带
     `hand`。
  5. **`→<8位hex>`**：纯指针条目；目标 id 必须在写入后的文件里存在（否则 E1002
     `pointer_dangling`）。
  引文为空是形状问题（`bad_source`）；text 为空合法。
- **bare line（手改的入口，L2）**：条目段里**不带** id + 来源形状的列表行
  （`- 某句话`）是合法存储语法，解析为 `{kind: "bare", text, line}`——**不是**
  问题，不阻塞读写。`steward show` 单独列出（`bare_lines`）；`steward write`
  请求**不得**携带 bare line（E1001，点名该行）：管家要么收养它（新 id +
  `hand`），要么不带上它——被略去的存储 bare line 在成功 envelope 里以
  `bare_lines_dropped` 报告（上一版本在 `.revisions/` 里，什么都不会丢）。条目段
  里的**非列表散文**仍是命名问题（`stray_line`）。
- **转义**：没有。条目行里任何地方都没有转义序列。语法之所以安全，是因为两个
  可能歧义的区域都被位置锚定：text 区不允许出现 ⤷（出现即拒绝），quote 是行剩余
  部分、可以容纳一切。
- **读的宽容（只用于解析，绝不原样写回）**：前导 BOM 被剥掉、CR 归一为 LF——
  都**只用于解析与形状检查**；`show` 以 `has_bom` / `crlf` 如实报告，并始终返回
  原样解码文本与原字节 sha256。BOM 与 CRLF 因此**不是**形状问题，下一次工具写入
  会安静地按规范形态重渲染（调用方的 payload 定义内容，工具的渲染是规范的——与
  digest 同一哲学，§4.8）。
- **空文件状态**：空段是标题行后直接接下一个标题或 EOF；初始文件是 frontmatter +
  五个空段。没有硬性大小限制；`show` 报 `line_count`、`byte_count`，超过 200 行
  （参考值，不是上限）报 `long: true`。
- **按 id 解析来源**：`show` 与 `write` 都用 `tools/steward/files.py` 的
  `resolve_fragments()`——一次只读遍历 live 碎片、每个候选文件只读一次
  （`journal get --id` 同款机制：metadata cache 无 id 列、FTS 表无 id 字段，因此
  没有更便宜的诚实机制）；未引用任何碎片的文件完全不触发遍历。遍历读不出任何
  候选（文件或目录）即 `sources_complete: false`，此时**没有任何条目**可以报
  `missing`——缺失的答案绝不伪装成空答案（与 digest `E0909` 同一诚实规则）。
- **修订（L1：没有修订链拒绝）**：重写在 journals 锁内先把**上一版本的原字节**
  以 create-only 方式落到数据根 `.revisions/alfred.rev<N>.md`（`N` 是**被替换文件
  自己 frontmatter 的 revision**；名字只给发布一个目标，发现按文件 frontmatter
  的 `revision` 值，绝不按文件名）。新 revision = max(现役 revision，已存最高
  revision) + 1——修订号丢失或被手改都**不阻塞写入**；`revision` 不是可用整数才
  是普通形状问题。主名 `.revisions/alfred.rev<N>.md` 已存在且字节相同（发布后、
  替换前崩溃）视为已发布并复用；已存在且**字节不同**（一次改名碰撞，L1：绝不
  阻塞写入）时，上一版本的原字节改以 create-only 方式落到
  `.revisions/alfred.rev<N>.<sha 前 12 位>.md`（该名已有相同字节则复用），两个
  文件都绝不覆盖；响应的 `revision_rel_path` 点名实际写入的那份。唯一剩下的
  `E1000 revision_sidecar_conflict` 原因：连 suffixed 名都已有不同字节（手工
  伪造的碰撞）。发现一律按 frontmatter 的 `revision` 值，suffixed 名由与
  `show` 列表、Data Doctor 共用的同一个名字模式（`tools/steward/files.py` 的
  `STEWARD_REVISION_NAME_RE`）覆盖。发布原语与 digest 同源
  （`tools/lib/staging.py` 的 stage → `os.link` → unlink → fsync_directory），实现
  放在 `tools/steward/files.py`（数据根家族不进 journal-tree 的
  `tools/lib/revisions.py`）。
- **写前自检与发布次序**（与 §4.8 同款）：渲染出的字节必须能被切分、区块逐字节
  等于重新渲染的区块、重新解析的 mapping 类型敏感相等、`body_sha256` 重算相等，
  失败即 `E0202 not_round_trippable` 零写入；然后 stage → 存上一修订 →
  `os.replace` → 清理 → fsync。整个事务在 journals 锁内（与每一条被引用碎片的
  quote 检查互斥于 `edit`/`digest write`）。
- **不入派生存储**：steward 文档不产生 FTS 行、metadata cache 行、生成索引条目
  或 `pending_writes` 条目；它不被搜索（在 `Journals/` 之外，kinds 规则与
  `is_live_fragment_path()` 准入谓词天然看不到它），`steward write` 也碰不到任何
  派生存储。`verify` 的 `steward_file` 检查（check 7）只看**结构**：文件缺失是
  正常的首写前状态、绝不是 issue；来源过期是 `show` 的报告，不是完整性缺陷；
  手改文件不是问题——只有存储语法读不出的行才是 warning。
- **备份/恢复**：`alfred.md` 与数据根 `.revisions/` 下的存储修订都是
  `canonical_source`（recovery schema 已扩展），`backup --full` 带着它们走
  manifest 验证恢复；staging 临时文件（`.` 开头）不进 canonical 清单也不进拷贝。
  B3 之前的 legacy 备份不可能含有 `alfred.md`，legacy 恢复路径因此**不**扩宽。
- **Data Doctor**：数据根 `.revisions/` 的存储修订（主名与 sha-suffixed
  碰撞名，同一 `STEWARD_REVISION_NAME_RE` 模式）从 `loose_revision_candidate`
  建议器中排除（它们是 canonical，不是散落的孤儿）；崩溃残留的 `.steward-*.tmp`
  照常报告——数据根 `.revisions/` 下的与 `steward write` 在数据根 staging 留下的
  都报告。advisory 文本/链接/隐私检测器会扫到
  steward 内容（引用的用户原话可能形似敏感串）——按 advisory 噪音接受，Data
  Doctor 只读不拦（§4.5 宪章边界）。

---

## 5. 基础设施增强

### 5.1 Schema 迁移

- `life-index migrate --dry-run` — 扫描 schema 版本分布
- `life-index migrate --apply` — 确定性迁移（补字段 + bump version）+ needs_agent 输出
- 迁移链框架：`register_migration(from, to)` 装饰器注册，`run_migration_chain()` 执行
- 补 entry id（§4.7）是与 schema 链并列的第二个独立重写理由；dry-run 与 apply 共用
  同一个规划器，dry-run 也逐文件算出将要发生的重写（含读回核验与可替换前置检查），
  对每个不会被迁移的文件给出路径与原因，不发布任何字节

### 5.2 搭便车事件通知

- 在 CLI 响应中增加 `events` 字段（零 cron、零进程、零外部依赖）
- 5 个默认注册的内置事件：`no_journal_streak`、`entity_audit_due`、
  `entity_profiles_stale`、`schema_migration_available`、`index_stale`。
  `monthly_review_due` 退出默认注册——人类可读 `index_YYYY-MM.md`
  是 `life-index generate-index` 的按需产物，日常 piggyback 事件不再因它缺失而
  提醒（`check_monthly_review_due` 函数保留，仅供显式调用）
- 检测总耗时 < 50ms（只做文件 stat，不读内容）
- 一次 `detect_events` 调用内，Journals 树最多遍历一次：首个需要 fragment stat 的
  detector 通过 `tools/lib/journal_files.py` 的 `scan_journal_files()` 取得扫描结果，
  按调用 context 共享给后续 detector；扫描不进入模块级缓存，调用结束即丢弃。
  `schema_migration_available` 从同一次扫描取最新十个 fragment，
  `no_journal_streak` 的最新日志日期也从同一次扫描的路径读出。
- `no_journal_streak` 的新鲜度语义是**规范文件名日历日期**：只认经日历校验的
  `life-index_YYYY-MM-DD_NNN.md` 文件名日期（`tools/lib/journal_files.py` 的
  `latest_journal_date()` / `days_since_journal_date()`，拼出不存在的日期如
  `2026-02-30` 的文件名不算新鲜日志），绝不使用文件 mtime——`edit`、
  `fragment note`、`migrate` 或备份/恢复触碰 mtime 都不会重置该事件。
  `health` 的 `data_directory` 检查共用同一规则，并暴露同源的
  `days_since_last_journal` 字段（空/仅 digest 档案为 `null`，今天或未来日期为 `0`）。

### 5.3 Entity 质量审计

- `life-index entity audit --json` — check/audit/stats 聚合门面，输出灯号和下一步
- 检测：重复实体、待裁候选、频繁共现无关系；零日志引用是 neutral fact，不是归档建议
- Agent 逐项访谈用户决定 merge_as_alias/keep_separate/add_relationship；写入必须有人判

> Entity Graph 的操作规范（别名准入、生产写入铁律、验证清单、回滚策略）见 [`docs/ENTITY_GRAPH.md`](./ENTITY_GRAPH.md)。
>
> **当前状态**：Entity Graph 已达 **Production Usable Baseline**。

### 5.4 操作级可观测性

- 所有 CLI 响应中增加 `_trace` 字段（trace_id + command + total_ms + steps）
- 上下文管理器模式：`with Trace("write") as t: t.step("validate")`

### 5.5 搜索评估与可观测体系

在分层搜索架构之上，建立了完整的搜索质量保障闭环：

- **结构化搜索指标落盘**：每次搜索自动写入 `~/.life-index/metrics/YYYY-MM.jsonl`，记录 query、latency、pipeline signal、result count 等关键字段
- **搜索诊断入口**：`life-index search --diagnose` 聚合最近搜索行为，输出退化线索（zero-result queries、degraded searches、latency outliers）
- **Eval 边界**：CI 阻断只依赖可复现的公开合成 Core assertion；本地 / 私有 query、baseline 与质量测量仅作仓库外 operator evidence，不进入控制流
- **中文检索**：索引按单个汉字建立；jieba 只在查询侧提供“哪些字是一个词”的建议，用于排序与 `match_level`，不决定某篇能否被找到
- **搜索常量集中管理**：活跃 keyword/entity 搜索参数（min_relevance、score weights 等）通过 `search_constants.py` 集中管理；已退役 semantic/RRF 参数仅作为兼容 no-op 默认值保留

### 5.6 不做什么（本轮实现层约束）

- 不做 WAL/checkpoint、Vector 增量更新、Agent Memory、Multi-Agent、Plugin、除 ADR-004 所述可移除的通用薄投影外的 MCP 扩张

> 更宽泛的"我们不做什么"系统边界已由 CHARTER §1.7 与第四章反模式黑名单承担。
> ADR-026 中的 checkpoint/resume 指 long-running L3 模块的 addressable intermediate artifacts，不等于在 L2 检索/索引基座中引入 WAL/checkpoint。

### 5.7 自动索引重建与新鲜度检查

搜索索引（FTS5 + metadata cache）通过 `tools/build_index/` 模块管理，支持自动新鲜度检测和增量重建：

- **TOKENIZER_VERSION 机制**：`search_constants.py` 中的 `TOKENIZER_VERSION` 整数与 FTS 索引一起存储。当文本的切分方式或索引存储形式变更时，bump 版本号触发自动全量重建（ADR-011）；实体词典变化不影响索引，不触发重建
- **Index Manifest**：`tools/lib/index_manifest.py` 管理 FTS 索引构建状态（counts + checksums + legacy vector fields fixed at disabled/empty），支持增量更新的原子性和恢复
- **Pending Queue**：`tools/lib/pending_writes.py` 实现待修复队列（ADR-017）。写入/编辑的
  FTS 行写穿失败（含索引锁繁忙短超时）时才把路径标记 pending；搜索前消费队列，增量修复
  索引。每个 path 带 generation：`mark_pending` 从队列级计数器取下一个值（计数器只增不减，
  队列清空后也不回退，离队后再入队的 path 不会拿到旧快照里的值），acknowledgement
  （`ack_pending(snapshot, only=repaired)`）没有宽容模式：只移除“generation 未被提升
  **且** 出现在本次实际修复列表里”的路径，因此同一 path 在构建期间再次入队不会丢事件；
  旧的无 generation 列表格式继续可读（按 generation 0 处理），任何不可用的 generation
  或 counter 值也按 generation 0 读取；JSON 解析器本身拒绝的文件（非法 JSON、超长整数、
  过深嵌套）按空队列读取。两者都不会从搜索或写入中抛出。队列变更
  （mark/ack/remove/clear）经队列锁文件用共享 `FileLock` 串行化，避免 read-modify-write
  交错丢路径
- **FTS 行写穿 + stat 增量扫描**：写入/编辑在提交后即时写穿该日志的 FTS 行
  （`fts_row` / `fts_row_updated`）；增量扫描以 `(mtime, size)` 侧表判定"未变更"，
  不再读取/哈希每个文件（详见下节）

#### Metadata cache freshness（write-time upsert + reconcile）

Metadata cache 的新鲜度不再依赖全库内容哈希：

- **Write/edit 即时 upsert**：`tools/write_journal/core.py` 在 journal 提交后追加
  `metadata_cache_row/post_commit` 非阻塞副作用记录并调用
  `metadata_cache.upsert_journal_cache_row()`（内部即 `parse_and_cache_journal` 的
  INSERT OR REPLACE 单行 upsert）；`tools/edit_journal` 在编辑提交后做同样 upsert
  （结果字段 `metadata_cache_updated`）。失败不影响 journal 本身，恢复手段是
  `life-index index --rebuild` 或下次搜索的 reconcile 自愈。
- **全量重建仅三种触发**（`evaluate_cache_state()`）：(a) 无 version sidecar；
  (b) sidecar 记录的 `schema_version` 或 `tool_version` 与当前不匹配；(c)
  `entity_graph.yaml` 变化（sidecar 的 `source_hash` 现在只是该文件的哈希；write 时的
  entity 候选晋升会改写 graph，因此这类 write 后的首次搜索会做一次全量重建）。
- **Reconcile**（`ensure_cache_version_current()` → `reconcile_cache_with_files()`）：
  非重建情况下，搜索路径以 `tools/lib/journal_files.py` 的 `scan_journal_files()` 对 fragment
  文件做**单次**目录扫描（stat 事实来自 `os.scandir` 的 `DirEntry.stat()`，在 Windows 上
  不产生额外系统调用），逐行比较 `(mtime, size)`——与 `is_cache_valid` 同一判据——只解析
  新增/变更文件（复用 `parse_and_cache_journal`），并删除文件已消失的行。未变更日志的内容
  永不被读取；`_scan_row_file_freshness` 的 dry-run 使用同一次扫描实现。增量
  `life-index index` 在非重建时也执行同一 reconcile，因此 index 之后的首个搜索不再解析
  整库；`--rebuild` 仍走上面的全量重建。
- **L2 读取（先收窄，再构建）**：缓存搜索不物化整张表。`_search_with_cache` 先用
  `l2_metadata._sql_prefilter()` 把日期范围、`query` 子串（CJK/大小写规则与 Python 相同）、
  topic/project/tags/mood/people 的包含关系与 location/weather 子串编译成一个 SQL
  **超集**谓词（大小写比较用缓存连接注册的 `l2_lower`，即 Python `str.lower`；列表项按写入
  时存储的 JSON 文本匹配），`get_all_cached_metadata(where_sql=..., params=...)` 只对谓词
  放行的行构建路径字段并解码 JSON 列。`_matches_filters` 仍是唯一判定者，结果集、顺序与
  每个字段都与整表读取后过滤一致。
- **`health --cache-audit` / `run_cache_audit()`**：以同一行级对比的 dry-run 形式输出
  `valid / stale / incompatible / missing` 与行级计数，不写任何文件。
- **可索引元数据与不可解析 frontmatter（两个派生存储共用一条规则）**：FTS 行构建与
  metadata cache 都只经 `tools/lib/frontmatter.py` 的 `normalize_indexable_metadata()`
  读取可索引字段；完整规则只在本节描述，其他文档指向本节。`normalize_indexable_metadata()`
  只在 root 不是 mapping 或为空 mapping 时返回 `None`：没有 `---` 区块、空区块
  （`---\n---`）、list/scalar root（包括 `false`、`0`、`[]`、`""` 这类假值：只有“没有
  文档”才读作空 mapping）、YAML 错误且 legacy `content:` 恢复也无法得到 mapping、
  递归别名（如 `custom: &a [*a]`，藏在 `!!pairs` 的 tuple 里也一样）。此时两个存储得到
  同一种处理——元数据全空，FTS 写入整篇原始文本行，缓存写入空行。只有未知键（含
  `_custom`）的非空 mapping 是可读的。`content` 键只有值是字符串时才按 legacy 形态并入
  正文；其他类型的值留在 metadata 里，重写 frontmatter 的工具会把它写回去。其余
  frontmatter 都可读：标量字段（`title`/`date`/`location`/`weather`/`project`/`abstract`）
  的 `None` 读作空串、字符串保留、数字/布尔转文字，mapping/list 转为扁平文本；列表字段
  （`topic`/`tags`/`mood`/`people`/`links`/`related_entries`）的 `None` 读作空列表、标量转
  单项列表、list 逐项转文字，mapping/list 项以及字段级 mapping 都转为扁平文本；其余键一律
  忽略（键不是字符串也一样，如 `2024: x`）。一个字段坏只损失该字段，不会让其他元数据变成
  原始文本行。扁平文本是确定性的深度优先渲染：mapping 渲染为 `key: value` 对，其他集合
  （list、`!!pairs`/`!!omap` 的 tuple、`!!set` 的 set——set 按类型名与文字排序）渲染为
  各项，以 `", "` 连接，非字符串键转文字。遍历是迭代式的，没有深度上限：任何深度的标量
  叶子都保持可搜索；集合包含自身时，递归引用处渲染为空。输出恒为可按 UTF-8 编码的文字
  （lone surrogate 替换为 U+FFFD，二进制按 UTF-8 解码，过长的整数用十六进制），对任何
  输入都不抛错。
- **统一日期规则**：`date` 一律取 `normalize_indexable_metadata()` 得到的 `date` 文本前
  10 个字符（形状为 `YYYY-MM-DD`，仅数字与连字符，不做日历校验）；不符合（如 `20260311`
  或 `[2026]`）或缺失时，回退到规范 fragment 文件名中的日期，否则 `""`。这条
  `frontmatter.indexable_date()` 规则用于 FTS parsed/raw 行、metadata cache 行、不经
  缓存的 L2 读取、兜底内容扫描、`timeline` 与生成的索引（`generate_index` 月/年/根
  索引与 `index_tree` 的 navigation entries / Index B）。缓存不再过滤 `_` 前缀键来决定“可解析”：它对 `parse_frontmatter()`
  的完整结果调用 `normalize_indexable_metadata(metadata) or empty_indexable_metadata()`，
  再套用同一条日期规则；只有 `_custom: x` 的 frontmatter 因此在两个存储里得到同一个
  文件名日期。
- **展示标签列、内容身份列与附件计数列**：cache 行写入时按*条目标签规则*一节计算 `display_label`
  列（v2.2.0），按 `classify_entry_kind()` 计算 `entry_kind` 列（v2.3.0），按
  `count_entry_attachments()` 计算 `attachment_count` 列（v2.4.0，双源去重、零磁盘 IO），读取方
  （含 FTS 结果的按路径查询）不再为标签、内容身份或附件数打开日志文件；`source_safe=True`
  （MCP 通道）则严格直读当前页源文件，绝不混用未校验旧缓存；sidecar schema 升至
  v2.4.0 时存量安装重建一次。
- **兜底内容扫描**（`l3_content.py`）：先严格按 UTF-8 读取；遇到 `UnicodeDecodeError`
  时把替换后的整篇文本作为可搜索正文、不带任何元数据（与 FTS raw 行完全一致）。可读文件
  用同一条规则读取，不可解析文件按整篇文本参与匹配。它用
  `journal_files.iter_journal_files()` 遍历与其它读者相同的 live fragment 集合（不假设
  `Journals/<year>/<month>/` 布局），并且**任何字面命中都被接纳**：title 或正文行包含
  查询即返回结果；回退扫描的相关度分数下限只决定报告的相关度，不丢弃字面命中。
- **已知边界（接受）**：工具外修改若 mtime 与大小均不变，则要到
  `life-index index --rebuild` 才能被发现；sidecar schema 自 v1.1.x 升到 v2.0.0 时存量
  安装会全量重建一次，v2.1.0 因列表列统一为 JSON 数组再重建一次，v2.2.0 因新增
  `display_label` 列再重建一次，v2.3.0 因新增 `entry_kind` 列再重建一次，v2.4.0 因新增
  `attachment_count` 列再重建一次。

#### FTS index freshness（signature reconciliation on every search）

FTS 索引的新鲜度**不再由时间戳推断**（`index_meta.last_updated`、数据库文件 mtime、
manifest 行数都不再是判据）。它和 metadata cache 用同一条规则：**逐 fragment 比较
`(mtime, size)` 签名**。

- **搜索 preflight（只读检查）**：pending 队列为空时，搜索先运行
  `index_freshness.check_full_freshness()` → `fts_update.inspect_fts_index()`：做一次
  `scan_journal_files()` 目录扫描，同时读取 `journals` 表的 path 集合与 `fts_file_stats`
  的签名集合。一个 live fragment 只有“有 FTS 行 **且** 有匹配签名行”才算 current；任何
  live fragment 缺行/缺签名/签名不符，或存在指向已消失文件的 FTS 行/签名行，或 pending
  队列非空，都判为 stale。目录 listing 与记录签名不一致时，按 metadata cache
  `_row_is_current` 的同一做法对该文件补一次真实 `stat` 确认后才当作变更。检查本身
  **不打开任何日志文件**；全部 current 时 preflight 不再执行其他步骤，也不写任何东西。
  队列非空时 preflight 直接进入修复；修复后重新运行同一只读比较，L3 fallback 的
  “current” 结论只来自这次比较，从不来自构建的返回值。该结论同时写进搜索结果的
  `index_status.signature_current`（`true`/`false`；没有真正运行签名检查时不出现），
  `retrieval_coverage` 在它为 `false` 时报告 `index_not_fresh`——一次“成功”的修复不等于
  索引已 current（例如某个文件读取一直失败）。字段契约见 `docs/API.md`。
- **不可读路径不是已删除路径**：`scan_journal_files()` 的扫描结果同时给出它无法 `stat`
  的文件与无法列出的目录（`unreadable_paths`）。扫描不会把这类路径当作 vanished：增量
  更新保留这些路径已有的 FTS 行与签名，并把它们计入 `fts.unreadable` /
  `fts.unreadable_paths`；签名检查只要存在这类路径就报告 `unreadable: <path>` 并判为
  not-current，绝不把索引判为 fresh。全量重建先清空数据库，这类路径此时没有可保留的行，
  只被报告，因此“重建成功”不会掩盖一个没有被索引的文件。
- **只有 stale 才修复**：preflight 在共享 index lock（`<data>/.index/index.lock`，由
  `get_index_lock_path()` 返回；普通构建、source-safe 构建与写穿共用这一把锁）下运行
  增量 archive scan（`build_all(incremental=True)`），只重读新增/变更/缺行/待修复的文件，
  删除已消失文件的 FTS 行与签名行，然后写 manifest。`life-index index` 走同一扫描。
  全量重建在持锁后若发现遗留的 `.rebuilding` marker，说明其创建者已死，会删除该 marker
  并继续，不再等待固定的 300 秒。
- **Write/edit 即时写穿**：`tools/write_journal/core.py` 在 journal 提交后追加
  `fts_row/post_commit` 非阻塞副作用记录并调用 `search_index.upsert_fts_row()`。
  行由**提交后的文件**经与全量重建同一条 "file → FTS row" 路径构建
  （`fts_update.read_journal_document` → `fts_update.insert_fts_doc`）。文件**只读取一次**
  （bytes）：行内容、`file_hash` 与签名都来自这次读取；读取前后各取一次 stat，只有
  `(st_mtime_ns, st_size, st_ino)` 不变才记录 `(mtime, size)` 签名，否则行照常写入但不
  记录签名，下一次扫描会重新读取。`tools/edit_journal` 在编辑提交后做同样写穿（结果字段
  `fts_row_updated` 与结构化的 `fts_row {status, reason, recovery}`）。写穿成功时
  `mark_pending` 记为 `skipped`——它只表示本次操作没有入队，队列里可能仍有更早的条目；
  失败时 `recovery_strategy` 为 `life-index index`，路径照旧入队（`queued`），由下一次
  搜索 preflight 修复。写穿**不修改 `index_meta.last_updated`**，也不改写
  tokenizer/schema 版本键：只有一次完成的 archive scan（增量或全量）才能推进
  `last_updated`。
- **准入规则**：只有 `journal_files.is_live_fragment_path()` 认可的 path（位于该 journals
  树内、相对路径无 dot-directory 分量、文件名分类为 fragment）才允许写入派生存储。FTS
  写穿与 metadata-cache upsert 都使用这一条谓词，因此编辑 `digest_*.md`、派生索引或
  `.revisions/` 内文件不会再写入随后被扫描删除的行；这些编辑返回
  `fts_row.status = "skipped"`。
- **与重建串行化**：写穿持有同一把 index lock（见上；`FILE_LOCK_TIMEOUT_FTS_ROW`
  短超时），因此不会插进一次全量重建的"枚举 → 删除/插入"窗口而被整表覆盖丢失。拿不到锁
  即按写穿失败处理并入队。锁序恒为 journals lock → index lock → queue lock（写入
  `tools/write_journal/core.py`、编辑 `tools/edit_journal/__init__.py` 均在持有 journals
  lock 的提交段内调用写穿；`build_all` 只持有 index lock，在锁内读取/确认 pending 队列；
  队列锁是叶子锁）；无反向持锁路径，故不会死锁。
- **(mtime, size) 侧表**：`journals_fts.db` 内的普通表 `fts_file_stats`
  （`path PRIMARY KEY, mtime, size`）记录每个已索引文件的签名；由全量重建、
  写穿和增量扫描共同维护，可从源文件 100% 重建（§1.2 机器检索层例外）。重建或清空
  `journals` 表时同步清空签名表，避免“签名匹配但行已丢失”。
- **增量扫描**（`life-index index`、pending 修复、staleness 修复；
  `fts_update.update_index`）：经 `tools/lib/journal_files.py` 枚举 fragment 文件，
  stat-only 比对侧表签名——签名未变**且已有 FTS 行**的文件不被读取；只读取签名变化、
  缺行或缺签名的文件；pending 队列中的 path 无论签名是否匹配都强制重读；文件消失则删除
  其 FTS 行与签名行。**每个可读的 live fragment 都有 FTS 行**：frontmatter 读不出
  mapping root（无 `---`、空/非法 YAML、list/scalar root、递归结构、非 UTF-8 字节）时，
  整篇文件文本（含 frontmatter 区块里的文字）分段后写入 `content`，`title` 与元数据列为空，
  `date` 按上文 *Metadata cache freshness* 的统一日期规则（frontmatter 日期，否则文件名）。
  该文件此后与普通行一样 current（不重试、不强制 fallback）。字段里的数字/布尔或
  mapping/list 都按扁平文字入索引，一个坏字段不损失其他元数据，也不算不可解析。这类
  文件在**全量重建**和**每次被重读**时计入 `fts.unparsable`/`fts.unparsable_paths`。
  完全无法读取（`OSError`）的文件不写任何东西并保持 not-current 以便后续重试：增量扫描
  保留其已有行与签名；全量重建先清空再写入，该文件此时没有行。两种模式都把这类文件计入
  `fts.unreadable`/`fts.unreadable_paths`，并在 `fts.total` 中照常计数，因此“重建成功”
  不会掩盖一个没有被索引的文件。FTS 行与 metadata cache 对不可解析 frontmatter 的
  容错是同一条规则（见上文 *Metadata cache freshness* 一节）。
- **其他新鲜度读者**：`check_index_stale`（event detector，含 pending 队列）与 L3
  fallback 的 `fs_consistency.index_is_current()` 都改为调用同一签名检查；旧的
  “newest journal mtime vs `last_updated`”和“manifest 行数 vs 实际行数”规则已删除。
- **版本升级**：`FTS_SCHEMA_VERSION` v2 → v3。存量 v2 安装没有签名行：已记录的
  schema 版本不匹配会经既有 `check_needs_rebuild` 机制在第一次增量更新时自动做
  一次全量重建并填充侧表，无需人工干预。
- **已知边界（接受）**：工具外修改若 mtime 与大小均不变，则要到
  `life-index index --rebuild` 才能被发现（与 metadata cache 同一判据、同一边界）。
  例外：该 path 仍在 pending queue 中时会被强制重读，所以写穿失败且同 mtime/size 的
  编辑仍可由搜索 preflight 修复。

#### Transactional write boundary

`tools/write_journal/core.py` uses one ordered `side_effects` record sequence as
the execution truth for the compatibility summaries `write_outcome`,
`index_status`, and `side_effects_status`.

1. Attachment bytes are copied into a transient same-filesystem staging tree.
   Final publication is atomic and create-only; a transaction never replaces a
   target it did not create, and compensation verifies creation identity before
   deleting a published path. Failed staging cleanup reports its concrete path.
2. The journal is written and fsynced under a unique temporary name; staged
   attachments are then published. The journal itself is published create-only
   with a hard link (`journal_commit`). A `FileExistsError` allocates the next
   sequence number, with a bounded number of retries; exhaustion fails with
   `PUBLISH_COLLISION`, and no filesystem error falls back to a replacing rename.
3. Any failure before a successful journal link removes the temp journal and
   compensates only attachments published by this transaction. No derived view
   runs before the durable journal commit. Once the link succeeds, the journal
   is committed and its actual path drives every result and derived projection;
   a temp-name cleanup failure is non-blocking and recorded separately.
4. Metadata relations, the metadata cache row upsert (`metadata_cache_row`),
   the FTS row write-through (`fts_row`), pending freshness, Index B, entity
   candidate capture, and confirmation snapshots run after commit. Their
   failure preserves the journal and produces `success_degraded` with a
   machine-readable recovery strategy. The legacy human-readable
   Markdown projections (`monthly_abstract`, `legacy_indices`) are recorded as
   `skipped` (`reason: "legacy_markdown_on_demand"`) — a default write never
   regenerates `INDEX.md`, `index_YYYY.md`, `index_YYYY-MM.md`, or
   `by-topic/*.md`; they are explicit on-demand artifacts of
   `life-index generate-index`.
5. `fts_row: complete` means the journal's FTS row was written through from
   the committed file; `mark_pending` is then recorded `skipped`, which means
   this operation queued nothing (older queue entries may remain).
   `mark_pending: queued` means the write-through failed, the existing atomic
   pending queue is durable, and the next search preflight or
   `life-index index` repairs it. Queue acknowledgement is generation-scoped:
   a path re-queued during the repair scan survives, and a live fragment whose
   frontmatter does not parse is indexed as raw text (complete, not queued).
6. Optional CLI `auto_index` runs only after `journal_commit=complete`, appends a
   nonblocking post-commit record, and re-projects compatibility summaries.

This is a bounded file transaction, not a WAL, background worker, database, or
new queue protocol.

#### Rewrite of an existing journal (`edit` / `migrate` / `confirm`)

Every tool that rewrites an **existing** journal file goes through one shared
primitive, `tools/lib/journal_rewrite.py`, inside the journals lock: the file's
bytes are read once under the lock, split into the stored frontmatter block
(opening delimiter through the closing delimiter line with its line ending) and
the untouched suffix. The split opens a block only where the text parser reads
one (`frontmatter.frontmatter_opens_block`), and the block boundary comes from
the **one** whole-line delimiter rule
(`frontmatter.is_frontmatter_delimiter_line`) the parser also uses, so the byte
split and the parser can never disagree about where the frontmatter ends. A
metadata-only change writes a newly formatted frontmatter block (LF)
plus the original suffix bytes **verbatim** — mixed line endings, indentation,
trailing whitespace and the presence or absence of a final newline survive, and
a reader without the lock never sees a half-written file, because the new bytes
go to a same-directory temp file (exclusive create, the original file's mode,
fsync) that is `os.replace`d onto the journal (bounded retry for Windows
transient WinError 5/32; temp removed on every failure path; the journal is
never truncated in place; the post-replace parent-directory fsync is
best-effort — its errors are ignored). A journal that cannot be replaced — a
symbolic link, or not writable by the current user
(`journal_rewrite.ensure_replaceable_journal`, called before any revision is
saved) — is refused with `PermissionError` before any temp exists, so both
platforms fail identically with nothing left behind. Immediately before the
replace, the outgoing file itself is read back with the public reader and
verified (`journal_rewrite.verify_outgoing_journal`): the rendered block
survived, the metadata reads back as the intended mapping (type-sensitively),
a metadata-only rewrite keeps the suffix and the reader-visible body
byte-identical, and a content edit's body reads back as computed — otherwise
the rewrite is refused (`E0202` `not_round_trippable`) with nothing written.
Body edits on legacy journals (`--replace-content` / `--append-content`)
rewrite the body region through the one shared LF normalizer
(`journal_rewrite.normalize_lf`): the written region contains no CR at all —
neither in the text carried forward nor in the text the caller supplied. On a
legacy file carrying fragment notes the edit applies to the original text only
and the notes region bytes ride along verbatim after it (the outgoing check's
content-edit case then also requires the region bytes to be identical before
and after), and supplied content containing the file's `notes_boundary` value
is refused. A metadata edit that changes no field value (type-sensitive
comparison, the same rule as the outgoing check) rewrites nothing and keeps no
revision. A new-form
fragment's words are never rewritten (`edit` refuses with `E0505`). The
revision copy `edit` keeps is byte-exact, and `migrate --apply` holds the same
journals lock for its whole batch, so a concurrent journals writer serializes
with it instead of being clobbered.

#### Fragment write path (`fragment add`)

`tools/fragment/` stores the user's own words as a fragment by importing the
shared write helpers above (lock, sequence allocation, attachment
staging/publish/compensate, FTS row and metadata-cache write-through); it moves
or edits none of them. Both commands use the create-only journal publication
described above. The fragment-specific dedupe rule is:

- **File-authority dedupe**: when `source.channel` + `source.message_id` are
  both supplied, a retry is recognized by scanning the fragment **files** in
  the candidate month and its two calendar neighbours (bytes prefilter, then
  frontmatter parse) — never the metadata cache, which a concurrent
  `index --rebuild` may empty under only the index lock. Same key + same text
  and same `reply_to` returns the stored fragment (`deduplicated: true`, nothing
  written); same key + different text or `reply_to` fails with
  `FRAGMENT_KEY_CONFLICT`. Files are written
  as bytes (UTF-8, LF, no BOM) on every platform, and `date` is
  `expressed_at`'s own wall clock (the offset is removed, no zone conversion).

After the publish the single FTS row and the single metadata-cache row are
written through (same side-effect records and recovery commands as `write`),
and Index B is refreshed non-blockingly (`index_b` record, `life-index
index-tree ensure --json` recovery), exactly like every other write hot path.
The legacy human-readable Markdown indexes are never regenerated by a default
fragment commit (`generated_indexes: skipped` with the shared
`legacy_markdown_on_demand` reason; `life-index generate-index` is the
explicit on-demand generator).

`fragment note` records a user-confirmed correction as a note beside a
fragment's words (stored form: §4.6). Its whole transaction runs inside the
journals lock against one snapshot of the target and every `based_on` basis:
path admission (live fragment, no symlink), the `edit` rewrite blocker on the
target, `expect_id` / basis-id / verbatim-quote checks against the basis
**original** texts, replay detection (same text + `by` + basis list returns
the stored note and refreshes the derived rows again), then one append-only
rewrite through `replace_journal_bytes` guarded by
`journal_rewrite.verify_outgoing_note_append` (the note-append sibling of
`verify_outgoing_journal`). No revision is saved — nothing is removed. After
the replace the fragment's FTS row and metadata-cache row are refreshed
exactly as `fragment add` does.

#### Disaster-recovery boundary

A full `backup` creates a self-contained timestamped directory and an atomic
`.life-index-recovery-manifest.json`. Its sorted SHA-256 artifact inventory marks
journals, attachments, and `entity_graph.yaml` as `canonical_source`, along with
the standing documents `alfred.md` and `user_profile.md` and their stored revisions under the data-root
`.revisions/`; discovered
`.index/` files are `rebuildable_derived` with `included: false`. Generated journal
indexes and `by-topic/` compatibility views may be copied for compatibility, but
remain classified as rebuildable rather than source truth.

The recovery manifest is a closed trust boundary: top-level and artifact fields,
normalized unique paths, path-to-classification/inclusion mapping, sizes, hashes,
and source/destination containment are validated. Symlink and Windows reparse-point
paths are rejected. Normalized exact paths are the artifact identity; case-distinct
paths remain valid on case-sensitive filesystems but are rejected before publication
or restore when the target filesystem cannot represent both. A full backup also fails
closed if caller exclusions remove a
canonical source. Timestamp collisions allocate create-only suffixed directories;
the destination catalog retains every resulting recovery point.

Manifest-backed restore validates every included artifact before writing and
accepts only an absent or completely empty destination. A nonempty destination is
rejected before mutation, so restore never has overlay semantics. A mid-copy failure
compensates only files and directories created by that attempt, returning the target
to a retryable empty state. The result distinguishes `manifest_verified` from
`legacy_unverified`; legacy restores carry an explicit unverified warning. After restore,
`.index/` and navigation views are rebuilt from canonical plain files; rebuild
failure remains a visible derived failure and does not authorize source mutation.
The older destination-level backup catalog remains list/incremental metadata, not
the recovery authority for a full backup. Its final publication is a short serialized
transaction after copying: acquire the catalog file lock, reload current history,
merge this backup's file entries and record, then atomically replace through a temporary
file. Interrupted publication leaves prior catalog bytes intact and makes the current
backup result non-successful.

### 5.8 搜索编排器（v1.2.0 smart-search v1 contract）

CHARTER APEX 定义了"确定性 vs 智能"的边界：CLI Core 层执行确定性搜索与 scaffold 生成，智能编排由宿主 agent / Skills 完成。

smart-search 架构：
- **CLI 入口**：`life-index smart-search`（注册于 `tools/__main__.py`，实现于 `tools/smart_search/__main__.py`）
- **默认工具流程**：无 provider/client 注入面，不读取 LLM key，返回确定性检索 scaffold、`agent_instructions`、`answer_scaffold` 与 `query_plan`；完整问句（及宿主给出的其他说法）一次交给与 `search` 相同的检索引擎，不拆词、不推断过滤条件。换说法、二次检索、过滤与总结由宿主 agent 完成。显式 `--synthesize` 仅发出一次 stderr 弃用警告，不改变 JSON/domain 输出；兼容契约细节以 `docs/API.md` 的 `PLATFORM-SSOT:SYNTHESIZE-TRANSITION` 命名块为唯一权威
- **宿主流程**：宿主 agent 可基于 scaffold 继续调用 search / smart-search / index navigation / read tools，完成 query 拆解、结果判断与总结
- **Data Minimization**：工具输出 bounded evidence；是否继续读取由宿主 agent 决定并受调用边界约束

### 5.9 常量集中管理

`tools/lib/search_constants.py` 作为搜索子系统所有阈值的唯一来源（CHARTER §4.3 合规）：

- 导出常量以 `tools/lib/search_constants.py` 的 `__all__` 为准，涵盖 legacy 兼容、FTS、评分、置信度、L3 回退、编排器、structured metadata retrieval 等全部参数
- 每个常量带 ADR 编号和决策 rationale

### 5.10 搜索增强

搜索子系统包含以下确定性增强能力：

- **Eval Anchor 确定性注入**（F1）：显式时间锚使 operator eval 在任意日期产出可复现测量，解决相对时间漂移；私有 baseline 路径与 corpus facts 不进入公开权威。
- **不替调用方改词**：检索不内置纠错、翻译或按词分类的名单；其他说法由调用方用 `--also` 给出，稳定的别名登记在 Entity Graph。
- **召回**：普通问句的词与相邻两字一律作为 `OR` 证据送入 FTS5（`query_terms.py` → `fts_query.py`），多一个词只会多一份证据，不会排除任何条目；已识别人物或地点的其他名称同样作为证据加入。不设最低命中数，不先 `AND` 再放宽（CHARTER §1.11）。
- **排序**：先按包含问句的多少（`match_level`），同级按 FTS5 原生 BM25（标题、标签、人物等列权重高于正文）。不叠加针对个别情形的手工加分。
- **先给全貌**：每个检索入口的响应都以 `overview`（总数、下一页、按命中程度/年份的分布、范围外命中数）开头，由 `overview.py` 唯一生成；页大小只限制展示，不隐藏“还有更多”。
- **宿主给出的其他说法（`also`）**：只作为补充证据带来条目，命中程度仍按用户原话判断，避免猜测的同义词排到原话之前。
- **时间说法只影响排序**：问句中的时间（如“第一天上学”里的“第一天”）是对意图的猜测，只提高该时段条目的名次；只有显式日期参数才过滤。问句除时间外没有别的内容时，该时段的条目全部列出；若这个时间就是某一天，那一天的条目排在最前。
- **Broad/private eval advisory**：Broad/private quality metrics remain observable and advisory; weak or errored broad metrics do not enter blocking failures or override exact Core results. 私有查询数、阈值、指标与语料事实仅存于公开制品之外的 operator evidence。

### 5.11 Import review queue authority（M7 历史照片冷启动）

`media.photo_timeline` 在既有 import ledger / rollback manifest / fingerprint 权威之上
additive 一个可恢复照片审阅队列。其权威架构有三条不变量（实现见 `tools/ingest/review.py`，
权威契约见 `docs/API.md` 「Review queue & batch import」）：

- **Ledger transaction + per-parent single-writer 权威**：所有 import ledger 读改写
  事务先取跨进程 `FileLock`（`.life-index/import-jobs/ledger.lock`），覆盖完整
  read-modify-write；`ledger.json` 只用同目录 temp + fsync + atomic replace 更新，已存在
  但 malformed/torn/unreadable 时 fail closed，绝不重置为空。需要 parent 投影的事务再
  取 `.life-index/import-jobs/<parent_id>/review.lock`，全局固定锁序为 **ledger →
  parent → journals**（journals 仅为 rollback 最终删除段的 innermost lock）；进程内嵌套
  helper 复用外层 ledger transaction，避免重入死锁。`confirm` / `rebind` / `run` /
  `status` / child `rollback` / reconciliation 均遵守该顺序。child rollback 的 parent
  投影由 child 自身精确 `proposal_ids` 驱动，绝不复用 parent 上一次选择。

- **Crash-safe plan↔ledger 更新（intent/reconciliation）**：ledger 是唯一权威（不引入
  第二个 store）。`confirm` 按 **durable intent → atomic plan replace → finalize** 三步
  在锁内更新：先在 parent job 写入 `pending_review_update` intent（含
  `expected_plan_fingerprint` / `expected_plan_revision`、完整 finalize 投影、prior 投影
  快照），再 atomic 替换 review-plan.json，最后从 intent finalize 并清 intent。reconcile
  （confirm/status/run/rollback 共用）收敛三窗口：intent 指纹匹配持久化 plan → 幂等
  finalize；intent 存在但 plan 仍旧/缺失 → abandon intent、恢复 prior 投影（首次 confirm
  空 shell 移除）；**无 intent 但 plan 与 ledger 指纹不一致** → fail closed
  （`recovery_required` + `authority_status = "plan_ledger_mismatch"`），`run` 返回
  `IMPORT_RECOVERY_REQUIRED`，绝不静默二选一。重复 status 收敛。

- **Crash-safe child publication ownership**：M7 child 在既有 job 目录内使用确定性
  staging 名。attachment/journal final path 出现前，既有 rollback manifest 已 durable
  记录 target kind/path、expected hash/size 与 staging filesystem identity；final 只由
  该 staging inode 以 create-only hard link 发布。故 post-publish/pre-manifest crash 可
  在重启后由 identity + checksum 证明并补偿 owned artifact；相同 bytes 但不同 identity
  的 preexisting/racing target 保留。committed manifest validation 与 rollback 都对新
  ownership proof fail closed；rollback 初检后在 shared journals lock 内排队 pending，
  紧邻首次 unlink 前对所有 target / staging 再做 confinement / identity / hash / size
  复检，任一变化则零删除失败；commit/成功 rollback 清除 staging。该证据是
  `import_rollback_manifest.v1` 的 additive 字段，不增加第二权威或 schema break。
  由此，`migrate`（§4.7）改变了文件字节后，一个以内容哈希为守卫的待决 import
  rollback 会拒绝该文件——这是有意行为。

- **Immutable provenance 权威**：source facts（adapter/provenance、content SHA-256、size、
  source 相对路径/ref、capture time value/source/timezone authority、GPS）不可变；一个
  selected attachment 必须绑定到同一不可变 source fact（`source_sha256` / `source_rel_path`
  / `source_ref` / `media_type` / `size_bytes` + 确定 `attachment_id`），`confirm` 做绑定
  交叉校验拒绝任何篡改。非 frozen proposal 的 canonical attachment / journal target 由
  effective date + content 在 `confirm` 时重新派生，绝不信任 incoming GUI 编辑。EXIF 日期
  权威绝不来自文件 mtime；offset 只取与所选 capture tag 配对的 offset tag（不借用兄弟
  tag），且必须有显式符号、合法分钟、落在 ±14:00 真实世界范围内，否则按相机本地 naive
  使用、绝不换算。单 proposal edit（`confirm --edit`）与 preview 都从持久化 immutable
  `source_facts` 解析 attachment（非客户端提供），故被取消选择的附件仍可重新选择 /
  预览；全部 `source_facts` 始终保留。

- **两个 revision、各自一个权威（M7-B package-3）**：parent review job 维护
  `plan_revision`（review-plan 内容）与 parent-ledger 拥有的 `queue_revision`（客户端并发
  令牌，初始 1）。每次「parent 可见投影的原子变更」令 `queue_revision` 恰好递增一次
  （stage / edit / legacy reconfirm finalize / run 转移到 batching 或 stale / 改变
  proposal states·active child·recovery 的 child commit-rollback-failure reconciliation /
  identity 变化的 rebind / 可见复合投影变化的 plan-authority reconciliation），而
  state-only 的 run / rollback / reconciliation **永不**改动 `plan_revision`。pending
  intent 携带 finalize 后的精确 `queue_revision`，crash replay 幂等、绝不二次递增；
  `updated_at` 等非权威字段单独变化不递增令牌；收敛后重复读为 no-write。`import stage`
  对重复 `source_root_identity`（actionable job 或 active child）拒绝创建第二个 job/plan
  （`IMPORT_REVIEW_ALREADY_STAGED`，零写入）；全 `skipped`/`imported`/`stale` 且无 active
  child 的 job 视为已完成、不阻塞新 stage。`import review` / `import reviews` 为有界分页 /
  发现的稳定只读投影，绝不暴露 source 文件系统定位或 proposal 正文。

---

## 6. 工程规范

### 6.1 代码风格指南

**命名约定**: 函数/变量 `snake_case` | 常量 `UPPER_SNAKE_CASE` | 类 `PascalCase`

**类型注解**: 必须使用

**路径处理**: 统一使用 `pathlib.Path`

**编码**: UTF-8

**JSON 输出格式**: 响应形状、通用返回约定及命令级例外（如 `entity` 的 envelope 变体与特定错误形状）均以 [`docs/API.md`](./API.md) 为唯一权威，本文档不重复定义或概括响应结构。

### 6.2 模块结构

`tools/` 的精确 public route 分类（Core / Non-Core / Legacy External Adapter）由 §0 的
`PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION` 命名块独占拥有。包结构以 `tools/__main__.py`（CLI 组合根）与 `tools/lib/`（共享基础设施目录）为准，本文档不复制目录树。

### 6.3 日志文件格式

#### 目录结构

```
~/Documents/Life-Index/
├── Journals/                    # 日志主目录
│   └── YYYY/MM/                 # 按年月组织
├── .life-index/index-b/         # canonical navigation indexes
├── by-topic/                    # legacy compatibility indexes
└── attachments/                 # 附件存储
```

#### Markdown 格式

```yaml
---
title: "日志标题"
date: 2026-03-07T14:30:00
location: "Lagos, Nigeria"
weather: "晴天 28°C"
mood: ["专注", "充实"]
tags: ["重构", "优化"]
topic: ["work", "create"]
abstract: "100字内摘要"
---

# 日志标题

正文内容...
```

#### Topic 分类（由调用方补齐，非硬必填）

> **SSOT**：`tools/lib/topics.py` `VALID_TOPICS`。此处不重复枚举，以代码为准。
> `write` / `edit` 遇到词表外的值照常保存并返回警告，契约见 `docs/api/capture-and-archive.md` 的*主题词表警告*一节。

### 6.4 静态模块边界不变量（static module boundary invariants）

> **执行者**：`tests/contract/test_layer_invariants.py`。以下三条是对全部 `tools/**/*.py` 的静态 AST 检查，违反任一条会让 contract 测试直接失败。

- **R1 — `tools/lib/` 只能向下依赖**：共享库不得 import 任何功能包（`tools.<其他包>`，非 `lib`），也不得 import CLI 组合根 `tools.__main__`。零豁免名单。
- **R2 — 私有名不跨包**：全仓生产代码禁止 `from <其他包>... import _私有名`（`__dunder__` 名除外）。零豁免名单：历史上的 10 条遗留 `tools.lib` 私有引用已提升为公共共享助手（`frontmatter` 的 `rewrite_form`/`same_value` 与 `entity_runtime` 的 `contains_entity_term`/`expand_related_entities`/`get_matching_role_labels`/`iter_entity_term_spans`），跨包共享代码一律使用公共名。
- **R3 — 生产代码不得 import `tools.__main__`**：CLI 入口是组合根，`import`、`from` 及解析到 `tools.__main__` 的相对导入一律禁止。零豁免名单：健康实现已独立为 `tools/health/` 包，`tools/host_agent_channel/dispatcher.py` 等消费方直接导入 `tools.health`。

Import 按文件在 `tools/` 下的位置静态解析（绝对与相对导入统一归一为完整模块路径）：子包内部的 `from .__main__ import ...` 解析为该子包自身模块，不会被误判为 `tools.__main__`。

---

## 相关文档

- [CHARTER.md](../CHARTER.md) — **项目宪章**（本文档从属于此；不变量与治理规则在此）
- [bootstrap-manifest.json](../bootstrap-manifest.json) - Authority anchor；onboarding 必须先刷新此文件
- [AGENT_ONBOARDING.md](../AGENT_ONBOARDING.md) - 基础版 Agent 安装与初始化流程
- [API.md](./API.md) - 工具接口详细文档
- [SKILL.md](../SKILL.md) — Agent 技能定义
- [README.md](../README.md) — 用户入口与安装提示
- [ENTITY_GRAPH.md](./ENTITY_GRAPH.md) — Entity Graph 操作规范（别名准入、写入铁律、验证清单）
- [VERSIONING.md](./VERSIONING.md) — 公开版本语义与 release artifact contract

---

> **权威指针**: 闭合 Core 准入域以 `CHARTER.md §1.10` 为活跃权威；本文件拥有 public route classification SSOT（`PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION` 命名块）。搜索架构保持 keyword + Entity Graph；`--semantic*` 为兼容 no-op；official eval gate 保持 keyword/default。
