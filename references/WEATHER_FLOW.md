# 天气处理流程

> 本文档整个流程仅适用于显式的标题日志写入 `life-index write`；默认碎片记录（`life-index fragment add`）**永不施加默认地点、永不查询天气**。

本文档详细说明 `life-index write` 的天气处理机制。

## 三层天气处理机制

`life-index write` 内置完整天气处理逻辑，Agent 只需调用命令，无需额外处理。

### 第一层：用户正文与明示信息为准（Host Agent 提取 SOP）

无论用户是单独声明字段，还是在**日志正文叙事或照片线索**中自然提到了具体时间、地点或天气，均属于用户明示事实，Host Agent 必须在调用 `life-index write` 前按以下 SOP 提取并填入结构化参数（严禁留空交由 API 或默认时间覆盖）：

1. **时间**：正文已明确提及日期或时间时，无条件以用户正文为准填入 `date`。
2. **地点（小地点必保留 + 上级行政区必补全）**：
   - 结构化 `location` 原则上**必须包含上级城市/省州与国家**（如 `"Hangzhou, China"` 或 `"London, United Kingdom"`），便于稳定检索与天气查询；
   - 若用户正文或照片线索中提到了更具体的**区县、古镇、景点、学校或地标**，**必须无条件保留在最前面**，并据常识补全所属城市/省州与国家（格式：`"<具体小地点>, <城市>, <国家>"`，如 `"West Lake, Hangzhou, China"`、`"Greenwich Park, London, United Kingdom"`）；**严禁**为迁就天气 API 把用户提到的具体小地点删掉粗化成光秃秃的城市名（工具内置多级地名简化会自动回退到城市级查天气）。
3. **天气（用户体感定阴晴 + 标准化词表 + 照常补气温）**：
   - 若用户正文已写出天气感受（如“阳光灿烂”“下着瓢泼大雨”“阴沉沉”），**阴晴状况无条件以用户正文为准，严禁用城市气象站 API 的相反阴晴结论（如把亲眼所见的晴天改成阴天）覆盖**；
   - 为避免检索索引出现大量近义词噪音，应将用户口语天气**归一化为与工具一致的标准天气词**（如“阳光灿烂”→ `Clear sky (晴朗)`、“多云转阴”→ `Partly cloudy (多云)` / `Overcast (阴天)`、“小雨/大雨”→ `Slight rain (小雨)` / `Heavy rain (大雨)`）；
   - **同时仍应调用 `life-index weather --location "<地点>" --date YYYY-MM-DD` 补齐当天最高/最低气温**，拼成标准格式传入 `weather`（如 `"Clear sky (晴朗) 29.1°C/17.7°C"`），保持全库温度字段一致（仅当离线或查询失败时省略气温，绝不阻断写入）。
   - 若正文未提及任何天气感受，则直接省略 `weather` 交由第二层自动填充，或全权采用 `life-index weather` 返回的标准天气描述与气温。

**示例**：
```
# 示例 1（显式声明字段）
用户：写一篇日志，地点是 London, United Kingdom，天气晴天，今天完成了...
→ location = "London, United Kingdom"（用户提供的结构化值，原样保留进 frontmatter）
→ weather = "Clear sky (晴朗) 18.5°C/10.2°C"（阴晴以用户为准并标准化，气温取自接口；离线或查不到则留纯标准词）

# 示例 2（正文叙事提到具体小地点与天气）
用户：写一篇日志，今天去西湖散步，阳光灿烂，心情特别舒畅...
→ location = "West Lake, Hangzhou, China"（保留具体小地点并补全城市与国家，原样写入 frontmatter）
→ 先调用 life-index weather --location "West Lake, Hangzhou, China" --date <日期> 查得气温 26.0°C/18.2°C（即使接口报 Overcast 也不覆盖用户晴天体感）
→ weather = "Clear sky (晴朗) 26.0°C/18.2°C"（阴晴以用户正文为准并标准化，气温取自接口）
```

### 第二层：自动填充（工具内部处理）

当用户未提供 location 或 weather 时，工具自动处理：

| 场景 | location 处理 | weather 处理 |
|------|--------------|--------------|
| 都未提供 | 按默认地点 fallback 顺序取值（见下）并写入 frontmatter；未配置则为空地点 | 有地点才调用天气 API 查询 |
| 仅提供 location | **原样保留进 frontmatter（verbatim，不改写）**；仅天气 API 查询用规范化后的地点名 | 调用天气 API 查询 |
| 仅提供 weather | 使用配置默认地点（未配置则为空地点） | 直接使用用户值 |

**宿主传入 `location` 优先级**（在回退到工具默认之前）：

1. 当次用户明确提及的地点 / 设备地点（最优先，原样传入 `location`）
2. 经用户授权且适用于本次的 `user_profile.md` 常驻城市（由宿主作为结构化 `location` 显式传入，覆盖旧环境/配置文件默认值）
3. 均未提供时省略 `location`，交由工具执行下方 fallback 顺序

**location 缺省时的 fallback 顺序**（由配置与环境决定）：

1. 环境变量 `LIFE_INDEX_DEFAULT_LOCATION`
2. `config.yaml` 的 `defaults.location`
3. 均未配置 → 空地点：不使用任何内置城市默认值，`location` 以空值原样写入 frontmatter

**未配置默认地点（空地点）时的行为**：

- `location_auto_filled: false`——没有实际施加任何默认地点，不得声称自动填充
- 跳过天气查询（没有可查询的地点）：`weather_auto_filled: false`、`weather_used` 为空
- 离线（`LIFE_INDEX_NO_NET=1`）或天气查询失败时的空天气结果与此一致：日志照常写入，`weather` 字段为空
- 返回 `needs_confirmation: true`，Agent 照常展示确认信息；用户可在此补充地点，随后按"用户修改场景处理"对齐天气

**地点规范化规则**（地点规范化只作用于天气 API 查询，**不改写 frontmatter 里的 location**）：

| 用户输入 | 规范化结果 |
|---------|-----------|
| "北京" | "Beijing, China" |
| "北京，中国" | "Beijing, China" |
| "Tokyo, Japan" | "Tokyo, Japan" (不变) |
| 其他中文城市 | "{城市}, China" |

### 多级行政区地点与精度回退

对 `<district>, <state>, <country>` 这类多级行政区输入，`life-index weather` 会逐级简化，并在回退到国家之前先去掉常见行政后缀（`State` / `Province` / `District` / `Prefecture` / `Municipality` 等），用 `<city>, <country>` 候选重试。只有所有城市级候选都失败时，才会回退到国家坐标。

当多段查询最终只解析到国家级坐标时，返回 JSON 会显式带上 `precision_fallback` 与 `warning`；此时 `location_name` 与 `location.lat` / `location.lon` 也可能只代表国家中心点。

**Agent 核对规则（多段行政区查询）**：

1. 查询后先检查 `location_name` 与 `location.lat` / `location.lon` 是否符合预期城市。
2. 若响应含 `precision_fallback` / `warning`，或只解析到国家，**不要**直接写入该天气；改用 `"<city>, <country>"` 形式重查，例如 `life-index weather --location "<city>, <country>" --date <日志日期 YYYY-MM-DD>`，或直接传 `--lat` / `--lon`（同样带 `--date`）。
3. `life-index write` 的天气自动填充遇到 `precision_fallback` 时会跳过写入（`weather_auto_filled: false`、`needs_confirmation: true`）；按第 2 步重查后再用 `life-index edit` 写入。

### 第三层：写入后确认（强制）

`life-index write` 返回 JSON 后，Agent **必须执行**：

1. **检查 `needs_confirmation` 字段**
2. **如果为 `true`**：
   - **必须**展示 `confirmation_message` 给用户
   - **必须**询问："地点和天气是否正确？"
   - 等待用户回复
3. **如果用户需要修改**：
   - 调用 `life-index edit` 更新 location/weather

**禁止行为**：
- 看到 `success: true` 就直接结束
- 忽略 `needs_confirmation` 字段
- 不展示确认信息就结束对话

## 流程图

```
┌─────────────────────────────────────────────────────────────┐
│                用户显式要求写标题日志                          │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│  Agent 调用 life-index write                                 │
│  参数: title, content, date, [location?], [weather?]         │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
            ┌─────────────┴─────────────┐
            │  用户提供 location?        │
            └─────────────┬─────────────┘
                   ┌──────┴──────┐
                   │             │
                  Yes           No
                   │             │
                   ▼             ▼
         ┌──────────────┐  ┌──────────────────────┐
         │ 使用用户值    │  │ 使用配置默认地点     │
         │              │  │                      │
         └──────┬───────┘  └──────────┬───────────┘
                │                     │
                └──────────┬──────────┘
                           ▼
            ┌─────────────┴─────────────┐
            │  用户提供 weather?         │
            └─────────────┬─────────────┘
                   ┌──────┴──────┐
                   │             │
                  Yes           No
                   │             │
                   ▼             ▼
         ┌──────────────┐  ┌──────────────────────┐
         │ 使用用户值    │  │ 调用 life-index      │
         │              │  │ weather 自动查询天气 │
         └──────┬───────┘  └──────────┬───────────┘
                │                     │
                └──────────┬──────────┘
                           ▼
              ┌────────────────────────┐
              │  写入日志文件           │
              │  返回 needs_confirmation│
              └────────────┬───────────┘
                           ▼
              ┌────────────────────────┐
              │  Agent 展示确认信息     │
              │  "地点: X, 天气: Y      │
              │   是否正确？"           │
              └────────────┬───────────┘
                           ▼
            ┌─────────────┴─────────────┐
            │  用户确认                  │
            └─────────────┬─────────────┘
                   ┌──────┴──────┐
                   │             │
                正确          需修改
                   │             │
                   ▼             ▼
              ┌────────┐  ┌──────────────────────┐
              │ 完成   │  │ 调用 life-index edit │
              └────────┘  │ 更新 location/weather│
                          └─────────────────────┘
```

## 用户修改场景处理

**重要**：`life-index edit` **不会自动查询天气**，Agent 需要手动调用 `life-index weather`。

**职责边界**：
- `life-index edit` 只负责 journal mutation
- `life-index weather` 只负责 weather capability
- “地点变了，天气也要一起对齐”属于 Agent / caller 的 orchestration 责任，不是任一单工具的隐式职责

| 用户反馈 | Agent 操作 |
|:---|:---|
| 用户补充了地点和天气 | 调用 `life-index edit --journal "<journal_path>" --set-location "..." --set-weather "..."` |
| 用户只补充了地点 | 1. 调用 `life-index weather --location "..." --date <日志日期 YYYY-MM-DD>` 获取天气<br>2. 调用 `life-index edit --journal "<journal_path>" --set-location "..." --set-weather "..."` |
| 用户只补充了城市（如 "London"） | 1. 推断为 "London, United Kingdom"<br>2. 调用 `life-index weather --location "London, United Kingdom" --date 2026-03-10`<br>3. 调用 `life-index edit --journal "<journal_path>" --set-location "..." --set-weather "..."` |

**错误示例**（不要这样做）：
```bash
# 只传 location，期望工具自动查询天气
life-index edit --journal "<journal_path>" --set-location "London"
# ❌ 结果：被 E0504 拒绝，整篇日志保持未修改（修改地点必须同时提供 --set-weather）
```

**正确示例**：
```bash
# Step 1: 查询天气（--date 用该日志的日期）
life-index weather --location "London, United Kingdom" --date 2026-03-10

# Step 2: 同时更新地点和天气
life-index edit --journal "..." --set-location "London, United Kingdom" --set-weather "阵雨 15.3°C/9.5°C"
```

## 天气 API 故障处理

当 `life-index weather` 失败或 `life-index write` 返回 `weather_auto_filled: false` 时，**先做离线门控判断，再决定是否进入 Fallback 链**：

> **兜底入口前置判定（故意离线 vs 供应商故障）：**
> 1. 若调用环境中显式设置了 `LIFE_INDEX_NO_NET=1`（显式离线 opt-in，自动化测试与本地门禁测试进程默认开启），**或** `life-index weather` CLI 返回了 `error.code == "E0400"` 且 `error.details.reason == "offline"`，这是**故意的离线模式**——**立即停止，不得执行下面的 Agent 网络搜索 Fallback**（`write` 的响应只返回 `weather_auto_filled: false` 而不会重复嵌入离线原因，因此 Agent 必须先核对调用环境中的 `LIFE_INDEX_NO_NET`）。
> 2. 只有在确认未显式离线、且属于真实供应商故障（超时、HTTP 错误、解析失败等）时，才走以下 Fallback 链。

### 第一层：工具内置 API（自动）

`life-index write` 内部调用 `life-index weather`（显式设置 `LIFE_INDEX_NO_NET=1` 时直接短路跳过，不拉起子进程）：
- 工具返回 `weather_auto_filled: false`
- 日志正常写入，weather 字段为空
- 返回 `needs_confirmation: true`

### 第二层：Agent 网络搜索 Fallback（**仅限非离线模式**）

**仅当确认未设置 `LIFE_INDEX_NO_NET=1` 且 CLI 未返回 `error.details.reason == "offline"`** 时，Agent 才利用自身能力进行 Fallback：

1. **使用网络搜索工具**
   - 搜索查询：`"{location} weather {date}"` 或 `"{location} 天气 {日期}"`
   - 从搜索结果中提取天气信息

2. **Fallback 成功**
   - 将搜索到的天气信息通过 `life-index edit` 写入日志
   - 告知用户天气来源

3. **Fallback 失败**
   - 告知用户天气查询失败
   - 询问用户是否手动输入天气

### 流程图（故障处理）

```
weather_auto_filled: false 或 weather CLI 失败
                     │
                     ▼
┌─────────────────────────────────────────────┐
│ LIFE_INDEX_NO_NET=1 或                      │
│ error.details.reason == "offline"？         │
└────────────────────┬────────────────────────┘
                     │
            ┌────────┴────────┐
            │                 │
           是                否
            │                 │
            ▼                 ▼
┌────────────────────┐ ┌─────────────────────────┐
│ 不联网兜底          │ │ Agent 使用网络搜索工具   │
│ 按正常确认流询问用户 │ │ 查询 {location} 天气     │
└────────────────────┘ └───────────┬─────────────┘
                                   │
                             ┌─────┴─────┐
                             │           │
                          成功         失败
                             │           │
                             ▼           ▼
                       ┌──────────┐  ┌──────────────────┐
                       │ 调用      │  │ 告知用户失败      │
                       │ life-    │  │ 询问是否手动输入  │
                       │ index    │  └──────────────────┘
                       └──────────┘
```

### Agent 行为示例

```
工具返回：weather_auto_filled: false, needs_confirmation: true

Agent：
1. 先检查当前环境未设置 LIFE_INDEX_NO_NET=1（若已设置，或 weather CLI 返回 details.reason == "offline"，则跳过联网搜索，直接向用户展示确认信息）
2. 确认属于在线环境下的供应商查询失败，使用网络搜索："London United Kingdom weather March 10 2026"
3. 从搜索结果提取天气信息："Partly cloudy, 15°C"
4. 调用 `life-index edit --journal "<journal_path>" --set-weather "Partly cloudy, 15°C"`
5. 告知用户：日志已保存。天气来源于网络搜索：Partly cloudy, 15°C。是否正确？
```

**这体现了 Agent-Native 原则**：工具提供基础能力，Agent 利用自身能力增强体验。
