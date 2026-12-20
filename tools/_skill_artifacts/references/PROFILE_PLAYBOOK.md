# Profile Playbook

`user-profile` 管理数据目录根下的**一份**用户画像 `user_profile.md`：关于用户
**这个人**的长期事实、偏好、身心状态与关注重心。命令参数与响应字段运行
`life-index user-profile <子命令> --help` 查看；写入契约与 `steward write` 同一套
整档替换事务，错误码（`E1000`–`E1003`）语义见
[Steward playbook](STEWARD_PLAYBOOK.md)。

## 主语边界（先分清再落笔）

画像只装**用户这个人**；管家如何服务与当前待办进 `alfred.md`（`life-index steward`）；
硬身份与关系网（含 `is_self` 本人锚点）进 `entity_graph.yaml`（`life-index entity
profile`）。三份常设文件的全仓唯一主语分工表见
[Alfred role playbook](ALFRED_ROLE.md)（日常即时落盘与晚间整理轻扫节律亦见该文件第 2 节）——画像条目不复制整张关系网，图谱也不承担
归纳画像。

`user-profile show --view session` 严格只读单个现役文件（不打开实体图），并附带
静态的 `entity_graph_hint` 指路提示；完整 `life-index user-profile show` 会额外在
运行时派生 `self_entity_id` 与精准提示（图谱缺失/旧格式/读不出时为 `null`）——它们
都不是画像文件的一部分：不要在 `user_profile.md` 里手写跨文件指针，也不要把提示文本
抄进条目。

## 会话开头加载协议（L0 极轻开场）

1. 每次会话的**第一次回复之前**，优先一步运行 `life-index brief --view session --json`（或 MCP `brief(view="session")`）合并轻读两份常设文档，也可等价运行两条会话视图读取——各读一个文件、不扫碎片
   与修订目录，文件不存在时如实返回 `exists: false`，什么都不创建：

   ```bash
   life-index steward show --view session
   life-index user-profile show --view session
   ```

2. 把返回内容当作**你已经知道的事**，此后不再盘问其中已回答过的事。
3. 会话视图刻意不返回 `text` 与 `file_sha256`：**只在需要写入之前**，再运行默认的
   完整 `life-index user-profile show` 取得原文与文件指纹，然后按整档替换契约提交
   `text`（原样全文 + 你的修改）、`expected_sha256`（首写为 `null`）与 `withdrawn`
   （精确点名撤下的每个 id）。

## 四段固定条目结构与行语法

四段固定顺序：`identity`、`preferences`、`wellbeing`、`focus`，**全部是条目段**
（没有散文段；自由散文是 `alfred.md` 的 `persona` 才有的待遇）：

- `identity`：自我背景与工作/事业上下文（职业、履历要点、当前角色）——不复制实体
  图的关系网。
- `preferences`：脾性特征、沟通方式、明确的喜好与忌口、生活习惯。
- **常驻城市**属于用户个人事实：记在 `identity` 或 `preferences`，用户说“把常驻
  城市改成 XX”时先存碎片、再 `user-profile write` 撤旧立新，**不改配置文件**
  （对话内一站式流程见 [Alfred role playbook](ALFRED_ROLE.md)）。
- `wellbeing`：身体健康、精力与睡眠、身心状态。判别口诀：**是习惯进
  `preferences`，是状况进 `wellbeing`**（"总熬夜是习惯，长期失眠是状况"）。
- `focus`：近期关注重心、当下的担忧/压力源、阶段目标——每条都要有时效意识
  （见护栏 3）。

条目行语法（分隔符是 ` ⤷ `，与 [Steward playbook](STEWARD_PLAYBOOK.md) 同一套来源
语法，只是多一个日期槽）：

```
- <8位小写hex> <文本> ⤷ <日期槽> ⤷ <来源>
```

- **日期槽**：新增或修改的行**必须传 `-`**，由 CLI 确定性盖上本地当天日期；未改动
  的行把原日期原样带回。把既有条目改传 `-` = 刷新它的日期（适合仍在持续的
  `focus` 条目）；改动条目却传具体日期会被拒绝（`E1002`，`date_must_be_pending`）。
- **来源**四种：碎片逐字引文（write 请求里的 pending 形态 `<32位hex> ⤷ - ⤷ <逐字
  引文>`，工具核验后把碎片当前文件的 sha256 盖进去；仅限用户真实自由说出的原话）、
  `inferred`（你的归纳，或**用户仅点选结构化选项卡片确认持久化的选择**——纯点选绝不
  合成假碎片塞进 `fragment add`）、指针（`→<8位hex>`）、`hand`（只能收养用户手写
  的 bare line，不能凭空新建）。逐字引用规则与 `fragment note`、digest 同一条，见
  [Fragment playbook](FRAGMENT_PLAYBOOK.md)。
- **上限**：`long_reference: 80` 条——只数条目行与手写行；超过时 `show` 返回
  `long: true`，提醒你精简，**不阻断写入**；被替换的旧版自动留在 `.revisions/`
  （`user_profile.rev*.md`），删错可找回。

一次新写入（write 请求里，日期槽与 sha 槽都是 pending 的 `-`）：

```
## identity
- a1b2c3d4 自由职业设计师，远程办公为主。 ⤷ - ⤷ 5bad8594aa11bb22cc33dd44ee55ff66 ⤷ - ⤷ 我是自由职业设计师，平时都在家办公。

## preferences
- b2c3d4e5 不吃香菜。 ⤷ - ⤷ 6cad8594aa11bb22cc33dd44ee55ff66 ⤷ - ⤷ 我不吃香菜。
- c3d4e5f6 说话直接，不喜欢被反复确认。 ⤷ - ⤷ inferred

## wellbeing
## focus
```

存储后由工具盖章（日期槽变为当天日期、sha 槽变为碎片文件指纹）：

```
- a1b2c3d4 自由职业设计师，远程办公为主。 ⤷ 2026-12-14 ⤷ 5bad8594aa11bb22cc33dd44ee55ff66 ⤷ 9f2e77aa…（64位hex） ⤷ 我是自由职业设计师，平时都在家办公。
```

## 相处模式（识别前缀与边界指针）

相处模式写在 `alfred.md` 的 `rules` 段（不在画像文件里），决定**记录与关心的
边界**。识别前缀约定（方便人与管家辨认；工具不解析它，对 CLI 来说只是普通条目
文本）：全档只保留一条，切换时撤旧立新——`相处模式：亲密` / `相处模式：克制`（兼容历史旧值 `相处模式：保守`，自动等价于克制模式）。

**CLI 对四段一视同仁，不做语义或模式拦截**：克制模式下把健康线索写进 `wellbeing`，
工具不会拦你——相处模式的完整矩阵与两种模式的边界由宿主按
[Alfred role playbook](ALFRED_ROLE.md) 执行。

**共同底线（两种模式都必须遵守）**：

- 只记真实依据，绝不编造；归纳必须有碎片原文支撑，或老实标 `inferred`。
- Fast 实时脉搏**永不落盘**："多久没写日志"、近 30 天记录频次这类实时状态不在画像
  里存任何字段，运行时需要时由 `life-index health --json` / `life-index aggregate`
  现算。

## 十二条防翻车护栏

1. **一次吐槽不立项**：单次情绪发泄不进画像；反复出现 2–3 次、或用户明说"记住"
   才写。硬事实（过敏、忌口、称呼）一次即可用引文记。
2. **写状况，不写人格诊断**：写"近两月常提到失眠"，不写"焦虑型人格"；病名/诊断
   仅在用户亲口说出时用引文记。
3. **`focus` 每条都有时效**：日期超过 2–3 个月的条目三选一——仍在提：传 `-` 刷新
   日期；已有结果：撤下（进 `withdrawn`）；拿不准：带选项问用户。
4. **更正留"反向记忆"**：用户说"别记这个"时，先存碎片、撤下画像条目，并在
   `alfred.md` 的 `rules` 记一条"不再归纳 X"，防止下次再犯。
5. **证据只认碎片原文**：整理稿、旧日志 frontmatter 的摘要/心情、上一版画像都不
   是用户原话，只能标 `inferred`；**绝不拿旧画像当新归纳的依据**（自我强化会放大
   最初的误判）。
6. **熟人感 ≠ 背诵档案**：开场最多自然运用 1 处与当下相关的上下文，不说"根据你的
   档案"；亲密模式下主动关心健康/担忧一次一件、点到为止，用户不接话就放下。
7. **归纳说出口要商量**：先用商量口气说出归纳并求证；用户通过自由原话确认后，把确认原话存成碎片，条目从 `inferred` 升级为引文；若用户仅点选选项卡片确认，保持 `inferred`（绝不合成假碎片）。
8. **接近 80 条上限的精简顺序**：先撤过期 `focus` → 合并同类归纳 → 撤已被引文
   覆盖的归纳 → 最后才动慢层硬事实；硬事实不为腾位置而撤；绝不把两条引文合成一条
   归纳丢掉出处。
9. **只给用户本人建档**：家人/他人的情况只从"用户的担忧/关心"视角落笔，不为他人
   展开隐私档案。
10. **模式切换说实话**：从亲密切到克制时，带选项询问已有敏感条目"留还是撤"，并
    诚实告知：撤下的内容仍留在 `.revisions/` 与既有备份里，不是物理抹除。
11. **老用户没选过模式先平权问一次**：不默认任何一种；问一次、记进 `alfred.md` 的
    `rules`，之后不再反复追问。
12. **从第 1 篇碎片起渐进生长；老库冷启动先轻读出草案**：新库头几周只记明说的事
    实；老库已有日志但 `user_profile.md` 不存在时，按下一节流程先给草案。

## 老库冷启动：先轻读，出草案，经确认再写入

老库（`life-index health --json` 中 `data.checks[name="data_directory"]` 的 `scan_complete` 为 `true` 且 `journal_count > 0`；若 `scan_complete == false` 则库状态未知，先报告 `unreadable_paths`）但 `user-profile show` 返回 `exists: false` 时，不要凭一场对话硬写完整画像：

1. **轻读**（全部有界，不整库扫描）：
   - `life-index health --json`：从 `data.checks[name="data_directory"]` 取 `journal_count`、`days_since_last_journal`、`scan_complete` 与数据目录路径，从 `data.checks[name="entity_graph"]` 取 `self_entity_id`；
   - 若 `self_entity_id` 非空，再运行 `life-index entity profile --id <self_entity_id> --json`
     认出本人锚点与既有关系；若为 `null` 则跳过这一步，不强行传空 `--id`；
   - 年度/近 2–3 月的索引视图：用 `life-index index-tree ensure --from YYYY-MM --to YYYY-MM --json`（注意：
     索引过期时会刷新派生 Index B，不修改任何日志原文）→ `life-index index-tree discover --from YYYY-MM --to YYYY-MM --json`
     → `life-index index-tree navigate --from YYYY-MM --to YYYY-MM --json` 有界圈定候选篇目；
   - `life-index journal batch-get` 精选 10–15 篇原文细读。
2. **出草案**：归纳 **≤12 条** 初始画像条目，按四段分组，每条标注证据来源
   （逐字引文或 `inferred`）。
3. **先给用户修改/确认再写入**：把草案按四段分组展示，明确问"哪些留、哪些改、
   哪些删"；用户确认后按上面的行语法落盘。**绝不跳过确认直接写入一版完整画像。**

## 红线

- **绝不把用户没说过的话放进引用里**：引文不是逐字原文就不要标碎片来源；概括、
  评论用 `inferred`。
- **绝不绕过拒绝、绝不手改文件去"修好"它**：每个拒绝都点名了原因，把原因告诉
  用户，按 [Steward playbook](STEWARD_PLAYBOOK.md) 的对应条目处理。
- **画像文件是用户的**：手改不是"弄坏了"——读出来如实报告，写不下如实拒绝，内容
  以现在读到的为准。
