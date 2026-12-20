# Life Index Charter — Amendment Register | 宪章修订登记册

> **文档角色**：公开、只增不改（append-only）的宪章历史修订与 §5.2 审批记录档案。
> **权威层级**：本文档**不是**现行权威规则；现行宪章条款以根目录 [`CHARTER.md`](../CHARTER.md) 为唯一权威。本文档用于完整保存历次修订流水、触发背景与主理人（Human Owner）书面审批记录，确保审计链长期可追溯。

---

## 一、修订总览（修订 1–21）

*本宪章首次批准于 Round 17 · Task 1*
*修订 1：Round 17 Phase 6-B — §4.5 搜索性能 SLO（2026-05-01）*
*修订 2：Round 19 Phase 1-C — §1.8 长期主义原则（2026-05-02）*
*修订 3：Round 20 — §1.9 Agent-Native 模块原则（2026-05-14，作者授权跳过 §5.2 24h cooldown）*
*修订 4：Round 20 — §1.10 模块-基础层契约边界（2026-05-14，记录的三方评审覆盖 §5.2 24h cooldown，详见 RFC）*
*修订 5：2026-05-20 — §5 修订流程改为 substantive gate（废除 24h cooldown 与三方评审覆盖机制；过程记录已归档到本地私有治理层）*
*修订 6：2026-05-23 — §1.11 召回优先检索真实模型（RFC-2026-05-23-l2-recall-first-truthfulness-model；§1.11 加入 §5.3 不可弱化清单）*
*修订 7：2026-06-14 — §1.12 运行时/平台可移植性（RFC-2026-06-14-runtime-platform-portability；§4.1 追加 3 条镜像反模式）*
*修订 8：2026-06-18 — 新增「北极星（Agent-Native 最高不变量 · APEX）」最高实质原则（RFC-2026-06-18-agent-native-north-star-apex；owner 亲签）*
*修订 9：2026-06-19 — 新增 APEX 第 6 点「评估即咨询，非闸门（Evaluation is Advisory, not a Gate）」（RFC-2026-06-19-evaluation-advisory-not-gate；owner 亲签）*
*修订 10：2026-07-10 — Owner 批准 C1–C7 闭合 Core 准入域，取代 §1.9 Core provider fallback，并完成 §5.2 D0 ratification record*
*修订 11：2026-07-11 — Owner 批准未来 advanced Addon 双通道边界；本修订仅落宪法级架构指导，不授权 Addon 实现*
*修订 12：2026-07-21 — Owner 批准 Structured Input Authority；结构化地点/天气为权威，正文 marker 行保持普通原文*
*修订 13：2026-11-12 — Owner 批准日志分碎片与整理稿两个种类、用户拥有的常设文档属于用户数据、Core 准入域新增 C8；本修订仅落条文，不授权任何实现*
*修订 14：2026-11-12 — 路由数量与准入域范围只在其归属文档中陈述，其余文档改用指针；不改变任何规则、路由或分类*
*修订 15：2026-12-10 — §1.1 把云盘镜像从「明确允许」改为用户自行决定（数据归用户，镜像未被禁止；原表述读作背书），新增产品立场与提醒义务，安装与备份文档须写明；方向更严：新增产品义务，未移除禁止*
*修订 16：2026-12-11 — APEX 第 6 点新增「范围」说明：向权威数据写入时的结构校验（标明出自某条碎片的用户原话必须逐字存在于该碎片的原文中、所引的编号必须存在、文件必须合乎其种类的格式）不属于评估，校验不通过的写入可以被拒绝；除此之外的任何把关仍适用第 6 点；§4.2 明确保存 C8 常设文档旧版的 `.revisions/` 目录属于增补；本修订仅落条文，不授权任何实现*
*修订 17：2026-12-13 — Owner 批准将 `CHARTER.md` 收束为现行不变量核心（v1.16.0 → v1.17.0）：将历次 §5.2 审批档案与修订流水逐字迁入本登记册；将重复或操作性内容收归各自权威文档（`docs/API.md`、`docs/CI_HARD_CHECKS.md`、`AGENTS.md`）；将固定季度评审日期改为按项目开发节奏触发（见 §5.1）。§5.3 保护条款一字未弱化*
*修订 18：2026-12-14 — Owner 批准将 `user_profile.md` 列入 §1.10 C8 用户拥有的常设文档清单（`docs/ARCHITECTURE.md` §4.1，标记“已批准，待实现”），定位为带参考条目上限与运行时双向指针感知的独立用户画像文档；不修改任何 §5.3 保护条款，也不在本修订中落实现*
*修订 19：2026-12-15 — Owner 批准增补 §1.10 C1 / C3 范围说明：允许日整理稿（day digest）携带可选的、由宿主撰写并署名的日级描述元数据（含 `written_by` 下的 `mood` 提议），并允许 C3 将现役有效日稿确定性投影进可重建的 Index B 导航树（含 `entry_count` / `digest_count` / `day_count`）与人类月/年索引（独立计数、独立指针），同时严格维持 FTS5、`content_term`、实体候选/邻居、C8 原话与 `journal get/batch-get` 的零进入隔离；不弱化任何 §5.3 保护条款，本修订仅落条文，待 M3 实施*
*修订 20：2026-12-18 — Owner 批准在 §1.3 / §1.5 / §2.2 / §4.1 增设严格受限的 Delegated Human Edit（Break-Glass Direct-Edit SOP）例外：仅现有 CLI 明确未覆盖的低频长尾 L1 数据修复/批改且经用户当轮明确点名或确认授权时，宿主 Agent 可充当用户双手机械直改，受前置 `.trash/direct-edit/<timestamp>/` 快照、黑名单文件禁改、零物理删除、改后强制 `life-index index` + `life-index verify --json` 与新增异常字节级回滚约束；日常读写、CLI 报错与常规路径严禁借道，不弱化任何 §5.3 保护条款*
*修订 21：2026-12-20 — Owner 批准增补 §1.10 C1 / C3 范围说明：允许日整理稿（day digest）携带独立于 9 项描述元数据的可选结构关系字段 `related_entries`（不要求 `written_by`，`digest write` 默认三态保留，并支持确定性仅改关系的 `digest link` 修订与 `.revisions/` 留痕），并允许 C3 将现役有效日稿投影进可重建关系图（`entry_relations` / `backlinked_by`）及跨种类共享候选推荐池（`related_candidates`），同时继续严格维持 FTS5、per-fragment metadata cache 行、`content_term`、实体候选/邻居、C8 原话与 `journal get/batch-get` 目标准入的零泄漏隔离；不弱化任何 §5.3 保护条款*

---

## 二、历次 §5.2 Substantive-Gate 审批档案（逐字保留）

### 修订 6 · §1.11 召回优先检索真实模型触发背景（2026-05-23）

**触发场景与起源**：v1.2.0 cycle2 absorption 跑出 eval baseline 后，CTO 与主理人 surface 两个长期 loophole：(1) semantic 阈值 dilemma（高漏低噪）；(2) hard truncation 20 与"不遗漏"承诺冲突。仓库外 operator eval 进一步确认没有可验证的 recall 增益，因此 L2 vector / semantic retrieval 从 opt-in 收紧为 deprecated no-op；该私有语料的查询、计数、指标与失败样本不进入公开权威。本条 §1.11 enshrine 产品承诺为宪法不变量，统一 runtime 方向。详见 RFC-2026-05-23-l2-recall-first-truthfulness-model 与 ADR-028。

### 修订 8–10 · APEX 对旧 §1.9 的收编与 §3.2 收紧说明（2026-06-18 – 2026-07-10）

- **APEX 原收编注**：旧文所列"Life Index 自建 L3 智能模块（自传引擎 / 心潮地图 / 数字家书）"——这些体验**保留**，但实现为"**宿主 agent 驱动的 Skills + GUI 呈现**"，非 Life Index 自有的 LLM 代码模块。§1.9 全文对应措辞已于 2026-07-10 D0 ratification 按本节精神收束。
- **§1.9 原过渡记录**：2026-06-03 的旧 sanctioned 解析序列与 Core 直接 provider fallback 许可现已被本条取代；Core 不得为无宿主场景建立 provider/client 路径。The former §1.9 P0→P1→P2→deterministic-only direct provider-fallback direction is superseded.
- **§3.2 amendment（v1.7.0, 2026-06-28）**：本条 §3.2 旧版"双管道"表述已被收紧。向量 pipeline 不再作为 L2 原语存在；`--semantic*` 仅是 compatibility no-op。Agentic paraphrase / synthesis 由 L3 calling agent 通过多次确定性 keyword/entity 调用完成。

### 修订 10 · C1–C7 闭合 Core 准入域（2026-07-10）

**Substantive-gate ratification record**:

- **Rationale**: align stale §1.9 fallback language with APEX and make Core
  admission reviewable against one closed, long-lived set of domains.
- **Opposition addressed**: (1) removing a standalone provider fallback may
  inconvenience direct CLI users, so #163 retains the already accepted
  no-op/no-answer `--synthesize` flag for at least two major versions and adds
  an explicit deprecation warning; (2) a
  closed list may delay a valuable primitive, so each addition remains possible
  through new Human Owner substantive approval without weakening the other
  admission criteria.
- **Impact**: this ratification affects §1.9 / §1.10 interpretation and the public
  architecture, API, CI, and Skill pointers only. It does not implement #163,
  #162, #165, or #164 and does not change runtime or data contracts.
- **Rollback**: any reversal or weakening requires a new §5.2 substantive
  amendment; no lower-level document can waive this ratification.
- **Gold Set regression**: PASS — observational evidence against the 2026-05-04
  baseline; D0 is docs-only and did not cause the result.
- **Human Owner ack**: COMPLETE — on 2026-07-10 the Human Owner substantively
  approved exactly C1–C7 and no additional domain.

This ratification lands D0 Charter authority only. It does not implement #163,
#162, #165, or #164 and does not change current runtime or data contracts.

### 修订 12 · Structured Input Authority（2026-07-21）

**Substantive-gate ratification record**:

- **Current rule**: before this amendment, prepared writes could treat recognized
  body marker lines as metadata, compact a multi-component structured location,
  and strip boundary whitespace from durable journal content.
- **Target rule**: trimmed non-empty structured arguments are authoritative and
  preserved; journal body text remains verbatim and semantically inert; configured
  location defaults and weather lookup run only when their structured field is
  missing.
- **Triggering real scenario and evidence**: a GUI or Host Agent write can contain
  literal marker-like prose while separately supplying location and weather. Focused
  synthetic RED cases reproduced body values displacing structured/default/query
  results; the rework RED also observed `Lagos, Ikeja, Nigeria` stored as
  `Lagos, Nigeria` and boundary whitespace removed from content.
- **Executed deterministic verification**: two focused prepare tests were added and
  first failed on the location compaction and content stripping above; after the
  minimal implementation, the unchanged tests passed (`2 passed`). The focused GUI
  public-authority assertion likewise failed on the stale blank-field statement and
  passed after the consumer contract was corrected (`1 passed`); the strengthened
  Charter ratification-record contract then passed (`1 passed`).
- **Rationale**: a journal body is durable user prose, while structured fields are
  the deterministic write contract. Parsing marker-like prose in Core created two
  competing authorities and could silently replace Host Agent or GUI choices.
- **Opposition addressed**: (1) inline marker parsing can look convenient for direct
  callers, but intent translation belongs to the Host Agent or GUI and must arrive as
  explicit structured arguments; (2) callers may have relied on marker precedence,
  but preserving those lines verbatim while requiring structured fields gives a
  deterministic migration path without rewriting user prose; (3) automatic defaults
  remain useful, so they are retained only for blank or missing structured fields.
- **Impact**: this amendment governs §1.3 / §1.5 and §2.1 / §2.3 interpretation,
  direct and prepared journal writes, the public API and Skill, the architecture
  projection, and the GUI consumer contract. It adds no field, provenance enum,
  envelope, schema family, runtime, credential path, or new acceptance system.
- **Rollback**: reversal or weakening requires a new §5.2 substantive amendment;
  lower-level code or documentation must never silently restore body-marker parsing.
- **Human Owner ack**: COMPLETE — 2026-07-21; the Human Owner explicitly approved
  this substantive amendment and its structured-input authority boundary.

### 修订 13 · C8 常设文档与日志种类（2026-11-12）

**Substantive-gate ratification record (C8 and journal kinds)**:

- **Current rule**: the closed admission list held exactly C1–C7; module state
  was either L1/L2 data state or module-local process state; journals had one
  kind.
- **Target rule**: C8 "User-owned standing documents" is added; user-owned
  standing documents are L1/L2 user data written only through Core; C1 journals
  have two kinds, fragment and digest, and a digest is Host-Agent-authored,
  attributed, stored verbatim by Core, and never the user's own words.
- **Triggering real scenario and evidence**: a user speaks short remarks to a
  host agent and each must be saved without the full-journal ceremony that
  `SKILL.md` requires for every record; an archive steward's persona and the
  user's standing instructions to it must survive a change of harness or model.
  Before this amendment §1.10 forbade module state in the user data directory
  and the closed list had no domain for a user-owned standing document.
- **Executed deterministic verification**: `tests/contract` in full and
  `tests/sanity/test_round17_baselines.py` passed on the amended documents; the
  amended expectations in `tests/contract/test_platform_ssot_absorption.py` and
  `tests/contract/test_core_command_classification.py` were first confirmed to
  fail against the unamended documents.
- **Rationale**: record the unit users actually produce, give the narrative
  layer an owner, and keep user-owned module settings with the user's data
  across runtime changes without letting modules write into the data directory.
- **Opposition addressed**: (1) a closed list that grows may lose meaning, so
  the addition keeps every non-waivable admission constraint and C8 documents
  are enumerated one by one; (2) storing agent-written narrative could read as
  Core storing interpretation, so a digest is a distinct attributed kind that
  Core only stores, validates, and versions.
- **Impact**: §1.2, §1.5, §1.10, a clarifying note in §4.2, and the
  architecture/CI pointers. No runtime, data-contract, or public-route change;
  the 31-route mapping is unchanged.
- **Rollback**: reversal or weakening requires a new §5.2 substantive amendment.
- **Human Owner ack**: COMPLETE — 2026-11-12; the Human Owner approved
  amendments A, B, and C, the names, and the §4.2 clarifying note in writing
  during the drafting session, and instructed the drafting agent to enter this
  ack on the Owner's behalf. The decision is the Owner's own; only the
  transcription was done by the agent.

### 修订 14 · 单一事实源指针原则（2026-11-12）

**Substantive-gate ratification record (single-source pointers)**:

- **Rationale**: The number of public routes is a fact owned by the mapping in
  `docs/ARCHITECTURE.md`. Restating it here and in other documents meant that
  adding one command required a Charter edit, and copies went stale: after
  amendment 13 several documents still named the old admission-domain range.
  Each fact is now stated once, in its owning document; other documents point
  to it.
- **Opposition addressed**: (1) "A pinned count protects against silent command
  creep." The protection is the exhaustive mapping and its contract test, which
  compares the dispatcher with the mapping route by route; a bare number adds
  no check that comparison lacks. (2) "Removing the number weakens the
  Charter." No rule changes: §1.10 still solely owns the admission domains and
  classification rules, and `docs/ARCHITECTURE.md` still owns only the mapping.
- **Impact**: one sentence in §1.10; pointer wording in `docs/ARCHITECTURE.md`,
  `docs/API.md`, `docs/CI_HARD_CHECKS.md`, and `SKILL.md`; the contract tests
  that pin those sentences. No runtime, data-contract, route, or classification
  change.
- **Rollback**: restore the previous sentence and pointer wording.
- **Human Owner ack**: COMPLETE — 2026-11-12; the Human Owner directed in
  writing that no fact be stated in more than one document and that a pointer
  be used wherever a reference is needed. The decision is the Owner's own; only
  the transcription was done by the agent.

### 修订 17 · 宪章瘦身与历史修订登记册分离（2026-12-13）

**Substantive-gate ratification record (Charter slimming and amendment register split)**:

- **Current rule**: `CHARTER.md` v1.16.0 (887 lines) embedded full historical
  ratification records, a 16-entry revision log, an expired fixed quarterly review
  date (`2026-07-23`), an unscaled `~20ms` performance table in §4.5, duplicated
  `--synthesize` / `#163` transition prose, and duplicated Appendices B and D.
- **Target rule**: `CHARTER.md` v1.17.0 retains all active constitutional
  invariants without weakening any §5.3-protected clause (§1.1, §1.2, §1.6,
  §1.11, §5.3); historical ratification records and revision logs live verbatim
  in append-only `docs/CHARTER_AMENDMENTS.md`; operational tables and repo
  hygiene rules point to their owning docs (`docs/API.md`,
  `docs/CI_HARD_CHECKS.md`, `AGENTS.md`); review cadence is triggered by project
  development milestones under §5.1 rather than a fixed quarterly date.
- **Triggering real scenario and evidence**: accumulated historical logs and
  duplicated transition prose inflated `CHARTER.md` to 887 lines, left an expired
  review date (`2026-07-23`) behind the `2026-12-11` approval date, and caused
  cross-document drift with `docs/API.md` and `AGENTS.md`.
- **Executed deterministic verification**: `tests/contract` in full,
  `tests/unit/test_onboarding_docs_safety.py`, `check_doc_sync.py`, and
  `scripts/gate.py --fast` passed on the amended documents, and byte-identity
  checks verified §1.1, §1.2, §1.6, §1.11 rules, and §5.3 unchanged; full local
  gate (`scripts/gate.py`) gates the push to `main`.
- **Rationale**: keep `CHARTER.md` concise, readable, and strictly focused on
  enduring constitutional invariants while preserving 100% of historical owner
  ratification evidence verbatim in a dedicated public register.
- **Opposition addressed**: (1) "Moving ratification records out of `CHARTER.md`
  could weaken auditability." Every historical ratification record and owner ack
  is preserved verbatim in `docs/CHARTER_AMENDMENTS.md` and pinned by contract
  tests, with explicit pointers from `CHARTER.md` header, §1.10, §2.3, and §5.2.
  (2) "Removing the §4.5 table or duplicated `--synthesize` prose could relax
  compatibility or quality guarantees." §1.6 (two-major-version CLI retention),
  §1.9 (zero LLM/provider in Core), §1.11 (recall-first + `--semantic*` no-op),
  and §4.5's constitutional blocker-vs-advisory rule remain unchanged; exact CLI
  warnings and gate/benchmark details remain enforced by `docs/API.md`,
  `docs/CI_HARD_CHECKS.md`, and runtime/contract tests.
- **Impact**: `CHARTER.md` (v1.16.0 → v1.17.0, revision 17), new
  `docs/CHARTER_AMENDMENTS.md`, `AGENTS.md` (repo hygiene rule),
  `.github/public-surface.allowlist`, `.github/scripts/check_doc_sync.py`, and
  `tests/contract/test_platform_ssot_absorption.py`. Zero runtime, data-format,
  or public-route change; zero weakening of §5.3-protected clauses.
- **Rollback**: `git revert` of this amendment commit restores `CHARTER.md`
  v1.16.0 and its prior test layout completely.
- **Human Owner ack**: COMPLETE — 2026-12-13; the Human Owner approved the
  Charter split direction, moving historical records to
  `docs/CHARTER_AMENDMENTS.md`, and replacing the fixed review date with
  development-cadence triggers under §5.1 in writing on 2026-12-13, and gave
  written final diff confirmation before push. The decision is the Owner's own;
  only the transcription was done by the agent.

### 修订 18 · C8 增补 user_profile.md（2026-12-14）

**Substantive-gate ratification record (C8 admission of user_profile.md)**:

- **Current rule**: `docs/ARCHITECTURE.md` §4.1 enumerates exactly one C8
  user-owned standing document (`alfred.md`), covering steward persona,
  standing rules, open matters, and ad-hoc background notes; no dedicated
  bounded user-profile standing document exists under C8.
- **Target rule**: `user_profile.md` is admitted under §1.10 C8 ("User-owned
  standing documents") and enumerated in `docs/ARCHITECTURE.md` §4.1 (initially
  marked "已批准，待实现"). It is a plain-text, user-owned, bounded standing
  document at the data-directory root with four fixed item sections
  (`identity`, `preferences`, `wellbeing`, `focus`), tool-stamped per-item
  dates, verbatim quote / `inferred` / `hand` provenance, a non-blocking
  item-count reference cap (`80` items via existing `long` / `long_reference`
  semantics per APEX §6), and runtime-derived mutual awareness with
  `entity_graph.yaml` (zero stored cross-file pointer copies in L1, plus clear
  agent signpost hints on read). Subject boundary: facts about the user as a
  person live in `user_profile.md`; steward behavior, service context, rules
  (including the user-chosen intimacy mode), and open matters live in
  `alfred.md`. Core CLI remains strictly deterministic and never enforces
  semantic or intimacy-mode filtering.
- **Triggering real scenario and evidence**: During real cold-start onboarding
  on an existing archive with dozens of journals and a confirmed `self` entity
  in `entity_graph.yaml`, a fresh host harness had no bounded, portable user
  dossier to load at startup: reading every historical journal does not scale,
  `Entities/<self_id>.md` carries only hard identity/relationships/mention
  counts, and `alfred.md` mixes steward contract state with user-portrait
  notes.
- **Executed deterministic verification**: Updated expectations in
  `tests/contract/test_platform_ssot_absorption.py` were first confirmed RED
  against the unamended documents (`4 failed`), then GREEN after amending
  `CHARTER.md`, `docs/CHARTER_AMENDMENTS.md`, and `docs/ARCHITECTURE.md`;
  `tests/contract` in full, `check_doc_sync.py`, and the full local gate
  (`scripts/gate.py`) verify the governance commit prior to push.
- **Rationale**: Give every user and any future host-agent harness a durable,
  portable, bounded plain-text portrait of the user that starts growing from
  the first fragment and stays strictly separated from hard retrieval graph
  edges (`entity_graph.yaml`) and steward contract/rules (`alfred.md`).
- **Opposition addressed**: (1) "A second C8 document duplicates `alfred.md`'s
  existing `about`/`watch` sections and risks double-source drift." Addressed
  by a clean subject-based split (`user_profile.md` owns facts about the user
  as a person; `alfred.md` owns steward persona, service context, rules, and
  steward triggers/open matters) and sharing one single C8 document registry
  and storage engine across CLI, backup, verify, and Data Doctor.
  (2) "Cross-file bidirectional pointers and periodic maintenance add 50-year
  dangling-reference and bloat debt." Addressed by zero-storage runtime-derived
  pointers (no stored cross-file pointer fields in either L1 file; live
  `self_entity_id` / `user_profile` hints computed at read time and rendered in
  derived `Entities/<self_id>.md`), an O(1) single-file `--view session` read
  path, tool-stamped per-item dates, and a non-blocking 80-item reference cap
  with `.revisions/` history preservation.
- **Impact**: `CHARTER.md` header/footer (v1.17.0 → v1.18.0, revision 18;
  zero edits to §5.3-protected clauses or substantive rule text),
  `docs/CHARTER_AMENDMENTS.md`, `docs/ARCHITECTURE.md` §4 / §4.1 (marked
  pending implementation; command classification table unchanged in this
  round), and `tests/contract/test_platform_ssot_absorption.py`. No runtime,
  data-format, or public-route change in this governance commit; implementation
  lands in the dedicated next round per §4.3.
- **Rollback**: `git revert` of this governance commit restores `CHARTER.md`
  v1.17.0 and removes `user_profile.md` from `docs/ARCHITECTURE.md` §4.1 with
  zero data impact.
- **Human Owner ack**: COMPLETE — 2026-12-14; the Human Owner explicitly
  approved admitting `user_profile.md` into C8 with the `user-profile` CLI
  name, four short sections (`identity` / `preferences` / `wellbeing` /
  `focus`), 80-item reference cap, zero-storage runtime-derived bidirectional
  pointers with explicit agent signpost hints, and user-chosen intimacy modes
  in writing on 2026-12-14. The decision is the Owner's own; only the
  transcription was done by the agent.

### 修订 19 · C1/C3 日整理稿元数据与导航投影范围说明（2026-12-15）

**Substantive-gate ratification record (C1/C3 day-digest descriptive metadata and rebuildable index projection)**:

- **Current rule**: `CHARTER.md §1.10` C1 scope notes cover day digests solely as
  verbatim attributed narratives with a closed 10-key provenance frontmatter
  (`docs/ARCHITECTURE.md` §4.4 / §4.8), and §4.8 excludes digests from all
  derived stores including Index B facet navigation and generated monthly/yearly
  indexes.
- **Target rule**: Under `CHARTER.md §1.10`, C1 permits a day digest to carry
  optional, Host-Agent-authored, attributed day-level descriptive fields
  (`title`, `abstract`, `location` as single string, `weather`, `project`,
  `topic`, `mood`, `tags`, `people`, requiring `written_by` when any optional
  descriptive field is present; closed key set preserved, prior values kept in
  `.revisions/`, Core performs shape validation and verbatim storage only). C3
  permits deterministic projection of current, structurally valid day digests
  into rebuildable navigation and generated time indexes (`Index B` carrying
  `entry_count` / `digest_count` / `day_count` and monthly/yearly indexes
  carrying separate digest counts and structured presentation) via attributed
  digest pointers read through `digest show`. Digests remain strictly excluded
  from FTS5, per-fragment metadata cache, `content_term` vocabularies, entity
  candidates/neighbors, C8 verbatim evidence, and `journal get/batch-get`.
  Digest staleness stays computed on read and is never materialized into indexes.
- **Triggering real scenario and evidence**: On real fragment-first usage where
  an entire month consists of zero-friction raw fragments (`fragment add`, which
  deliberately carries no interpretive metadata) plus evening day digests,
  monthly indexes rendered empty metadata columns across every fragment row while
  omitting the day digest entirely, and Index B facet navigation (`discover` /
  `navigate`) could not locate fragment-day topics, tags, people, or locations.
- **Executed deterministic verification**: Updated expectations in
  `tests/contract/test_platform_ssot_absorption.py`, `tests/contract/test_core_command_classification.py`,
  and `.github/scripts/check_doc_sync.py` verify the governance commit; full
  M3 implementation and cross-platform gate (`scripts/gate.py`) follow in
  dedicated M3 implementation commits.
- **Rationale**: Close the fragment-first retrieval loop across both machine
  facet navigation (`Index B`) and human monthly/yearly browsing (`index_YYYY-MM.md`
  / `index_YYYY.md`) without sacrificing zero-friction raw capture or polluting
  verbatim user-word evidence and entry counts.
- **Opposition addressed**: (1) "Proposed `mood` is subjective emotional
  attribution and risks being mistaken for user-authored fact." Addressed by
  storing `mood` strictly on `written_by`-attributed day digests presented for
  evening review (revisions preserved in `.revisions/` on correction), marking
  digest provenance separately in indexes, keeping `mood` out of Index B machine
  facets in M3, and keeping verbatim/C8 evidence exclusively on fragments.
  (2) "Projecting digests into C3 creates a second retrieval channel that could
  double-count entries or break `journal batch-get` consumers." Addressed by
  preserving existing `count` / `entries` / `entry_pointers` semantics strictly
  for user journal entries, exposing separate `digest_count` / `day_count` /
  `digest_pointers` dereferenced via `digest show`, and explicitly excluding
  digests from FTS5, `content_term`, entity candidates/neighbors, and
  `batch-get`.
  (3) "Older binaries enforce a closed 10-key digest schema and will reject new
  metadata-bearing digests with `unexpected_fields`." Addressed as safe fail-closed
  rejection (zero data loss); release notes and rollback guidance require
  upgrading readers before enabling metadata writes and retaining the updated
  reader schema if projection behavior is ever rolled back.
- **Impact**: `CHARTER.md` (v1.18.0 → v1.19.0, revision 19; C1/C3 scope notes
  only, zero weakening of §5.3-protected clauses), `docs/CHARTER_AMENDMENTS.md`,
  `docs/ARCHITECTURE.md` (§4.4 / §4.8 target notes marked pending M3
  implementation), and `tests/contract/test_platform_ssot_absorption.py`. No
  runtime or data-format change in this governance commit; M3 implementation
  lands in the following commits per §4.3.
- **Rollback**: `git revert` of this governance commit restores `CHARTER.md`
  v1.18.0 and prior `docs/ARCHITECTURE.md` text with zero data impact.
- **Human Owner ack**: COMPLETE — 2026-12-15; the Human Owner explicitly
  approved the C1/C3 day-digest descriptive metadata scope notes (including
  Host-Agent-proposed `mood` under `written_by`), flat write payload keys (D1),
  two-section monthly index layout (D2), Index B `digest_count` + `day_count`
  (D3), and post-commit non-blocking refresh for both monthly/yearly indexes
  and Index B (D4) in writing on 2026-12-15. The decision is the Owner's own;
  only the transcription was done by the agent.

### 修订 20 · 受控用户授权代操例外（Delegated Human Edit / Break-Glass Direct-Edit SOP）（2026-12-18）

**Substantive-gate ratification record (bounded Delegated Human Edit / Break-Glass Direct-Edit SOP)**:

- **Current rule**: `CHARTER.md` §1.3, §1.5, §2.2, and §4.1 state a blanket
  boundary: every read/write of user data must go through the L2 CLI, L3 must
  access data only through L2 and must never read or write L1 files directly,
  and any L3/L4 direct L1 path is a constitutional anti-pattern. No bounded
  exception exists for low-frequency long-tail L1 repairs that the CLI
  deliberately does not cover.
- **Target rule**: Preserve the blanket rule for all routine and high-frequency
  reads/writes, all CLI-error paths, and all existing CLI-covered operations —
  L3 still must not create convenience bypasses or parallel write paths. Add
  one strictly bounded **Delegated Human Edit (Break-Glass Direct-Edit SOP)**
  exception under §1.3 / §1.5 / §2.2 / §4.1: only for low-frequency long-tail
  L1 data repairs that the current CLI explicitly does not cover (for example
  backfilling captions on historical fragment attachments, cleaning legacy
  string attachment references, repairing damaged frontmatter, or moving
  mis-filed months), and only when the user explicitly names or confirms
  authorization in that conversation turn, the Host Agent may act as the
  user's hands and mechanically follow `references/DIRECT_EDIT_SOP.md`:
  take a full byte snapshot of each target file under
  `<DATA_DIR>/.trash/direct-edit/<timestamp>/` before editing; never
  physically delete (`rm` / `unlink` / `Remove-Item`) — even on a user
  deletion request, only atomically move the file into that snapshot directory;
  never directly edit blacklisted files (`alfred.md` → `steward write`,
  `user_profile.md` → `user-profile write`, `.index/` and
  `.life-index/index-b/` → rebuildable derived indexes only via `index` /
  `generate-index`); make only the minimal authorized change and never rewrite
  original fragment words unless explicitly named; and after editing mandatorily
  run `life-index index` (plus `life-index generate-index` when dates,
  directories, or titles changed) and `life-index verify --json`, rolling back
  byte-for-byte from the snapshot immediately if `verify` reports any new
  anomaly. CLI errors and ordinary routine writes are strictly forbidden from
  using this route. This exception grants no parallel write path, no new CLI
  authority, and no L3 ownership of long-term data truth.
- **Triggering real scenario and evidence**: The CLI has grown toward 34
  commands and the governance direction is to stop infinite long-tail CLI tool
  bloat while keeping routine paths 100% deterministic. Real long-tail repair
  cases — a malformed OSS XML attachment reference, legacy string attachment
  cleanup, and deferred backfill of photo captions on historical fragments —
  otherwise forced the user to hand-edit YAML in Notepad or forced endless
  one-off micro-commands for one-time repairs. Those hand edits bypassed
  snapshotting, blacklist protection, zero-physical-deletion, and post-edit
  verification entirely, while micro-commands would add permanent CLI surface
  for rare migrations.
- **Executed deterministic verification**: `tests/contract` in full,
  `tests/unit/test_onboarding_docs_safety.py`, `tests/unit/test_command_help_contract.py`,
  `tests/unit/test_main_cli.py`, `python scripts/sync_skill_artifacts.py --check`,
  and `.github/scripts/check_doc_sync.py` verify this governance commit;
  `tests/contract/test_platform_ssot_absorption.py` pins the amended header,
  the Amendment 20 gate record, the bounded exception clauses, and the
  unchanged §5.3-protected clauses.
- **Rationale**: Routine recording, editing, indexing, and retrieval must stay
  100% deterministic through the CLI. Yet a 50-year personal archive will
  always accumulate rare one-off L1 repairs that do not justify permanent CLI
  surface. Upgrading the absolute ban into a strictly bounded, mechanically
  audited Dual-Track exception stops CLI bloat, prevents unsafe ad-hoc
  Notepad edits, and preserves data safety through pre-edit snapshots,
  blacklists, zero physical deletion, and mandatory post-edit reconciliation.
- **Opposition addressed**: (1) "Convenience Bypass / weak-model slippery
  slope — once a direct-edit exception exists, weak host models will use it
  for ordinary changes and every CLI error." Addressed by the dual gate (the
  current CLI must explicitly lack the capability AND the user must explicitly
  name or confirm authorization in the current turn), explicit prohibition of
  routine writes and CLI-error workarounds (`E0202` / `E0505` must stop and
  report), a hard blacklist that even user authorization cannot override, and
  the no-precedent rule: this exception never justifies new CLI bloat or
  parallel paths. (2) "Derived index/hash/schema corruption — raw edits break
  FTS5 / metadata cache / Index B, and editing a fragment referenced by
  `digest` or `alfred.md` changes its `sha256`." Addressed by mandatory
  post-edit `life-index index` (plus `generate-index` for date/directory/title
  moves) and `life-index verify --json`; any new anomaly triggers immediate
  byte-level rollback from the pre-edit snapshot. Minimal-change rules forbid
  rewriting original fragment words or hand-editing referring hashes; a
  fragment's `sha256` honestly shows `input_modified` / `changed` as normal
  mechanism. (3) "Irreversible deletion risk — a direct edit may delete data
  or attachments." Addressed by the pre-edit snapshot of every target file
  under `.trash/direct-edit/<timestamp>/` preserving relative paths, and the
  zero-physical-deletion rule: even when the user asks to remove something it
  is only atomically moved into that snapshot directory; `rm` / `unlink` /
  `Remove-Item` are forbidden.
- **Impact**: `CHARTER.md` (v1.19.0 → v1.20.0, revision 20; bounded exception
  notes added only under §1.3 / §1.5 / §2.2 / §4.1; §1.1, §1.2, §1.6, §1.11,
  and §5.3 untouched), `docs/CHARTER_AMENDMENTS.md`, `docs/ARCHITECTURE.md`
  §1.5 write-boundary note, new `references/DIRECT_EDIT_SOP.md` and packaged
  mirror, `SKILL.md` / `references/ALFRED_ROLE.md` /
  `references/FRAGMENT_PLAYBOOK.md` pointers and mirrors, `docs/API.md` help
  surface note, tiered `life-index --help` / `--help-all`, and the matching
  contract/unit tests. No runtime data migration and no change to canonical
  journal formats.
- **Rollback**: `git revert` of this governance commit restores `CHARTER.md`
  v1.19.0 and the prior Skill/help text with zero data impact; any data edit
  performed under the SOP remains individually recoverable from its
  `.trash/direct-edit/<timestamp>/` snapshot.
- **Human Owner ack**: COMPLETE — 2026-12-18; the Human Owner explicitly
  approved upgrading the blanket "L3 must never touch L1 files" rule to this
  strictly bounded Dual-Track model (Delegated Human Edit / Break-Glass
  Direct-Edit SOP) in writing during the conversation on 2026-12-18. The
  decision is the Owner's own; only the transcription was done by the agent.

### 修订 21 · C1/C3 日整理稿逻辑双链与共享候选推荐（2026-12-20）

**Substantive-gate ratification record (C1/C3 day-digest structural `related_entries` and relation-graph parity)**:

- **Current rule**: Under `CHARTER.md` v1.20.0 §1.10 (Revision 19), a day digest
  carries a closed key set (10 core keys plus 9 optional `written_by`-attributed
  descriptive fields) without `related_entries`, and C3 projects admitted day
  digests only into Index B and monthly/yearly indexes. Derived backlinks
  (`entry_relations` / `backlinked_by`) and `related_candidates` cover journal
  entries only, leaving day digests disconnected from the archive's link graph.
- **Target rule**: Under C1, add optional structural `related_entries` (one-way
  canonical journal/digest links, independent of the 9 descriptive fields and
  not requiring `written_by`, three-state preserved on `digest write`, and
  updatable via deterministic relation-only `digest link` revisions preserving
  prior bytes in `.revisions/`). Under C3, allow deterministic projection of
  admitted live day digests into the rebuildable `entry_relations` /
  `backlinked_by` graph and the shared cross-kind `related_candidates` pool
  (folding only digest-covered raw fragments while preserving same-day
  structured journals). Strictly preserve isolation of digests from FTS5,
  per-fragment `metadata_cache` rows, `content_term` vocabularies, entity
  candidates/neighbors (including filtering digest targets out of journal
  `related_entries` entity edge extraction), C8 verbatim evidence, and
  `journal get/batch-get` target admission.
- **Triggering real scenario and evidence**: After M3 promoted day digests into
  first-class daily narrative records with full day-level metadata, real usage
  exposed a link-graph gap: all existing day digests had zero outgoing or
  incoming links, journals could neither link/discover digests nor see digest
  backlinks, and cross-month conceptual journals (e.g., single-character or
  compound-tag themes) were crowded out of `related_candidates` by weak
  `same_topic + close_in_time` ties.
- **Executed deterministic verification**: `tests/contract/test_platform_ssot_absorption.py`
  and `.github/scripts/check_doc_sync.py` verify the governance commit; full
  implementation, unit/contract tests, and dual-platform `scripts/gate.py`
  follow in Slices 1–3.
- **Rationale**: Achieve relation-graph parity between structured journals and
  day digests under the existing one-way declaration + derived reverse-index
  architecture (zero ripple writes to historical files, zero new top-level CLI
  commands, zero MCP surface expansion) while keeping verbatim user-word
  evidence and digest snapshot/revision guards uncompromised.
- **Opposition addressed**: (1) "Relation projection could leak AI-authored
  digest prose into FTS5 search, entity extraction, or verbatim quotes."
  Addressed by projecting only canonical `related_entries` paths into
  `entry_relations` and metadata-only entries into `related_candidates`,
  filtering digest targets out of `entity/candidate_edges.py`, and keeping
  digests strictly excluded from FTS5, `metadata_cache` rows, `content_term`,
  and `journal get/batch-get`. (2) "Requiring `written_by` on `related_entries`
  would block backfilling legacy 10-field digests or force false body
  attribution, while full-replace `digest write` could silently erase links."
  Addressed by defining `related_entries` as an independent structural relation
  field not requiring `written_by` and using three-state preservation on
  `digest write`. (3) "Older binaries enforce a closed digest key set and fail
  closed with `unexpected_fields` on digests carrying `related_entries`."
  Addressed as safe fail-closed rejection with zero data loss; release notes
  require upgrading readers before writing digest links.
- **Impact**: `CHARTER.md` (v1.20.0 → v1.21.0, revision 21; C1/C3 scope notes
  only, zero weakening of §5.3-protected clauses), `docs/CHARTER_AMENDMENTS.md`,
  `docs/ARCHITECTURE.md` (§4.8 target note marked pending Slices 1–3), and
  `tests/contract/test_platform_ssot_absorption.py`. Runtime code lands in
  Slices 1–3.
- **Rollback**: `git revert` restores `CHARTER.md` v1.20.0 and prior docs with
  zero data impact.
- **Human Owner ack**: COMPLETE — 2026-12-20; the Human Owner explicitly
  approved the converged Astra + Kimi review architecture (C1/C3 scope notes
  for day-digest `related_entries`, independent structural relation field
  allowing legacy unattributed digest backfill, `digest link` / `digest
  candidates`, and relation-graph parity with preserved FTS5/edit isolation)
  in writing on 2026-12-20. The decision is the Owner's own; only the
  transcription was done by the agent.
