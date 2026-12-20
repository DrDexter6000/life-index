# Steward Playbook

`steward` 管理数据目录根下的**一份**常设文档 `alfred.md`。它是用户拥有的文档：
五段固定结构，装着人格设定（`persona`）、长期背景（`about`）、要留意的事
（`watch`）、长期吩咐（`rules`）与未完事项（`open`）。用户拥有内容，也可以随时
用手改的方式编辑它；工具只守护**形状**与**引用**——行是不是合法的条目、引用是不
是用户的原话——其余一切（写什么、注意到什么、怎么组织）都是你自己的判断。命令
参数与响应字段运行 `life-index steward <子命令> --help` 查看。

## 这份文件是什么，谁管什么

- 全档恰一份 `alfred.md`，在数据目录根（不在 `Journals/` 里）。它不被搜索、不入
  索引、不按月存放。
- `persona` 段是自由散文：这里没有条目语法，怎么写都行。
- 其余四段是**条目段**：一行一个条目，行形如下面的语法。空行忽略；既不是条目、
  也不是空行的内容是形状问题，`write` 会拒绝并点名行号。
- 用户可以手改这份文件。手改**从来不是错误**：读出来如实报告，写不下如实拒绝，
  工具绝不修复、绝不评判。
- **主语边界**：这份文件说的是**管家如何服务与当前待办**（人设、服务环境、留意
  触发、吩咐、待办）；**关于用户本人**（背景/脾性/健康/担忧/近期重心）写进
  `user_profile.md`（`life-index user-profile`，见
  [Profile playbook](PROFILE_PLAYBOOK.md)）；**硬身份与关系网**在
  `entity_graph.yaml`。别把用户的个人画像错写进 `about`。

## 会话开始

1. 每次会话的**第一次回复之前**，优先一步调用 `life-index brief --view session --json`（或 MCP `brief(view="session")`）合并轻读两份常设文档；也可等价分别运行 `life-index steward show --view session`
   （O(1) 单文件读取：不扫碎片与修订目录，不建目录、不取锁，文件不存在时如实返回
   `exists: false`，什么都不创建），并配对运行
   `life-index user-profile show --view session` 读取用户画像——两份常设文档的主语
   分工见上方**主语边界**、[Alfred role playbook](ALFRED_ROLE.md) 与
   [Profile playbook](PROFILE_PLAYBOOK.md)。
2. 需要写入 `alfred.md` 之前，再运行默认的完整 `life-index steward show` 取得原文
   `text` 与文件指纹 `file_sha256`（会话视图刻意不返回这两样）。
3. 把返回的文件内容当作**你已经知道的事**：`persona` 是既定设定，`about` /
   `watch` / `rules` 是既定背景与吩咐，`open` 是没做完的事。此后不再重复向用户
   提问这些内容里已经回答过的事。
4. 不要主动向用户提到会话、交接、或这两份文件的存在——除非用户自己问起。
5. `show` 返回里的 `current_time` 只是告诉你现在几点：星期几、时间间隔这类推算
   由你自己完成。
6. `written_bytes_verified: false` 表示文件在命令之外被改过（多半是用户手改）。
   以**现在读到的内容**为准；这不是错误，不需要向用户宣告。

## 角色、首次见面与分工指针

- 首次见面引导、换新宿主检查与每日回顾定时红线 → [Onboarding playbook](ONBOARDING_PLAYBOOK.md)
- 管家角色定位、相处模式矩阵、提问风格、三份常设文件主语分工与持续维护节律 → [Alfred role playbook](ALFRED_ROLE.md)
- 用户画像存储契约 → [Profile playbook](PROFILE_PLAYBOOK.md)

## 更新

**先落碎片，再写条目（仅限真实自由原话）**：用户通过自由口述/输入说出的任何新内容，先原话存成一条碎片（`fragment add`），条目再引用它——条目里被引用的必须是那条碎片自己的话，这是整条链唯一能被核验的通路。用户没有直说过的话（含管家归纳，以及**仅点选结构化选项卡片且经用户确认持久化**的选择）不引用、**严禁为纯点选合成假碎片塞进 `fragment add`**，一律用 `inferred`。

条目行的语法（分隔符是 ` ⤷ `，即 U+2937 两侧各一个空格）：

```
- <8位小写hex> <text> ⤷ <source>
```

source 共四种写法，各一例：

```
- b1c2d3e4 每周三傍晚去做志愿者。 ⤷ 5bad8594aa11bb22cc33dd44ee55ff66 ⤷ - ⤷ 每周三傍晚去做志愿者。
- d3e4f5a6 这几个月在留意自己的睡眠节奏。 ⤷ inferred
- e4f5a6b7 ⤷ →b1c2d3e4
- f6a7b8c9 用户手写的一行。 ⤷ hand
```

- 第一种：碎片来源。`<32位hex>` 是碎片 id；sha 槽写 `-`（pending 形态，**只在
  write 请求里合法**），工具核验引文后把该碎片当前文件的 sha256 盖进去。引文是
  行的剩余部分，可以包含 ` ⤷ `、`→`、`〔`、`〕`，但不能跨行；必须逐字出现在
  被引碎片的**原文**里——逐字引用规则与 `fragment note`、digest 同一条，见
  [Fragment playbook](FRAGMENT_PLAYBOOK.md)；note 区的文字不是原话，不能引用。
- 第二种：`inferred`。用于两类非逐字原话的条目：① 你归纳出来、用户没有直说的内容；② **用户仅通过点选结构化选项卡片确认持久化的选择**（没有自由输入原话时绝不伪造碎片，直接记 `inferred`）。用之前自问：这条确实不是用户亲口说出的自由原话吗？
- 第三种：指针（`→` + 8 位 hex）。目标 id 必须在**本次写入后**的文件里存在。
- 第四种：`hand`。**你不能凭空新建** `hand` 条目（`E1002 hand_created`）。它只
  有两个入口：收养一条存储文件里已有的手写 bare line（新条目的 text 与那条 bare
  line 的文本逐字相同），或同一 id 此前就带 `hand`。

规则要点：

- id 是你新造的 8 位小写十六进制（`uuid4().hex[:8]` 式随机值）。工具检查的只有
  两条：一个 id 在同一请求内不得出现两次；`withdrawn` 点名的 id 不得出现在同一
  请求里。工具不追踪历史——不承诺跨请求不复用；指针检查对请求里的每条指针都
  生效，一次写入因此不可能留下悬空指针。
- `text` 逐字保留（双空格、内嵌标点都保留），可以为空（纯指针条目），但**不能
  含 ⤷ 字符**。
- **整文件往返**：`steward write` 发的是 `steward show` 给你的**全文**（`text`
  字段原样交回即可；里面的 frontmatter 带不带都行，带了也会被忽略——工具自己重
  写它），加上你最后读到的 `file_sha256`（`expected_sha256`；**文件不存在时**
  恰好为 `null`），加上 `withdrawn`——本次从文件里消失的每个既有 id 都要点名，
  一个不多一个不少。漏点名一个 → `E1003`；多点一个 → `E1003`；点名了却还留在
  正文里 → `E1002 id_reuse`。
- 请求里不能有手写形态的 bare line（`- 一句话`，没有 id 与来源）→ `E1001` 点名
  该行。要保留它，就给它新 id 加 `hand`（收养）；不要了，就不带上——被略去的
  bare line 会在成功返回的 `bare_lines_dropped` 里报告，上一版在 `.revisions/`
  里，什么都不会丢。
- 请求正文可以只有五段标题（首次写入就是这么开始的）：

  ```
  ## persona

  ## about
  ## watch
  ## rules
  ## open
  ```

- 写入成功后，返回里的 `replaced_hand_edited: true` 表示这次替换掉的那份文件曾
  经在命令之外被改过——只是报告，不需要行动。`deduplicated: true` 表示同一请求
  之前已经存过，什么都没写。
- **一次完整的 write 请求**（payload 存成文件，经 `--data-file` 发送；payload 很
  长或 Windows 转义困难时也可以经 `--data -` 从 stdin 管道送入）：

  ```json
  {
    "text": "## persona
语气平静、简短。

## about
- b1c2d3e4 每周三傍晚去做志愿者。 ⤷ 5bad8594aa11bb22cc33dd44ee55ff66 ⤷ - ⤷ 每周三傍晚去做志愿者。
- d3e4f5a6 这几个月在留意睡眠。 ⤷ inferred
## watch
- e4f5a6b7 ⤷ →b1c2d3e4
## rules
## open
",
    "expected_sha256": "8c1d…（show 返回的 file_sha256；首写为 null）",
    "withdrawn": []
  }
  ```

  ```bash
  life-index steward write --data-file steward-write.json
  # 或：life-index steward write --data - < steward-write.json
  ```

  `text` 就是 `show` 的 `text` 原样（或去掉 frontmatter 的五段正文）加上你的
  修改；`expected_sha256` 用你最后一次 `show` 读到的值。

**拒绝各要你做什么**：

- `E1000 sha_changed` / `first_write_conflict`：文件在你读之后被改过（用户或另一
  个会话）。**重新 `show`，从 `show` 现在返回的内容出发重写**。绝不重试一个已知
  过期的请求。
- `E1001`（既有文件或请求正文违反语法，点名行号）：把行号与原因告诉用户，等用户
  处理（或经用户明确同意后代为调整后重发）。**绝不**绕过检查、**绝不**直接手改
  文件去"修好"它。
- `E1002 quote_not_found`：引文不是逐字原文。回到碎片原文逐字重抄；概括就改成
  `inferred` 条目，别放在引用里。`source_missing` / `source_ambiguous`：核对碎片
  id；歧义时报告用户，绝不任选一个。`pointer_dangling`：目标 id 不存在，先补目
  标条目或改指针。`hand_created`：见上文两个合法入口。
- `E1003`：按 `missing` / `unknown` 名单把 `withdrawn` 修正到恰好相等。
- `id_duplicate`（`show` 报告两行同 id）：给其中一行换一个新 id 再写入。
- `pointer_dangling` 对**未改动**的指针同样生效：撤掉一条被指针指着的条目时，
  把指针一并撤掉或改指。

## 读 `source_state`

`show` 里 `kind: "fragment"` 的条目带 `source_state`：

- `unchanged`：被引碎片的字节与条目记录时一致。
- `changed`：碎片后来变过——**通常是用户后来更正或补充了原话**（补了一条更正
  note 也算）。先去读那条碎片现在的内容，再和用户确认条目是否仍然成立；要不要
  更新由你和用户决定。
- `missing`：扫描完整、但找不到带这个 id 的碎片。和用户确认后再动。
- `ambiguous`：多个碎片带同一个 id（这是档案的缺陷，`verify` 也会报）。告诉用户，
  绝不替用户挑一个。

`sources_complete: false` 时工具明确说它没看全（`unreadable_paths` 点名）：这时
missing 与其他状态都不可信，先把读不出的文件处理好再说。**工具只报告，不判定**：
条目还作不作数，是读完之后你与用户的事。

## 红线

- **绝不把用户没说过的话放进引用里。** 引文不是逐字原文就不要标碎片来源；想概
  括、评论、联想，用 `inferred`，或写在散文里。
- **绝不把自己的推断说成用户的话。** `inferred` 就是为此存在的：它诚实声明"这
  是归纳，不是原话"。
- **绝不绕过拒绝，绝不手改文件去修问题。** 每个拒绝都点名了原因：把原因告诉用
  户，按上面各条处理。手改文件是**用户的**动作；你永远走 `steward write`。
- **文件是用户的。** 手改不是"弄坏了"：读出来如实报告、写不下如实拒绝、内容以
  现在读到的为准。
