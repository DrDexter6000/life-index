# Fragment Playbook

`fragment add` is the default way to record: when the user wants something kept — a
passing remark, a thought, a dictation, a forwarded message — the host agent stores
that user's own words verbatim instead of authoring a titled journal entry. The rules
needed to act are in `SKILL.md`（「高频记录热路径卡」与 `Core Workflows`）; this playbook holds the detail and edge cases.

Do not use `write` unless the user explicitly asks for a titled journal entry.

```
life-index fragment add --data '{"text":"用户的话，一字不改"}'
life-index fragment add --data-file fragment.json   # Windows 推荐：UTF-8 文件
```

**传 payload 的 Windows 安全规则（机械执行）**：

- **绝不用裸 PowerShell 管道（`--data -`）传中文等非 ASCII 文本**：Windows PowerShell 5.1 默认按 ASCII / 控制台代码页把管道文本交给子进程，会把中文静默存成 `???`，命令却仍返回 `success: true`。
- 优先把 JSON 写成 UTF-8 文件再传 `--data-file fragment.json`（用 PowerShell 7 也必须确认 `$OutputEncoding` 为 UTF-8 并抽验落盘中文完好）。
- **不要依赖 `< fragment.json` 重定向**：它在 Windows PowerShell 5.1 与 7.6 均不支持；需要 stdin 时确保是已验证的 UTF-8 字节流，任何 `E0001`（非合法 UTF-8）都按失败处理，不把乱码当成功。

规则（机械执行）：

1. **原话原样传入 `text`**：不改写、不提炼、不加标题；工具只统一换行符并去
   首尾空白。碎片没有 title/topic/mood/tags/abstract——这些键会被拒绝并提
   示"碎片只存用户本人的原话与事实"。
2. **只在确实知道时才传时间与来源**：`expressed_at` 是用户说这句话的真实时刻
   （`ingested_at` 独立保留真实录入时刻），拿不准就整个省略，不要编（传时必须带
   时区 offset）。**历史月份归档另传显式 `date`**：纯 `YYYY-MM-DD` 或墙钟
   date-time（可选 offset 只剥掉，绝不换算时区），它决定 `Journals/YYYY/MM/`、
   文件名日期、`attachments/YYYY/MM/` 与去重窗口，`expressed_at` 保持真实说话
   时刻——不为归档月伪造说话时间；省略 `date` 时行为与旧版完全一致（取
   `expressed_at` 的墙钟）。其余
   可选：`source`（如 `{"channel":"whatsapp","message_id":"..."}`）、`location`、
   `place`、`weather`、`occurred`、`reply_to`、`attachments`（本地文件；附带照片
   时的 `attachment inspect` EXIF 探针——可直接探文件夹——与历史补录分流口径一律按
   [Alfred role playbook](ALFRED_ROLE.md) 第 3 节执行；可读的照片 EXIF/GPS 会自动
   存为该附件的 `exif` 事实，并在 `digest prepare` 的 `fragments[].attachments[]`
   回读，照片 GPS 绝不升格为碎片地点）。
   不知道就省略——**绝不编造地点**，工具也永不施加默认地点、永不查天气、
   永不联网。
3. **没有确认步骤**：返回 `success: true` 即已落盘、立即可被 `search` 检索。
   没有 `needs_confirmation`；不要追问用户"地点对不对"（这是 `write` 的流程）。
   连续批录可给每条加 `--compact`：健康写入只回精简确认对象（含 `stored_text`
   原文回显，可立即确认中文未损伤）；任何错误或降级写入仍回完整诊断
   envelope，绝不隐藏失败。
4. **重试安全**：带 `source.channel` + `source.message_id` 重发同一句话会返回
   `deduplicated: true`（什么都不写）；同键不同正文返回 `E0206` 键冲突——
   此时不要重试，按 `details.existing` 处理。识别窗口是归档 `date`（省略时为
   `expressed_at` 墙钟）所在的一个日历月（含相邻月）。**同键重发但这次带了新的
   本地附件时**，去重仍不落库、但响应会诚实点名：`unapplied_attachments_count > 0`、
   `unapplied_attachments`（来源路径列表）与 `dedupe_warning`（去重绝不改动已存
   碎片；此时响应自动放弃 `--compact` 精简、回全量诊断）——把这些新附件路径如实
   告诉用户，可直接用 `life-index edit --journal "<rel_path>" --add-attachment "<local_path>"`
   补挂到该碎片（碎片原话正文与批注区逐字节不变；移除引用用 `--remove-attachment`，
   只改 frontmatter 不删磁盘文件），绝不当成已保存。
5. **读回**：用返回的 `rel_path` 执行 `journal get --path <rel_path>`（或用
   `journal get --id <id>`）；返回的 `id` 是这条碎片的持久身份，文件移动或改名
   后仍可取回，供以后 `reply_to` 引用。带更正 note 的碎片：
   `content` 始终是原话，`notes` 数组单独给出每条更正。读回与检索条目
   （`journal get` / `journal list` / `search` / `timeline` / `on-this-day`）另带
   **内容身份判别字段 `entry_kind`**：`"fragment"` = 本 playbook 存的原话碎片，
   `"journal"` = `write` 写的结构化标题日志——判断"这是碎片还是日志"、决定用
   `fragment note`（`entry_kind == "fragment"`）还是 `edit`（`entry_kind == "journal"`）
   一律以它为准；旧 `kind` 字段只是文件名分类、仅向后兼容（碎片命名的旧结构化
   文件也显示 `kind: fragment`），不要拿它当判据。
6. **意图分流（唯一权威）**：涉及 `fragment add` 与 `write` 的意图判断（含显式写日志与历史日期补记）时，**必须先读并按 [Alfred role playbook](ALFRED_ROLE.md) 第 3 节唯一判尺执行**，本手册不重复定义分流条件。

## 回答对话里的问题（reply_to 的 prompt 形式）

用户回答的是**宿主 agent 在聊天里问过的问题**、而这个问题没有存成条目时，在
`reply_to` 里用 `{"prompt": "<问题原文>", "by": "<谁问的，可选>"}` 把问题一起记下：
`prompt` 原样保存（换行统一为 LF、去首尾空白），以后读回这条碎片就知道答案在回答
什么。问题和答案一起存储，但问题本身不是用户的原话条目，不要另用 `fragment add`
存一条；被回答的东西是本档案里已存的条目时，仍用 `{"id": ...}` 形式。

## 更正（fragment note）

用户确认某条碎片里的话**说错了**（"是周二，不是周一"）时，不改原话——用
`fragment note` 把更正记在原话旁边。操作规则在这里：

```
life-index fragment note --data '{"path":"<目标 rel_path>","expect_id":"<目标 id>","text":"<用户确认的更正>","based_on":[{"path":"<依据 rel_path>","id":"<依据 id 或省略>","quote":"<依据原文中逐字出现的一句>"}],"by":"<署名，如 host-agent>"}'
```

规则（机械执行）：

1. **只有用户确认过的更正才记 note**："它说错了、正确的是 X" 由用户说出，不由
   agent 推断。润色、补写、解释不是更正——没有 note 可记。
2. **`text` 就是更正本身**（用户的话，如"是周二，不是周一"），不是对原话的改写。
3. **`based_on` 指向用户确认更正的那条碎片**（可以是目标自己）：`quote` 必须逐字
   出现在那条碎片的**原文**里（先 `journal get` 抄原文，不要凭记忆写）；note 里
   的文字不算原文。`id` 给出时必须是那条碎片的 `id`。
4. **`expect_id` 与 `based_on[].id` 用碎片自身的 id**：即 `fragment add` 返回的
   `id`，也就是 `journal get` 输出顶层的 `id`（同一个值；`null` 表示该文件没有
   id，此时两个都省略）。目标带 `id` 时必须给 `expect_id`；传 `rel_path` 等其他
   值只会得到 `E0208`。
5. **重试安全**：同样的 text + `by` + 依据列表重发返回 `deduplicated: true`，什么
   都不写；`by`、text 或依据有任何不同就是另一条 note。
6. **读回**：`journal get --path <rel_path>` 的 `notes` 数组按存入顺序给出每条
   更正（`id` / `noted_at` / `by` / `text` / `based_on`）；`notes_malformed: true`
   出现时说明 note 区损坏——原话仍完整可读，把文件与该标志告诉用户，不要自行
   修复或重试 `fragment note`（它会拒绝）。
7. `edit` 永远改不了 `notes_boundary`，也不改原话；更正只有 `fragment note` 一条路。

## 记录后的行为边界（指针）

碎片落盘后的确认、轻访谈与连发收拢行为见 [Alfred role playbook](ALFRED_ROLE.md)；点选选项卡片（没有用户自由原话）时**严禁合成假碎片**塞进 `fragment add`，存证规则见 [Onboarding playbook](ONBOARDING_PLAYBOOK.md)。

## 事后补图注与低频长尾修复（指针）

历史碎片的附件图注补填、旧格式附件引用清理、损坏 frontmatter 修复等现有 CLI 明确未覆盖的低频长尾数据修复，**仅在用户当轮明确点名或确认授权**时，按 [Direct edit SOP](DIRECT_EDIT_SOP.md) 先快照备份，再用强制 `life-index index` + `life-index verify --json` 体检收口；日常记录与常规 `edit` 严禁走该通道。
