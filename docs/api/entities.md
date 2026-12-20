# Life Index API — 实体图谱

[← 返回 API 总目录](../API.md)

## entity

<!-- M16-CONTRACT: entity -->

### M16 Public JSON Contract: entity

#### JSON Shape / Top-Level Fields

`entity` has multiple subcommand shapes. All share a common envelope pattern but with known deviations:

**Standard envelope** (used by `build --from-batch`, `audit --json`, `maintain --normalize`, `maintain --delete`, `maintain --add-relationship`, `--audit`, `--stats`, `--check`, `--review`, `--list`, `--propose`, `--apply-batch`):

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the subcommand succeeded |
| `schema_version` | string | yes | `"v1.1.1"` — top-level output schema版本（取代 `m16.entity.v0`） |
| `provenance` | object | yes | Provenance envelope；详见 [v1.1.1 Observability Contract](../API.md#v111-observability-contract) |
| `data` | object\|array | yes | Subcommand-specific result payload |
| `error` | null\|string | yes | `null` on success; string on some error paths |

**action deviations** (`--unmerge`, `--review --action ...`; flat envelope, no `data` wrapper):

| Field | Type | Description |
|-------|------|-------------|
| `success` | bool | Whether the action succeeded |
| `action` | string | `"merge_as_alias"`, `"add_relationship"`, `"unmerge"`, etc. |
| `source_id` | string | Source entity ID when applicable |
| `target_id` | string | Target entity ID when applicable |
| `transferred_names` | array | Names/aliases transferred from source to target for merge |

**`--resolve` envelope:**

| Field | Type | Description |
|-------|------|-------------|
| `success` | bool | Whether resolution succeeded |
| `data` | object\|null | Resolved entity or null |
| `error` | null\|string | `null` on success; plain string (e.g., `"Entity not found"`) on failure |

#### Field Semantics

- `success`: subcommand execution success.
- `data`: subcommand-specific payload. Shape varies by subcommand (see per-subcommand examples below).
- `error`: on most subcommands, `null` for success. Known deviations:
  - `--resolve` returns a plain string error message on failure (not a structured error object).
  - `--unmerge` and `--review --action ...` return flat action objects without `data` wrapper.
- `--audit` data contains: `audit_date`, `total_entities`, `issues[]`, `summary{}`, and neutral `facts{}`.
- `build --from-journals --preview --json` previews journal-frontmatter seed candidates without mutating `entity_graph.yaml`; `data` contains `preview`, `source`, `new_entities`, `added[]`, `skipped_existing[]`, and `skipped_low_frequency[]`.
- `build --from-batch FILE --preview/--apply --json` delegates to `--apply-batch` and preserves its `data` shape: `preview`, `new_entities`, `new_relationships`, `conflicts`, `duplicates_skipped`, and `conflict_items`.
- `profile --id ENTITY_ID --json` and `profile --name NAME --json` assemble a confirmed entity profile from `entity_graph.yaml` plus the FTS index; `data` contains `identity`, `relationships`, `mentions`, `evidence`, `stats` (computed over the full deduplicated FTS match set before the 20-item display cap, with `mentions_shown`/`mentions_truncated`/`mentions_omitted`), and for `is_self: true` entities a live runtime-derived `user_profile` signpost (`{rel_path, exists, hint}`). Candidate entities fail closed and point to `entity --review`.
- `audit --json` data is a read-only workflow facade containing `workflow: "audit"`, `traffic_light`, `pending_count`, `structural_issue_count`, `quality_issue_count`, `duplicate_count`, `next_step{}`, and `components{check,audit,stats}`.
- `maintain --normalize --preview/--apply --backup --json` data contains `workflow: "maintain.normalize"`, `preview`, `applied`, `summary{entity_count,change_count,review_question_count}`, `changes[]`, `review_questions[]`, and `backup_path`.
- `maintain --delete --id ENTITY_ID --preview/--apply --backup --json` data contains `workflow: "maintain.delete"`, `preview`, `applied`, `backup_path`, `deleted_id`, `deleted_name`, and `cleaned_refs[]`.
- `maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --preview/--apply --json` data contains `workflow: "maintain.add_relationship"`, `preview`, `applied`, `source_id`, `source_name`, `target_id`, `target_name`, `relation`, `input_relation`, `operation`, and `changed`. Applies only to confirmed source and target entities. It writes `source: user,status: confirmed,evidence: []`; existing candidate edges are promoted instead of duplicated.
- `--stats` data contains: `total_entities`, `by_type{}`, `total_aliases`, `total_relationships`, `top_referenced[]`, `top_cooccurrence[]`.
- `--check` data contains: `total_entities`, `issues[]`, `summary{}`.

#### Error Behavior / Error Codes

**Known deviations**: `entity` error handling is inconsistent across subcommands.

- Most read subcommands (`--audit`, `--stats`, `--check`, `--review`) use the standard `{success, data, error}` envelope with `error: null` on success.
- `--unmerge` and `--review --action ...` return a **flat shape** without a `data` wrapper — this is a documented deviation from the standard envelope.
- `--resolve` returns `error` as a **plain string** (e.g., `"Entity not found"`) instead of a structured error object with `code`/`message`/`recovery_strategy`.
- Parser errors (missing required flags) raise `SystemExit` with a plain text message, not a JSON error envelope.
- Runtime alignment to the unified error format is deferred to a post-M16 milestone.

#### schema_version Policy

`entity` emits a top-level `schema_version` field set to `"v1.1.1"`. Subcommand output shapes are stable; new fields in `data` objects may be added without a version bump. A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
python -m tools.entity [options]
python -m tools.entity build --from-journals --preview --json
python -m tools.entity build --from-batch batch.yaml --preview --json
python -m tools.entity build --from-batch batch.yaml --apply --json
python -m tools.entity profile --id ENTITY_ID --json
python -m tools.entity profile --name NAME --json
python -m tools.entity audit --json
python -m tools.entity maintain --normalize --preview --json
python -m tools.entity maintain --normalize --apply --backup --json
python -m tools.entity maintain --delete --id ENTITY_ID --preview --json
python -m tools.entity maintain --delete --id ENTITY_ID --apply --backup --json
python -m tools.entity maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --preview --json
python -m tools.entity maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --apply --json
python -m tools.entity --set-self --id ENTITY_ID --json
python -m tools.entity --unset-self --json
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `build --from-journals --preview --json` | subcommand | ❌ | - | 预览 journal frontmatter 冷启动候选，零写入 |
| `build --from-batch FILE --preview --json` | subcommand | ❌ | - | 预览用户确认批量实体/关系导入，零写入 |
| `build --from-batch FILE --apply --json` | subcommand | ❌ | - | 应用用户确认批量实体/关系导入；委托 `--apply-batch` |
| `profile --id ENTITY_ID --json` | subcommand | ❌ | - | 装配 confirmed 实体档案，按稳定 ID 选择 |
| `profile --name NAME --json` | subcommand | ❌ | - | 装配 confirmed 实体档案；名称必须唯一，否则 fail-closed 返回候选 |
| `audit --json` | subcommand | ❌ | - | 聚合 `--check` / `--audit` / `--stats` 的只读健康 facade |
| `maintain --normalize --preview --json` | subcommand | ❌ | - | 预览旧实体类型到 `type` + `attributes.kind` 的迁移计划，零写入 |
| `maintain --normalize --apply --backup --json` | subcommand | ❌ | - | 应用 deterministic normalize plan；必须创建 `entity_graph.yaml.backup_*` |
| `maintain --delete --id ENTITY_ID --preview --json` | subcommand | ❌ | - | 预览实体删除影响，零写入 |
| `maintain --delete --id ENTITY_ID --apply --backup --json` | subcommand | ❌ | - | 删除实体并清理引用；必须创建 `entity_graph.yaml.backup_*` |
| `--list` | flag | ❌ | false | 列出实体图谱中的所有实体 |
| `--type` | string | ❌ | - | 按当前类型过滤（`actor`, `artifact`, `place`, `project`, `event`, `concept`） |
| `--add` | string | ❌ | - | 添加新实体（JSON 格式） |
| `--resolve` | string | ❌ | - | 解析实体名称歧义 |
| `--audit` | flag | ❌ | false | 执行实体质量审计 |
| `--stats` | flag | ❌ | false | 输出图谱统计 |
| `--check` | flag | ❌ | false | 执行图谱完整性检查 |
| `--review` | flag | ❌ | false | 打开 Review Hub（风险优先审订队列） |
| `--unmerge` | flag | ❌ | false | 按 merge 墓碑复原实体（需 `--id` 和 `--target-id`） |
| `--propose` | string | ❌ | - | 宿主 agent 提交实体/关系假设（JSON），只写 `status=candidate` |
| `--apply-batch` | string | ❌ | - | 应用用户确认后的 JSON/YAML 批量实体/关系文件 |
| `--set-self` | flag | ❌ | false | 将 `--id` 指定的 confirmed 实体设为唯一 self 锚点；显式用户判决写路径 |
| `--unset-self` | flag | ❌ | false | 撤销当前 self 锚点，不删除实体 |
| `--preview` | flag | ❌ | false | 仅预览影响，不修改图谱（配合 `maintain --delete` / `maintain --add-relationship` / `--apply-batch` / `--review --action preview`） |
| `--id` | string | 条件必填 | - | 源实体 ID |
| `--target-id` | string | 条件必填 | - | 目标实体 ID（用于 merge） |
| `--relation` | string | 条件必填 | - | `maintain --add-relationship` 或 `--review --action add_relationship` 的关系类型 |
| `--add-alias` | string | ❌ | - | 为实体添加别名（需 `--id`） |
| `--action` | enum | ❌ | - | `merge_as_alias` / `add_relationship` / `confirm_candidate` / `reject_candidate` / `keep_separate` / `undo_keep_separate` / `skip` / `preview` |
| `--export` | enum | ❌ | - | 导出格式：`csv` / `xlsx`（配合 `--review`） |
| `--import` | string | ❌ | - | 从文件导入审订结果（配合 `--review`） |
| `--output` | string | ❌ | - | 指定输出文件路径（配合 `--review --export`） |

#### Retired top-level primitives

Owner decision on 2026-07-05: Life Index has no historical install base that
depends on these top-level flags, so the compatibility-demotion plan was
replaced by a clean cutover. Calls return `ENTITY_PRIMITIVE_REMOVED` with a
replacement command.

| Retired flag | Replacement |
|---|---|
| `--seed` | `entity build --from-journals --preview --json`, then user-authorized batch/review apply |
| `--update` | `entity --add-alias ALIAS --id ENTITY_ID` |
| `--merge` | `entity --review --action preview`, then `entity --review --action merge_as_alias` |
| `--delete` | `entity maintain --delete --id ENTITY_ID --preview --json`, then `entity maintain --delete --id ENTITY_ID --apply --backup --json` |

### 主要操作模式

#### `entity profile`

只读装配 confirmed 实体档案，用于回答“关于某人/某项目/某实体”的问题时先取
结构化上下文，再按 `mentions` 指针下钻日志。输入可用稳定 ID，或唯一名称/alias。
名称歧义时不会猜测；candidate 实体不会生成 confirmed profile。

```bash
life-index entity profile --id actor-alice --json
life-index entity profile --name Alice --json
```

若需要给宿主 agent 一个可直接阅读的持久档案目录，运行：

```bash
life-index generate-index --entities --json
```

该命令将 `entity profile` 的 confirmed-only 装配结果确定性渲染到
`Entities/index.md` 和 `Entities/<entity_id>.md`，并在根 `INDEX.md` 加入口。
这些文件是派生视图；编辑它们不会回流到 `entity_graph.yaml`。

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.x",
    "generated_at": "2026-07-06T10:00:00+00:00",
    "generator": "entity",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "data": {
    "identity": {
      "entity_id": "actor-alice",
      "primary_name": "Alice",
      "aliases": ["Ally"],
      "type": "actor",
      "kind": "human",
      "status": "confirmed",
      "is_self": true
    },
    "relationships": [
      {
        "target": "actor-bob",
        "target_name": "Bob",
        "target_aliases": [],
        "relation": "friend_of",
        "source": "user",
        "created_at": "2026-07-01T00:00:00+00:00",
        "status": "confirmed",
        "evidence": ["Journals/2026/03/life-index_2026-03-15_001.md"]
      }
    ],
    "mentions": [
      {
        "rel_path": "Journals/2026/03/life-index_2026-03-15_001.md",
        "date": "2026-03-15",
        "title": "Primary Mention"
      }
    ],
    "evidence": ["Journals/2026/03/life-index_2026-03-15_001.md"],
    "stats": {
      "first_mention": "2026-03-15",
      "latest_mention": "2026-03-15",
      "mention_count": 1,
      "relationship_count": 1,
      "mentions_shown": 1,
      "mentions_truncated": false,
      "mentions_omitted": 0
    },
    "user_profile": {
      "rel_path": "user_profile.md",
      "exists": false,
      "hint": "如需了解用户的个人画像与长期背景，可运行 life-index user-profile show --view session（文件：user_profile.md）。"
    }
  },
  "error": null
}
```

`mentions` scans the full FTS match set for the entity primary name and aliases
without a 200-entry truncation cap, computes `stats` (`mention_count`,
`first_mention`, `latest_mention`, `mentions_shown`, `mentions_truncated`,
`mentions_omitted`) over all deduplicated matches, and slices `mentions` to at
most 20 newest-first journal pointers for display. `user_profile` is included
only when `identity.is_self` is `true` (runtime-derived, zero L1 storage).
`relationships` includes confirmed outgoing edges whose target entity is also
confirmed (with `target_aliases` projecting the target entity's confirmed alias
list); candidate entities or candidate edges are excluded.

#### `entity audit --json`

聚合结构检查、质量审计与统计信息，给宿主 agent 一个低认知负担的只读健康入口：

```bash
life-index entity audit --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "workflow": "audit",
    "traffic_light": "yellow",
    "pending_count": 1,
    "structural_issue_count": 0,
    "quality_issue_count": 1,
    "duplicate_count": 0,
    "next_step": {
      "command": "life-index entity --review",
      "reason": "pending entity review items"
    },
    "components": {
      "check": {"total_entities": 2, "issues": [], "summary": {}},
      "audit": {"audit_date": "2026-07-05", "summary": {}, "issues": [], "facts": {}},
      "stats": {"total_entities": 2, "by_type": {"actor": 2}}
    },
    "component_errors": {}
  },
  "error": null
}
```

`traffic_light` is `green` when no pending or structural item needs attention,
`yellow` when there are pending review/quality items, and `red` when structural
or duplicate confirmed-entity issues require review. If the graph is malformed,
the facade still returns a red payload from `--check`; failing subcomponents are
reported in `component_errors` instead of crashing.

#### `entity build --from-batch`

用户已确认的结构化实体/关系批量录入 workflow facade。该入口复用
`entity --apply-batch` 原语；返回 shape 与 `--apply-batch` 保持一致。

```bash
life-index entity build --from-batch batch.yaml --preview --json
life-index entity build --from-batch batch.yaml --apply --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "preview": true,
    "new_entities": 2,
    "new_relationships": 1,
    "conflicts": 0,
    "duplicates_skipped": 0,
    "conflict_items": []
  },
  "error": null
}
```

`--preview` is read-only. `--apply` writes the same confirmed graph changes as
`entity --apply-batch FILE`. Exactly one of `--preview` or `--apply` is required.
Name conflicts are not merged automatically; they are routed into the review
queue by the underlying batch primitive.

#### `entity build --from-journals`

从 journal frontmatter 生成冷启动候选计划。该 facade 当前只支持
`--preview`，用于替代旧的直接冷启动写盘入口。

```bash
life-index entity build --from-journals --preview --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "preview": true,
    "source": "journals",
    "new_entities": 3,
    "added": [
      {"id": "seed_actor_alice", "primary_name": "Alice", "type": "actor", "attributes": {"kind": "human"}, "frequency": 2}
    ],
    "skipped_existing": [],
    "skipped_low_frequency": []
  },
  "error": null
}
```

`--preview` is read-only. `--apply` is intentionally unsupported for
`--from-journals`; confirmed graph writes still require user judgment through
batch authorization, review actions, or explicit advanced primitives.

#### `entity maintain --normalize`

预览或应用实体类型归一化计划。该 facade 用于从旧的
旧 `person` 图谱迁移到稳定 L1 `type` + 开放 `attributes.kind`。
普通图谱加载会对 `type: person` fail-closed 并指向本命令；该 facade 的
专用 loader 会容忍旧类型以便生成迁移计划。它不重建图谱、不改 entity ID；关系、
alias、证据、source/status/created_at、merge tombstone 与
`not_duplicate_of` 记录必须保留。

```bash
life-index entity maintain --normalize --preview --json
life-index entity maintain --normalize --apply --backup --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "workflow": "maintain.normalize",
    "preview": true,
    "applied": false,
    "summary": {
      "entity_count": 4,
      "change_count": 3,
      "review_question_count": 0
    },
    "changes": [
      {
        "entity_id": "person-alice",
        "primary_name": "Alice",
        "from": {"type": "person", "kind": null},
        "to": {"type": "actor", "kind": "human"},
        "reason": "person entity maps to actor/human"
      }
    ],
    "review_questions": [],
    "backup_path": null
  },
  "error": null
}
```

`--preview` is read-only. `--apply` requires `--backup`; the backup is written
next to `entity_graph.yaml` as `entity_graph.yaml.backup_*` before the atomic
replacement. Ambiguous mappings are reported in `review_questions` instead of
being rewritten.

#### `entity --audit`

执行实体质量审计：

```bash
life-index entity --audit --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "audit_date": "2026-04-09",
    "total_entities": 42,
    "issues": [
      {
        "type": "possible_duplicate",
        "severity": "high",
        "entities": ["Morgan A", "Morgan"],
        "entity_ids": ["p001", "p002"],
        "entity_refs": [
          {"entity_id": "p001", "primary_name": "Morgan A"},
          {"entity_id": "p002", "primary_name": "Morgan"}
        ],
        "confidence": 0.9,
        "evidence": "alias overlap: ...",
        "suggested_action": "merge"
      },
      {
        "type": "candidate_entity",
        "severity": "low",
        "entity_id": "p003",
        "entity_ids": ["p003"],
        "entity_refs": [{"entity_id": "p003", "primary_name": "Morgan"}],
        "primary_name": "Morgan",
        "message": "Candidate entity 'Morgan' awaits human review",
        "why": "human review required before confirmation: repeated unknown person mention",
        "evidence_paths": ["Journals/2026/07/life-index_2026-07-02_001.md"],
        "suggested_action": "review"
      }
    ],
    "summary": {"high": 1, "medium": 0, "low": 1},
    "facts": {
      "zero_journal_reference_entities": [
        {"entity_id": "p004", "primary_name": "Alice"}
      ]
    },
    "fact_annotations": {
      "zero_journal_reference_entities": {
        "classification": "neutral_fact",
        "is_issue": false,
        "message": "Zero journal references are neutral facts for observability, not an issue and not an action recommendation."
      }
    }
  },
  "workflow_hint": {
    "workflow": "audit",
    "preferred_command": "life-index entity audit --json",
    "reason": "Use the audit workflow facade for graph health; --audit is a low-level quality component."
  },
  "error": null
}
```

`zero_journal_reference_entities` is a neutral fact for observability. A
`source=user,status=confirmed` entity or relationship with `evidence=[]` is
healthy and is not an action recommendation. Questions enter review as
`candidate_entity` or `candidate_relationship` with `suggested_action: "review"`.
Pairs marked with `not_duplicate_of[]` by `keep_separate` are user judgments
and are not reported again as `possible_duplicate` unless that mark is undone.

#### `entity --stats`

输出图谱统计：

```bash
life-index entity --stats
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "total_entities": 42,
    "by_type": {"person": 15, "place": 8, "concept": 19},
    "total_aliases": 23,
    "total_relationships": 56,
    "top_referenced": [
      {"entity_id": "p001", "primary_name": "Alice", "incoming_count": 12}
    ],
    "top_cooccurrence": [
      {
        "entities": [
          {"entity_id": "p001", "primary_name": "Alice"},
          {"entity_id": "p002", "primary_name": "Bob"}
        ],
        "cooccurrence": 5
      }
    ]
  },
  "error": null
}
```

#### `entity --check`

执行图谱完整性检查：

```bash
life-index entity --check
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "total_entities": 42,
    "issues": [
      {
        "type": "dangling_relationship",
        "severity": "high",
        "entity_id": "p001",
        "target": "p999",
        "relation": "friend",
        "description": "Entity p001 references non-existent target p999"
      },
      {
        "type": "duplicate_lookup",
        "severity": "medium",
        "name": "小明",
        "entity_ids": ["p001", "p002"],
        "description": "Name '小明' resolves to multiple entities: ['p001', 'p002']"
      }
    ],
    "summary": {
      "dangling_relationships": 1,
      "duplicate_lookups": 1,
      "schema_issues": 0
    }
  },
  "error": null
}
```

#### `entity --review`

打开 Review Hub，返回风险优先审订队列：

```bash
life-index entity --review
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "queue": [
      {
        "item_id": "review-1",
        "risk_level": "high",
        "category": "possible_duplicate",
        "description": "alias overlap: ...",
        "action_choices": [
          {
            "action": "merge_as_alias",
            "source_id": "p001",
            "target_id": "p002",
            "relation": null,
            "evidence": [],
            "preview_required": true,
            "label": "Same",
            "description": "Preview merging the source entity into the target entity as aliases."
          },
          {
            "action": "keep_separate",
            "source_id": "p001",
            "target_id": "p002",
            "relation": null,
            "evidence": [],
            "preview_required": true,
            "label": "Different",
            "description": "Persist a user-confirmed non-duplicate decision."
          },
          {
            "action": "skip",
            "source_id": "p001",
            "target_id": "p002",
            "relation": null,
            "evidence": [],
            "preview_required": false,
            "label": "Not-sure",
            "description": "Leave the item unchanged for later review."
          }
        ],
        "action_names": ["merge_as_alias", "keep_separate", "skip"],
        "source_id": "p001",
        "target_id": "p002",
        "entity_ids": ["p001", "p002"],
        "why": "alias overlap: ...",
        "evidence": [],
        "suggested_action": "merge"
      }
    ],
    "total": 1
  },
  "error": null
}
```

Queue items include `why`, `evidence`, and structured `action_choices`.
Each action choice is the GUI/host-agent payload: `action`, `source_id`,
`target_id`, `relation`, `evidence`, and `preview_required`. `action_names`
is a compatibility summary only; consumers that preview/apply should use the
structured `action_choices[]` payload.

Preview a specific review action with the queue item id and action payload:

```bash
life-index entity --review --action preview --review-action merge_as_alias --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action preview --review-action keep_separate --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action preview --review-action add_relationship --id review-2 --source-id p001 --target-id p002 --relation friend_of --json
```

Apply only after user judgment:

```bash
life-index entity --review --action merge_as_alias --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action keep_separate --id review-1 --source-id p001 --target-id p002 --json
life-index entity --review --action confirm_candidate --id review-3 --source-id person-morgan --json
life-index entity --review --action reject_candidate --id review-3 --source-id person-morgan --json
life-index entity --review --action confirm_candidate --id review-4 --source-id person-alice --target-id person-bob --relation friend_of --json
life-index entity --review --action undo_keep_separate --id review-5 --source-id person-alan --target-id person-alen --json
```

For backwards compatibility, older calls that pass the source entity through
`--id` without `--source-id` still work. New GUI and host-agent integrations
should treat `--id` as the review item id and pass `--source-id` explicitly.

Confirming an entity candidate changes it to `status: confirmed`; confirming a
relationship candidate changes that edge to `status: confirmed`. Rejecting
removes only the candidate entity or edge. `keep_separate` writes symmetric
`not_duplicate_of[]` records with `source: user` and `created_at` so audit
respects the user's non-duplicate decision. `undo_keep_separate` removes that
mark and lets future audit runs report the pair again if it still matches a
duplicate heuristic.

#### `entity --propose`

Host agents can persist a hypothesis as a candidate. This is the agent lane of
the candidate pool and never writes confirmed graph state:

```bash
life-index entity --propose '{"kind":"entity","id":"actor-morgan","entity_type":"actor","primary_name":"Morgan","attributes":{"kind":"human"},"reason":"Host agent saw repeated evidence.","evidence":["Journals/2026/07/life-index_2026-07-02_001.md"]}'
life-index entity --propose '{"kind":"relationship","source_id":"person-alice","target_id":"person-bob","relation":"friend_of","reason":"Host agent hypothesis.","evidence":["Journals/2026/07/life-index_2026-07-03_001.md"]}'
```

Candidates are persisted with `source: agent,status: candidate` and appear in
`entity --review`; the candidate-pool principles are owned by
[`docs/ENTITY_GRAPH.md`](../ENTITY_GRAPH.md) §9.

The deterministic write lane also promotes repeated unknown
actor/place/project frontmatter values into `source: seed,status: candidate`
after `LIFE_INDEX_ENTITY_CANDIDATE_THRESHOLD` occurrences (default `2`).

#### `entity --apply-batch`

Applies a user-confirmed JSON/YAML batch file with entities and relationships.
Run preview first, then apply:

```bash
life-index entity --apply-batch batch.json --preview
life-index entity --apply-batch batch.json
```

Input shape:

```json
{
  "entities": [
    {"id": "person-alice", "type": "actor", "primary_name": "Alice", "aliases": [], "attributes": {"kind": "human"}},
    {"id": "person-bob", "type": "actor", "primary_name": "Bob", "aliases": [], "attributes": {"kind": "human"}}
  ],
  "relationships": [
    {"source": "person-alice", "target": "person-bob", "relation": "friend_of"}
  ]
}
```

Preview/apply data reports `new_entities`, `new_relationships`, `conflicts`,
and `duplicates_skipped`. Clean batch assertions write
`source: user,status: confirmed,evidence: []`. Name conflicts are never merged
automatically; they become `status: candidate` review items while clean rows
still apply. Invalid batches fail atomically without changing the graph. Reusing
the same batch is idempotent.

#### `entity --review --action merge_as_alias`

用户确认两实体是同一对象后，通过 review action 合并。合并前应先 preview：

```bash
life-index entity --review --action preview --id p001 --target-id p002
life-index entity --review --action merge_as_alias --id p001 --target-id p002
```

返回：

```json
{
  "success": true,
  "action": "merge_as_alias",
  "source_id": "p001",
  "target_id": "p002",
  "transferred_names": ["旧名字", "别名A"]
}
```

合并是可逆的：目标实体保存完整合并墓碑，`entity --unmerge` 依墓碑复原并移除合并产生的
alias / 转移关系；墓碑内容与可逆合并规则由 [`docs/ENTITY_GRAPH.md`](../ENTITY_GRAPH.md) §6.4 独占定义。

#### `entity --unmerge`

按 merge 墓碑恢复被吸收实体，并移除合并产生的 alias / 转移关系：

```bash
life-index entity --unmerge --id p001 --target-id p002
```

返回：

```json
{
  "success": true,
  "action": "unmerge",
  "restored_id": "p001",
  "target_id": "p002"
}
```

#### `entity maintain --add-relationship`

用户口头或书面确认一条自由关系事实后，使用 maintain 关系原语两段式写入 confirmed 边：

```bash
life-index entity maintain --add-relationship --id actor-alice --target-id actor-bob --relation friend_of --preview --json
life-index entity maintain --add-relationship --id actor-alice --target-id actor-bob --relation friend_of --apply --json
```

返回（标准 envelope）：

```json
{
  "success": true,
  "data": {
    "workflow": "maintain.add_relationship",
    "preview": false,
    "applied": true,
    "source_id": "actor-alice",
    "source_name": "Alice",
    "target_id": "actor-bob",
    "target_name": "Bob",
    "relation": "friend_of",
    "input_relation": "friend_of",
    "operation": "add",
    "changed": true
  },
  "error": null
}
```

规则：

- `--preview` 只读，不修改 `entity_graph.yaml`。
- `--apply` 写入 `source: user,status: confirmed,created_at,evidence: []`。
- 已存在同一 `(source_id,target_id,relation)` confirmed 边时幂等，不重复写入。
- 已存在同一 candidate 边时提升为 `source: user,status: confirmed`，保留并去重既有 `evidence`。
- source/target 必须存在且是 confirmed 实体；candidate 实体 fail-closed 并指向 `entity --review`。
- `relation` 必须在受控关系词表内（词表与暂缓关系由 [`docs/ENTITY_GRAPH.md`](../ENTITY_GRAPH.md) §4.1 独占定义）。已知别名会归一到 canonical relation；未知关系不落盘。

#### `entity --review --action add_relationship`

Review 队列中已有关系候选时，Agent 可用 review action 写入 confirmed 边；工具只执行确定性写入，不判断关系真伪。用户直接确认的自由关系事实应使用 `entity maintain --add-relationship`：

```bash
life-index entity --review --action preview --id p001 --target-id p002 --relation friend_of
life-index entity --review --action add_relationship --id p001 --target-id p002 --relation friend_of
```

写入的边会带 `source: review`、`status: confirmed`、`created_at` 和 `evidence` 字段。

#### `entity maintain --delete`

删除实体必须通过 maintain facade，两段式执行：先 preview，用户确认后 apply，
并强制创建 `entity_graph.yaml.backup_*`。

```bash
life-index entity maintain --delete --id p003 --preview --json
life-index entity maintain --delete --id p003 --apply --backup --json
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "data": {
    "workflow": "maintain.delete",
    "preview": true,
    "applied": false,
    "backup_path": null,
    "deleted_id": "p003",
    "deleted_name": "Old Contact A",
    "cleaned_refs": [
      {"entity_id": "p001", "primary_name": "Alice", "relation": "colleague"}
    ]
  },
  "error": null
}
```

#### `entity --candidate-edges`

生成候选关系边报告（只读，零生产图谱写入）。扫描 journal 中的 `people` co-occurrence、`related_entries`、wikilinks `[[X]]` 与正文共现，输出去重后的候选边 JSON。

```bash
life-index entity --candidate-edges --output=json
```

返回：

```json
{
  "success": true,
  "schema_version": "v1.1.1",
  "provenance": {"...": "v1.1.1 provenance envelope（字段见「v1.1.1 Observability Contract」）"},
  "candidates": [
    {
      "type": "people_cooccurrence",
      "source": "Alice",
      "target": "Bob",
      "evidence_paths": ["2026/05/life-index_2026-05-10_001.md"],
      "confidence": 0.2,
      "suggested_action": "review-required-low-confidence"
    }
  ],
  "total": 1,
  "error": null
}
```

**Candidate 字段说明**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | string | 提取器类型：`people_cooccurrence` / `related_entry` / `wikilink` / `body_cooccurrence` |
| `source` | string | 源节点名称 |
| `target` | string | 目标节点名称 |
| `evidence_paths` | array | 支撑该候选的 journal 相对路径列表（至少 1 条） |
| `confidence` | float | 置信度 0.0–1.0，基于 evidence 数量线性计算 |
| `suggested_action` | string | 建议操作：`auto-confirm-recommended`（≥3 evidence）、`review-recommended`（2 evidence）、`review-required-low-confidence`（<2 evidence） |

**行为约束**：
- **只读**：不创建、修改或删除 `entity_graph.yaml` 或任何 journal 文件
- **确定性**：不调用 LLM，纯本地确定性扫描
- **路径隐私**：`evidence_paths` 均为相对路径，使用 `/` 分隔符

### Agent 使用约束

- `--check` 应在 `--audit` 之前运行，作为快速健康检查
- `--audit` 结果中的 `suggested_action` 仅为建议，最终合并/删除决策需用户确认

生产写入确认铁律、冷启动 preview-first、删除回滚等操作与治理规则由
[`docs/ENTITY_GRAPH.md`](../ENTITY_GRAPH.md)（§6 生产写入规则、§10 回滚策略）独占定义；
本文档只拥有 CLI 参数、返回值与错误码。

---

## entity-graph-eval

> **Graph ablation evaluation.** Runs search across effective
> Entity Graph on/off combinations with legacy semantic/hybrid slots retained as
> no-op compatibility fields. Default path is fully deterministic —
> zero LLM calls. Output schema version: `gbrain-ablation.v1`.

### 端点

```bash
life-index entity-graph-eval --queries <fixture.json> [--output stdout|<path>] [--data-dir <dir>]
python -m tools.eval.ablation --queries <fixture.json> [--output stdout|<path>] [--data-dir <dir>]
```

### 参数

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| queries | path | (required) | JSON fixture path with ablation queries |
| output | string | `stdout` | `stdout` or a file path for JSON output |
| data-dir | path | — | Override data directory (sets `LIFE_INDEX_DATA_DIR`) |

### 返回值

```json
{
  "success": true,
  "schema_version": "gbrain-ablation.v1",
  "query_count": 25,
  "combinations": [
    {
      "entity_graph": false,
      "semantic": false,
      "hybrid": false,
      "precision_at_5": 0.12,
      "recall_at_5": 0.08,
      "mrr_at_5": 0.15,
      "query_count": 25
    }
  ]
}
```

**Output contains 4 effective entries** — one for each Entity Graph on/off
combination and legacy semantic/hybrid compatibility slots:

| Flag | Values | Effect |
|------|--------|--------|
| `entity_graph` | true/false | Entity Graph alias expansion on/off |
| `semantic` | true/false | Deprecated no-op; retained for historical comparison shape |
| `hybrid` | true/false | Deprecated no-op; retained for historical comparison shape |

### LLM 边界

- Default path: **zero LLM calls**. All search uses FTS keyword + deterministic ranking.
- `semantic=true` combinations are deprecated no-ops. They do not use `sentence-transformers`, do not download models, and make no API call.
- No `anthropic`, `openai`, or `llm_client` imports in the module.

### Fixture format

The queries fixture is a JSON array of objects:

```json
[
  {
    "id": "AQ01",
    "query": "search terms",
    "category": "entity_expansion",
    "expected_relevant_ids": ["life-index_2026-03-04_002.md"]
  }
]
```

---
