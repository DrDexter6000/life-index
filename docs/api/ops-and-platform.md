# Life Index API — 运维与平台

[← 返回 API 总目录](../API.md)

## eval

> **Internal developer evaluation tooling.** `eval` reports advisory search
> quality observations against a local/private query set when one is configured. Public source
> releases ship the harness but not the eval data. It is not a user search
> endpoint and must not be used to write or mutate journal data.
>
> **M04 注**：以下文档描述内部开发者 eval 测量子系统的实现行为，不是公开的
> CLI/API 扩展。没有新增公共 CLI flag（如 `--export-ir` 或 `--export-trec`）。

### 端点

```bash
life-index eval [options]
python -m tools eval [options]
```

### 参数

| 名称 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| data-dir | path | temp fixture data | 使用指定数据目录运行 eval |
| save-baseline | path | - | 保存当前 eval 结果为 baseline JSON |
| compare-baseline | path | - | 与既有 baseline JSON 对比 |
| json | flag | false | 输出完整 JSON |
| semantic | flag | false | Deprecated compatibility no-op；eval 仍运行 keyword gate |
| no-semantic | flag | false | Deprecated compatibility no-op；eval 仍运行 keyword gate |
| semantic-report | flag | false | Deprecated compatibility no-op；返回禁用/无运行诊断，不执行第二次向量 pass |
| judge | enum | keyword | `keyword` 运行确定性评估；`llm` 作为兼容输入保留，但立即返回非成功结果 |
| live | flag | false | 使用真实 `~/Documents/Life-Index` 数据运行诊断 |
| no-overlay | flag | false | 禁用本地私有 eval overlay |
| overlay-path | path | - | 指定私有 eval overlay YAML |

### 本地 / 私有 Eval 数据

公开源码只包含 deterministic eval harness。私有查询、标题、路径、计数、指标、
阈值与 corpus facts 均由 operator 在公开制品之外提供和保存。缺失时，数据依赖
eval 返回显式 skipped 状态；存在时，其结果仍为 advisory，不能替代公开合成 Core
assertion，也不能覆盖 exact Core result。

### LLM 边界

- `judge=keyword` 是唯一执行路径；它不初始化 provider client、不读取 LLM key、不调用外部 LLM。
- `--judge llm` 为本版本保留的兼容输入。它在评估、配置读取或 provider 模块加载前立即返回退出码 `2` 和稳定错误 `EVAL_LLM_JUDGE_HOST_AGENT_REQUIRED`；不会静默退回 keyword，也不会声称已执行。
- 语言辅助评估属于 Host Agent + Life Index Skill，不属于产品 CLI。
- `--semantic` / `--semantic-report` 仅为兼容 no-op，不等同于 LLM judge，也不加载 embedding 模型。

<!-- PLATFORM-SSOT:EVAL-LLM-TRANSITION:START -->
### `eval --judge llm` compatibility boundary

`life-index eval --judge llm` remains recognizable for compatibility, but it
fails before evaluation or any provider/configuration import. The stable
non-success payload is:

```json
{
  "success": false,
  "error": {
    "code": "EVAL_LLM_JUDGE_HOST_AGENT_REQUIRED",
    "message": "Language-assisted evaluation belongs to the Host Agent + Life Index Skill."
  }
}
```

There is no fallback to keyword and no provider/model recommendation. The A5
candidate removes product eval provider selection, prompts, clients, and calls
while preserving deterministic C7 metrics. #163 remains open pending review;
this runtime fact does not close the Issue or complete D1-A.
<!-- PLATFORM-SSOT:EVAL-LLM-TRANSITION:END -->

### 返回值

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "eval",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "data": {
    "summary_lines": ["Deterministic evaluation completed"],
    "metrics": {},
    "judge_mode": "keyword",
    "semantic_enabled": false,
    "aggregate_eval": {},
    "smart_aggregate_eval": {}
  }
}
```

### 内部测量输出（M04 实现）

`run_evaluation()` 在 JSON 结果中附加以下内部开发者测量字段。这些字段由
`tools/eval/run_eval.py` 生成，供 baseline 保存、回归比较和 CI 门控使用。

#### `ir_eval` — IR 测量制品

`ir_eval` 是 Pack A 引入的纯增量内部测量节，基于现有的 `tools/eval/eval_qrels.py`、
`eval_run.py`、`eval_export.py` 等无依赖 helper 构建。

| 字段 | 类型 | 说明 |
|------|------|------|
| `ir_eval.qrel_coverage` | object | Qrel 覆盖分类报告，见下表 |
| `ir_eval.run_coverage` | object | Run 覆盖统计报告，见下表 |
| `ir_eval.artifacts.qrels` | dict | query ID → doc ID → int grade 的 qrels 字典 |
| `ir_eval.artifacts.run` | dict | query ID → doc ID → float score 的 run 字典 |

**隐私约束**：`artifacts.qrels` 和 `artifacts.run` 仅包含 query ID 和 doc ID；
不序列化原始 query 文本、日志标题或正文内容。该约束由
`tests/unit/test_eval_runner.py::test_eval_runner_includes_ir_eval_artifacts` 校验。

**`qrel_coverage` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `total_queries` | int | 总查询数 |
| `resolved` | int | 已解析到至少一个 doc ID 的查询数 |
| `ambiguous` | int | 存在多个可能 doc 匹配的查询数 |
| `unresolved` | int | 无法解析到 doc ID 的查询数 |
| `negative` | int | 负例查询数（预期无匹配结果） |
| `min_results_only` | int | 仅含 `min_results` 期望、无 title 期望的查询数 |
| `broad_eval` | int | 使用 broad_eval 谓词评估的查询数 |
| `broad_eval_with_titles` | int | 同时使用 broad_eval 和 must_contain_title 的查询数 |
| `unresolved_ids` | list[str] | 未解析查询 ID 列表 |
| `ambiguous_ids` | list[str] | 歧义查询 ID 列表 |
| `procedural_only_ids` | list[str] | 纯过程性查询 ID 列表 |
| `warnings` | list[str] | 构建过程中的警告信息 |

**`run_coverage` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `total_queries` | int | 总查询数 |
| `total_result_items` | int | 结果项总数 |
| `emitted_items` | int | 实际写入 run 的项数 |
| `skipped_empty_doc_ids` | int | 因 doc ID 为空而被跳过的项数 |
| `length_mismatch_query_ids` | list[str] | 结果长度与期望长度不匹配的查询 ID |
| `duplicate_doc_ids_query_ids` | list[str] | 存在重复 doc ID 的查询 ID |
| `queries_with_no_run_items` | list[str] | 没有任何 run 项的查询 ID |
| `warnings` | list[str] | 构建过程中的警告信息 |

#### Baseline 规范化策略（M04 Pack B）

Baseline 查找遵循确定性 local/private 路径偏好：

1. **Canonical 目录**：优先使用配置的私有 eval 目录中的 `baselines/`。
2. **Fallback 目录**：仅当调用方显式传入 fallback 目录时才使用。
3. **确定性排序**：在同一目录内，按 embedded `frozen_at` 或 `anchor_date` 降序、
   文件名降序排序；mtime 仅作为最终 tie-breaker。

`save-baseline` 写入时开发者自行指定路径；`compare-baseline` 读取调用方显式传入的
baseline 路径。`_find_latest_baseline()` 使用上述策略为未设置
`LIFE_INDEX_TIME_ANCHOR` 的 eval run 推断稳定时间锚点。

#### `compare_against_baseline()` diff 增量（M04 Pack C）

当使用 `compare-baseline` 时，`diff` 对象在保留原有字段（`metric_deltas`、
`regressions`、`new_failures`、`new_passes`、`recall_gap_changes`）的基础上，
新增以下内部比较节：

| 字段 | 类型 | 说明 |
|------|------|------|
| `diff.eval_comparison` | object | 基于 `EvalRun` 的 typed pass/fail 比较结果 |
| `diff.ir_run_comparison` | object | 基于 qrels/run 的 IR 指标比较结果 |
| `diff.companion_eval_deltas` | list[object] | aggregate / smart-aggregate / timeline 的 companion 比较增量 |

**`eval_comparison` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `baseline_commit` | str | baseline 的 git commit |
| `candidate_commit` | str | current 的 git commit |
| `baseline_anchor` | str | baseline 的锚定日期 |
| `candidate_anchor` | str | current 的锚定日期 |
| `total_shared_queries` | int | 两边共有的查询数 |
| `fixed_query_ids` | list[str] | 从失败变为修复的查询 ID |
| `regressed_query_ids` | list[str] | 从通过变为失败的查询 ID |
| `still_failing_ids` | list[str] | 两边均失败的查询 ID |
| `still_passing_ids` | list[str] | 两边均通过的查询 ID |
| `new_in_candidate` | list[str] | current 新增而 baseline 没有的查询 ID |
| `missing_from_candidate` | list[str] | baseline 有而 current 缺失的查询 ID |
| `failure_delta` | int | current 相对 baseline 的失败数变化（负值表示改善） |

**`ir_run_comparison` 字段**：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `metric_deltas` | list[object] | 每项含 `metric_name`、`baseline_value`、`candidate_value`、`delta`、`direction` |
| `per_query_deltas` | list[object] | 每项含 `query_id`、`status`，以及可选 `baseline_score`、`candidate_score`、`delta`、`metric_deltas` |
| `queries_compared` | int | 实际参与比较的查询数 |
| `queries_skipped_no_qrel` | int | 因缺少 qrel 而跳过的查询数 |

> **降级行为**：当 baseline 为 legacy 格式（不含 `ir_eval` 节）时，
> `ir_run_comparison` 不会崩溃，而是显式报告 `queries_skipped_no_qrel` 并继续。

**`companion_eval_deltas` 字段**：

`companion_eval_deltas` 是一个列表，每项对应一个 companion eval 节
（`aggregate_eval`、`smart_aggregate_eval`、`timeline_eval`），结构如下：

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `section` | str | 节名称 |
| `baseline_mode` | str \| null | baseline 的评估模式：`hard_gate` / `diagnostic` / `null` |
| `current_mode` | str \| null | current 的评估模式 |
| `passed_delta` | int | current 通过数 − baseline 通过数 |
| `failed_delta` | int | current 失败数 − baseline 失败数 |
| `pass_rate_delta` | float | current 通过率 − baseline 通过率 |
| `comparable` | bool | 两节是否可比较 |
| `reason` | str | 不可比较时的原因说明 |

> **隔离原则**：companion eval deltas 始终与搜索 MRR/Recall/P 指标分离，
> 不会合并到 `metric_deltas` 中。诊断模式与硬 gate 模式之间的结构差异会降级为
> 显式警告，不会导致崩溃。

## upgrade

### Endpoint

```bash
life-index upgrade --plan --json
life-index upgrade --apply --json
python -m tools upgrade --plan --json
python -m tools upgrade --apply --json
```

### Purpose

`upgrade` is a deterministic, read-only host-agent operations primitive. It
diagnoses whether the installed Life Index program is current or requires clean
replacement. It does not install, uninstall, fetch, pull, repair, deliver a
skill, modify an environment, touch user journals, or replace the developer
release workflow.

`--plan` reports installed package and bootstrap manifest versions, PyPI
release/yank status, optional checkout freshness plus a read-only remote probe,
health JSON parseability, sync-skill discovery status, `actions[]`, and
`recommended_next_step`.

`--apply` builds the same read-only plan. It never runs executable in-place
`git pull`, `git fetch`, `pip install --upgrade`, `pip install -e`, or
`sync-skill --install` operations.

### Replacement behavior

A known update or program inconsistency produces one human-required action:

```json
{
  "id": "reinstall_managed_environment",
  "description": "Leave the existing environment and checkout untouched; create a fresh dedicated install.",
  "side_effect": "write",
  "command": null,
  "reason": "Follow AGENT_ONBOARDING.md.",
  "safe_to_run": false,
  "requires_human": true
}
```

The host agent must follow `AGENT_ONBOARDING.md`, create a fresh dedicated
install, and leave shared/global Python environments plus existing developer-
or user-owned checkouts untouched. User data remains separate and must never be
deleted, moved, or overwritten.

Healthy/current apply returns a truthful successful no-op. Dirty, ahead,
diverged, unreachable, unknown, or otherwise human-risk states retain
fail-closed diagnostics and never authorize mutation.

### JSON contract

```json
{
  "success": false,
  "schema_version": "m36.upgrade.v0",
  "command": "upgrade",
  "mode": "apply",
  "error": {
    "code": "UPGRADE_REINSTALL_REQUIRED",
    "message": "The program environment must be replaced through the canonical onboarding path."
  },
  "data": {
    "installed": {
      "package_version": "1.5.1",
      "bootstrap_manifest_repo_version": "1.5.1",
      "install_type": "package|editable|unknown",
      "repo_path": null
    },
    "pypi": {
      "status": "ok|partial",
      "error": null,
      "latest_non_yanked": "1.5.2",
      "recommended_version": "1.5.2",
      "current_version_yanked": false,
      "current_yanked_reason": null
    },
    "git": null,
    "health": {},
    "sync_skill": {},
    "onboarding": "AGENT_ONBOARDING.md",
    "actions": [],
    "recommended_next_step": {},
    "partial": false,
    "reinstall_required": true,
    "applied_actions": []
  }
}
```

Every `actions[]` item contains:

| Field | Type | Description |
|---|---|---|
| `id` | string | Stable action id |
| `description` | string | Human-readable action summary |
| `side_effect` | string | `"read"` or `"write"` |
| `command` | string \| null | Displayable read command, or `null` when human replacement is required |
| `reason` | string | Why the action exists |
| `safe_to_run` | bool | Whether an automatic operation is allowed |
| `requires_human` | bool | Whether the host agent must stop and involve the user |

### Exit and error behavior

- Plan normally exits 0 with `success: true`, including partial advisory
  metadata.
- Reinstall-required apply exits 1 with
  `error.code = "UPGRADE_REINSTALL_REQUIRED"`,
  `data.reinstall_required = true`, and `data.applied_actions = []`.
- Healthy/current apply exits 0 with `success: true`,
  `data.reinstall_required = false`, and `data.applied_actions = []`.
- Existing human-risk states remain fail-closed. Common codes include
  `UPGRADE_DIRTY_WORKTREE`, `UPGRADE_GIT_REQUIRES_HUMAN`, and
  `UPGRADE_REQUIRES_HUMAN`.

### Freshness rules

Version equality is not sufficient for editable/source diagnostics. A checkout
behind its tracking ref, or a read-only remote probe that sees newer commits,
requires clean replacement. Dirty, ahead, and diverged states require human
review. Remote probe failure marks the report partial and freshness unknown.

PyPI metadata is advisory and non-fatal. Yanked releases are never recommended
as targets. Network failure does not authorize a write.

### schema_version Policy

`upgrade` retains top-level `schema_version = "m36.upgrade.v0"`. The
`reinstall_managed_environment.command` value is `null` and validates under
the current v0 output contract. Top-level envelope fields remain unchanged.
---

## bootstrap

### 端点

```bash
life-index bootstrap --json
python -m tools bootstrap --json
```

### 语义

`bootstrap` 是只读安装 / 数据状态检测命令，用于 Agent onboarding 前置判断。它不 clone、不 install、不 migrate、不 repair、不写入用户数据、不修改 `.venv`，也不删除任何 checkout。

`bootstrap` 会以有界、非致命、只读方式查询最新发布版本。网络不可用、超时或设置 `LIFE_INDEX_NO_NET=1` 时，`freshness` 返回 `"unknown"` 并继续使用本地检测。`install_in_sync` 仍只表示本机安装包版本是否与当前 checkout manifest 版本一致。

`journal_count` 使用共享 canonical journal-file 计数口径，只统计文件名匹配 `life-index_YYYY-MM-DD_NNN.md` 的日志文件；standard `health` 与 `migrate --dry-run` 使用同一口径。

### 参数

| 参数 | 必填 | 说明 |
|---|---:|---|
| `--json` | yes | 输出 JSON contract |
| `--data-dir <path>` | no | 覆盖 Life Index 数据目录；仅影响本次检测 |
| `--checkout-path <path>` | no | 要评估的本地 checkout 路径 |
| `--checkout-origin discovered\|host_managed\|user_designated` | no | `--checkout-path` 的来源；默认 `discovered` |

### checkout origin 规则

`safe_to_adopt: true` 只会在以下条件同时满足时出现：

1. checkout 含 `SKILL.md`、`pyproject.toml`、`bootstrap-manifest.json`;
2. 未发现强 development-directory 信号；
3. `--checkout-origin` 是 `host_managed` 或 `user_designated`。

随机发现的 checkout 即使结构完整，也返回 `verdict: "ambiguous"`，并通过 `needs_human` 要求 Agent 让用户或 host platform 明确安装目标。

### 返回值

```json
{
  "success": true,
  "schema_version": "m34.bootstrap.v0",
  "command": "bootstrap",
  "detected_state": {
    "has_user_data": true,
    "journal_count": 12,
    "data_dir": "<data-dir>",
    "installed_version": "1.3.0",
    "manifest_version": "1.3.0",
    "install_in_sync": true,
    "install_type": "editable",
    "freshness": "current",
    "latest_release": "1.3.0",
    "update_available": null,
    "update_reasons": [],
    "freshness_error": null,
    "suggested_refresh_step": null,
    "git_freshness": "current",
    "git_upstream": "origin/main",
    "git_behind_count": 0,
    "git_ahead_count": 0,
    "git_error": null,
    "migration_needed": 0,
    "migration_check_error": null,
    "checkout_assessment": null
  },
  "route": "upgrade",
  "route_reason": "Existing journal data detected in <data-dir>",
  "execution_policy": {
    "needs_human": "relay_items_and_stop",
    "safe_next_steps": "run_in_order_without_additions",
    "uncertain_or_failed_step": "stop_and_report_exact_output",
    "data_safety": "never_delete_or_overwrite_user_data",
    "default_recovery": "refresh_or_reinstall_code_only_then_rerun_bootstrap"
  },
  "needs_human": [],
  "safe_next_steps": [
    "life-index migrate --dry-run",
    "life-index index --rebuild",
    "life-index index-tree materialize --json",
    "life-index generate-index --all-months",
    "life-index sync-skill",
    "life-index health"
  ]
}
```

If `update_available` is set or `install_in_sync` is `false`, both
`suggested_refresh_step` and the first inserted `safe_next_steps` item are the
read-only canonical pointer `life-index upgrade --plan --json`, regardless of
whether `install_type` is `editable` or `package`. The returned upgrade plan
then points replacement cases to `AGENT_ONBOARDING.md`; bootstrap never exposes
an executable git, pip, or skill-install refresh command.

For editable/git checkouts, bootstrap uses local read commands plus
`git ls-remote` and never fetches or updates refs. It reports `git_freshness`,
`git_upstream`, `git_behind_count`, and `git_ahead_count`. Exact ahead/behind
counts are reported only when the remote tip matches the local tracking ref.
If they differ, freshness is `"unknown"`, counts are `null`, and `git_error`
routes the caller to `life-index upgrade --plan --json` rather than claiming a
stale tracking ref is current.

If release freshness cannot be checked, `freshness` is `"unknown"` and
`freshness_error` explains why. This is diagnostic only; bootstrap remains
read-only.

### route 值

| route | 说明 |
|---|---|
| `fresh_install` | 未发现既有 journal 数据 |
| `upgrade` | 已发现既有 journal 数据 |

### needs_human codes

| code | 说明 |
|---|---|
| `AMBIGUOUS_CHECKOUT` | checkout 结构完整但缺少 host/user 正向采纳授权 |
| `DEV_DIR_FOUND` | checkout 有 development-directory 强信号 |
| `INVALID_CHECKOUT` | checkout 缺少必要文件；保持原路径不动，在新空目标创建 dedicated install，后续 cleanup 须按 onboarding 证明 ownership |
| `INSTALL_REFRESH_UNKNOWN` | 需要刷新安装但 bootstrap 无法识别安装类型；Agent 应停止并转达 |
| `MIGRATION_CHECK_FAILED` | in-process migration scan 失败；不得当作无需迁移 |

---

## sync-skill

### Endpoint

```bash
life-index sync-skill [--json] [--host-skill-dir <path>] [--host-home <path>] [--install] [--uninstall] [--list] [--dry-run] [--source-root <path>]
```

### Purpose

- Synchronize the current `SKILL.md` and `references/` artifacts into an existing host agent skill directory.
- Preserve custom trigger phrases already present in the target `SKILL.md`.
- Write a `LAUNCHER.json` locator into the delivered skill directory so the host
  agent can find and call the exact `life-index` console command that performed
  the delivery (the full file contract is below).
- Report a missing or ambiguous host skill directory as a loud, non-fatal `skipped` diagnostic with `data.delivered=false`.
- Support explicit first delivery with `--install` when the caller provides a known host target.
- List and remove Life Index-managed host agent skill artifacts without touching user data.
- Surface playbook freshness (`playbook_status`) and `CHANGELOG.md` pointer so
  upgrade agents can distinguish code changes from unchanged playbook content.

### Behavior

- Bare `sync-skill` never creates or guesses a new host skill directory.
- The command does not read, write, move, or delete journal data.
- `--host-skill-dir` must resolve to the canonical Life Index skill leaf
  `<host-home>/skills/life-index`. With `--install`, if the provided path is
  the host `skills/` parent, the command normalizes it to
  `<host-home>/skills/life-index` and emits
  `HOST_SKILL_DIR_PARENT_NORMALIZED`.
- `--install --host-home <path>` creates and syncs
  `<host-home>/skills/life-index`.
- `--install --dry-run --host-home <path>` reports the planned install and any
  nested duplicate cleanup without creating, copying, or deleting files.
- During `--install`, if a prior broken install left managed Life Index
  artifacts at `<host-home>/skills/SKILL.md` and
  `<host-home>/skills/references/`, the command installs the canonical slot
  first, then removes only those parent-level artifacts and emits
  `HOST_SKILL_DIR_PARENT_STRAY_CLEANED`. If the parent artifacts contain
  non-Life Index content or cannot be proven managed, they are preserved and
  reported with `HOST_SKILL_DIR_PARENT_STRAY_PRESERVED`.
- If `--install` is run without `--host-skill-dir` or `--host-home`, the
  command may select a missing canonical slot only when a default host home has
  provably managed 1.4.2 parent-level Life Index artifacts to recover. It does
  not guess a new host target from unmanaged parent files.
- During `--install`, if the legacy double slot
  `<host-home>/skills/life-index/life-index` contains a managed Life Index
  skill tree, the command merges its custom triggers into the canonical
  `<host-home>/skills/life-index/SKILL.md` and removes the duplicate only after
  the canonical playbook is written. Symlinks, non-directories, missing
  `SKILL.md`, or trees with extra top-level files are reported in
  `data.dedupe.skipped` and are not removed.
- If `--install` is run without `--host-skill-dir` or `--host-home`, and the
  only discovery ambiguity is the canonical slot plus its managed nested
  duplicate (`skills/life-index` and `skills/life-index/life-index`), the
  command auto-selects the canonical slot, emits
  `HOST_SKILL_DIR_NESTED_DUPLICATE_AUTOCONVERGED`, and then applies the same
  safe dedupe behavior above.
- `--list` is read-only. It enumerates discovered Life Index skill directories
  under the documented host homes (`.codex`, `.agents`, `.hermes`, `.claude`)
  and matching host-home environment variables.
- `--uninstall --host-home <path>` removes only managed Life Index skill
  directories under that explicit host home: `<host-home>/skills/life-index`
  and one-level nested `<host-home>/skills/<category>/life-index` variants.
- `--uninstall --dry-run --host-home <path>` reports matching targets without
  deleting them.
- `--uninstall` without explicit `--host-home` is refused. The command never
  deletes the host home, parent `skills/` directory, source checkouts, pip
  packages, data directories, journals, or non-matching paths.
- If `--host-skill-dir` is omitted, the command checks the documented host skill
  directory environment and default locations, including flat
  `skills/life-index` and one-level nested `skills/<category>/life-index`
  layouts.
- If multiple unrelated host skill directories are found, or if the nested
  duplicate contains unmanaged top-level content, the command does not guess;
  it reports all matches and requires `--host-skill-dir`.
- `--source-root` defaults to the current installed checkout root, falling back
  to packaged wheel skill artifacts when no checkout root is present.

#### `LAUNCHER.json` contract

Every real delivery — `--install`, or a sync whose `data.delivered` is `true` —
writes `LAUNCHER.json` into the delivered skill directory:

```json
{
  "schema_version": 1,
  "launcher": "/abs/path/to/.venv/bin/life-index",
  "version": "1.6.2",
  "commit": "<full-40-char-git-commit-or-null>",
  "written_at": "2026-12-12T10:00:00+01:00"
}
```

- `launcher` is the absolute path of the `life-index` console command beside the
  interpreter that performed the delivery (`life-index.exe` on Windows). When
  that file does not exist, `launcher` is `null` and the delivery diagnostics
  contain `LAUNCHER_NOT_FOUND`; no other location is guessed and PATH is never
  searched.
- `version` is the package version. `commit` is the full git commit of the
  program checkout (local `git rev-parse HEAD` only; `null` outside a checkout
  or when unavailable). `written_at` is the local ISO 8601 write time.
- The file is written atomically (same-directory temp + replace) as UTF-8 with
  LF line endings and a trailing newline.
- Re-delivery does not rewrite the file when its content differs only in
  `written_at`, so repeated syncs keep the original write time.
- `--dry-run` never writes it; `--uninstall` removes it together with the whole
  managed skill directory. `SKILL.md` itself stays byte-identical to the
  repository copy; no path is ever filled into it.

### JSON contract

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "synced",
    "delivered": true,
    "target_dir": "<host-skill-dir>",
    "copied": [
      "SKILL.md",
      "references/GROUNDED_QUERY_PLAYBOOK.md",
      "references/WEATHER_FLOW.md",
      "LAUNCHER.json"
    ],
    "launcher": "<absolute-console-path-or-null>",
    "playbook_status": "updated",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "not_applicable",
      "nested_dir": null,
      "removed": [],
      "skipped": []
    },
    "diagnostics": []
  }
}
```

When `--install` creates the target skill directory, `data.status` is
`"installed"` and `data.delivered` is `true`:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "installed",
    "delivered": true,
    "target_dir": "<host-home>/skills/life-index",
    "copied": [
      "SKILL.md",
      "references/GROUNDED_QUERY_PLAYBOOK.md",
      "references/WEATHER_FLOW.md",
      "LAUNCHER.json"
    ],
    "launcher": "<absolute-console-path-or-null>",
    "playbook_status": "installed",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "not_applicable",
      "nested_dir": null,
      "removed": [],
      "skipped": []
    },
    "diagnostics": []
  }
}
```

When no `life-index` console command exists beside the interpreter that performs
the delivery, `data.launcher` is `null` and `data.diagnostics` contains
`LAUNCHER_NOT_FOUND`.

When `--install --dry-run` previews an install or nested cleanup, no files are
created, copied, or removed:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "dry_run",
    "delivered": false,
    "target_dir": "<host-home>/skills/life-index",
    "copied": [],
    "playbook_status": "would_install",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "would_remove",
      "nested_dir": "<host-home>/skills/life-index/life-index",
      "removed": [],
      "skipped": []
    },
    "diagnostics": []
  }
}
```

When `--install` auto-converges a managed nested duplicate discovered without
an explicit target, `data.target_dir` is the canonical single-level slot and
`data.diagnostics` records the convergence:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "synced",
    "delivered": true,
    "target_dir": "<host-home>/skills/life-index",
    "copied": [
      "SKILL.md",
      "references/GROUNDED_QUERY_PLAYBOOK.md",
      "references/WEATHER_FLOW.md",
      "LAUNCHER.json"
    ],
    "launcher": "<absolute-console-path-or-null>",
    "playbook_status": "updated",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "removed",
      "nested_dir": "<host-home>/skills/life-index/life-index",
      "removed": ["<host-home>/skills/life-index/life-index"],
      "skipped": []
    },
    "diagnostics": [
      {
        "code": "HOST_SKILL_DIR_NESTED_DUPLICATE_AUTOCONVERGED",
        "message": "Managed nested Life Index skill duplicate found; using canonical host skill directory <host-home>/skills/life-index and converging nested duplicate <host-home>/skills/life-index/life-index."
      }
    ]
  }
}
```

When no host skill directory is available:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "skipped",
    "delivered": false,
    "target_dir": null,
    "copied": [],
    "playbook_status": "not_delivered",
    "changelog": "CHANGELOG.md",
    "dedupe": {
      "status": "not_applicable",
      "nested_dir": null,
      "removed": [],
      "skipped": []
    },
    "diagnostics": [
      {
        "code": "HOST_SKILL_DIR_NOT_FOUND",
        "message": "No existing host skill directory was found; skill artifact sync was not delivered. Checked: <candidate-list>"
      }
    ]
  }
}
```

`success=true` with `data.delivered=false` means the command completed but the
host agent playbook was not updated. Onboarding and upgrade chains must surface
that diagnostic instead of treating it as a completed delivery.

Listing discovered agent skill artifacts:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "listed",
    "action": "list",
    "discovered": ["<host-home>/skills/life-index"],
    "removed": [],
    "skipped": [],
    "diagnostics": []
  }
}
```

Uninstalling managed agent skill artifacts:

```json
{
  "success": true,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "uninstalled",
    "action": "uninstall",
    "host_home": "<host-home>",
    "dry_run": false,
    "removed": ["<host-home>/skills/life-index"],
    "skipped": [],
    "diagnostics": []
  }
}
```

If no explicit host home is supplied for uninstall, the command fails closed:

```json
{
  "success": false,
  "schema_version": "m35.sync_skill.v0",
  "command": "sync-skill",
  "data": {
    "status": "refused",
    "action": "uninstall",
    "host_home": null,
    "dry_run": false,
    "removed": [],
    "skipped": [],
    "diagnostics": [
      {
        "code": "UNINSTALL_REQUIRES_HOST_HOME",
        "message": "--uninstall requires explicit --host-home; no data, clone, or package paths are inferred."
      }
    ]
  }
}
```

---

## Topic 分类定义

| Topic | 含义 | 示例场景 |
|-------|------|----------|
| `work` | 工作/职业 | 项目进展、会议、职业发展 |
| `learn` | 学习/成长 | 读书笔记、课程学习、技能提升 |
| `health` | 健康/身体 | 运动、饮食、体检、医疗 |
| `relation` | 关系/社交 | 家人、朋友、社交活动 |
| `think` | 思考/反思 | 人生感悟、决策思考、复盘 |
| `create` | 创作/产出 | 文章、代码、设计作品 |
| `life` | 生活/日常 | 日常琐事、娱乐、购物 |

---

## 配置文件

配置文件位置：`~/Documents/Life-Index/.life-index/config.yaml`

详见 [config.example.yaml](../../config.example.yaml)

### 当前与安装后个性化相关的配置说明

- 用户可在 `config.yaml` 中记录 `defaults.location`
- 安装完成后，agent 仅可在用户明确要求时写入该偏好
- 但是否被当前运行时写入链路自动消费，应以实际验证结果为准；Agent 不得在未验证时声称其已生效

### `digest.day_boundary`

**本键已退役（不再读取）。** 日界固定为自然日 `"00:00"`：一天从 `00:00` 墙钟开始，
没有任何时段仍算作前一天。`tools/lib/config.py` 的 `get_day_boundary()` 恒返回
`"00:00"`——配置里遗留的 `digest.day_boundary` 键（哪怕值非法）或整个 `digest`
段被忽略，digest 命令**绝不**再因它报 `E0003`。

仍然有效的校验只有两处，都用 `canonical_day_boundary()`：

- **已存 digest 自己的 `day_boundary`**（`HH:MM`）：每个 digest 命令都在**该值**
  下评估那一天——遗留 `"04:00"` digest 的 stale 判定、幂等重放、历史修订引用
  校验都按它自己的日界进行（三态契约见 `docs/ARCHITECTURE.md` 的
  *Day attribution and ordering*）；首写的新 digest 恒存 `"00:00"`，重写沿用
  既有存储值。
- **write 回传的 `snapshot.day_boundary`**（`HH:MM`）：形状非法以 `E0001` 拒绝；
  与写入实际用的日界不同以 `E0901`（`day_boundary_changed`）拒绝。

规则本身（日界如何移动归属日）在 `docs/ARCHITECTURE.md` 的 *Day attribution and
ordering* 一节。

---

## CLI version / bootstrap authority

### 端点

```bash
life-index --version
life-index version
```

### 用途

- 暴露当前已安装 package version
- 暴露程序所在检出的 git commit（与技能目录 `LAUNCHER.json` 的 `commit` 同源，可互相印证）
- 暴露当前 checkout 所携带的 `bootstrap-manifest.json`
- 供 onboarding / upgrade / repair 流程做 freshness gate 使用

### 返回值

```json
{
  "package_version": "<package-version-from-pyproject>",
  "commit": "<full-40-char-git-commit-or-null>",
  "bootstrap_manifest": {
    "repo_version": "<repo-version-from-bootstrap-manifest>",
    "onboarding_schema_version": "2.0",
    "manifest_schema": 1,
    "requires_checkout_sync": true,
    "target_ref": "main",
    "release_channel": "stable",
    "required_authority_docs": [
      "bootstrap-manifest.json",
      "CHARTER.md",
      "AGENT_ONBOARDING.md",
      "SKILL.md",
      "docs/API.md",
      "docs/ARCHITECTURE.md",
      "docs/ENTITY_GRAPH.md",
      "docs/VERSIONING.md",
      "tools/lib/AGENTS.md",
      "README.md"
    ],
    "skill_artifacts": [
      "SKILL.md",
      "references/"
    ]
  }
}
```

### 说明

- `package_version` mirrors `pyproject.toml` `[project].version`
- `commit` comes from a local `git rev-parse HEAD` in the program checkout
  (bounded timeout, no network); wheel installs or other non-checkouts report
  `null`
- `bootstrap_manifest.repo_version` mirrors `bootstrap-manifest.json`
- Formal releases require those two values to match
- `life-index health` 会在 `data.upgrade_freshness` 暴露会话可见的本地
  freshness 信号（installed/manifest mismatch、checkout vs upstream ref）。
- `life-index --version` 仍用于 authority/version 校验；`bootstrap --json`
  仍是安装、升级、repair route 的权威状态机。
- onboarding agent 不得用 `health` 替代 `bootstrap --json` / manifest
  freshness gate；health 信号只用于提醒宿主 agent 先刷新代码/playbook。

---

## Web runtime freshness fields

### `/api/health`

- `status`
- `version`
- `bootstrap_manifest`
- `runtime`

### `/api/runtime`

- `package_version`
- `bootstrap_manifest`
- `user_data_dir`
- `journals_dir`
- `life_index_data_dir_override`
- `readonly_simulation`

### 说明

- `/api/health` 与 `/api/runtime` 现在都可用于 Web onboarding / acceptance 时确认运行实例对应的 package version 与 bootstrap authority

---
