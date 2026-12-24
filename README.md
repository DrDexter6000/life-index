<h1 align="center">Life Index | 人生索引</h1>

<p align="center"><em>"Your life, indexed."</em></p>

<p align="center"><strong>Agent-Native 的个人人生档案系统 ——</strong></p>

<p align="center"><strong>不是个人知识库，不是 Agent 记忆，是你留给未来的数字遗产。</strong></p>

<div align="center">

<p align="center"><a href="./README.en.md">English</a> | <strong>简体中文</strong></p>

</div>

<p align="center">
  <a href="https://github.com/DrDexter6000/life-index/actions/workflows/backstop.yml"><img src="https://img.shields.io/github/actions/workflow/status/DrDexter6000/life-index/backstop.yml?branch=main&label=Backstop%20(advisory)" alt="Backstop CI (advisory)"></a>
  <img src="https://img.shields.io/badge/检索-Keyword_+_Index_Tree_+_Entity_Graph-78206E" alt="检索：Keyword + Index Tree + Entity Graph，无 Vector RAG">
  <img src="https://img.shields.io/badge/python-≥3.11-3776AB?logo=python&logoColor=white" alt="Python ≥3.11">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="License"></a>
</p>

<p align="center">
  <img src="./assets/life_index_readme.png" alt="Your Digital Legacy" width="600">
</p>

<p align="center">
  <a href="#日常怎么用和-alfred-对话就是全部">日常体验</a>  •
  <a href="#快速开始">快速开始</a>  •
  <a href="#为什么需要-life-index">为什么做</a>  •
  <a href="#四个承诺与数据安全底线">数据安全与承诺</a>  •
  <a href="https://github.com/DrDexter6000/life-index-gui">可视化 GUI</a>  •
  <a href="#愿景与架构">愿景与架构</a>  •
  <a href="#设计决策--design-decisions">设计决策</a>
</p>

---

## TL;DR

Life Index 是一个 **agent-native、本地优先**的人生档案系统 —— 把你每天说的话、照片和经历原样存成 50 年后仍能用任何文本编辑器打开的 Markdown，并交给你的 AI Agent 当私人档案管家来记录、整理与回溯。

- **随手记，不改原话**：高频记录像发消息一样丢给管家 **Alfred**，原话一字不改存成纯文本（写入即进索引立即可搜）；每晚可由定时任务自动织成带地点 / 天气 / 情绪与历史反链的日整理稿（Day Digest）。
- **可追溯找回，零内置 LLM**：核心检索基于 **SQLite 全文索引 + 实体图谱（亲属/别名扩展）+ 可重建目录导航**，零 token、离线可复现；语义理解与多轮推理全部交给你自己的宿主 Agent（**不内置 LLM / embedding / 工具内 Vector RAG** —— [为什么？](#设计决策--design-decisions)）。
- **数据安全落在代码里**：写入只新建不覆盖、改前逐字节存 `.revisions/`、批注与原话物理隔离、整理稿引文必须逐字核验、所有清理可逆归档，且工具与数据彻底分离（默认存 `~/Documents/Life-Index/`）。
- **即开即用，支持可选 MCP**：纯 CLI 即可完整运行；另提供可选 6 工具 MCP 投影（`pip install "life-index[mcp]"`，仅 `fragment_add` 可写，破坏性维护均限定 CLI-only）。

```bash
# 随手记一条原话碎片（零 LLM、零联网、不改写一个字）
life-index fragment add --data '{"text":"今天终于把搜索优化收尾了"}'
# Windows PowerShell 传中文请写无 BOM UTF-8 文件：life-index fragment add --data-file note.json

# 离线检索（关键词 + 实体图谱别名扩展，返回可审计排序与覆盖状态）
life-index search --query "团团"
```

---

## 日常怎么用：和 Alfred 对话就是全部

2.0 最核心的体验升级，是为你配备了一位人格化的私人档案管家 **Alfred**（随时可以给他改名），并随时间维护你的长期吩咐与个人画像。

装完并同步技能后，**安装流程会自动无缝交棒给 Alfred** —— 他会主动向你打招呼、报告现有档案状态，并一次性带你定好**相处模式**（亲密老友 / 克制边界，绝不预设推荐）与**每晚定时回顾**（依赖宿主是否支持定时能力，不支持时随时手动触发）。此后技能全局生效：在你的 Agent 里打开任意普通对话，喊一声 **`你好 Alfred`**（英文 **`Hello Alfred`**；偶尔未命中技能时带一句 `/life-index`）即可自然开始：

| 你怎么开口（统一入口，Alfred 可改名） | 自动进入的模式 | 背后发生了什么 |
| :--- | :--- | :--- |
| **「你好 Alfred，帮我记一下……」**<br>*(随手丢一句话、照片或附件)* | **碎片流（默认高频）** | **一字不改**原样落盘，**写入即进索引立即可搜**；本地原图/GUI 通道自动保留原始 EXIF 时间与 GPS（注：普通聊天框传图若被客户端压缩剥离 EXIF，工具会主动提示）；每晚定时汇总成带地点 / 天气 / 情绪确认与历史反链的日整理稿 |
| **「你好 Alfred，帮我记一篇日志……」**<br>*(完整长文、专题复盘、补记某天)* | **正式日志（完整元数据）** | 生成带标题、地点、天气、标签、情绪与关联推荐的结构化日志，写入即保鲜索引 |
| **「你好 Alfred，我搬来这边后一共回了几次老家？心态有什么变化？」** | **模糊追问 & 跨年线索推理** | Life Index 提供不截断候选的确定性检索、实体图谱与目录导航，你的 Agent 理解模糊意图、多轮搜齐跨年线索并**每条结论附原始日志出处**，方便随时核对 |

<details>
<summary>💬 场景示意：普通一天的交互流（点击展开）</summary>

<br>

*(以下为交互形态示意；实际输出会附带真实日志文件路径与出处。)*

- **☀️ 白天随手记（原话碎片 + 附件）**
  > **你**：「你好 Alfred，帮我记一下：刚带娃逛完古镇，阳光灿烂，她在溪边踩水笑疯了。」（附本地原图）  
  > **Alfred**：已原样存为今日碎片（保留照片原始拍摄时间与地点线索），不改写你一个字。

- **🌙 每晚定时整理（初次见面手把手配好，支持手动触发）**
  > **Alfred**：「今天收了 3 条碎片，帮你织好了今日整理稿——抬头是地点、天气和情绪供核对，顺手连上了去年夏天第一次带她玩水的那篇。没意见我就落盘？」

- **🔍 随时抛模糊大问题（跨年找线索，每条带出处核对）**
  > **你**：「你好 Alfred，我搬来这边工作之后，一共回了几次老家？每次回去心态有什么变化？」  
  > **Alfred**：多轮查齐近两年相关碎片与日志，按时间列出 4 次返乡记录、摘录你当时的原话，并附上每一篇原始日志出处供核对。

</details>

> 🎨 想用杂志风界面翻看回忆，或在手机上随手拍无损原图带实时定位录入？配套的视觉体验层正在独立公开仓 [`life-index-gui`](https://github.com/DrDexter6000/life-index-gui) 中演进。

<details>
<summary>🎨 可视化 GUI（点击展开查看动态演示与独立公开仓）</summary>

<br>

CLI Core 是地基，GUI 是建在这个地基上的人类体验层。GUI 的当前公开说明、真实界面截图、移动访问与快速开始见独立公开仓 [`life-index-gui`](https://github.com/DrDexter6000/life-index-gui)。

GUI 不替代 CLI，也不新增自己的智能层；AI+ 只做 handoff 与证据呈现，智能仍归宿主 Agent。GUI 2.0 消费 CLI 的可执行集成契约（版本握手、reader-first 守门、能力投影）见 [`docs/GUI_2_0_CONTRACT.md`](./docs/GUI_2_0_CONTRACT.md)。

<p align="center">
  <a href="https://github.com/DrDexter6000/life-index-gui">
    <img src="https://raw.githubusercontent.com/DrDexter6000/life%2Dindex%2Dgui/main/public/launch/life%2Dindex%2Dgui%2Dhero%2Dscreen.webp" alt="Life Index GUI hero screen 动态演示" width="760">
  </a>
  <br>
  <em>GUI hero screen（脱敏演示语料）。更多截图与快速开始见 GUI 公开仓。</em>
</p>

</details>

---

## 快速开始

**准备条件**：**Python 3.11+**；若希望通过自然语言使用，需要一个支持命令行或技能（Skill）的宿主 Agent。`sync-skill` 自动探测 `.claude` / `.codex` / `.hermes` / `.agents` 宿主目录，其它宿主（如自定义目录或仅支持 MCP 的客户端）可显式传 `--host-skill-dir` 或接入可选 MCP。用户数据默认存放在独立目录 **`~/Documents/Life-Index/`**（可用 `LIFE_INDEX_DATA_DIR` 自定义），与代码彻底隔离。

### 方式一：3 步命令行直接跑通（3 分钟体验）

```bash
# 1. 安装（默认零 LLM、零大模型依赖）
pip install life-index
# 可选：加装 6 工具薄 MCP 投影（启动命令：python -P -m tools.mcp_projection）
# pip install "life-index[mcp]"

# 2. 记下第一条原话碎片并立刻搜到它（Windows PowerShell 传中文请用 UTF-8 文件 --data-file）
life-index fragment add --data '{"text":"First fragment in Life Index"}'
life-index search --query "First fragment"

# 3. 交付技能给你的宿主 Agent（完成后对 Agent 说“你好 Alfred”即可开始）
life-index sync-skill --install --host-home ~ --json
```

### 方式二：直接交给你的 Agent 安装（适合不想敲命令的普通用户）

> 💡 下面这段指令直接整段复制发给你的 Agent 即可。它写得偏严谨，是为了确保 Agent 走只读诊断计划、**绝不会误删你已有的任何日志或破坏你的 Python 环境**；装完后 Agent 会自动交棒给 Alfred 向你打招呼。

<details>
<summary>🗣️ 点击展开：复制给 Agent 的安装提示词（基于 AGENT_ONBOARDING.md）</summary>

<br>

把下面这段话直接发给你的 Agent（Claude Code、Codex、Hermes 等能读文档并执行命令的宿主均可）：

```text
请阅读并严格按照这个仓库里的 `AGENT_ONBOARDING.md` 完成 Life Index 的安装、初始化与验证：
https://github.com/DrDexter6000/life-index/blob/main/AGENT_ONBOARDING.md

要求：
1. 先阅读 `AGENT_ONBOARDING.md`；如果本地还没有 Life Index 命令或 checkout，按文档第 3A 节取得一个可运行的 `bootstrap`
2. 运行 `life-index bootstrap --json` 或 checkout 内 `python -m tools bootstrap --json`
3. 在重建 `.venv`、运行 `health`、采纳 checkout、删除任何目录、或判断 fresh install / upgrade / repair 之前，先看 bootstrap JSON
4. 如果发现本地 checkout，必须通过 bootstrap 的 `--checkout-path` / `--checkout-origin` 规则评估；只有 `safe_to_adopt: true` 才能采纳
5. 先处理 `needs_human`，再按 `execution_policy` 与 `safe_next_steps` 顺序执行；不要把 "clean slate" / "fresh install" / "start from scratch" 理解为可以删除已有日志数据
6. 所有 Python/CLI 命令都必须使用文档指定的虚拟环境路径
7. 如果某一步失败，立即停止并报告精确错误
8. 最终请使用中文按文档要求向我汇报结果，并在技能同步成功后交棒给 Alfred 完成初次见面引导
```

</details>

<details>
<summary>⌨️ 常用命令与源码开发安装（点击展开）</summary>

<br>

```bash
# 从源码可编辑安装（开发者）
git clone https://github.com/DrDexter6000/life-index.git
cd life-index
python3 -m venv .venv
.venv/bin/pip install -e .    # Windows: .venv\Scripts\pip install -e .
```

| 操作 | 命令 |
| :--- | :--- |
| 查看全部命令 / 单命令详情 | `life-index --help` / `life-index <command> --help` |
| 查看版本与 commit | `life-index --version` |
| 随手记原话碎片 / 正式写日志 | `life-index fragment add` / `life-index write` |
| 关键词与实体检索 / 开场或当日只读简报 | `life-index search --query "..."` / `life-index brief --view session` |
| 汇总整理稿与逻辑反链 | `life-index digest write` / `life-index digest link` |
| 批量照片 EXIF 分日导入 / 单图探针 | `life-index import --source media.photo_timeline` / `life-index attachment inspect` |
| 一键修复 SQLite 与导航目录索引 | `life-index index`（全量重算加 `--rebuild`） |
| 按需生成人读 Markdown 索引 | `life-index generate-index` |
| 完整可恢复本地备份（明文 + SHA-256 清单） | `life-index backup --dest <dir> --full` |
| 启动可选 6 工具 MCP 服务（stdio） | `python -P -m tools.mcp_projection`（需 `life-index[mcp]`） |
| 运行单元测试 | `python -m pytest tests/unit/ -v` |

> **安全调试**：手工调试或验收时，务必设置临时 `LIFE_INDEX_DATA_DIR` 沙盒目录，不要直接操作真实用户目录。卸载技能使用 `life-index sync-skill --uninstall --host-home ~`（绝不触碰用户数据）。

</details>

<details>
<summary>🔍 故障排除（点击展开）</summary>

<br>

**技能触发不稳定** → 用 `"/life-index" + 意图词` 或 `你好 Alfred`（例如 `/life-index 记一下：...`）

**Windows PowerShell 传中文变成 `???`** → Windows PowerShell 5.1 管道默认非 UTF-8；写无 BOM UTF-8 JSON 文件后用 `--data-file <file>` 传入，或改用可选 MCP 的 `fragment_add`

**工具报错（ModuleNotFoundError）** → 确认使用 `.venv/bin/python`（而非系统 python）；在宿主技能目录内运行时，先读该目录的 `LAUNCHER.json`（`AGENT_ONBOARDING.md` 在仓库里，用于安装/升级/修复诊断，不在技能目录内），或运行 `life-index bootstrap --json` 判定安装状态

**fresh install 时 health 显示 degraded** → 全新 / 空数据安装的 pre-init `degraded` 属预期，不当作失败；若 `safe_next_steps` 含索引或 skill artifact 命令，按原顺序执行后重跑 health

**旧集成仍传 `--semantic*`** → 这是兼容 no-op，不会安装模型、构建向量索引或改变搜索结果。核心检索是关键词 + Index Tree + Entity Graph；要"按意思搜"请让你的宿主 Agent 做 query 改写 + 多轮检索

**升级到新版本** → 先运行 `life-index bootstrap --json` 按返回的 `execution_policy` 与 `safe_next_steps` 执行，升级后务必重跑 `life-index sync-skill` 刷新宿主技能包

</details>

---

## 为什么需要 Life Index

所有人都在为 AI 构建记忆。

你的知识库在管理你学到的东西。你的 Agent 在记住你说过的话。整个技术世界都在忙着让信息更高效、让 AI 更聪明。

**但有谁在乎过，你作为一个人，正在遗忘什么？**

> 你的 Notion 沉淀了知识 —— 但没有记录你第一次看见她时的怦然心动。
> 你的 Agent 记住了上周的决定 —— 直到评分机制将它判为"不再重要"。
> 十年前那个改变你人生的决定 —— 你还记得当时的心情吗？

| | **Life Index** | **知识库** (Notion / Obsidian) | **Agent 记忆** (Mem0 / Zep 等) |
| :--- | :--- | :--- | :--- |
| **核心追问** | "那时的我，什么心情？" | "我现在知道什么？" | "我刚才说了什么？" |
| **演化形态** | **只追加不替代 —— 保留每一圈心智年轮** | 随认知迭代不断重构、改写旧稿 | 随相关性评分衰减、合并或淘汰 |
| **保质期** | **永久 —— 按数字遗产设计** | 长期，围绕当下知识结构组织 | 短期工作上下文，用完即弃 |
| **与 Agent 的关系** | **面向 Agent 的确定性原子工具层**（结构化错误码、原话校验、零内置 LLM） | 面向人类编辑为主（Obsidian 同样是本地 Markdown，但无原话不可改与 Agent 原子契约） | 为 Agent 内部压缩记忆服务，常做隐式摘要与淘汰（含云端或自托管） |

Life Index 只守住一件事：**让你的人生碎片永远可检索、永远可追溯、绝不被悄悄覆盖**。

### 一个父亲的初心

这是我在 GitHub 上创建的第一个仓库。

我只是一个零编程基础的平凡父亲，甚至连这篇 README 也是在 AI 的帮助下完成的 —— 我创建它不是为了展示编程技术，而是因为我迫切需要一个**专门存放人生碎片的地方**。

对我来说，Life Index 真正的用法发生在深夜：偶然翻到女儿两岁时的照片，那种**幸福中带怅然若失的复杂情绪**可以被准确地固定下来——不仅是她的笑脸，更是我当时作为父亲的心跳、阳台上的光线、以及那个知道"这一刻正在消逝"的清醒。这些记录最终会成为一本**数字化家书**：也许有一天我不在人世，她打开这些文件，读到的不仅是爸爸的爱，还有爸爸这一生跌撞出来的经验、犯过的错误与得来的智慧。

<details>
<summary>📎 一篇真实的日志长什么样？（点击展开）</summary>

```yaml
---
schema_version: 3
title: "想念尿片侠"
date: 2026-03-04T19:43:02
location: "Chongqing, China"
weather: "Cloudy (浮云、阵雨) 18.5°C / 12.0°C"
mood: ["思念", "温暖", "感伤"]
entities: []
people: ["团团"]
tags: ["亲子", "回忆", "成长", "感伤"]
project: "LifeIndex"
topic: ["think", "create"]
abstract: "翻看女儿团团小时候的照片，怀念那个2岁上下的尿片侠，感叹时光流逝与父女情深。"
links: []
attachments: [{"filename": "2yo_Tuantuan.jpg", "rel_path": "../../../attachments/2026/03/2yo_Tuantuan.jpg", "description": "团团2岁的样子"}]
---

# 想念尿片侠

在翻过往资料的时候，看到了团团小时候的照片，那个只有2岁上下的尿片侠。

突然有一种伤感 —— 我好想这个小娃娃，好想再见她一面，
好想再能体验一次把小肉坨坨抱在怀里的感觉。

三岁之后的团团依然是全宇宙最重要最珍贵的存在 ——
但确实，那个让我神魂颠倒的尿片侠、她长大了，属于我和那个婴儿的时光、已经一去不复返了。

我既希望我们一家人永恒停留在团团2岁的时光 —— 也盼望她长大可以去感受更美好的世界。
总而言之，小疙瘩，爸爸想你了。

![团团2岁的小疙瘩](../../../attachments/2026/03/2yo_Tuantuan.jpg)
```

<p align="center">
  <img src="./assets/2yo_Tuantuan.jpg" alt="2岁的团团" width="400">
  <br>
  <em>——那个让我神魂颠倒的小疙瘩</em>
</p>

</details>

---

## 四个承诺与数据安全底线

围绕 **写入人生 + 检索人生**，我们做出四条写进《[宪章](./CHARTER.md)》、只能变严不能变松的承诺；更重要的是，**它们不是口号，而是落进了源码和自动化门禁里的硬约束**：

| | 承诺 | 一句话 |
| :---: | :--- | :--- |
| **P1** | **心智年轮** | 每篇日志写下后都留存，编辑留字节级修订，更正不改原话。 |
| **P2** | **无 LLM 即可 · 有 Agent 更强** | CLI Core 不调用任何 LLM 就能完成记录与检索；Agent 编排只让它更强。 |
| **P3** | **纯 Markdown 永远** | 即使明天 Life Index 消失，你的数据依然能用任何文本编辑器打开。 |
| **P4** | **五十年契约** | 始于一位父亲写给女儿的信，被工程化设计为能在作者之后继续存活。 |

### 你的数据如何被代码保护（可直接在源码里审计）

- **物理防覆盖**：`fragment add` 与 `write` 采用同目录临时文件 + `fsync` + `os.link` **只新建不覆盖**，绝不覆盖既有文件；`edit` 改前先跑往返无损序列化校验（不通过直接 `E0202` 拒写）并把旧字节原样存入 `.revisions/`。
- **原话零改动批注**：对碎片补充或更正时，`fragment note` 绝不改动原话一字节，而是在文末用随机隔离边界追加批注，检索还会标注命中来自 `original`、`note` 还是 `both`。
- **整理稿逐字防篡改**：`digest write` 强制校验所有声称引用自碎片的原话必须**逐字存在于对应碎片**（否则 `E0904` 拒写），AI 提议的地点/天气/情绪等描述字段必须带 `written_by` 署名，且整理稿永不污染原话检索池。
- **可逆清理 + 故障注入验证**：全仓没有一条 CLI 命令会物理删除你的日志；维护归档统一移入 `.trash/maintenance/` 并支持 SHA-256 字节级还原；写入链路配有 20+ 故障注入场景、全仓 380+ 测试文件与 AST 级零 LLM 静态门禁（`.github/scripts/check_l2_no_llm.py`）。
- **诚实说明 4 处真实边界**：
  1. **明文备份与加密责任**：`life-index backup` 是**明文复制 + SHA-256 恢复清单校验**（完整灾难恢复请使用 `life-index backup --dest <dir> --full`；无清单的增量/旧版目录也可按实际存在文件恢复含常设档、图谱与 `.revisions/`，但不会做 SHA-256 清单核验）；**工具本身不加密**，若需同步到云端请先在本地自行加密。
  2. **离线边界**：`fragment add` 与 `search` 100% 离线（`search` 仅可能刷新可重建的 `.index/`，绝不改真相源）；仅 `write` 缺天气时默认请求 Open-Meteo、`bootstrap`/`upgrade` 查询 PyPI 版本、传入 `source_url` 下载远端附件——前两者均可设环境变量 `LIFE_INDEX_NO_NET=1` 彻底关断。
  3. **Schema 迁移边界**：`edit` / `digest` / `alfred.md` / `user_profile.md` 与 `migrate --apply` 改写前均会保留 `.revisions/` 字节级快照；`migrate --apply` 在升级时会清理已退役的 v2 旧字段，重大迁移前仍建议先 `backup --full`。
  4. **人读索引清理边界**：`INDEX.md`、`index_YYYY.md`、`index_YYYY-MM.md`、`by-topic/` 永不自动删除并保留人工回顾正文；`Entities/*.md` 为可再生实体页，过期页可由显式 `generate-index` 清理。

<details>
<summary>展开 · 四个承诺的宪章约束载体与否证条件</summary>

<br>

**P1 · 心智年轮**

> Agent 记忆随评分淘汰，知识库随认知迭代覆盖。Life Index 选择第三条路：**追加而不替代**。你五年前的判断，即使后来被证明是错的，也是你的一圈心智成长年轮。
> · **约束**：[CHARTER](./CHARTER.md) §1.2 纯文本永久性
> · **否证**：任一次 `edit_journal` 操作丢失 prior content，即视为违约。

**P2 · 无 LLM 即可 · 有 Agent 更强**

> 行业惯例是先公布**端到端 + LLM 合成**的"漂亮分数"，让人误以为是检索系统本身的能力。Life Index 反向操作 —— **CLI Core 自证原子搜索能力地板，LLM 增强是显式 opt-in**：search 结果由确定性代码产出（可审计、可复现、零 token、完全离线）；切换 Claude / GPT / DeepSeek / 本地 Llama，CLI Core 这一侧无需任何配置变更。**LLM 是上层 frosting，不是地基；地基本身已经能扛住。**
> · **约束**：[CHARTER](./CHARTER.md) §1.5 + §1.9 + §1.10 + §1.11（§1.11 入 §5.3 不可弱化清单）
> · **当前可验证面**：20+ CLI 命令 · 全自动单元/契约/集成测试套件 · 公开 synthetic token-match blocker（哨兵覆盖无索引路径 + 完整 recall-first 契约套件）· 私有质量 eval 仅作 advisory evidence
> · **否证**：(a) L2 默认 retrieval 路径加入 precision threshold 截断 token-match 候选；(b) 任一默认路径模块隐含 bundled LLM / provider client 初始化 / 读取 API key；(c) 默认路径引入 embedding 模型或向量索引构建 —— 任一即视为违约。

**P3 · 纯 Markdown 永远**

> `.index/` 与 `.life-index/index-b/` 下的派生检索与导航投影均可删除重建。你的日志、附件、实体图谱与常设文档，任何文本编辑器都能直接读，不需要 Life Index 在场。**软件可以消亡，数据不会。**
> · **约束**：[CHARTER](./CHARTER.md) §1.1 + §1.2 + §1.6（均入 §5.3 不可弱化清单）
> · **否证**：用户原始内容以非 Markdown 格式存储为唯一副本，或 `.index/` 与 `.life-index/index-b/` 无法从真相源完整重建。

**P4 · 五十年契约**

> CHARTER §5.3 不可弱化清单约束所有未来的 maintainer —— 他们只能让承诺**变得更严**，不能变得更松。
> · **约束**：[CHARTER](./CHARTER.md) §5.3 不可修订的章节
> · **否证**：§5.3 自身、§1.1、§1.2、§1.6、§1.11 中任一条被弱化。

</details>

> *即使 Life Index 最终成为只有一个开发者、一个用户、一直 0🌟 的孤独仓库 —— 我也会持续迭代，因为那个用户就是我自己，而它保存的是我留给女儿的东西。*

### 我们刻意不做的事

**✕ 云端存储 · ✕ 富文本编辑 · ✕ 实时协作 · ✕ 内置 LLM / embedding 模型 · ✕ 工具内 Vector RAG · ✕ AI 替你思考**

这些取舍的详细说明见 → [设计决策](#设计决策--design-decisions)。

---

## 愿景与架构

### 远景：从人生碎片到数字人格

Life Index 的起点是一个父亲的日志，但它的终点远不止于此。当你持续记录 —— 一年、五年、二十年 —— 这些碎片会自然生长为**心智年轮**：

```
今天的一篇日志 → 一年的情感轨迹 → 十年的人生叙事 · 完整的心智年轮 → 独一无二的数字人格
```

数十年后，当数据积累到足够密度，这些记录能够回答一个问题：

> **"如果爸爸还在，他会怎么看这件事？"**

这不是科幻，是 Life Index 的终极目标。而通往它的第一步 —— 一个可靠的、属于你自己的人生档案系统 —— **已经建好了。**

<details>
<summary>关于灵魂的一段独白（点击展开）</summary>

<br>

> 从出生的那一刻起，大脑就是一台物理降级的碳基多模态模型。
>
> 它终其一生都在通过五个感官通道采集碎片化的训练语料，
> 在回忆的梦境中做无监督学习，反复调整神经突触间的权重，
> 直到一个名为"灵魂"的涌现现象开始产生自我意识。
>
> Life Index 不是赋能 Agent 的记忆系统，也不是管理知识的 Knowledge Base。
> 它是人类灵魂这场漫长碳基演算的数字化转录。
>
> 当你收集了足够多的碎片，也许有一天 ——
> 这颗刻录着你一生回忆的梦核，就会孵化出一个硅基灵魂，
> 替你走向时间的尽头。

</details>

### 四层架构：越往下越持久

```
┌──────────────────────────────────────┐
│          Interface Layer             │
│    🗣️ 自然语言 (Agent)  🎨 GUI       │   ← 你选择怎么交互
│    1-3 年生命周期，随体验趋势迭代       │
└──────────┬───────────────┬───────────┘
           │               │
           │    ┌──────────▼──────────┐
           │    │ Intelligence Layer  │
           │    │ 🧠 回忆编排·实体消解  │   ← 需要"思考"时才启动（你的宿主 Agent）
           │    │ LLM 推理·回忆录生成   │
           │    └──────────┬──────────┘
           │               │
           ▼               ▼
┌──────────────────────────────────────┐
│           CLI Core (SSOT)            │
│    ⚙️ 写入·检索·索引·实体·验证        │   ← 所有操作的唯一权威
│    确定性操作直连，不经过 Agent         │
│    5-10 年生命周期                    │
└──────────────────┬───────────────────┘
                   │
                   ▼
┌──────────────────────────────────────┐
│    📁 ~/Documents/Life-Index/        │
│    纯 Markdown + YAML + 实体图谱      │   ← 你的数字遗产（真相源）
│    Journals/ · attachments/ · .revisions/ │
│    任何文本编辑器可读，永不过期         │
│    50 年生命周期                      │
└──────────────────────────────────────┘
```

**一句话原则：能确定的事不问 Agent，需要思考的事才找 Agent。** 确定性操作（写日志、按标签/关键词/实体搜索、浏览时间线）由 GUI 或 CLI 直连完成；需要"思考"的操作（开放式回忆编排、回忆录生成、数字人格）才经由 Intelligence Layer —— 而那一层是**你的宿主 Agent**，不是 Life Index 自己内建的智能。

### 两件事 × 两层

| | **L2 · CLI Core**<br>确定性 · 零 LLM · 零 token | **L3 · Agentic Enhancement**<br>你的 Agent · 你的 LLM · 你的 API key |
| :--- | :--- | :--- |
| **✍️ write**<br>记录人生 | 原话碎片（`fragment add`）、隔离批注（`fragment note`）与结构化日志修订<br>Day Digest 整理稿逐字引文校验与逻辑反链（`digest write` / `link`）<br>无损附件归档、EXIF 提取、可选天气查询（可 `LIFE_INDEX_NO_NET=1` 关闭）与索引实时刷新 | Day Digest 整理起草与 `related_entries` 关联判断<br>情感 / 实体 / 标签建议<br>内容编辑与复盘建议 |
| **🔍 search**<br>检索人生 | FTS5 关键词检索（`retrieval_coverage.v1` 不截断候选）与 `backlinked_by` 反链查询<br>可重建目录导航（写入即保鲜）<br>Entity Graph 别名与亲属短语确定性扩展<br>`brief --view session` / `day` 一键物理只读简报 | Query 改写 / 意图识别<br>多轮检索编排<br>证据筛选 / 摘要 / 解释<br>带出处回答与报告生成 |

> *The intelligence is yours; the memory is yours; Life Index is the protocol layer that lets the two meet.*

### 开发路线

**CLI Core 当前稳定线** 已在真实日常使用中稳定运行，当前包版本以 `life-index --version` 和 [CHANGELOG.md](./CHANGELOG.md) 为准。**地基已成；GUI 体验层在独立公开仓演进，CLI 仓提供确定性底座与可执行的 [GUI 2.0 集成契约](./docs/GUI_2_0_CONTRACT.md)。**

<details>
<summary>🧱 已经建好的地基（CLI Core，点击展开）</summary>

<br>

| 核心能力 | 状态 | 说明 |
| :--- | :---: | :--- |
| 原话碎片 + 隔离批注 + 结构化修订 | ✅ | `fragment add` / `note` 原话零修改；`write` / `edit` 改前无损序列化校验并存 `.revisions/` |
| 日整理稿 + 逻辑反链 | ✅ | `digest write` 逐字引文校验 + `written_by` 署名；`digest link` / `candidates` 与只读 `backlinked_by` |
| 一键物理只读简报 (`brief`) | ✅ | `brief --view session` / `day` 零写入、零锁、零子进程返回开场或当日事实包 |
| 双活派生索引 + 统一修复 | ✅ | 写入即保鲜 SQLite（`.index/`）与可重建导航目录（`.life-index/index-b/`）；`life-index index` 一键修复 |
| 可选薄 MCP 投影（6 工具） | ✅ | `life-index[mcp]`（`python -P -m tools.mcp_projection`）：仅 `fragment_add` 可写，`health` / `journal_get` / `brief` / `attachment_inspect` 物理只读，`search` 仅刷可重建 `.index/` |
| 照片 EXIF 时间线导入 & 探针 | ✅ | `import --source media.photo_timeline` 支持 JPG/PNG/HEIC EXIF 提取与分日归档；`attachment inspect` 只读复探本地或归档文件 |
| 关键词检索 + 实体图谱深度扩展 | ✅ | 召回优先不截断；按单字建索引，任何原文片段都能找回；支持角色/亲属短语反向展开与 FTS5 安全转义 |
| 数据体检 + 可逆归档 + 备份恢复 | ✅ | `maintenance audit` / `verify` 只读校验；`.trash/maintenance/` 可逆还原；明文全量/增量备份 + SHA-256 恢复清单（完整恢复基于 `--full`） |
| 一页式诊断安装 (`bootstrap`) | ✅ | 只读诊断输出 `execution_policy` 与 `safe_next_steps`；`sync-skill` 可靠交付技能与 `LAUNCHER.json` |
| 跨平台设计与门禁覆盖 | ✅ | 支持 Windows / macOS / Linux（Python 3.11+）；本地权威门禁 `scripts/gate.py` 双跑 Windows + WSL Linux，GitHub 云端 Backstop（advisory）运行 Linux |

</details>

<details>
<summary>🔭 远景模组（点击展开）</summary>

<br>

在稳固的 CLI Core + GUI 之上，更多模组将陆续生长 —— 每个都是**稳定记录格式 + 确定性检索 + Entity Graph 增强 + 宿主 Agent 编排**的组合：

| 模组 | 代号 | 说明 |
| :--- | :--- | :--- |
| 视觉相册年轮（GUI） | **光影年轮** | 基于 CLI 已落地的 EXIF 时间线，在 GUI 呈现跨年视觉地图与杂志化回顾 |
| 社媒历史归档 | **回溯导入** | 解析各平台官方导出 zip，把过去 20 年的博文/推文纳入 Life Index |
| 童年记忆手动录入 | **穿越时空** | 那些珍贵的童年碎片，现在就可以录入 |
| 回忆录自动生成 | **自传引擎** | 把碎片日志编织成完整叙事；你的人生，成书 |
| 数字人格 | **数字灵魂** | 数十年数据积累后的终极能力——"如果爸爸还在……" |

</details>

<details>
<summary>🕰️ 五十年存活愿景（点击展开）</summary>

<br>

50 年跨越至少 3 次硬件淘汰、5 次操作系统大版本，可能还要跨过我自己这一生的剩余时长。让一个一个人开发的项目活过 50 年，工程上近乎傲慢。但 Life Index 的承诺正建立在"承认这种傲慢"之上：

- **数据这一层**用 Markdown + YAML 兑现 —— 即使"Life Index"这个名字消失，你的日志依然能被任何文本编辑器打开。
- **承诺这一层**用外部约束兑现 —— [CHARTER §5.3](./CHARTER.md) 把数据主权、纯文本永久性、向下兼容、召回优先锁进"不可弱化清单"。
- **作者这一层**是最薄弱的一环 —— 我不假装能活 50 年，但只要我还在写代码，宪章第零条就锁定了：宪章高于代码、高于本人。

**50 年的真正含义不是"我保证活到那时"，而是"今天的我，把未来的我也约束住了"。**

</details>

---

## 设计决策 · Design Decisions

> Life Index 的几个关键取舍 —— 都不是技术债，是**有证据、有架构一致性的主动选择**。

<details>
<summary>🧭 为什么不做 in-tool vector RAG（点击展开）</summary>

<br>

很多人第一次看 Life Index 会问：一个 2026 年的个人检索系统，为什么默认搜索还是关键词，而不是向量语义？

这是一个刻意的选择，有四层理由：

**① 架构上 —— 智能归宿主 Agent，工具只做确定性原语。**
Life Index 给宿主 Agent 提供可审计、可复现、零 token、离线的确定性原语；"按意思理解"本就该由越来越强的宿主 Agent 来做。把语义塞进工具内部，等于在 Agent 和数据之间插进一个会静默出错的概率层。

**② 检索上 —— 关键词召回优先，向量不进默认路径。**
检索层对用户的承诺是"不遗漏你每一个人生碎片"（[CHARTER §1.11](./CHARTER.md)），要求默认 **recall-first**：忠实返回所有 token-match 候选，不在源头做相关度阈值截断。向量检索天然带噪声，与 recall-first 有结构性张力。

**③ 验证上 —— 公开 blocker 保护 recall-first，不发布私有语料指纹。**
仓库内的 synthetic token-match blocker 负责阻断真实匹配被删除，并辅以完整的 recall-first 契约测试套件；本地 / 私有质量 eval 保留为 advisory evidence，用于观察排序表现，不覆盖 Core truth。

**④ 工程上 —— 默认安装更轻、更快、更离线。**
启用工具内语义检索曾需要约 **1.3 GB** 的 ML 栈（torch + CUDA），把首次安装拖到约 **16 分钟**。如今我们已将其彻底移出工具依赖，默认安装秒装、秒跑、完全离线。`--semantic*` 旗标仅保留为兼容 no-op。

</details>

<details>
<summary>🤖 Agent-Native & AaaU：把 Agent 当作真正用户来打磨（点击展开）</summary>

<br>

> Agent-First 是"顺手考虑 Agent 的需求"；Agent-Native 是"系统从第一行代码起就说 Agent 的母语"；而 **AaaU（Agent as a User）** 更进一步：**既然 CLI 是给你的宿主 Agent 天天操作用的，就该拿对待人类用户的 UX 标准去打磨 Agent 的使用体验。**

Life Index 有两位用户：人类决定记什么、看什么，宿主 Agent 每天替你调用工具完成录入、归档、检索与体检。因此：

- **少靠记忆，多靠默认与工具自证**：曾经需要 Agent 死记硬背的规矩，被不断沉淀为合理的默认值、一键只读简报（`brief`）、精简渐进披露的 `SKILL.md`，以及附带枚举错误码与下一步恢复建议的报错信息。
- **在真实日常中反复磨平摩擦**：每一次日常记录暴露的卡顿（上下文过胖、重复刷索引、Windows 管道中文乱码、多步往返）都被当成正经的用户体验缺陷修进工具本身。**你的 Agent 直接从已经被磨顺的起点开始工作，而方向、记忆与最终取舍始终属于你。**
- **克制的伦理分寸**：相处模式严禁标推荐、纯选项卡片点选禁合成假碎片、绝不静默归档普通闲聊。

我们把**精确、低摩擦的机器接口**交给 Agent，把**自然语言对话与杂志级视觉体验**留给人类。

</details>

<details>
<summary>📐 三条设计底线（点击展开）</summary>

<br>

```
宁可功能简单，不可系统复杂
宁可人工维护，不可自动化陷阱
宁可牺牲性能，不可牺牲可靠性
```

向量阈值调参、重模型安装、静默摘要覆盖，很容易变成第二条说的"自动化陷阱"。keyword + Entity Graph + 可重建目录导航简单、可审计、可复现。

</details>

<details>
<summary>🔒 数据主权与目录结构：必须备份 vs 可删重建（点击展开）</summary>

<br>

Life Index 采用「本地优先」和「程序与数据彻底分离」策略，用户数据默认存储在系统用户目录下：

```
~/Documents/Life-Index/
│
│  ── 必须备份（用户真相源，永不依赖程序存活）──
├── Journals/                    # 原话碎片、结构化日志与日整理稿（按 YYYY/MM/ 组织）
│   └── 2026/03/...
├── attachments/                 # 原图、视频、音频（原样字节保存）
├── entity_graph.yaml            # 人物 / 地点 / 主题实体图谱与别名
├── alfred.md / user_profile.md  # 可选常设文档（管家规矩与用户画像）
├── .revisions/                  # 修改前的字节级历史修订快照
├── .trash/maintenance/          # 可逆归档隔离区（支持 SHA-256 还原）
├── .life-index/config.yaml      # 可选用户配置（与导入台账）
│
│  ── 可随时删除重建（派生态）──
├── .index/ & .cache/            # SQLite FTS5、关系图与元数据缓存（写入即保鲜）
├── .life-index/index-b/         # 可重建导航目录投影（写入即保鲜）
└── INDEX.md / by-topic/ / Entities/  # 按需人读 Markdown（`generate-index` 生成）
```

任何时候删除 `.index/`、`.cache/` 或 `.life-index/index-b/`，运行 `life-index index --rebuild`，所有检索与导航投影即可完整重建（**注意：不要整目录删除 `.life-index/`，以免误删其中的 `config.yaml`**）。

> **备份提醒**：请使用 `life-index backup --dest <dir> --full` 生成带 SHA-256 清单的可完整恢复本地明文备份；**工具本身不提供加密**，如需同步到第三方云盘，务必先在本地自行加密 —— 保护好你的数字遗产。

</details>

---

## 文档导航

| 文档 | 适用场景 |
| :--- | :--- |
| **[CHARTER.md](./CHARTER.md)** | **项目宪章 —— 不变量与不可弱化承诺** |
| **[SKILL.md](./SKILL.md)** | Agent 技能定义、触发词与日常工作流 |
| **[AGENT_ONBOARDING.md](./AGENT_ONBOARDING.md)** | Agent 安装、升级、修复与交棒引导 |
| **[CHANGELOG.md](./CHANGELOG.md)** | 版本发布记录与升级兼容说明 |
| **[API.md](./docs/API.md)** | CLI 命令参数、返回信封与错误码契约 |
| **[GUI_2_0_CONTRACT.md](./docs/GUI_2_0_CONTRACT.md)** | GUI 2.0 消费 CLI 的可执行集成契约 |
| **[ARCHITECTURE.md](./docs/ARCHITECTURE.md)** | 实现架构、数据格式与关键决策 |
| **[ENTITY_GRAPH.md](./docs/ENTITY_GRAPH.md)** | 实体图谱操作与别名扩展规范 |
| **[VERSIONING.md](./docs/VERSIONING.md)** | 版本治理与 release 规则 |

## 参与贡献

Life Index 是一个由真实日常需求长期驱动的开源项目，理念早已超出"一个父亲写给女儿的日志"的边界。如果你是创作者、心理咨询师、家庭文化研究者、agent-native 工程师，或量化自我（QS）实践者，欢迎以任何方式参与：

- **模组开发** —— 每个[远景模组](#开发路线)都是独立功能单元，遵循 [CHARTER §1.9](./CHARTER.md) agent-native 原则，默认不持 LLM。
- **提 Issue** —— 分享使用场景、报告 Bug、提出你想要的模组方向。
- **文档翻译 / 分享故事** —— 让更多人用母语了解这个项目；如果你用它记录下了重要瞬间，我们很想听到。

## 许可证

[GNU Affero General Public License v3.0](./LICENSE) (`AGPL-3.0-only`) —— 你的人生数据属于你。

白话说：本地使用、个人记录、在自己电脑上运行 Life Index 不受任何影响。若你把修改版作为托管或网络衍生服务提供给他人，就需要按 AGPL 公开相应服务代码和修改。

---

> *"我既希望我们一家人永恒停留在团团2岁的时光 —— 也盼望她长大可以去感受更美好的世界。*  
> *总而言之，小疙瘩，爸爸想你了。"*  
> *—— 摘自 Life Index 第一篇日志，2026年3月4日*
>
> *Tuan Tuan, this one is for you. 这不是关于她的成长记录，而是关于我爱她的记录。*
