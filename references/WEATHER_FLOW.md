# 天气处理流程

> 本文档整个流程仅适用于显式的标题日志写入 `life-index write`（用户显式要求写标题日志时的完整 SOP）；默认碎片记录（`life-index fragment add`）**永不施加默认地点、永不查询天气**。

本文档详细说明 `life-index write` 的天气处理机制与写入后的 Save-First 确认契约。

## 第一层：用户正文与明示信息为准（Host Agent 提取 SOP）

无论用户是单独声明字段，还是在**日志正文叙事或照片线索**中自然提到了具体时间、地点或天气，均属于用户明示事实，Host Agent 必须在调用 `life-index write` 前按以下 SOP 提取并填入结构化参数（严禁留空交由默认值或 API 覆盖）：

1. **时间**：正文已明确提及日期或时间时，无条件以用户正文为准填入 `date`。
2. **地点（小地点必保留 + 上级行政区必补全）**：
   - 结构化 `location` 原则上**必须包含上级城市/省州与国家**（如 `"Hangzhou, China"` 或 `"London, United Kingdom"`），便于稳定检索与天气查询；
   - 用户正文或照片线索提到的更具体**区县、古镇、景点、学校或地标**必须无条件保留在最前面，并据常识补全所属城市/省州与国家（格式 `"<具体小地点>, <城市>, <国家>"`，如 `"West Lake, Hangzhou, China"`）；**严禁**为迁就天气 API 把用户提到的具体小地点粗化成光秃秃的城市名（工具内置多级地名简化会自动回退到城市级查天气）。
3. **天气（用户体感定阴晴 + 标准化词表 + 照常补气温）**：
   - 正文写出的天气感受（如"阳光灿烂""下着瓢泼大雨""阴沉沉"）**无条件定阴晴，严禁用气象站 API 的相反阴晴结论覆盖用户体感**（如把亲眼所见的晴天改成阴天）；
   - 口语天气归一化为标准天气词（"阳光灿烂"→ `Clear sky (晴朗)`、"多云转阴"→ `Partly cloudy (多云)` / `Overcast (阴天)`、"小雨/大雨"→ `Slight rain (小雨)` / `Heavy rain (大雨)`）；
   - 同时调用 `life-index weather --location "<地点>" --date YYYY-MM-DD` 补齐当天最高/最低气温，拼成标准格式传入 `weather`（如 `"Clear sky (晴朗) 29.1°C/17.7°C"`），保持全库温度字段一致（仅离线或查询失败时省略气温，绝不阻断写入）。
   - 正文未提及天气时，省略 `weather` 交由第二层自动填充。

**示例**：

```
# 示例 1（显式声明字段）
用户：写一篇日志，地点是 London, United Kingdom，天气晴天，今天完成了...
→ location = "London, United Kingdom"（用户提供的结构化值，原样保留进 frontmatter）
→ weather = "Clear sky (晴朗) 18.5°C/10.2°C"（阴晴以用户为准并标准化，气温取自接口；离线或查不到则留纯标准词）

# 示例 2（正文叙事提到具体小地点与天气）
用户：写一篇日志，今天去西湖散步，阳光灿烂，心情特别舒畅...
→ location = "West Lake, Hangzhou, China"（保留具体小地点并补全城市与国家，原样写入 frontmatter）
→ weather = "Clear sky (晴朗) 26.0°C/18.2°C"（先查 `life-index weather --location "West Lake, Hangzhou, China" --date <日期>` 取气温；接口报阴天也不覆盖用户晴天体感）
```

## 第二层：自动填充（工具内部处理）

用户未提供 location 或 weather 时，工具自动处理：

| 场景 | location 处理 | weather 处理 |
|------|--------------|--------------|
| 都未提供 | 按默认地点 fallback 顺序取值（见下）写入 frontmatter；未配置则为空地点 | 有地点才调用天气 API 查询 |
| 仅提供 location | **原样保留进 frontmatter（verbatim，不改写）**；仅天气 API 查询用规范化后的地点名 | 调用天气 API 查询 |
| 仅提供 weather | 使用配置默认地点（未配置则为空地点） | 直接使用用户值 |

**宿主传入 `location` 优先级**（在回退到工具默认之前）：

1. 当次用户明确提及的地点 / 设备地点（最优先，原样传入 `location`）
2. 经用户授权且适用于本次的 `user_profile.md` 常驻城市（**仅适用于当下/近几日**，由宿主作为结构化 `location` 显式传入，覆盖旧环境/配置文件默认值；**严禁把今日常驻城市套用到多年前的历史日期**——历史日期缺乏同时代地点证据时宁可留空并告知用户，若需留空且本机配置了全局默认地点，可先按历史日存为原话碎片再补全）
3. 均未提供时省略 `location`，交由工具执行下方 fallback 顺序

**location 缺省时的 fallback 顺序**（由配置与环境决定）：

1. 环境变量 `LIFE_INDEX_DEFAULT_LOCATION`
2. `config.yaml` 的 `defaults.location`
3. 均未配置 → 空地点：不使用任何内置城市默认值，`location` 以空值原样写入 frontmatter

**空地点时**：`location_auto_filled: false`（没有实际施加任何默认地点，不得声称自动填充）、跳过天气查询（`weather_auto_filled: false`、`weather_used` 为空）；离线（`LIFE_INDEX_NO_NET=1`）或天气查询失败时的空天气结果与此一致——日志照常写入，`weather` 字段留空。

**地点规范化**（只作用于天气 API 查询，**不改写 frontmatter 里的 location**）："北京"/"北京，中国" → `"Beijing, China"`；`"Tokyo, Japan"` 等已带国家形式不变；其他中文城市 → `"{城市}, China"`。

## 多级行政区地点与精度回退

对 `<district>, <state>, <country>` 这类多级行政区输入，`life-index weather` 会逐级简化（回退到国家之前先去掉常见行政后缀 `State` / `Province` / `District` / `Prefecture` 等，用 `<city>, <country>` 候选重试），只有所有城市级候选都失败才回退到国家坐标；此时返回 JSON 显式带上 `precision_fallback` 与 `warning`，`location_name` 与 `location.lat` / `location.lon` 可能只代表国家中心点。

**Agent 核对规则**：

1. 查询后先核对 `location_name` 与 `location.lat` / `location.lon` 是否符合预期城市。
2. 响应含 `precision_fallback` / `warning` 或只解析到国家时，**不要**直接写入该天气；改用 `life-index weather --location "<city>, <country>" --date <日志日期 YYYY-MM-DD>` 重查，或直接传 `--lat` / `--lon`（同样带 `--date`）。
3. `write` 的天气自动填充遇到 `precision_fallback` 会跳过写入（`weather_auto_filled: false`、`needs_confirmation: true`）；按第 2 步重查后再经 Correction Flow 写入。

## 写入即保存：Save-First 确认（条件触发，不再强制等回复）

调用 `life-index write --data-file <payload.json> --compact --json`（附件对象必须使用 `source_path` 或 `source_url`，传入 `"path"` 会以 `E0001` 拒绝；`--compact` 对常规与待确认写入返回精简行动字段，任何失败/降级/附件错误自动展开为完整信封）。`write` 返回后按返回字段机械执行；**保存与确认解耦**：

1. **落盘即已保存**：`success: true` 且 `journal_commit.status == "complete"` 即日志 durable 保存（`confirmation.persisted: true`）——对外永远先说"已保存"，绝不把保存表述成"待确认后才生效"，也绝不因等回复而阻断收尾。
2. **`needs_confirmation` 是条件位**：仅当地点/天气被自动补全（`confirmation.auto_filled_fields` 非空）、对应字段缺失（如空地点），或存在候选关联（`confirmation.pending_approval_candidates: true`）时为 `true`；地点与天气均为用户明示且无候选时为 `false`——干净收尾，不再追问。
3. **默认值 opt-out**：`auto_filled_fields` 非空或字段留空时，`confirmation_message` 会注明实际记录（如"地点为默认地点自动记录""地点未记录（未配置默认地点）"）并明示**无需专门回复确认**；Agent 在 4 行刊头（[Alfred role playbook](ALFRED_ROLE.md) §7）如实展示，顺口带一句"默认先这样记，想改随时说"即可。
4. **候选关联 opt-in**：`pending_approval_candidates` 为 `true` 时，`confirmation_message` 逐条列出候选链接；**沉默绝不视为同意**，仅当用户明确同意才运行 `life-index confirm --journal "<journal_path>" --approve-related "<候选 rel_path>"` 写回关联。

## 用户修改场景处理（Correction Flow）

**重要**：`life-index edit` **不会自动查询天气**，Agent 需手动调用 `life-index weather`；"地点变了，天气也要一起对齐"属于宿主编排责任，不是任一单工具的隐式职责。**必须修改已保存的日志（原地更新），绝不能重新 `write` 创建第二篇 canonical journal。**

| 用户反馈 | Agent 操作 |
|:---|:---|
| 用户补充了地点和天气 | `life-index edit --journal "<journal_path>" --set-location "..." --set-weather "..."` |
| 用户只补充了地点 | 1. `life-index weather --location "..." --date <日志日期 YYYY-MM-DD>` 获取天气<br>2. `life-index edit --journal "<journal_path>" --set-location "..." --set-weather "..."` |
| 用户只补充了城市（如 "London"） | 推断为 "London, United Kingdom"，再按上一行执行（先带 `--date` 查天气，后 edit） |

**职责边界**：`life-index edit` 只负责 journal mutation；`life-index weather` 只负责 weather capability。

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
life-index edit --journal "<journal_path>" --set-location "London, United Kingdom" --set-weather "阵雨 15.3°C/9.5°C"
```

## 天气查询失败处理

`life-index weather` 失败或 `write` 返回 `weather_auto_filled: false` 时，**先做离线门控判断，再决定是否允许 Agent 兜底**：

1. **显式离线（调用环境设置了 `LIFE_INDEX_NO_NET=1`，或 CLI 返回 `error.code == "E0400"` 且 `error.details.reason == "offline"`）**：立即停止，不得联网兜底（`write` 的响应只返回 `weather_auto_filled: false`，不重复嵌入离线原因，Agent 必须先核对 `LIFE_INDEX_NO_NET`）；`weather` 留空，日志照常保存，向用户如实说明天气未获取即可。
2. **非离线的真实供应商故障（超时、HTTP 错误、解析失败）**：Agent 可用自身网络搜索能力兜底，但**绝不静默改写 `weather`**——搜到的天气必须向用户注明来源并经其认可后，才经 Correction Flow（`life-index edit --journal "<journal_path>" --set-weather "..."`）写入；用户未认可前 `weather` 保持留空，绝不因天气查询失败而阻断写入或重试 `write`。

**这体现 Agent-Native 原则**：工具提供确定性能力与权威字段；Agent 只在用户可 ground（知情且认可来源）的前提下增强体验。
