# Digest Playbook

`digest` 把某个归属日的碎片整理成**宿主 agent 自己写的一天叙述**。碎片记录的是用户
的原话，是这条档案的记录本身；digest 是建立在这些原话之上的整理稿。命令细节与响应
字段运行 `life-index digest <子命令> --help` 查看。

## 一条 day digest 是什么

- 一条 digest 属于**一个归属日**，归属日就是**自然日历日**：一天从墙钟 `00:00`
  开始，没有任何时段仍算前一天，不需要任何日界设置。（已存在的遗留 digest 保留
  自己存储的日界，读取与重写时按它自己的日界评估；`show --revision N` 读回的
  历史修订也按该修订自己存储的日界。）
- 材料只有那一天的碎片（原文 + 更正 note）。`digest prepare` 给出的 `fragments`
  就是全部材料；没有提供的碎片不属于这一天。
- digest 记下自己写自哪些碎片的哪些字节（fingerprint）。碎片之后被改动（补了一条
  note、改了日期），digest 就**过期**，不会自动更新。
- digest 不被搜索，也不就地编辑；重写会生成新修订，旧修订的原始字节保存在
  `.revisions/` 里，`digest show --revision N` 可以读回。
- 现役有效 digest 会被确定性投影进可重建的 Index B 导航树（例如
  `index-tree navigate` 的 `digests[]`）；带描述字段的 digest 在 Index B 投影其
  6 个分面值（`weather`/`location`/`topic`/`project`/`tag`/`people`）。人类可读
  月/年索引（`index_YYYY-MM.md` 的 `[整理稿]` 行与描述元数据展示）只在显式
  `life-index generate-index` 时生成/刷新（默认写入不再自动重建）；
  **没有描述字段的遗留 10 字段 digest 同样投影**——
  展示标签由正文推出，不贡献任何 facet 值。
  过期的 digest 在被重写前继续投影，任何索引都不会标它 `stale`；碎片之后的改动
  是否触发重写仍由你判断（`digest pending` 会列出）。
- 正文写什么、写多长、用什么结构、注意到哪些事，都是**你自己的判断**——本 playbook
  不规定这些。

## 循环

1. **找活**：每日定时复盘首选一次只读 `life-index brief --view day --json`（或 MCP `brief(view="day")`），一步拿到 `digest_status`（今日/昨日待整理态、近 1–2 天刚补录或加注过的 `recently_touched` 历史 `pending`/`stale` 日期、`ingested_today_count` 与陈年积压 `backlog_pending_dates`）、自动跨月 `recent_7_days`、`standing_ages`、`archive_activity` 与历史同日线索；单独排查历史范围仍可用 `life-index digest pending`（可加 `--range 2026-03-01..2026-03-31`，每条 `pending` 带 `latest_ingested_date`，每条 `stale` 带 `latest_activity_date`）。
   - `pending`：还没有 digest、且至少有一条**未覆盖的原始碎片**的天——只含结构化
     `write` journal 的天**不进** `pending`（对它显式 `digest prepare` /
     `digest write` 仍然可用）；已被一条遗留日界 digest 合法覆盖的碎片也不重复触发；
   - `stale`：有 digest，但那一天已经不是它写下时的样子（按该 digest 自己存储的
     日界重新评估）；
   - `misfiled`：碎片物理所在的目录与它归属日的目录窗口对不上（放错月份，或落在
     月份目录的嵌套子目录里），日的扫描看不到它——报告给用户，**不要自己移动文件**；
   - `digest_problems`：读不出、放错位置（不在 canonical `Journals/YYYY/MM/`
     目录）、或同一天多份的 day digest——只报告，绝不静默取舍；文件名日期不是
     真实日历日的 `digest_YYYY-MM-DD.md` 也在这里点名。
   - `scan`（`scan.complete` / `scan.problems` / `scan.unreadable_paths`）：
     `scan.complete == false` 或 `scan.problems` 非空（如 `unreadable_directory`、
     `unreadable_file`、`raw_fragment_invalid_id`、`orphaned_by_legacy_boundary`）
     意味着归档视图不完整或有损坏的原始碎片——把这些 problem 如实报告给用户，
     **绝不把缺失的覆盖面当成"没有待写"**；`scan.unreadable_paths` 点名列不出/
     读不出的路径。
   哪一天该写由你判断（比如今天还没过完，你可以等）。**若作为每日定时回顾执行，优先处理当前归属日、如有遗漏的昨天，以及 `digest_status.recently_touched` 中近 1–2 天内刚补录或加过更正批注的历史日期（单晚设合理上限如最多 5 天，超出部分在回复末尾一句轻问是否接着整理）；遇到更早未碰过的陈年积压（`backlog_pending_dates`）时绝不自动批量补写，仅在汇报末尾轻提积压天数即可。**
2. **拿材料**：`life-index digest prepare --date 2026-03-07`。只读，不取锁、不建目录。
   返回里：
   - `snapshot`：写请求必须**原样回传**的对象，不要改、不要自己拼；
   - `fragments`：那天的碎片（`id`、`path`、`sha256`、`text`、`notes`、`reply_to`…），
     顺序就是写入顺序；
   - `problems`：这一天的结构问题（缺 id、id 格式错、重复 id、文件读不出）；
   - `existing`：这一天已有的 digest（正文、修订号、结构问题），没有则为 `null`。
   **`existing.problems` 或 `problems` 含 `conflict_scan_incomplete`（或
   `scan.complete == false`）时，这一天不处于可安全写入状态**：先把这些原因告诉用户
   （列出的目录读不出，工具无法确认当天是否已有 digest），不要写。
3. **写正文与备关联候选**：只读 `fragments` 里的材料（引用规则见下一节）。拟好当日元数据（`title` / `abstract` / `people` / `tags` / `topic` / `project`）后，可调用只读 `life-index digest candidates --data-file <draft.json> --json` 拿 Top 8 跨日志/跨整理稿候选，挑出 1–4 篇真正有叙事或主题呼应的放入 `related_entries`（宁缺毋滥，不要硬凑），随 `digest write` 一次落盘成 `revision 1`。
4. **提交**：

   ```bash
   life-index digest write --data @digest.json
   ```

   `digest.json` 的形状：

   ```json
   {
     "date": "2026-03-07",
     "body": "## 一天的开头\n\n> 今天下雨了，我带了伞。\n> 〔15c1cf2c〕\n",
     "title": "雨天的暂停（可选描述字段，全部 9 个见下一节）",
     "mood": ["calm"],
     "topic": ["life"],
     "written_by": {"persona": "host-agent", "model": "<模型名，可选>"},
     "snapshot": { "...": "digest prepare 返回的 snapshot，原样粘贴" }
   }
   ```

   无论处于何种相处模式，每次 `digest write` 都应显式填写 `written_by` 署名；正文素材严格仅限当日碎片（挂起事项等待办放在晚间回顾回复里提示，绝不混入整理稿正文）。语气与互动差异见 [Alfred role playbook](ALFRED_ROLE.md)。

5. **看结果**：`success: true` 即已落盘。`deduplicated: true` 表示同一个请求之前已经
   存过（什么都没写）。`fragments_not_quoted` 列出这一版没有任何引用声明的碎片（只是
   信息），`unchecked_blockquotes` 列出没有被当作引用检查的块引用（见下一节）。
   真实首写或重写提交后，工具会**自动、非阻断**地刷新仍活跃的派生投影——Index B
   导航（`side_effects` 里的 `index_b` 一条 `post_commit` 记录）。成功时
   `write_outcome: "success"`；失败时提交仍然成功，但
   `write_outcome: "success_degraded"`，失败记录带显式 `recovery_strategy`
   （`life-index index-tree ensure --json`）——按提示补跑一次即可，绝不要重写
   digest 本身。人类可读 Markdown 月/年/根索引不再随默认写入重建：
   `legacy_indices` 记录恒为 `skipped`（`reason: "legacy_markdown_on_demand"`），
   仅当用户要看这类页面时才显式运行 `life-index generate-index`（存量全量重建用
   `life-index generate-index --rebuild`）。幂等重放
   （`deduplicated: true`）不做任何刷新。真实提交后还会非阻断同步派生
   关系索引（`metadata_relations`），且 `related_entries` 采用三态保留语义（重写时省略
   该键保留既有链接、传非空列表替换、传 `[]` 显式清空）。当日整理稿落盘后，按
   [Alfred role playbook](ALFRED_ROLE.md) 第 2 节执行常设文件轻扫（有实际变化才按对应
   playbook 更新，无变化直接跳过）。
6. **失败就重来，不要绕过**：
   - `E0901`：这一天在 `prepare` 之后变了（加了碎片、改了碎片、日界改了）；
   - `E0903`：既有 digest 不是你 `prepare` 时看到的那一版；
   - 两者都意味着**重新 `prepare`，用新的 `snapshot` 重写**。绝不修改 `snapshot` 里
     的 `inputs` / `existing` 去"凑"过检查——那样即使写成功，记录的也是错的来源。
   - `E0900`（当天有结构问题）、`E0905`（既有 digest 文件本身不是可读的 day digest）：
     把原因告诉用户，不要手改文件。

## 一天的描述字段

`digest write` 的 payload 支持 9 个**可选**的日级描述字段（平铺顶层键，与 `date` /
`body` 并列，原样存入 frontmatter）：

| 字段 | 类型 | 规则 |
|------|------|------|
| `title` | string | 单行非空字符串（去首尾空白后必须非空、不得含换行） |
| `abstract` | string | 同上 |
| `location` | string | 同上 |
| `weather` | string | 同上 |
| `project` | string | 同上 |
| `topic` | string 或 string[] | 单个 topic 或非空列表；**每项**必须属于词表：`work` / `learn` / `health` / `relation` / `think` / `create` / `life`（发送字符串会自动归一成列表） |
| `mood` | string[] | 非空列表，每项单行非空字符串（**不要发裸字符串**，会被 `E0001` 拒绝） |
| `tags` | string[] | 同 `mood` |
| `people` | string[] | 同 `mood` |

- 这些字段是**你署名的描述**，不是用户原话：携带任意一个时必须同时给 `written_by`
  （否则 `E0001`）。Core 只校验形状并原样存读，绝不推断、修改或拥有这些解释。
- **日级 `location` 与 `weather` 提案（先落盘、再自然确认）**：严格按
  [Alfred role playbook](ALFRED_ROLE.md) 第 7 节的三档优先级提案日级 `location`
  （当日碎片线索 `fragments[].location`/原文/EXIF 城市优先；近期外出行程与
  `user_profile.md` 常驻城市兜底**仅适用于当下/近几日，严禁把今日常驻城市套用到更早历史日期**——历史日期缺同时代地点线索时 `location` 与 `weather` 一律留空）。确定 `location` 后，
  若碎片已有 `fragments[].weather` 则沿用，否则默认按 [Weather flow](WEATHER_FLOW.md)
  调用 `life-index weather --location "<地点>" --date YYYY-MM-DD` 补齐当天 `weather`
  （离线或查询失败留空，绝不阻断 `digest write`）。与 `mood` 相同，先主动落盘并在
  晚间回顾里自然请用户核对：无异议即默认认可，用户要求修改时用修正后的值
  **重写一个新修订**（绝不手改文件）。
- **`mood` 是你在晚间回顾里提出的归因提案**：随 digest 写入并附 `written_by` 署名，
  默认在晚间回顾时呈现给用户、无异议即视为接受；用户提出更正时，用修正后的值
  **重写一个新修订**（不要手改文件），旧值保留在 `.revisions/` 里。**字段语言约定**：
  面向人读与统计的字段（`mood`、`tags`、`title`、`abstract`、`people`、`project`）
  与整理稿正文**一律跟随用户原话/档案的主语言**（例如中文档案统一用中文情绪词如
  `["温暖", "专注"]`，避免与 `write` 日志中英文混用导致趋势统计断层；已落盘的历史英文
  digest 保持原样不代改）；仅 `location`、`weather` 可按标准格式使用英文（如
  `Lagos, Nigeria`、`Partly cloudy 31°C`）或中英一致格式。
- **重写是全量替换**：重写时省略某个描述字段，即从新修订中移除它；给出新值即替换。
  只想改正文时，先看 `digest prepare` 的 `existing.descriptive`（已有 digest 存储的
  描述字段），把要保留的原样带上，不要让一次正文改写静默丢掉整天的元数据。
- **先升级工具，再写带元数据的 digest**：旧版本二进制不认识这些键，会把带元数据的
  digest 当成 `unexpected_fields` 问题文件拒绝读取与重写（`E0905`）。宿主环境先确认
  `life-index` 已升级到携带本特性的版本（**升级顺序：先升级读取方，再写元数据**），
  再发送带描述字段的请求。

## 引用

声称某句话来自用户时，用块引用，并在块的**最后一行**放来源标记：`〔` + 碎片 id 的
前缀（8–32 位小写十六进制）+ `〕`。

```
> 今天下雨了，我带了伞。
> 〔15c1cf2c〕
```

标记也可以跟在同一行末尾——`> 今天下雨了，我带了伞。〔15c1cf2c〕` 与上面等价。

**标记只属于顶层块引用的最后一行。** 写在别处时：读者会把它看成引用、而工具无法检查的
位置（列表项里的块引用、紧跟在块引用行后的续行）会被拒绝（`E0904
marker_outside_quote`）；普通正文里的标记（例如指路用的引用）会被接受并列进
`unchecked_markers`，告诉作者它没有被当成引用检查。

- 标记行的前缀越长越不容易撞车；两条碎片前缀相同时工具会拒绝（`E0904
  source_ambiguous`）并给出候选，换更长的前缀即可。
- 引文必须是被引碎片**原文**的逐字子串——逐字引用规则（先 `journal get` 抄原文、
  不做模糊匹配、note 文字不算原话）见 [Fragment playbook](FRAGMENT_PLAYBOOK.md)；
  引用 note 里的文字会被拒为 `quote_not_found`。
- **没有标记的块引用是普通 Markdown**：不检查、不会拒绝。写完后看 `digest write`
  响应里的 `unchecked_blockquotes`（每项一个 `body_line`），确认哪些块没有被当成
  引用检查——如果那本该是一句引用，补上标记再写一次。

## 关联链接（逻辑双链：`related_entries` / `digest candidates` / `digest link`）

day digest 与正式 `write` 日志在关系图谱层完全平权：单向声明 `related_entries`（最多 10 项，规范 `Journals/YYYY/MM/(life-index_...|digest_...).md`，禁自链、禁链当日已被覆盖的原始碎片，同日结构化日志允许互链），由可重建的 `entry_relations` 索引提供跨种类反向链接 `backlinked_by`。`related_entries` 是独立结构字段，**不要求 `written_by`**（早期无署名 10 字段旧稿同样可安全补链）。

- **日常新写 digest（先落盘、再自然告知）**：拟好草稿元数据后跑 `life-index digest candidates --data-file <draft.json> --json`，按候选的 `entry_kind` 区分对象（`"journal"` → `journal get`，`"digest"` → `digest show`），精选强呼应条目直接写入 `digest write` 的 `related_entries`；晚间回顾顺带轻提关联了哪几篇，用户有异议时用 `digest link --remove` 撤掉。
- **事后补链 / 拆链（零正文重写）**：
  ```bash
  life-index digest link --date YYYY-MM-DD --add Journals/2026/03/life-index_2026-03-09_001.md [--remove ...] [--expected-revision N --expected-file-sha256 <sha>] --json
  ```
  正文、`inputs`、`day_boundary` 与其他元数据一字节不动；旧版自动归档到 `.revisions/` 并生成 `revision_change_kind: "relation_only"` 新修订（若此前用户曾用 `reply_to` 回复旧修订，`digest show` 会客观显示该回复对应旧版本号，无需据此催用户重新回复）。集合无变化时幂等返回 `deduplicated: true`（不递增修订号，但会重试关系索引同步）。
- **历史存量 digest 批量补链流程**：
  1. 一次备料：`life-index digest candidates --all-missing --json`（只读、不建库，返回全部缺外链 digest 的身份/哈希与各自 Top 8 候选，不含正文）；
  2. 逐篇语义精选：挑出 1–4 篇真正强呼应条目（无强相关或 `evidence_status == "insufficient_metadata"` 时直接留空，绝不硬凑）；
  3. 逐篇落盘：`life-index digest link --date <D> --add <target...> --expected-revision <rev> --expected-file-sha256 <sha> --json`；
  4. 收口复核：`life-index verify --json` 确认 `related_entries` 零断链。
- **`digest show` 的反链口径**：`backlinked_by` 反映**当前现役归档**中指向本 digest 的所有日志与整理稿（`backlinked_by_scope: "current_live_sources"`）；若关系索引缺失或不可读，严格只读返回 `backlinked_by: null` 与 `relation_index_status: "missing" | "unavailable"`（绝不偷偷建库或伪装空数组）。

## 回复

用户回应 digest 里说过的内容时，把用户的回答存成一条**碎片**，并用 `reply_to` 指回
digest 的 id 和用户读到的那一版：

```bash
life-index fragment add --data '{"text":"那天其实没下雨。","expressed_at":"2026-03-08T08:40:00+08:00","reply_to":[{"id":"<digest id>","version":1}]}'
```

- `id` 是 digest 的 id（`digest prepare` 的 `existing.id`，或 `digest write` 返回的
  `id`）；`version` 是用户读到的那一版修订号。
- 不确定用户读的是哪一版就省略 `version`（读回时是 `version_unknown`）——**不要猜**。
- `digest show` 的 `replies` 列出这些回复：`responds_to_revision` 是用户回答的修订，
  `addressed_to_current_revision` 说明它是否针对当前修订。回复不改变当天的碎片集合。

## 红线

- **绝不把用户没说过的话放进带标记的引用里。** 引文不是逐字原文就不要标记它；
  想概括、评论、联想，写在标记之外。
- **`snapshot.complete` 为 `false` 的日不写。** 先修 `problems`（缺 id、重复 id、
  读不出的文件）或告诉用户；不要删碎片、不要改 id、不要跳过一个碎片来凑齐。
- **拒绝就是拒绝。** `E0900`/`E0901`/`E0903`/`E0904`/`E0905` 各有原因：把原因
  告诉用户，不要手改 journal 树里的文件、不要绕过工具、不要重试一个已知过期的请求。
- **不移动、不改写碎片。** `misfiled` 只是报告；要不要重新归档是用户的事。

碎片本身的记录规则（原话原样、更正 note、读回）见
[Fragment playbook](FRAGMENT_PLAYBOOK.md)。晚间回顾的语气、`written_by` 署名与不催账政策见 [Alfred role playbook](ALFRED_ROLE.md)；每日定时的整理范围（只整当前归属日，最多近 1–2 天，绝不批量补写积压）见 [Onboarding playbook](ONBOARDING_PLAYBOOK.md)。
