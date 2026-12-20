# Ops Playbook（安装、升级、索引维护、迁移与灾备恢复）

本手册为低频运维按需懒加载指南：日常记录、检索与晚间整理**无需**读取本文件；仅在遇到安装/升级、命令定位异常、索引重建、Schema 迁移、数据备份/灾难恢复或排查 `_trace`/`events` 时加载。

## 1. 命令定位与 `--help` 自足规则

1. 读 `SKILL.md` 同目录的 `LAUNCHER.json`，用其中 `launcher` 字段的绝对路径代替下文命令里的 `life-index`；没有该文件或 `launcher` 为 `null` 时用 PATH 上的 `life-index`；两样都没有或命令报告不认识某个子命令时停下如实告诉用户，**绝不去找或使用机器上别的 life-index 安装**——旧版本程序会用旧规则改写用户数据。
2. `life-index --version` 返回的 `commit` 字段用于核对当前调用的程序版本。
3. 运行 `life-index --help` 看核心日常命令菜单（`life-index --help-all` 列出全部命令，含 onboarding、维护、兼容别名与 eval）；运行 `life-index <command> --help` 看精确 flags、payload 字段、示例与错误码。
4. 安装到宿主的 runtime bundle 只含 `SKILL.md`、`references/*.md` 与 `LAUNCHER.json`；`AGENT_ONBOARDING.md`、`bootstrap-manifest.json`、`CHANGELOG.md` 与仓库架构说明留在仓库（或仓库 URL），仅在安装/升级/repair/权威刷新时使用。

## 2. 安装、升级、技能同步与故障恢复

- **首次安装 / repair / 环境异常**：读 `AGENT_ONBOARDING.md`，运行 `life-index bootstrap --json`，严格按 `execution_policy` / `needs_human` / `safe_next_steps` 执行；遇到 `ModuleNotFoundError`、venv 损坏、`health` 异常、Windows 首次写入转义问题时，先回到 `bootstrap --json` 输出，不自行扩写 repair 决策树。
- **升级**：先运行 `life-index upgrade --plan --json`；`--apply` 只做只读诊断并返回 no-op 或 `UPGRADE_REINSTALL_REQUIRED`，后者按 `AGENT_ONBOARDING.md` 新建 dedicated install，保持现有环境、checkout 与用户数据不动。
- **技能同步（`sync-skill`）**：`sync-skill --install` 目标槽位始终是 `<host-home>/skills/life-index/`；若传入 `<host-home>/skills` parent 会自动归一化到 canonical slot，并可清理已知 1.4.2 parent-slot 坏状态及嵌套重复 `skills/life-index/life-index`；若返回 `HOST_SKILL_DIR_AMBIGUOUS`，需让用户指定 `--host-skill-dir`。
- **运维纪律与锚点**：旧版本无法自带新检测码时，以 `bootstrap-manifest.json` + `CHANGELOG.md` 为人工校验锚点；GUI 栈升级/运维见 GUI 仓更新手册。

## 3. 索引维护

| 场景 | 操作 |
|:---|:---|
| 日常写入 | 无需手动维护：`write` / `fragment add` / `edit` / `digest write|link` 提交后自动保持 SQLite（`.index/`）与 Index B（`.life-index/index-b/`）两类可重建派生投影新鲜 |
| 搜索结果异常/缺失 | `life-index index --rebuild` 全量重建 |
| 人类可读 Markdown 索引（`INDEX.md` / `index_YYYY.md` / `index_YYYY-MM.md` / `by-topic/*.md` / `Entities/*.md`） | 仅按需 `life-index generate-index`——默认写入从不生成或删除它们 |
| 首次安装 / 手动编辑过日志文件 | `life-index index` 初始化或增量更新索引 |
| 升级后刷新 Agent playbook | `life-index sync-skill` 同步 `SKILL.md` + `references/` |

- 月度/年度叙事总结没有内置生成命令：由宿主 agent 基于 `aggregate` / `trajectory` / 检索等确定性证据撰写，不走工具侧 `abstract`。

## 4. Schema 迁移

1. **扫描**：`life-index migrate --dry-run` 查看版本分布和缺失字段；
2. **执行**：`life-index migrate --apply` 自动迁移并获取 `needs_agent` 列表；
3. **语义回填**：Agent 逐条处理 `needs_agent`（读取正文 → 提取 abstract/mood → `life-index edit` 更新）。

## 5. 备份与灾难恢复

1. **备份**：`life-index backup --dest DEST --full`。canonical sources 是 `Journals/`、`attachments/`、`entity_graph.yaml`、`alfred.md`、`user_profile.md`、`.revisions/`——派生的 `.index/` **不**备份，恢复后只重建派生索引，绝不把旧 `.index/` 当真相来源；仅当 `success=true` 且 `recovery_manifest_path` 指向 timestamped backup 内的 `.life-index-recovery-manifest.json` 才算 complete；`files_excluded` 排除 canonical sources 时不算成功，也不得用 exclude pattern 移除它们。
2. **恢复**：只恢复到已证明不存在或完全为空的目录（设为 `LIFE_INDEX_DATA_DIR` 后运行 `life-index backup --restore BACKUP_PATH`）；非空目标必须停止处理，不 overlay、不手工绕过保护；restore 中途 copy 失败时，只有补偿把目标完全清空后才允许重试。恢复验证要求 `restore_mode="manifest_verified"` 且 `recovery_manifest_verified=true`；`restore_mode="legacy_unverified"`（`recovery_manifest_verified=false`）的 warning 原样呈现、保持 unverified，不升格为 verified。
3. **重建与验证**：恢复成功后依次运行 `life-index index --rebuild`、`life-index generate-index --rebuild`，用已知关键词 `life-index search` 验证，最后 `life-index verify --json`。
4. **失败判断**：copy/hash/manifest 校验失败即不 complete，如实报告 `errors[]` 中的具体 artifact 并停止，不宣称灾备成功。完整边界与错误码见 `life-index backup --help`。

## 6. 响应中的 `events` 与 `_trace`

- **`events`**：CLI 响应中的搭便车事件通知（如长期未记录、实体档案过期），Agent 自主决定是否向用户提及；
- **`_trace`**：操作级诊断数据（`trace_id`、耗时、步骤状态），仅用于排查性能或故障。
