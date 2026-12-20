# Entity Maintenance Playbook

This is the compact host-agent path for Entity Graph maintenance. It assumes
the CLI is deterministic and the host agent does the reading, grouping, and
user interview. Suggestions are free; confirmed graph writes still require
user judgment（写入必须有人判）.

## Start Every Maintenance Task

1. Run `life-index health --json`.
2. If `data.upgrade_freshness.suggested_refresh_step` is present, run its
   read-only `life-index upgrade --plan --json` pointer and follow the returned
   onboarding guidance before reading graph signals or changing data.
3. Read `data.entity_maintenance.traffic_light`, `pending_count`, and
   `next_step.command`.

For repository-clone 运维纪律, follow `SKILL.md`; do not duplicate friction
logs or other notes into the product checkout.

Stop when the light is green and `pending_count` is zero. On a yellow or red
light, continue with `life-index entity audit --json` and the sections below.

## When Entity Work Triggers

- The user asks to 整理人物 / 谁是谁 / 检查实体.
- A journal write surfaces new entity candidates.
- `life-index entity audit --json` or `life-index health --json` reports a
  yellow/red entity-maintenance light.
- Cadence: a weekly one-minute `life-index entity audit --json` check; a
  monthly ten-minute interview of at most five groups; normalize or delete
  only with a preview first and explicit user approval.

## Answer With Profiles (实体档案回报)

For "about this person/project/entity" questions, resolve the entity first
with `life-index entity profile --id ENTITY_ID --json` (preferred) or
`life-index entity profile --name NAME --json`; when `--name` matches several
entities the command fails closed with `ENTITY_PROFILE_AMBIGUOUS_NAME` — rerun
with `--id`. Then read `<data>/Entities/<entity_id>.md` first. Follow the
profile's `mentions` pointers into journals; if the profile is missing or
insufficient, run
`life-index generate-index --entities --id ENTITY_ID --json` (or the full
`life-index generate-index --entities --json`) to generate it, then continue with
`search`. When search expands aliases or relationships, use the
`entity_expansion` attribution block to explain why a result matched. Profiles
are derived reading material; never write them back into `entity_graph.yaml`.

## Audit

Use `life-index entity audit --json` for the full read-only facade. Read
`traffic_light`, `pending_count`, `structural_issue_count`, and
`next_step.command`. Treat `zero_journal_reference_entities` as neutral facts,
not problems. If the audit returns a `next_step.command`, follow that command
instead of inventing a parallel repair path.

## Review (筛 → 荐 → 问 → 写)

Three-way separation of duties: the CLI only runs deterministic JSON
primitives; the agent reads evidence, buckets candidates, and proposes
reasoned recommendations; the user is the sole authority for confirmed-state
graph writes. When human judgment is needed:

1. Run `life-index entity --review`.
2. 按 `evidence` 指针读原文 before judging each queue item, and keep the
   selected `action_choices[]` payload (`action`, `source_id`, `target_id`,
   `relation`, `evidence`, `preview_required`).
3. 把候选按人物分桶：很确定 same / 很确定 different / 拿不准 / 低价值可缓；
   group at most five items per round by person, place, project, or artifact.
4. 给带理由建议，而不是复述队列；ask the user Same / Different / Not-sure,
   and accept 批量授权（如"你确定的那批照办"）.
5. Preview before writing:
   `life-index entity --review --action preview --review-action merge_as_alias --id REVIEW_ITEM_ID --source-id SOURCE_ID --target-id TARGET_ID --json`.
6. Apply only after user confirmation:
   `life-index entity --review --action merge_as_alias --id REVIEW_ITEM_ID --source-id SOURCE_ID --target-id TARGET_ID --json`.

When the user says two similar names are distinct, preview `keep_separate`
first, then persist the human judgment:
`life-index entity --review --action keep_separate --id REVIEW_ITEM_ID --source-id SOURCE_ID --target-id TARGET_ID --json`.
If that call was wrong, undo it:
`life-index entity --review --action undo_keep_separate --id REVIEW_ITEM_ID --source-id SOURCE_ID --target-id TARGET_ID --json`.

A user-confirmed candidate is confirmed with:
`life-index entity --review --action confirm_candidate --id REVIEW_ITEM_ID --source-id ENTITY_ID --json`
(add `--target-id TARGET_ID --relation RELATION` when the candidate carries a
relationship). Give an entity a known alias with:
`life-index entity --add-alias ALIAS --id ENTITY_ID`.
A mistaken merge is undone with:
`life-index entity --unmerge --id MERGED_ID --target-id TARGET_ID`.

When the user states or corrects a relationship fact
（用户口述/纠正人物关系事实时），主动复述并提议写入图谱；建议自由，写入仍必须
有人判。After confirmation, preview and apply:

```bash
life-index entity maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --preview --json
life-index entity maintain --add-relationship --id SOURCE_ID --target-id TARGET_ID --relation RELATION --apply --json
```

Use
`life-index entity --review --action preview --review-action add_relationship --id REVIEW_ITEM_ID --source-id SOURCE_ID --target-id TARGET_ID --relation RELATION --json`
and
`life-index entity --review --action add_relationship --id REVIEW_ITEM_ID --source-id SOURCE_ID --target-id TARGET_ID --relation RELATION --json`
only for a relationship item that came from the review queue. Pass the queue
`REVIEW_ITEM_ID` through `--id` and the payload entity through `--source-id`.
Do not wait for the user to ask why the graph was not updated.

**`--relation` 合法值随版本演进，绝不凭记忆硬编码关系清单**（canonical 集合已含
`caregiver_of`、`neighbor_of`、`employed_by` 等，别名会自动归一到 canonical 值）：
写前先运行 `life-index entity maintain --help`，它的帮助文本动态列出全部当前
canonical `--relation` 值——以该清单为准。

## Update Attributes (属性修订)

User-stated attribute facts (address, contact details, notes) go through the
deterministic primitive — never through direct file edits:

1. Preview:
   `life-index entity maintain --update-attributes --id ENTITY_ID --attributes '{"street": "...", "notes": "..."}' --remove-attributes old_key --preview --json`
   (`--attributes` takes an inline JSON object or `@file.json`;
   `--remove-attributes` repeats per key or accepts comma-separated keys;
   either one alone is enough.)
2. Restate the diff to the user, then apply after confirmation:
   `life-index entity maintain --update-attributes --id ENTITY_ID --attributes '{...}' --apply --backup --json`
   (`--preview` never mutates `entity_graph.yaml`; `--backup` is optional for
   this operation but recommended.)
3. The self-anchor keys (`self`, `self_source`, `self_created_at`) are refused —
   they belong to `life-index entity --set-self` / `life-index entity --unset-self`,
   not to this primitive.

### Queue-external observations (队列外观察义务)

While writing journals or reading evidence, a new name or relationship clue is
worth one light sentence to the user, or a silent candidate-pool proposal:
`life-index entity --propose '{"kind":"entity","primary_name":"...","entity_type":"actor","reason":"..."}'`.
Candidates never affect confirmed retrieval; they wait for the next interview
round.

## Normalize

When the audit or health output points to schema normalization:

1. Preview with `life-index entity maintain --normalize --preview --json`.
2. Explain the planned type/kind changes and any review questions.
3. Apply only after user approval:
   `life-index entity maintain --normalize --apply --backup --json`.

## Delete

Deletion is a maintenance operation, not a direct primitive:

1. Preview with `life-index entity maintain --delete --id ENTITY_ID --preview --json`.
2. Confirm with the user that the entity and affected relationships are correct.
3. Apply with backup:
   `life-index entity maintain --delete --id ENTITY_ID --apply --backup --json`.

## Cold Start (冷启动录入)

For existing journals, use
`life-index entity build --from-journals --preview --json`, read the candidate
evidence, then interview the user before any confirmed write. When the user
dictates family members or relationships, ask for identities and direction
first, and ask 哪个实体是你本人 (which entity represents the user). After the
user confirms each item, create `source=user,status=confirmed` entities with
`life-index entity --add '{"id":"actor-alice","type":"actor","primary_name":"Alice"}'`,
write the user-confirmed relationship
edges with the `--preview` / `--apply` form of `life-index entity maintain --add-relationship`,
then set the self anchor with `life-index entity --set-self --id ENTITY_ID --json`
and run `life-index entity --check`. `evidence=[]` is a healthy state for
user-confirmed facts. If the user later revokes that anchor, run
`life-index entity --unset-self --json`.

## Build Or Batch Import (批量录入)

Do not demand a fixed template: the user may hand you an Excel/CSV/Markdown
table, a paragraph, or photo transcriptions. Restate the parsed structure and
obtain batch authorization, convert the material to a JSON or YAML batch file
(carrying `entities: [{id, type, primary_name, aliases?, attributes?}]` and
optional `relationships: [{source, target, relation}]`), then run:

1. `life-index entity build --from-batch FILE --preview --json`
2. `life-index entity build --from-batch FILE --apply --json`
3. `life-index entity --check`

Name conflicts go to review. Do not auto-merge them.

## Table / Direct-Edit Channel (表格/直编通道)

For users who prefer tables:
`life-index entity --review --export csv --output review.csv` (or
`--export xlsx`), let the user fill the decision column, then
`life-index entity --review --import review.csv`. Direct editing of
`entity_graph.yaml` is **user-only** (human operators): the host agent must
NEVER edit `entity_graph.yaml` directly and must always use CLI primitives.
Human operators who edit it directly must run `life-index entity --check`
afterwards, and can sanity-check retrieval with
`life-index smart-search --query "..."`.

## Red Lines

- Tools do not contain LLM reasoning or interactive TUI behavior.
- Candidate items are suggestions; confirmed items are user judgments; graph
  writes go only through CLI primitives（写入必须有人判）.
- No zero-human-judgment automatic merge; high-confidence candidates still
  queue or wait for batch authorization.
- Use CLI primitives for writes; do not edit graph data silently.
