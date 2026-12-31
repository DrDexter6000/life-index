# Life Index API — 检索与导航

[← 返回 API 总目录](../API.md)

## search_journals

<!-- M16-CONTRACT: search -->

### M16 Public JSON Contract: search

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the search executed successfully |
| `schema_version` | string | yes | `"v1.1.1"` — top-level output schema version (replaces `m16.search.v0`) |
| `provenance` | object | yes | Provenance envelope；详见 [v1.1.1 Observability Contract](../API.md#v111-observability-contract) |
| `diagnostics` | object | no | 仅 `--explain` 时出现；详见 [v1.1.1 Observability Contract](../API.md#v111-observability-contract) |
| `overview` | object | on success | What the search found as a whole; always the first field after `success`, see *Overview* below |
| `query_params` | object | yes | Echo of all input parameters |
| `merged_results` | array | yes | Unified result list across all levels |
| `l1_results` | array | yes | Level-1 (index-only) results |
| `l2_results` | array | yes | Entries of this page found by the metadata layer (with `--level 2`: the page itself) |
| `l3_results` | array | yes | Entries of this page found by the full-text layer. Totals are in `overview` |
| `semantic_results` | array | yes | Semantic pipeline results (empty if unavailable) |
| `entity_hints` | array | yes | Entity graph match hints for the query |
| `entity_expansion` | object | yes | Attribution block for deterministic Entity Graph query expansion: `{applied, expansions}` |
| `total_found` | int | yes | Number of results in this response (after `--limit` applied) |
| `total_matches` | int | yes | Total results matched (complete candidate set before truncation); always present, includes zero. `total_matches >= total_found` always holds. |
| `total_available` | int | yes | Total results available (may exceed page); alias for `total_matches` (backward compatibility) |
| `has_more` | bool | yes | Whether more results exist beyond current page |
| `retrieval_coverage` | object | yes | `retrieval_coverage.v1` authority for retrieval completeness; see `retrieval_coverage` Authority below |
| `display_summary` | string | yes | Human-readable "Showing X of Y results" summary |
| `semantic_available` | bool | yes | Legacy compatibility field; current value is `false` because in-tool semantic/vector search is disabled |
| `performance` | object | yes | Timing breakdown (`total_time_ms`, etc.) |
| `warnings` | array | yes | Non-fatal warnings |
| `index_status` | object | yes | Index freshness or pending-writes observability |
| `search_plan` | object\|null | yes | Structured query understanding |
| `ambiguity` | object | yes | Ambiguity signal report |
| `hints` | array | yes | Invocation-time hints (≤5) |
| `semantic_policy` | string | no | Deprecated compatibility echo for accepted `--semantic-policy` input |
| `semantic_fallback_used` | bool | no | Deprecated compatibility field; current value is `false` |
| `semantic_effective_policy` | string | no | `"deprecated_noop"` when legacy semantic flags were requested, otherwise `"off"` |
| `entity_graph_status` | object | no | Entity graph resolution status |

#### Field Semantics

- `success`: retrieval execution success, not "Agent has answered the user". Empty results (`E0303`) are still `success: true`.
- `merged_results`: primary result list consumers should use; items have `path`, `rel_path`, `title`, `kind`, `display_label`, `date`, `rrf_score`, and `attachment_count` (`int | null`; `null` only if the file could not be read). `title` is exactly what the file says (empty for an untitled fragment); show `display_label` then (rule: `docs/ARCHITECTURE.md`, *条目标签规则*) and read `kind` (e.g. `"fragment"`). `attachment_count` counts unique local archive attachment references declared across frontmatter `attachments` and the original body (notes stripped, external URIs such as `http:`/`https:`/`data:` excluded, bare directory mentions excluded, zero disk presence check; may exceed `len(frontmatter.attachments)` when legacy inline body links exist). `snippet` is a passage of the original text holding the most different query words, marked with `<mark>`. Metadata filters (`people`, `mood`, `location`, `weather`, `topic`, `project`, `tags`, `--entry-kind journal|fragment`, and `--has-attachments`) build an immutable L0 candidate set applied strictly as AND intersection across L1/L2/L3 (including `--no-index` and temporal queries) before pagination (`total_matches`/`has_more`/`limit`/`offset`). Within a single multi-value filter (`--people`, `--entry-kind`, etc.), repeated or comma-separated values use OR semantics; `--people` uses the shared `FacetCanonicalizer` (Entity Graph alias canonicalization with ambiguous-alias protection) across both SQL prefilter and Python matching so counts match `index-tree discover`. `--entry-kind` accepts only `journal` and/or `fragment` (valid even without `--query`/`--date`) and rejects `digest` or unknown values with `E0001` (`CHARTER.md §1.10` C3; use `life-index digest list` for paginated digest browsing). `--has-attachments` (MCP `has_attachments: true | null`; `false` is rejected with `E0001` / `INVALID_PARAMETERS` to protect recall-first semantics) returns only entries with `attachment_count > 0` and supports filter-only enumeration without `--query` (honoring `retrieval_coverage.v1` with no 100-item cap). A file with a notes region adds `matched_in` (`"original"`/`"note"`/`"both"`); `"note"` means the matching words are an annotation, not the user's own words. No notes region → no field; the snippet text is unchanged. Results are capped by `--limit` (default 20) at the presentation layer. The retrieval core always returns the complete ranked candidate set; use `--limit 0` to bypass truncation.
- **What a plain query finds**: every entry that contains any word of the query, or any two neighbouring Chinese characters of it, in its body, title, abstract, tags, topic, project, people, mood, or location. Matching works on characters, so how a sentence is cut into words never hides an entry. More words only improve the order; they never exclude an entry. A query consisting only of stop words is searched as typed. Letter case, full and half width, and accents make no difference. A query of symbols only (an emoji) is looked up in the files themselves. The command adds no synonyms and corrects no spelling; confirmed Entity Graph names are added next to the words as typed. Upper-case `AND` / `OR` / `NOT` make a query an expression that is applied exactly: neighbouring words mean `AND`, `AND NOT` means `NOT`, `NOT` excludes whole words only, and a quoted part is searched as one phrase (punctuation and spaces inside it make no difference: `"备份恢复"` also finds `备份/恢复`). A `NOT` with nothing before it, or more than 50 nested parentheses, is refused with `E0001`. With `--also`, the other wordings stand beside the expression, so its `NOT` does not apply to them.
- **Order**: entries that contain more of the query come first (`match_level`), then BM25 relevance with title, tags and names weighted above the body; equal entries come newest first. When the question names a time ("去年夏天"), entries of that time rank higher; nothing outside it is hidden. When the question is one calendar day and nothing else ("12月21日", "2026/12/21"), that day's entries come before all others. Use list order or `search_rank`; do not re-sort by `final_score`.
- `time_parsed`: the time recognised in the question, with `"applied_as": "ranking"`. Only `--date-from` / `--date-to` / `--year` / `--month` filter, by the date in the entry itself, not by its folder or file name.
- `merged_results[].match_level` (also in `--compact`): how much of a query of several words the entry contains. `literal` = the whole query, ignoring whitespace and punctuation; `all_terms` = every word that is not a stop word, not necessarily adjacent; `partial` = only some. It never removes a result. The field is absent for one-word queries and for queries with operators or quotes.
- `merged_results[].confidence`: a label derived from `match_level`: `high` when the entry contains everything asked for, `medium` for at least half of the words, `low` below that or when the entry matched only by its metadata.
- `merged_results[].search_rank`: 1-based position in the full ranked list, before `--limit` / `--offset`.
- `total_matches`: complete candidate set size before presentation-layer truncation. Invariant: `total_matches >= total_found` always holds. Per CHARTER §1.11, the retrieval/ranking layer must not silently hard-cap results.
- `retrieval_coverage` (`retrieval_coverage.v1`): single authority for retrieval completeness. `total_found` / `total_matches` / `total_available` / `has_more` are **projections** of it (`total_matches`/`total_available` = `observed_total`; `total_found` = `returned`; `has_more` = `next_offset is not None`). Full shape, complete/partial rules, the `partial_reasons` / `limits_applied` vocabulary, and the high-cardinality fail-closed behavior are documented in **`retrieval_coverage` Authority** below.
- `display_summary`: human-readable count such as "Showing 5 of 56 results" or "Showing all 20 results" (when `--limit 0` or no truncation applied).
- `query_params`: exact echo of all CLI inputs, including defaults filled in.
- `entity_expansion`: caller-facing attribution for Entity Graph query expansion. `applied` is true when at least one expansion was applied; `expansions[]` entries contain `from`, `to`, `via`, `entity_id`, and `primary_name`. S1 emits `via: "alias"`; relation attribution uses the same shape when relation-aware expansion is enabled. This field is a hint, not a gate, and is block-level attribution rather than per-result attribution.
- `performance.total_time_ms`: wall-clock time of the in-process retrieval pipeline, in milliseconds — from the search entry point to the finished response envelope. It is not the whole-process wall clock: interpreter start-up, module import and tokenizer (jieba) loading happen before the entry point and are not included. It also excludes post-retrieval presentation of the CLI process (e.g. the `events` block).
- `index_status`: two mutually exclusive paths — `freshness` (no pending writes) or `pending_before_search`/`auto_updated`/`pending_consumed` (writes in queue).
- `search_plan.intent_type`: `recall` / `count` / `compare` / `summarize` / `unknown`.
- `ambiguity.has_ambiguity`: signal only; Agent decides final interpretation.

#### Error Behavior / Error Codes

Errors use the structured unified format: `{success: false, error: {code, message, details, recovery_strategy}}`.

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E0300 | Index does not exist | continue |
| E0301 | Search failed | fail |
| E0302 | Query is empty | ask_user |
| E0303 | No results | continue_empty |

Note: `E0303` / empty results indicate successful execution with no matches; callers must not treat this as a search failure.

#### SLO / Performance Expectation

- **p95 latency ≤ 500ms** for a warm keyword-only `search` on archives with up to
  10,000 fragments. Reference measurement (synthetic fragments, one rare word,
  five runs): 10,000 fragments — pipeline median 359ms, max 386ms, whole-process
  wall clock median 1.35s. The same query on 100,000 fragments: pipeline median
  3.7s, whole-process wall clock median 5.9s.
- What dominates the pipeline is the per-fragment freshness check, not the result
  set: every search reconciles the FTS index and the metadata cache against the
  archive's `(mtime, size)` signatures (one stat-only directory walk each; see
  `docs/ARCHITECTURE.md`, *Metadata cache freshness* / *FTS index freshness*).
  The L2 metadata layer materialises only rows its SQL pre-filter admits — for a
  query-only search on a 100,000-fragment archive, none of them. A bigger archive
  therefore grows with those walks (and with answer size), not with the metadata
  cache row count.
- SLO is a monitoring target, not a unit-test gate.

#### schema_version Policy

`search` emits a top-level `schema_version` field set to `"v1.1.1"`. Schema versioning remains additive-only in sub-structures:
- `evidence_pack.schema_version = "1.0.0"` (when `--include-evidence` used on smart-search, which internally calls search).
- Top-level field names and types are stable; new fields may be added without a version bump.
- A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
python -m tools.search_journals [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| query | string | ❌ | - | 搜索的问题或词，按用户原话 |
| --also | string | ❌ | - | 同一问题的另一种说法（同义词、口语、别名、另一种语言；可重复）。与 `query` 一次搜完，只增加结果：排序仍以原话为准，条目的 `matched_wordings` 列出它完整答上的说法。仅 `--level 3` 使用 |
| topic | string | ❌ | - | 按主题过滤：匹配条目自身 frontmatter 的 `topic` 字段（不读 `by-topic/` 派生页）；没有任何条目携带该 topic 时返回零结果 |
| project | string | ❌ | - | 按项目过滤：匹配条目自身 frontmatter 的 `project` 字段（不读派生页） |
| tags | string | ❌ | - | 按标签过滤（逗号分隔；匹配条目自身 frontmatter 的 `tags` 字段，不读派生页） |
| date_from | string | ❌ | - | 起始日期 (YYYY-MM-DD) |
| date_to | string | ❌ | - | 结束日期 (YYYY-MM-DD) |
| location | string | ❌ | - | 按地点过滤 |
| weather | string | ❌ | - | 按天气过滤 |
| mood | string | ❌ | - | 按心情过滤（逗号分隔） |
| people | string | ❌ | - | 按人物过滤（逗号分隔） |
| level | int | ❌ | 3 | 搜索层级: 1=索引, 2=元数据, 3=全文；`--level 1` 首先匹配 **live fragments**（按 frontmatter 的 `topic`/`project`/`tags`），仍存在 `by-topic/` 派生页时仅补充磁盘上不存在对应现役文件的兼容指针——写入侧已不再更新这些派生页，live fragments 永远是唯一保证新鲜的一层 |
| --no-index | flag | ❌ | false | 禁用 FTS 索引（默认启用 FTS） |
| --semantic | flag | ❌ | false | Deprecated compatibility no-op；接受但行为等同关键词 + Entity Graph |
| --no-semantic | flag | ❌ | false | Deprecated compatibility no-op；接受但行为等同关键词 + Entity Graph |
| --semantic-policy | enum | ❌ | fallback | Deprecated compatibility no-op；`fallback` / `hybrid` 均不触发向量检索 |
| --semantic-weight | float | ❌ | 1.0 | Deprecated compatibility no-op；不影响排序 |
| --fts-weight | float | ❌ | 1.0 | Deprecated compatibility no-op；不影响排序 |
| --limit | int | ❌ | 20 | 返回结果数量限制（默认 20）；传入 0 时返回全量结果（跳过呈现层截断） |
| --offset | int | ❌ | 0 | 结果偏移量（分页起始位置） |
| --read-top | int | ❌ | 0 | 读取前 N 条结果的完整正文（默认 0 不读取）；`full_content` 是**原文**，`notes` / `notes_malformed` 与 `journal get` 相同 |
| --explain | flag | ❌ | false | 输出搜索评分详情与 `diagnostics` 诊断块 |
| --diagnose | flag | ❌ | false | 输出最近搜索行为诊断摘要并退出 |
| --diagnose-days | int | ❌ | 7 | 诊断回看天数 |
| --enable-source-tier | flag | ❌ | false | 启用 source-tier 排名加权。开启后，搜索结果会按文档 frontmatter 丰富度（topic/people/tags/related_entries）进行额外加权；默认关闭以保持行为不变 |
| year | int | ❌ | - | L0 预过滤：限定年份（如 2026），先缩小候选集再进入搜索管道 |
| month | int | ❌ | - | L0 预过滤：限定月份（需配合 --year） |

### 返回值

```json
{
  "success": true,
  "query_params": {
    "query": "重构",
    "level": 3,
    "semantic": true
  },
  "merged_results": [
    {
      "path": "C:/Users/.../Documents/Life-Index/Journals/2026/03/life-index_2026-03-06_001.md",
      "rel_path": "Journals/2026/03/life-index_2026-03-06_001.md",
      "title": "搜索功能重构",
      "date": "2026-03-06",
      "rrf_score": 0.85
    }
  ],
  "entity_hints": [
    {
      "matched_term": "示例别名",
      "entity_id": "EXAMPLE-PERSON-001",
      "primary_name": "示例人物",
      "entity_type": "actor",
      "expansion_terms": ["示例人物", "示例别名"],
      "reason": "alias_match"
    }
  ],
  "entity_expansion": {
    "applied": true,
    "expansions": [
      {
        "from": "Ally",
        "to": ["Alice"],
        "via": "alias",
        "entity_id": "actor-alice",
        "primary_name": "Alice"
      }
    ]
  },
  "total_found": 5,
  "total_matches": 56,
  "total_available": 56,
  "has_more": true,
  "display_summary": "Showing 5 of 56 results",
  "semantic_available": false,
  "semantic_effective_policy": "deprecated_noop",
  "warnings": ["--semantic is deprecated and ignored; using keyword + Entity Graph search."],
  "performance": {"total_time_ms": 45}
}
```

### Overview (`overview`)

A page shows a few entries while thousands may match. Every successful `search`
(CLI, `--compact`, MCP) and `smart-search` response therefore opens with
`overview`, ahead of any result, so a caller whose host cuts a long output still
learns how many entries match and how to get the rest.

| Field | Meaning |
|---|---|
| `total_matches` | All matching entries |
| `returned`, `offset` | The part on this page |
| `next_offset` | Offset of the next page of the same search; `null` when nothing follows |
| `hint` | The same in one sentence, including what lies outside the filters or could not be searched |
| `result_set` | Name of this exact ranked list. A different value on a later page means entries were added or moved in between: start again from the first page |
| `outside_filters` | Entries that match the words but were excluded by the given filters. Present only when filters were given and the index answered; otherwise `hint` says that they were not counted |
| `by_match_level` | Entries per `match_level`; `other` counts entries found only by their metadata |
| `by_wording` | With `also`: how many entries answer the question, and each other wording, in full. Absent, like `by_match_level`, when the query has operators or quotes |
| `by_year` | Entries per year |

The counts in `by_match_level` and `by_year` add up to `total_matches`. `partial`
entries contain only some of the words, so the number of entries that contain
everything asked for is `literal` + `all_terms`. Completeness is still decided by
`retrieval_coverage`; `overview` takes its totals from it.

### `retrieval_coverage` Authority (`retrieval_coverage.v1`)

`retrieval_coverage` is the single authority for retrieval completeness; the legacy `total_found` / `total_matches` / `total_available` / `has_more` fields are projections derived from it so they cannot drift (`total_matches`/`total_available` = `observed_total`; `total_found` = `returned`; `has_more` = `next_offset is not None`). `aggregate` (projected at `evidence_pack.retrieval_coverage`) and `index-tree` `discover`/`navigate` responses also carry a `retrieval_coverage.v1` object projected under this same authority vocabulary.

Shape:

```json
{
  "schema_version": "retrieval_coverage.v1",
  "status": "complete | partial",
  "observed_total": "<int, post-threshold admitted-set size>",
  "returned": "<int, items in THIS response window>",
  "next_offset": "<int | null>",
  "partial_reasons": ["unread_page", "threshold_excluded", "source_cap", "index_not_fresh", "query_too_long"],
  "limits_applied": ["fts_threshold:<n>", "query_terms_dropped:<n>", "result_limit:<n>", "l2_source_cap:<n>"]
}
```

- `status` is `"complete"` **iff** this single response carries the whole admitted set with no remainder: `returned == observed_total`, `next_offset` is null, and both `partial_reasons` and `limits_applied` are empty. A `partial` status **always** carries ≥1 entry in `partial_reasons` (there is no "partial without a reason"); each reason explains one honest defect. The `partial_reasons` vocabulary is closed and every entry has a real emission path; reasons without a reachable emission path were removed rather than advertised.
- `unread_page` is recorded whenever this response window does NOT carry the whole admitted set (`returned < observed_total`) — including a nonzero-offset final page where `next_offset` is already null. `next_offset` / `has_more` signal **only** whether the same deterministic query can mechanically continue to a next page; they do not imply completeness, and `next_offset` is emitted only when it strictly advances past the current offset (an empty window never yields `next_offset=0` or a cursor equal to the offset). (The tool holds no snapshot/cursor between pages; if the corpus changes between requests, each page recomputes against the current `observed_total` and stays honest — it never fabricates `complete`.)
- `index_not_fresh` is recorded when the index is not current at retrieval time: the search preflight's post-repair signature verdict is `false` (`index_status.signature_current: false`, even with `auto_updated: true` — a path whose read fails keeps the index not-current however often the repair retries), or no signature verdict exists and a stale/failed update is reported (`index_stale:` / `index_update_failed:` / `pending_index_update_failed:`).
- `result_limit:<n>` is recorded in `limits_applied` only when the presentation `limit` truly bound the result window (`offset + limit < observed_total`); a final page whose shortfall comes from the `offset` alone records no `result_limit`, and a `limit` that excluded nothing records nothing. `query_too_long` with `query_terms_dropped:<n>` is recorded when a very long query (a pasted page) holds more distinct terms than one search looks for; entries containing only the dropped terms may be missing. `l2_source_cap:<n>` (from the existing `l2_total_available` field, which preserves the upstream source total even when an L0 candidate filter narrows the returned window) is recorded only when the L2 metadata source was actually capped (`l2_truncated=true`).
- Default token-match relevance threshold is `0`: neither the FTS layer nor the merge/ranking layer drops low-relevance token-matches via a dynamic threshold. An explicit nonzero threshold marks `partial` with `threshold_excluded` + `fts_threshold:<n>` **only when it actually excludes ≥1 candidate**; a configured threshold that excludes 0 does not mark partial. `min_relevance=0` is the intentional Phase 1 recall-first default: search passes an explicit zero token-match threshold and thereby bypasses the legacy high-frequency dynamic threshold; this is by design, not an omission.
- Level 1/2 responses build `retrieval_coverage` from the level's own complete result array (`l1_results` / `l2_results`; `merged_results` stays empty). The presentation layer paginates that array — not the empty `merged_results` — and scopes `returned`/`offset`/`next_offset` to the page window, with the legacy totals projected from the coverage authority.
- **High-cardinality protection**: if the admitted candidate set exceeds the safety bound (`FTS_MAX_RETRIEVAL_BOUND`), the search **fails closed** rather than returning a truncated subset that could be mistaken for complete. It surfaces a machine-readable resource failure via the standard error envelope: `success:false`, `error.code=E0301`, `error.details.reason="retrieval_resource_bound"` (with `observed` and `bound`), no `merged_results`, and no `retrieval_coverage`. The CLI exits nonzero. Ordinary sets (at/below the bound) remain fully complete.

### Entity 命中与扩展返回字段

- `entity_hints`：search 对 query 中实体命中结果的结构化解释字段
- 每个 hint 包含：`matched_term` / `entity_id` / `primary_name` / `entity_type` / `expansion_terms` / `reason`
- `entity_hints[].reason` includes direct entity/alias reasons such as `alias_match`,
  plus `relation_match` when a controlled relationship term expands through confirmed
  graph edges.
- `entity_hints` 属于 read-only suggestion layer，不会修改 query 语义本身；它与 `query_params.expanded_query` 互补存在
- `entity_expansion`：search 对 Entity Graph 扩展的块级归因字段，形状为 `{applied, expansions}`；每个 expansion 包含 `from` / `to` / `via` / `entity_id` / `primary_name`
- `entity_expansion.applied=false` 时 `expansions=[]`；该字段只解释确定性扩展来源，不决定是否展示或过滤任何结果

### 查询理解与歧义信号返回字段

#### `search_plan` — 结构化查询理解

L2 Deterministic Preprocessing 的输出，描述 query 在进入检索之前被 CLI 如何结构化理解。**caller-facing field**，供 Agent / Web / 上层 orchestrator 消费。

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `raw_query` | string | 原始查询文本 |
| `normalized_query` | string | 标准化后查询（去标点、trim、全角转半角） |
| `intent_type` | string enum | 查询意图：`recall` / `count` / `compare` / `summarize` / `unknown` |
| `query_mode` | string enum | 查询模式：`keyword` / `natural_language` / `mixed` |
| `keywords` | string[] | 从 query 提取的关键词列表 |
| `date_range` | object \| null | 解析出的时间范围：`{since, until, source}` |
| `topic_hints` | string[] | 推断的主题映射（work/health/learn 等） |
| `entity_hints_used` | array | 使用的实体 hint 列表 |
| `expanded_query` | string | 扩展后的查询文本 |
| `pipelines` | object | 启用的管道：`{keyword: bool, semantic: bool}` |

> `search_plan` 不替用户下最终结论，只记录 query 被如何理解。

#### `ambiguity` — 歧义信号报告

CLI 对"存在多个合理解释 / 需要上层 judgment"的结构化声明。**报告 signal，不替 Agent 裁决**。

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `has_ambiguity` | boolean | 是否存在歧义信号 |
| `items` | array | 歧义信号列表 |
| `items[].type` | string | 歧义类型枚举（见下表） |
| `items[].severity` | string | `low` / `medium` / `high` |
| `items[].reason` | string | 为什么认为这里有歧义 |
| `items[].candidates` | string[] | 可选的多种解释 |

歧义类型枚举：

| type | severity | 说明 |
|------|----------|------|
| `aggregation_requires_agent_judgement` | high | count/compare/summarize 需要 Agent 判断最终答案 |
| `time_range_interpretation` | medium | 相对时间表达存在多种解释窗口 |
| `entity_resolution_multiple_candidates` | medium | 实体解析返回多个候选 |
| `query_too_broad` | low | query 过宽，结果可能不可信 |

#### `hints` — 调用时局部提示

L3 Invocation-Time Hints，提供与本次调用相关的局部提示。**不变成长篇 prescriptive prompt，不替代 SKILL.md**。

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `type` | string | 提示类型（如 `retrieval_boundary`、`refinement_suggestion`、`time_range_parsed`） |
| `severity` | string | `low` / `medium` / `high` |
| `message` | string | 提示内容（≤ 120 字符） |

> 单次调用 hints ≤ 5 条。

#### 三者边界

| 字段 | 所属层 | 作用 | 不做什么 |
|------|--------|------|----------|
| `search_plan` | L2 | 记录 query 被如何结构化理解 | 不替用户下最终结论 |
| `ambiguity` | L2→L4 边界 | 报告歧义信号 | 不替 Agent 裁决 |
| `hints` | L3 | 提供调用时局部提示 | 不变成长篇 prescriptive prompt |

> 当前搜索结果中的 `path` 经常是绝对路径；上层调用方不应直接把它拼进 Web 路由。

### `index_status` — 索引状态可观测性

搜索返回值包含 `index_status` 字段，提供索引更新状态的机读信号。存在两条互斥路径：

#### No-pending freshness 路径（无待消费写入）

当 pending 队列为空时，`index_status` 包含 `freshness` 子字段：

```json
{
  "index_status": {
    "freshness": {
      "fts_fresh": true,
      "vector_fresh": true,
      "overall_fresh": true,
      "issues": []
    }
  }
}
```

- `freshness`：`check_full_freshness()` 的完整报告。新鲜度由**每篇 live fragment 的
  `(mtime, size)` 签名**判定：一次只读目录扫描（`scan_journal_files()`）对比
  `fts_file_stats` 与 `journals` 表中的 path 集合；live fragment 必须同时有 FTS 行与匹配的
  签名行，且不得存在指向已消失文件的行/签名。该检查不打开任何日志文件；全部 current 时
  搜索 preflight 不写任何东西。manifest 只表示上一次 archive scan 是否完成（缺失/partial
  仍会触发一次构建），其行数不再参与新鲜度判定。
- `fts_fresh`：上述签名检查通过且 tokenizer/dictionary/schema 版本键匹配时为 `true`。
- `vector_fresh` 是 legacy compatibility 字段；当前始终为 `true`，不代表存在向量索引。
- `auto_updated`：若签名检查/版本检查判为 stale 触发了增量构建，为 `true`；否则为 `false`
  （仅 stale 时出现）。增量构建只读取新增/变更/待修复的文件，并删除已消失文件的 FTS 行。
- `signature_current`（additive）：搜索 preflight **修复之后**重新运行只读签名比较的结论，
  `true`/`false`。`false` 表示索引在检索时仍不 current（例如某个 fragment 的读取一直失败），
  此时即使 `auto_updated: true`，`retrieval_coverage` 也会报告 `index_not_fresh`。
  **没有真正运行签名检查时不出现该键**（例如注入的测试替身），此时 coverage 回退到既有
  判定（见 `retrieval_coverage` 一节）。

#### Pending-writes 路径（有待消费写入）

当 pending 队列非空时，`index_status` 包含 pending 可观测性字段：

```json
{
  "index_status": {
    "pending_before_search": true,
    "auto_updated": true,
    "pending_consumed": true
  },
  "pending_consumed": true
}
```

| 子字段 | 类型 | 成功值 | 失败值 | 说明 |
|--------|------|--------|--------|------|
| `pending_before_search` | bool | `true` | `true` | 搜索开始时 pending 队列非空。此字段仅在该路径存在，值**始终为 `true`**（成功/失败均不变） |
| `auto_updated` | bool | `true` | `false` | 增量索引构建是否成功执行 |
| `pending_consumed` | bool | `true` | `false` | 本次消费开始时在队列中的路径是否已全部处理并移除、且队列已空。构建期间新入队的路径会保留到下一次搜索，此字段为 `false` |

- 顶层 `pending_consumed`（bool）同时保留，作为向后兼容的快速判断字段
- 消费使用队列的 generation 快照（`ack_pending`）：只有“构建开始时读到的 generation 仍未被
  `mark_pending` 提升”且“该 path 实际被修复”时才移除。同一 path 在构建期间再次入队会保留，
  构建期间新入队的 path 也原样保留
- 队列中的 path 无论其 `(mtime, size)` 签名是否匹配都会被强制重读（签名无法证明写穿已成功）；
  不可解析（frontmatter 读不出 mapping root）的 live fragment 仍会按原始文本建行并记录签名，
  计入 `fts.unparsable`，不会留在队列中
- 队列为空时搜索先做只读签名检查；队列非空时 preflight 直接进入修复，并在修复后重新运行同一
  只读比较。L3 fallback 使用的 `index_signature_current` 结论只来自这次比较，不来自构建返回值；
  同一结论出现在 `index_status.signature_current` 中，并被 `retrieval_coverage` 消费
- 构建失败时，`warnings` 数组中追加 `pending_index_update_failed: {error}` 条目，pending 队列保留以供下次搜索重试

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0302 | 查询为空 | ask_user |
| E0303 | 无结果 | continue_empty |
| E0300 | 索引不存在 | continue |

### caller-facing 解释语义

- `search_journals` 返回结果列表表示 retrieval execution 成功，不等于 Agent 已完成最终用户答案
- `E0303` 或空结果应解释为“执行成功但没有匹配结果”，不应解释为执行失败
- 工具 failure 与空结果必须在调用方叙述中严格区分
- Web / Agent 调用方如需做自然语言总结，应基于**同一次 retrieval 返回的结果集**进行解释；不应在上层路由中再维护第二套并行检索 / merge / ranking 真相

---

## smart_search

<!-- M16-CONTRACT: smart-search -->

### M16 Public JSON Contract: smart-search

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the search executed successfully |
| `schema_version` | string | yes | `"m16.smart_search.v0"` — top-level output schema version |
| `query` | string | yes | User's original query |
| `rewritten_query` | string | yes | Search query used by deterministic scaffold; equals original unless deterministic routing expands it |
| `filtered_results` | array | yes | Primary bounded result list from deterministic retrieval |
| `summary` | string | yes | Empty in deterministic scaffold mode; host agents synthesize from returned evidence |
| `citations` | array | yes | Empty in deterministic scaffold mode; host agents cite returned evidence |
| `agent_decisions_summary` | string | conditional | Compatibility summary when `--explain` is absent; currently reports zero in-tool decisions |
| `agent_decisions` | array | conditional | Compatibility array retained by `--explain`; currently empty because orchestration decisions belong to the Host Agent |
| `agent_unavailable` | bool | yes | `true` for deterministic scaffold output; host agent synthesis happens outside the tool |
| `diagnostics` | object | no | 仅 `--explain` 时出现；确定性诊断块，详见 [v1.1.1 Observability Contract](../API.md#v111-observability-contract) |
| `performance` | object | yes | Timing breakdown (`total_time_ms`, conditional sub-fields) |
| `smart_search_mode` | string | yes | `deterministic_scaffold` or `deterministic_aggregate` |
| `agent_instructions` | object | yes | Provider-free guidance for the calling agent |
| `answer_scaffold` | object | yes | Suggested response shape and citation policy for the calling agent |
| `query_plan` | object | yes | Query decomposition and strategy metadata |
| `answer` | object | no | 当前产品 CLI 不输出；语言合成属于 Host Agent + Life Index Skill |
| `evidence_pack` | object | no | Additive: retrieval evidence (requires `--include-evidence`) |
| `aggregate_result` | object | no | Additive: deterministic aggregate output when aggregate intent detected |
| `retrieval_coverage` | object | yes | Additive: `retrieval_coverage.v1` completeness authority scoped to THIS response window |
| `events` | array | no | Piggyback event notifications |

#### Field Semantics

- `success`: retrieval execution success. Evidence pack construction failure does not affect this.
- `filtered_results`: primary result list for consumers. Items have `title`, `kind`, `display_label`, `path`, `date`, `rrf_score`. `title` stays empty for an untitled fragment — show `display_label` instead and never write the label back as a title (rule: `docs/ARCHITECTURE.md`, *条目标签规则*); `kind` names the file-name kind of the entry.
- `smart_search_mode`: default is `deterministic_scaffold`; current explicit
  `--synthesize` is an accepted deterministic no-op/no-answer compatibility path.
- `agent_instructions` / `answer_scaffold`: the v1 agent-ready contract. Calling agents should synthesize from returned evidence and cite only returned results.
- `query_plan.strategy`: `keyword_only` for default search; deterministic
  strategy names may be added for bounded tool-side routing.
- The whole question is searched once, as asked, by the same engine as `search`,
  together with any `--also` wordings; `query_plan.sub_queries` lists what was
  searched. Nothing is cut out of the question and no date filter is derived from it.
- `agent_unavailable`: current product CLI returns `true`; the Host Agent owns synthesis.
- `performance`: non-stable; sub-fields may expand. Consumers should tolerate unknown keys.
- `answer.*`: not emitted by the product CLI; consumers synthesize from returned evidence in the Host Agent.
- `aggregate_result`: computed by `tools.aggregate.core.run_aggregate`; LLM never computes counts.
- `retrieval_coverage`: the additive completeness authority for this
  smart-search response. `filtered_results` is a bounded window of at most 15
  candidates (`ORCHESTRATOR_MAX_CANDIDATES`) — never treat it as the user's
  whole journal record set. `status` is `complete` **iff** this one response
  carries the whole admitted set with no remainder (`returned == observed_total`,
  `next_offset` null, empty `partial_reasons` / `limits_applied`); anything else
  is honestly `partial` with ≥1 reason. Full shape and continuation semantics:
  see **Honest Coverage & Continuation** below.

#### Error Behavior / Error Codes

Errors use the structured unified format: `{success: false, error: {code, message, details, recovery_strategy}}`.

Evidence pack uses best-effort failure: `success: true`, no `evidence_pack`, but `performance.evidence_build_ms` and `performance.evidence_error` present.

#### SLO / Performance Expectation

- **Default path p95 ≤ 8s**. Degraded mode p95 ≤ 500ms.
- SLO is a monitoring target, not a unit-test gate.

#### schema_version Policy

`smart-search` emits a top-level `schema_version` field set to `"m16.smart_search.v0"`. Schema versioning is additive-only:
- `evidence_pack.schema_version = "1.0.0"` (when `--include-evidence` is used).
- Top-level field names and types are stable; new fields may be added without a version bump.
- A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
life-index smart-search --query "..." [options]
python -m tools.smart_search --query "..." [options]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| query | string | ✅ | - | 自然语言搜索查询 |
| also | string | ❌ | - | 同一问题的另一种说法（可重复）；含义与 `search --also` 相同 |
| explain | flag | ❌ | false | 保留稳定兼容字段并输出确定性 `diagnostics` / provenance；不表示工具内 Agent 或 LLM 决策 |
| include-evidence | flag | ❌ | false | 在输出中包含 evidence pack |
| format-entity-annotated | flag | ❌ | false | 与 `--include-evidence` 同用时，增加人类可读的 `formatted_evidence` |
| synthesize | flag | ❌ | false | 至少保留两个主版本；不注入 LLM、不添加 `answer`、不改变 domain payload，并在 stderr 发出一次稳定弃用警告；见命名 transition block |
| offset | int | ❌ | 0 | 公开 continuation 参数：传入上一响应 `retrieval_coverage.next_offset` 获取下一窗口；必须 ≥ 0，非法值以 argparse 错误退出（code 2）。未传递时调用形状与既有契约逐字节一致 |

### 返回值

**默认输出**（无额外标志）：

```json
{
  "success": true,
  "overview": {"total_matches": 3, "returned": 3, "offset": 0, "next_offset": null, "hint": "...", "result_set": "...", "by_match_level": {"all_terms": 1, "partial": 2}, "by_year": {"2026": 3}},
  "query": "我和女儿之间有哪些珍贵的回忆？",
  "rewritten_query": "我和女儿之间有哪些珍贵的回忆？",
  "filtered_results": [
    {"title": "...", "kind": "fragment", "display_label": "...", "path": "...", "date": "...", "rrf_score": 0.85}
  ],
  "summary": "",
  "citations": [],
  "agent_decisions_summary": "0 decisions made",
  "agent_unavailable": true,
  "smart_search_mode": "deterministic_scaffold",
  "agent_instructions": {
    "schema_version": "smart_search.agent_instructions.v1",
    "role": "calling_agent",
    "mode": "deterministic_scaffold",
    "steps": [
      "Use filtered_results as bounded evidence; do not cite outside returned results."
    ]
  },
  "answer_scaffold": {
    "schema_version": "smart_search.answer_scaffold.v1",
    "query": "我和女儿之间有哪些珍贵的回忆？",
    "citation_policy": "cite_only_returned_results",
    "result_count": 3
  },
  "query_plan": {
    "schema_version": "v1.1.1",
    "raw_query": "我和女儿之间有哪些珍贵的回忆？",
    "expanded_query": "我和女儿之间有哪些珍贵的回忆？",
    "sub_queries": ["我和女儿之间有哪些珍贵的回忆？"],
    "strategy": "keyword_only",
    "fallback_decision": false
  },
  "retrieval_coverage": {
    "schema_version": "retrieval_coverage.v1",
    "status": "complete",
    "observed_total": 3,
    "returned": 3,
    "next_offset": null,
    "partial_reasons": [],
    "limits_applied": []
  },
  "performance": {
    "total_time_ms": 142.5,
    "rewrite_time_ms": 0,
    "filter_time_ms": 0,
    "search_time_ms": 45.0,
    "total_available": 3
  }
}
```

#### 默认输出字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `success` | bool | 搜索是否成功执行 |
| `query` | string | 用户原始查询 |
| `rewritten_query` | string | 确定性 scaffold 使用的检索查询；通常等于原始查询 |
| `filtered_results` | list[dict] | 主要结果列表，由确定性检索返回 |
| `summary` | string | 默认确定性模式为空；宿主 agent 负责总结 |
| `citations` | list[string] | 默认确定性模式为空；宿主 agent 负责引用返回证据 |
| `agent_decisions_summary` | string | CLI 默认输出的兼容性摘要；当前为零个工具内决策，传递 `--explain` 时替换为 `agent_decisions` |
| `agent_unavailable` | bool | `true` 表示工具只返回 scaffold，宿主 agent 负责合成 |
| `smart_search_mode` | string | `deterministic_scaffold` / `deterministic_aggregate` |
| `agent_instructions` | object | 给调用 Agent 的消费规则：只基于返回证据回答，不得外部补证 |
| `answer_scaffold` | object | 给调用 Agent 的答案结构建议与引用政策 |
| `query_plan` | object | 查询分解、检索策略与 fallback 判定 |
| `retrieval_coverage` | object | Additive：本响应窗口的 `retrieval_coverage.v1` 完整性权威 |
| `performance` | object | 性能指标（详见下方 `performance` 子字段表） |

#### `--explain` 输出变化

当传递 `--explain` 时，`agent_decisions_summary`（string）被替换为兼容性字段 `agent_decisions`（list[dict]）。当前工具内不拥有 LLM 决策阶段，因此该数组为空；确定性执行来源记录位于 evidence/planner 元数据。未传递 `--explain` 时，输出包含当前为 `"0 decisions made"` 的 `agent_decisions_summary`，不含 `agent_decisions`。

#### Honest Coverage & Continuation

`smart-search` 在 `deterministic_scaffold` 路径上始终输出顶层 `retrieval_coverage`（`retrieval_coverage.v1`），它是本响应窗口完整性的**唯一权威**。字段结构与 `search` 的 `retrieval_coverage` Authority 一节完全相同（`schema_version` / `status` / `observed_total` / `returned` / `next_offset` / `partial_reasons` / `limits_applied`）；区别仅在语义范围：

- **窗口语义**：`filtered_results` 交付的是同一确定性 ranked list 的 `[offset, offset+15)` 窗口（15 = `ORCHESTRATOR_MAX_CANDIDATES`）。`observed_total` 是 admitted set 全量大小（即 search child 的 `observed_total`；child 不完整时它是观察下界）。窗口被截断时 `partial_reasons` 必含 `unread_page`，`limits_applied` 记录 `result_limit:15`（仅当窗口、而非 offset，真正约束了本响应）。
- **child 权威消费**：每个 search child 的 `retrieval_coverage.v1` 是唯一完整性输入。child `partial`（无论其 legacy `has_more` / `total_*` 投影是否看起来完整）时，父级即 `partial` 并继承其 `partial_reasons` / `limits_applied`。child `complete` 且候选 ≤ 15 时父级才是 `complete`。
- **`partial_reasons` 封闭词表（Revision 4）**：smart-search 层与检索层共用同一封闭词表，集中在 `tools/search_journals/coverage.py`，词条为 `unread_page` / `source_cap` / `threshold_excluded` / `child_failed` / `index_not_fresh` / `query_too_long`。不发明、不发布其它词条。
  - `child_failed` — 任一 search child 返回失败 envelope，**或** child 响应没有/带有无效的 `retrieval_coverage.v1` 权威对象（旧 mock / 旧调用方兼容输入）。两种情况都无法证明完整性：响应保留已有安全结果（不伪造 success+complete），fail closed 为 `partial`，并发出**安全 warning**（失败 envelope 为 `subquery_failed: ...`；权威缺失为 `subquery_coverage_missing: ...`），这些 warning 不含查询文本或任何用户内容。legacy `has_more` / `total_*` 只是兼容投影，`has_more=true` 或 `total > 已观察` 时额外记 `unread_page`。
- **Continuation（机械可执行）**：`next_offset` 是非空整数时，用同一 query（确定性 query/filter/date 语义不变）+ 公开 continuation 参数取下一页：
  - Python 入口：`SmartSearchOrchestrator().search(query, offset=next_offset)`
  - CLI 入口：`life-index smart-search --query "..." --offset <next_offset>`
  - 页间按稳定 journal `rel_path` 去重累计，直到 `next_offset` 为 null。最终页（非零 offset）仍是 `partial`（`unread_page`）——它不携带全集，只有累计后的消费方才能宣称看全。`status=complete` 的单响应才自带完整性证明。
  - 工具不持有 snapshot/cursor/session 状态：语料在页间变化时每页按当前 admitted set 重算并保持诚实。offset 传给声明了显式 `offset` 参数的检索后端；生产后端（`hierarchical_search`）返回全量 admitted set，窗口由 smart-search 层本地应用。
  - 窗口顺序就是 `search` 的顺序（`search_rank`），页边界可重复执行。
- **兼容投影同源（Revision 4）**：`total_matches` / `total_available` / `total_found` / `has_more`（含 `evidence_pack.has_more` 与内部 raw envelope）全部由 `project_legacy_from_coverage(retrieval_coverage)` 投影：`total_matches = total_available = observed_total`，`total_found = returned`，**`has_more` 仅表示存在机械下一页（`next_offset is not None`）**，不表示 partial 状态。不可续页的 `partial`（如 `child_failed`、权威缺失）诚实地 `has_more=false`；完整性只由 `retrieval_coverage.status` / `partial_reasons` 判定，`has_more=false` 与 `status=partial` 并存不矛盾。
- `deterministic_aggregate` 同样执行检索并携带 `overview` 与 `retrieval_coverage`；`aggregate_result` 只是附加，其完整性由 `aggregate` 自身负责。

#### `performance` 子字段

| 子字段 | 类型 | 条件 | 说明 |
|--------|------|------|------|
| `total_time_ms` | float | 始终 | 总搜索耗时（毫秒） |
| `rewrite_time_ms` | float | 始终 | 当前确定性产品 CLI 路径固定为 `0` |
| `filter_time_ms` | float | 始终 | 当前确定性产品 CLI 路径固定为 `0` |
| `search_time_ms` | float | 始终 | 底层检索耗时 |
| `total_available` | int | 始终 | Core 报告的可用总数 |
| `evidence_build_ms` | float | 仅传递 `--include-evidence` 时 | Evidence pack 构建耗时；`--synthesize` 单独使用不触发构建 |
| `evidence_error` | string | evidence 构建失败且 `--include-evidence` 时 | 构建失败错误信息 |

> **稳定性说明**: `performance` 子字段集合可能在未来扩展。调用方应容忍未知键。

#### Consumer Guidance（字段消费指引）

| 字段 | Agent 消费者 | GUI 消费者 | 稳定性 |
|------|-------------|-----------|--------|
| `success` | 必须检查 | 必须检查 | **stable** |
| `query` | 引用 | 展示 | **stable** |
| `filtered_results` | 主要结果 | 展示 | **stable** |
| `agent_instructions` | 默认消费规则 | 不需要 | **stable** |
| `answer_scaffold` | 默认答案结构 | 不需要 | **stable** |
| `query_plan` | 检索策略诊断 | 可选（高级） | **stable additive** |
| `smart_search_mode` | 路径判断 | 可展示 | **stable** |
| `summary` | 默认空；宿主 agent 可忽略 | 展示 | **stable** |
| `citations` | 默认空；宿主 agent 应引用 evidence | 可点击链接 | **stable** |
| `answer` / `answer.*` | 当前产品 CLI 不输出；`--synthesize` 不注入 LLM、不添加 `answer`，并保持普通 deterministic domain payload；see the named `--synthesize` transition authority block | 当前无此字段；语言合成由 Host Agent + Skill 完成 | **stable** |
| `evidence_pack` | 按需 | 按需 | **stable** |
| `formatted_evidence` | 可展示 | 可展示 | **stable additive** — 仅 `--include-evidence --format-entity-annotated` 时出现 |
| `aggregate_result` | aggregate/count/bucketed-frequency queries | count/bucket/claim display | **stable additive** - deterministic `aggregate` result; LLM never computes counts |
| `retrieval_coverage` | 完整性判定与 `--offset` 续页的唯一权威；`partial` 时必须向用户披露 `partial_reasons` / `limits_applied` | 可展示完整性状态 | **stable additive** — `deterministic_scaffold` 路径始终存在 |
| `evidence_pack.items[].entity_matches` | 按需 | 按需 | **stable**，实体匹配溯源；消费者应容忍缺失字段 |
| `rewritten_query` | 不需要 | 不需要 | **internal** — 检索查询诊断，消费者应使用 `query` |
| `agent_unavailable` | 不需要 | 不需要 | **internal** — 诊断信号，UI 应从 `answer`/`summary` 存在性推断 |
| `agent_decisions_summary` | 不需要 | 不需要 | **internal** — 仅调试用 |
| `agent_decisions` | 不需要 | 不需要 | **internal** — 仅 `--explain` 时出现 |
| `performance.*` | 不需要 | 可选（高级） | **non-stable** — 性能分析用，子字段可能扩展 |

> **稳定性定义**: `stable` = 字段语义承诺不变；`internal` = 仅用于调试/诊断，可能在未来移除或改名；`non-stable` = 子字段集合可能扩展，消费者应容忍未知键。

### 说明

- `smart-search` 产品 CLI 不启用工具内嵌 LLM；宿主 agent / Skills 负责 query 改写、多轮检索策略、判断与总结。当前显式 `--synthesize` 是 accepted deterministic no-op/no-answer 兼容路径，见下方 transition block
- Clear aggregate/count/bucketed-frequency intents add a top-level `aggregate_result` computed by deterministic `aggregate`, next to the normal search result.
- `aggregate_result` is computed by `tools.aggregate.core.run_aggregate`; LLM must not compute the count.
- 默认模式下 `agent_unavailable: true`，表示工具只提供确定性检索 scaffold
- Data Minimization：工具返回 bounded evidence；后续读取由宿主 agent 显式调用
- 实现详见 `docs/ARCHITECTURE.md` §5.8

### Aggregate Result（`aggregate_result`）

当 `smart-search` 通过确定性路由检测到 aggregate/count/bucketed-frequency 意图时（如 "过去60天我有多少天晚睡" 或 "按月统计一下我今年写日志的频率"），返回值增加顶层 `aggregate_result` 字段。

> **确定性路由**: 路由使用正则模式匹配，不依赖 LLM。`tools.aggregate.core.run_aggregate` 是唯一的计算器。LLM 永远不计算计数。

`aggregate_result` 的值是 `run_aggregate` 的完整输出，包含 `command`、`unit`、`range`、`predicate`、`result`（含 `count`、`denominator`、`exactness`、`confidence`）、`buckets`、`matched_entries`、`excluded_entries`、`unknown_entries`、`evidence_paths`、`limitations`、`performance`、`claim_envelope`、`evidence_pack`。

#### 当前支持的自动路由模式

| 模式 | 匹配条件 | 路由到 |
|------|----------|--------|
| 晚睡计数 | "过去N天" + 聚合信号（多少/统计/count） + "晚睡" | `unit=day`, `predicate=entry_time_after=22:00`, `range=<anchor-N+1>..<anchor>` |
| 写日志频率趋势 | "今年" + 写日志关键词 + 聚合信号（频率/趋势/统计） | `unit=month`, `predicate=journal_count`, `range=<year-01-01>..<anchor>` |

> `LIFE_INDEX_TIME_ANCHOR=YYYY-MM-DD` 环境变量用于覆盖当前日期锚点（测试用）。未设置时使用 `date.today()`。

#### Additive 契约

- `aggregate_result` 是**纯增量的**：不存在时不影响现有字段
- 所有现有 smart-search 必需字段（`success`、`query`、`filtered_results` 等）始终保留
- 非 aggregate 意图的查询**不会**包含 `aggregate_result`
- `aggregate_result` 出现时检索照常执行，其余字段与普通响应相同
- `aggregate_result.claim_envelope` 与 `aggregate_result.evidence_pack` 是 additive 子字段；它们不表示完整 Index Tree API 或 batch/cursor 平台已经实现

### Evidence Pack（`--include-evidence`）

默认行为（不传递 `--include-evidence`）下，返回值**不包含** `evidence_pack` 字段。

当传递 `--include-evidence` 时，返回值增加 `evidence_pack` 字段，结构如下：

| 字段 | 类型 | 说明 |
|------|------|------|
| `evidence_pack.query_context` | object | 查询上下文，含 `query`、`expanded_query`、`search_plan`、`entity_hints` |
| `evidence_pack.items` | array | 检索证据项列表，每项含 `document`（文档引用）、`scores`（评分明细）、`snippet`（片段）、`entity_matches`（实体匹配溯源，仅匹配时出现） |
| `evidence_pack.semantic_candidates` | array | Deprecated legacy 字段；当前恒为空列表 |
| `evidence_pack.total_available` | int | 与 `performance.total_available` 一致；多子查询时为已观察到的唯一候选数下界 |
| `evidence_pack.has_more` | bool | 仅表示存在机械下一页（由 `retrieval_coverage` 投影，`has_more = next_offset is not None`）。不可续页的 partial（如 `child_failed`）诚实地为 `false`；完整性只由 `retrieval_coverage.status` / `partial_reasons` 判定 |
| `evidence_pack.no_confident_match` | bool | **检索层级信号**：底层搜索管道是否未找到高置信度匹配。这是检索质量指标，不是答案质量信号。调用方不应将其等同于 `answer.confidence` 的判断依据 |
| `evidence_pack.diagnostics` | object | **确定性检索诊断**。不依赖 LLM，从已有搜索结果字段推导。详见下方 Diagnostics 子节 |
| `evidence_pack.schema_version` | string | 证据包 schema 版本。当前为 `"1.0.0"`。旧 payload 反序列化时默认 `"1.0.0"` |
| `performance.evidence_build_ms` | float | evidence pack 构建耗时（毫秒） |

> **Forward-compatibility**: Evidence pack 的每个对象可能包含未在本文档中列出的额外字段（来自内部 `extra` 字典）。调用方应容忍未知字段，不应做严格 schema 校验。所有 9 个内部 dataclass（`ScoreBreakdown`、`DocumentRef`、`EntityMatch`、`EvidenceItem`、`SemanticCandidate`、`QueryContext`、`PipelineComposition`、`EvidenceDiagnostics`、`EvidencePack`）均携带 `extra` 字典；`from_dict()` 将未知键保留到 `extra`，`to_dict()` 将其重新发出。这提供了零开销的前向兼容机制。

#### Validation Behavior

`tools/evidence/types.py` 提供可选的 `validate_evidence_pack(pack: EvidencePack) -> None` 校验函数。

- 调用方可选择在消费前调用，以拒绝无效域值。
- 无效值（如不在已知集合中的 `confidence`、`provenance`、`retrieval_outcome`、`primary_pipeline`）抛出 `ValueError`。
- 当前闭合集合：`confidence` = `high` / `medium` / `low`；`provenance` = `keyword`（legacy payload may contain `semantic` / `hybrid`）；`retrieval_outcome` = `ok` / `weak_results` / `no_confident_match` / `zero_results`；`primary_pipeline` = `none` / `fts`（legacy payload may contain `semantic` / `hybrid`）。
- 未知 `schema_version` 发出 `UserWarning`，**不**抛出异常，以保留前向兼容。
- `extra` 字典中的字段完全绕过校验，不检查、不丢弃、不修改。
- 校验不修改输入对象。

#### Diagnostics（`evidence_pack.diagnostics`）

当 `--include-evidence` 请求 evidence pack 时，`diagnostics` 字段始终存在。纯确定性推导，不调用 LLM、不访问文件系统、不触发额外搜索。

**字段结构：**

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `retrieval_outcome` | string enum | 检索质量分类（见下表） |
| `outcome_reason` | string | 当前分类的具体原因（见下表） |
| `notes` | string[] | 上下文观察（如置信度分布、截断信息）。为空时省略 |
| `suggestions` | string[] | 改善检索的可操作建议。为空时省略 |
| `pipeline_composition` | object | 参与本次检索的管道组成。见下方 Pipeline Composition 子节 |

**`retrieval_outcome` 枚举值：**

| 值 | 含义 | 触发条件 |
|----|------|----------|
| `ok` | 检索正常，有高或中置信度结果 | 至少一个 item confidence 为 `high` 或 `medium` |
| `weak_results` | 有结果但质量较弱 | 全部 low confidence 且 `no_confident_match` 为 false |
| `no_confident_match` | 搜索核心标记无高置信匹配 | `no_confident_match` 为 true |
| `zero_results` | 无任何检索结果 | `merged_results` 为空 |

**`outcome_reason` 枚举值：**

| 值 | 对应 outcome | 说明 |
|----|-------------|------|
| `confident_results_present` | `ok` | 存在 medium/high 置信度结果 |
| `all_items_low_confidence_full_recall` | `weak_results` | 全部 low，total 不超过 items 数且 `has_more=false`（已全量召回） |
| `low_confidence_with_potential_under_recall` | `weak_results` | 全部 low，且 total > items 数或 `has_more=true`（结果集不完整或可能还有更多未召回） |
| `all_items_low_confidence` | `no_confident_match` | `no_confident_match` flag 且全部 low |
| `search_core_flagged_no_confident` | `no_confident_match` | `no_confident_match` flag 但存在 medium/high |
| `no_matches_found` | `zero_results` | 无关键词 / Entity Graph 匹配结果 |
| `results_truncated_before_delivery` | `zero_results` | total_available > 0 但 items 为空 |

> `outcome_reason` 值为描述性文本，可能在不升级 `schema_version` 的情况下扩展。调用方不应将其视为闭合枚举进行严格校验。

**Legacy semantic diagnostics：**

旧 payload 可能包含 `semantic` / `hybrid` pipeline 字段；当前运行时不再生成 semantic-only 结果。诊断层按关键词 / Entity Graph 结果判定 `ok`、`weak_results`、`no_confident_match` 或 `zero_results`。

**Pipeline Composition（`pipeline_composition`）：**

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `primary_pipeline` | string enum | `none` / `fts`（legacy payload may contain `semantic` / `hybrid`） |

`primary_pipeline` 的判定规则（从 `merged_results` 的 `source` 字段确定性推导）：

| 值 | 条件 |
|----|------|
| `none` | `merged_results` 为空，或所有 item 的 `source` 均不含 `fts` |
| `fts` | 至少一个 item 的 `source` 含 `fts` |
| `semantic` | Legacy payload only；当前运行时不再生成 |
| `hybrid` | Legacy payload only；当前运行时不再生成 |

**Consumer Guidance（消费指引）：**

| `retrieval_outcome` | Agent 行为 | GUI 行为 |
|---------------------|-----------|----------|
| `ok` | 消费 `filtered_results` / evidence，由宿主 agent 合成 | 正常展示结果 |
| `weak_results` | 向用户说明结果置信度较低，建议调整查询；可参考 `suggestions` | 显示弱结果提示，提供 `suggestions` 给用户 |
| `no_confident_match` | 明确告知用户未找到高置信匹配；参考 `suggestions` 建议换词或加过滤 | 显示"未找到精确匹配"提示 |
| `zero_results` | 如实报告无结果；参考 `suggestions` 建议放宽条件 | 显示空结果页面和 `suggestions` |

> `notes` 是观察性描述，`suggestions` 是可操作建议。两者均为 `string[]`；为空时序列化输出可能省略该字段。

**诊断示例（`weak_results`）：**

```json
{
  "evidence_pack": {
    "diagnostics": {
      "retrieval_outcome": "weak_results",
      "outcome_reason": "all_items_low_confidence_full_recall",
      "notes": [
        "All 3 items have low confidence.",
        "total_available equals item count (full recall, weak quality)."
      ],
      "suggestions": [
        "Query may be too vague or match tangential content.",
        "Try adding time range or entity filters."
      ]
    }
  }
}
```

#### Entity Match Provenance（`evidence_pack.items[].entity_matches`）

当 `entity_hints` 中的实体匹配到某个 evidence item 的文本字段时，该 item 会包含 `entity_matches` 数组。未匹配到任何实体的 item 不包含此字段。

**字段结构：**

| 子字段 | 类型 | 说明 |
|--------|------|------|
| `entity_id` | string | 实体唯一标识 |
| `primary_name` | string | 实体确定性显示名；旧 payload 可能为空字符串 |
| `entity_type` | string | 实体类型（如 `actor`、`place`、`project`、`event`、`artifact`、`concept`） |
| `matched_terms` | array\<string\> | 匹配到的实体术语（已去重）。来源包括 `entity_hints[].matched_term` 和 `entity_hints[].expansion_terms` 中的别名，仅包含在 item 文本中实际出现的术语 |
| `match_sources` | array\<string\> | 匹配来源字段（如 `title`、`snippet`、`metadata`、`abstract`，已排序去重） |
| `query_matched_term` | string | 可选，原始 query 中触发匹配的术语 |

**特性：**
- 纯确定性推导：从已有 `entity_hints`（含 `matched_term` 和 `expansion_terms`）和搜索结果字段（`title`、`snippet`、`abstract`、`metadata`）推导，不调用 LLM、不访问文件系统
- `matched_terms` 仅包含在 item 文本中实际出现的术语（来自 `matched_term` 或 `expansion_terms`），不会包含未出现的候选词
- `query_matched_term` 始终保留原始 `matched_term`，即使 item 中只匹配到了 `expansion_terms` 里的别名
- 当 `entity_matches` 为空数组时，序列化输出中省略此字段
- 旧 payload（无 `entity_matches`）仍可正常反序列化

**匹配语义（S1-C 实测确认）：**

- **大小写不敏感**：实体图谱查找（`resolve_via_runtime`）、确定性查询扩展（`expand_query_with_entity_graph`、`resolve_query_entities`）以及证据实体匹配溯源（`_build_entity_matches`）均使用大小写归一化进行匹配。`life index` 与 `Life Index` 和 `LIFE INDEX` 等效。原始实体名称/别名在输出（`matched_terms`、`primary_name`、`aliases`）中保留原始大小写
- **ASCII 边界匹配**：ASCII 实体名/别名使用大小写不敏感的字母数字边界匹配；短别名不会匹配到无关单词内部。例如 `LI` 不匹配 `life`，`Ali` 不匹配 `Alibaba` / `Align` / `Ali_note`
- **下划线语义**：`_` 被视为 ASCII word character，因此 `my_LI_project` 不匹配 `LI`。这是为了避免代码式标识符、文件名片段或标签中的短别名误报
- **非 ASCII 子串匹配**：中文等非 ASCII 术语保留子串匹配行为；系统当前不引入中文分词边界。调用方应将极短中文别名视为可能产生误报的高风险别名
- **路径隐私**：Evidence Pack 的 `document.path` 是相对文档引用或被省略；消费者不得依赖绝对文件系统路径，系统也不应通过 `evidence_pack.items[].document.path` 暴露本机绝对路径
- **abstract + metadata 双重归因**：`metadata.abstract`（或 `metadata.summary`）的文本同时出现在 `abstract` 和 `metadata` 两个来源字段中，导致 `match_sources` 可能包含 `["abstract", "metadata"]` 双重归因。这是确定性文本扫描的正常结果，不代表独立匹配
- **`metadata` 源聚合**：`metadata` 源字段由 frontmatter 中所有字符串值（含列表元素）拼接而成，覆盖 `location`、`weather`、`people`、`tags` 等全部元数据字段

#### 最佳努力失败行为

Evidence pack 采用**最佳努力（best-effort）**策略：

- 若 evidence 构建失败，搜索本身仍返回 `success: true`
- 返回值**不携带** `evidence_pack` 字段
- `performance` 中记录 `evidence_build_ms` 和 `evidence_error`（错误信息）
- 调用方不应将 `evidence_pack` 缺失等同于搜索失败

<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:START -->
### `--synthesize` transition authority

Current runtime: the product CLI accepts `--synthesize` for at least two major versions and constructs `SmartSearchOrchestrator()` with no injection surface. It emits no `answer` and preserves the ordinary deterministic domain payload.

Current warning: exactly one stderr line is emitted: `DEPRECATED: --synthesize is a compatibility no-op; synthesis belongs to the Host Agent + Life Index Skill.`

A3/A4 implementation: search/smart-search production packages contain no dormant/injectable LLM rewrite, filter, provider, prompt, trust-gate, or synthesis implementation. The Tier 1 no-LLM hard check enforces the documented static structural policy over these production roots. A5 extends the deterministic-only boundary and structural scan to product eval; #163 remains open pending review, so D1-A is not complete.

Intelligence owner: Host Agent + Skill remain responsible for planning, multi-hop reasoning, orchestration, interpretation, and synthesis.
<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:END -->

### `--synthesize` current compatibility behavior

The named transition block above is the sole authority for current versus target
status. The product CLI has no provider/client injection path and does not emit
`answer`, including when `--synthesize` is present. The flag emits the stable
warning above and then uses the same deterministic execution path. Only timing
metadata may vary between separate invocations; the domain payload is equivalent.

#### 组合标志语义

| 标志组合 | 行为 |
|----------|------|
| （无标志） | 确定性结果；不进行工具内 LLM rewrite/filter/summary |
| `--include-evidence` | 添加 evidence_pack |
| `--synthesize` | 当前接受至少两个主版本；stderr 发出一次稳定弃用警告；不注入 LLM、不添加 `answer`，domain payload 与普通调用等价 |
| `--include-evidence --synthesize` | 添加 evidence_pack；stderr 发出一次稳定弃用警告；`--synthesize` 不改变 JSON/domain 输出 |

### Aggregate Delegation（自动聚合路由）

当 smart-search 检测到明确的聚合/计数/趋势意图时，会在检索结果之外附加确定性 `aggregate` 的计算结果。识别为纯确定性模式匹配（无 LLM）。

**触发条件（确定性，无 LLM）**：

| 查询模式 | 路由参数 | 示例 |
|----------|----------|------|
| "过去N天" + 聚合信号 + "晚睡/late sleep" | `unit=day`, `predicate=entry_time_after=22:00` | "过去60天我有多少天晚睡" |
| "过去N天" + 聚合信号 + "多少篇/条日志/日记/记录" | `unit=entry`, `predicate=journal_count` | "过去90天有多少篇日志" |
| "过去N天" + 聚合信号 + "多少天写日志/有记录" | `unit=day`, `predicate=journal_count` | "过去90天有多少天写日志" |
| "past/last N days" + "how many/count" + "journal entries/logs" | `unit=entry`, `predicate=journal_count` | "past 30 days how many journal entries" |
| "今年" + "写日志" + 聚合/趋势信号 | `unit=month`, `predicate=journal_count` | "统计一下我今年写日志的频率趋势" |
| "过去N天" + 聚合信号 + 引号词 + "提到/mention" | `unit=entry`, `predicate=term_presence=TERM` | `过去60天有多少次提到"OpenClaw"` |
| "过去N天" + 聚合信号 + 引号词 + "多少天提到" | `unit=day`, `predicate=term_presence=TERM` | `过去60天有多少天提到"OpenClaw"` |
| "past/last N days" + "how many" + 引号词 + "mention" | `unit=entry`, `predicate=term_presence=TERM` | `past 60 days how many entries mention "OpenClaw"` |
| "past/last N days" + "how many days" + 引号词 + "mention" | `unit=day`, `predicate=term_presence=TERM` | `past 60 days how many days mention "OpenClaw"` |
| "今年/this year" + 聚合信号 + 引号词 + "提到/mention" | `unit=entry`, `predicate=term_presence=TERM` | `今年有多少次提到"OpenClaw"` |
| "过去N天" + 聚合信号 + `field=value` or `field:value` | `unit=entry`, `predicate=field_equals=FIELD:VALUE` | "过去60天有多少篇 topic=work 的日志" |
| "过去N天" + 聚合信号 + "多少天" + `field=value` or `field:value` | `unit=day`, `predicate=field_equals=FIELD:VALUE` | "过去60天有多少天 topic=work 的日记" |
| "今年/this year" + 聚合信号 + `field=value` or `field:value` | `unit=entry`, `predicate=field_equals=FIELD:VALUE` | "今年有多少篇 topic=health 的日志" |
| "past/last N days" + "how many/count" + `field=value` or `field:value` | `unit=entry`, `predicate=field_equals=FIELD:VALUE` | "past 30 days count journal entries where topic=work" |
| "past/last N days" + "how many days" + `field=value` or `field:value` | `unit=day`, `predicate=field_equals=FIELD:VALUE` | "past 30 days how many days topic=health journal" |

**委派行为**：

- 使用 `LIFE_INDEX_TIME_ANCHOR=YYYY-MM-DD` 环境变量（若存在）确定时间锚点；否则使用 `date.today()`
- 路由成功时，`aggregate` 为唯一计算器（`tools.aggregate.core.run_aggregate`），不经过 LLM rewrite/filter/synthesis 管线
- 正常检索字段（`filtered_results`、`summary` 等）保留但为空值
- `agent_unavailable` 在当前产品 CLI 中为 `true`；它不是 aggregate 路由是否执行的标志

**`field_equals` 自动路由限制**：

- 仅支持显式 `field=value` 或 `field:value` 语法（field 必须匹配 `[A-Za-z_][A-Za-z0-9_]*`）；不支持模糊自然语言字段提取
- value 可选地用单引号、双引号或弯引号包围，路由会自动去除引号；未加引号的 value 在第一个空白处结束，加引号的 value 可包含空格
- 不含时间范围（"过去N天" 或 "今年/this year"）的查询不触发 `field_equals` 路由
- 不含聚合信号（"多少"/"count"/"how many" 等）的查询不触发路由
- 单位（`entry` vs `day`）由 "篇/条/个" vs "天" 或英文 "entries" vs "days" 决定

#### `aggregate_result` 输出字段

仅在 smart-search 委派到 `aggregate` 时出现。结构与 `aggregate` 命令输出一致（见 aggregate 章节）。关键字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `aggregate_result.command` | string | 固定为 `"aggregate"` |
| `aggregate_result.range` | object | 解析后的日期范围 `{"since", "until"}` |
| `aggregate_result.predicate.type` | string | 谓词类型，如 `entry_time_after`、`journal_count` |
| `aggregate_result.result.count` | int | 计算结果计数 |
| `aggregate_result.result.exactness` | enum | `exact` / `approximate` / `partial` / `not_measurable` |
| `aggregate_result.limitations` | array | 局限性说明（如"日志写入时间不等于实际入睡时间"） |
| `aggregate_result.claim_envelope` | object | 证据化结论外壳；结构同 aggregate 命令 |
| `aggregate_result.evidence_pack` | object | aggregate 专用证据包；结构同 aggregate 命令 |

**示例**：

```json
{
  "success": true,
  "query": "过去60天我有多少天晚睡",
  "rewritten_query": "过去60天我有多少天晚睡",
  "filtered_results": [],
  "summary": "",
  "citations": [],
  "agent_decisions": [],
  "agent_unavailable": true,
  "aggregate_result": {
    "success": true,
    "command": "aggregate",
    "predicate": {"type": "entry_time_after", "threshold": "22:00", "definition": "..."},
    "range": {"since": "2026-03-15", "until": "2026-05-13"},
    "result": {
      "count": 7,
      "denominator": 60,
      "exactness": "partial",
      "confidence": "high",
      "min_count": 7,
      "max_count": 11,
      "unknown_count": 4,
      "unknown_bucket_count": 4,
      "count_semantics": "partial_lower_bound"
    },
    "limitations": ["No reliable time-of-day field was available for one or more journal entries."]
  },
  "performance": {"total_time_ms": 45.2}
}
```

**field_equals 路由示例**：

```json
{
  "success": true,
  "query": "过去60天有多少篇 topic=work 的日志",
  "rewritten_query": "过去60天有多少篇 topic=work 的日志",
  "filtered_results": [],
  "summary": "",
  "citations": [],
  "agent_decisions": [],
  "agent_unavailable": true,
  "aggregate_result": {
    "success": true,
    "command": "aggregate",
    "predicate": {"type": "field_equals", "field": "topic", "value": "work"},
    "range": {"since": "2026-03-17", "until": "2026-05-15"},
    "result": {
      "count": 12,
      "denominator": 60,
      "exactness": "exact",
      "confidence": "high"
    },
    "limitations": []
  },
  "performance": {"total_time_ms": 38.1}
}
```

**Consumer Guidance**：

- 非聚合查询不包含 `aggregate_result` 字段
- `aggregate_result` 为附加字段（additive），不影响现有字段语义
- `aggregate_result.claim_envelope` 和 `aggregate_result.evidence_pack` 位于 `aggregate_result` 内，不新增 smart-search 顶层字段
- `agent_unavailable` 在当前产品 CLI 中为 `true`；aggregate 路由本身不调用 LLM

### Aggregate Evaluation Coverage (Internal Developer Tooling)

`life-index eval` may consume operator-supplied evaluation data stored outside
public artifacts. Public source releases ship the deterministic harness, not
private corpus facts. When no local query set is present, data-dependent eval
runs return an explicit skipped state instead of inventing placeholder results.
Operator data may also contain companion sections for deterministic
aggregate/analyze checks:

- `aggregate_queries` exercises the aggregate primitive directly.
- `smart_aggregate_queries` exercises smart-search deterministic aggregate
  routing before normal retrieval.

The smart-aggregate companion set is a route-family coverage matrix, not a
product scenario registry. Each operator-supplied case must prove that a query
maps to an already documented generic deterministic primitive such as
`journal_count`, `entry_time_after`, `term_presence`, or `field_equals`. Public
authority does not pin private query text, IDs, thresholds, expected counts, or
corpus observations.

These cases do not participate in search MRR/Recall/Precision calculations;
they are reported under `aggregate_eval` and `smart_aggregate_eval` so
aggregate regressions and smart-search route regressions are visible without
polluting retrieval metrics.

`aggregate_eval` exposes numeric `total_queries`, `passed_queries`, and
`failed_queries`; a `metrics` object; category summaries; `per_query` records;
and `failures`. Per-query records carry an operator-supplied ID plus
`eval_mode`, `command`, `count`, `exactness`, and `pass`. Public documentation
defines field semantics but deliberately supplies no private case ID, expected
count, pass rate, title, query, or threshold.

`smart_aggregate_eval` uses the same high-level shape, with per-query entries
adding `eval_mode: "smart_aggregate"`, `route_present`, and predicate-detail
fields such as `predicate_term` or `predicate_threshold` when applicable. It
validates that a natural-language smart-search query produced a top-level
`aggregate_result` with the expected deterministic aggregate contract:

The same aggregate fields are present for smart-aggregate diagnostics.
Per-query records add `eval_mode`, `route_present`, predicate-detail fields,
`unit`, and exactness/pass facts. Private IDs, predicate values, thresholds,
expected counts, and measured pass rates remain outside public artifacts.

#### Diagnostic-Only Mode

When `run_evaluation()` is called without an explicit `data_dir` (default/live
eval against real user data), aggregate companion checks and smart aggregate
route companion checks run in **diagnostic-only** mode. In this mode:

- `diagnostic_only` is set to `true`.
- `failed_queries` is always `0` — count mismatches do not fail the gate.
- `failures` is an empty list.
- Mismatches are reported as `diagnostic_observations` with `id`, `query`,
  `reason`, `expected`, and `actual` fields.

When `data_dir` is explicitly provided for a synthetic or private evaluation,
aggregate and smart aggregate route checks retain deterministic mismatch
accounting, including `failed_queries`, but the evaluation remains advisory and
does not decide CI or merge success. Blocking authority belongs only to the
separately executed public synthetic deterministic contracts and Core sentinel.

This is an eval-system extension, not a second Gold Set. Real-log diagnostic
queries should be promoted into `aggregate_queries` or `smart_aggregate_queries`
only after their expected counts, route criteria, and evidence criteria are
stable.

---

## index-tree

### 端点

```bash
life-index index-tree materialize --from 2026-03 --to 2026-06 --json
life-index index-tree materialize --from 2026-03 --to 2026-06 --incremental --json
life-index index-tree freshness --from 2026-03 --to 2026-06 --json
life-index index-tree ensure --from 2026-03 --to 2026-06 --json
life-index index-tree discover --from 2026-03 --to 2026-06 --facet location --facet project --json
life-index index-tree navigate --from 2026-03 --to 2026-06 --filter "location=London, United Kingdom" --filter "project=Life Index" --json
life-index index-tree navigate --entity-neighbors "Alice" --entity-relation works_on --json
python -m tools index-tree navigate --from 2026-03 --to 2026-06 --filter "project=Life Index" --json
```

`index-tree` 是 Index Tree Evidence Navigation 公共契约。Canonical navigation
主路径是 Index B 物化、freshness guard、facet 值发现、结构化导航和显式 entity-neighbor 遍历，供 host
agent 做有界候选集规划和读取。`nodes`、`lens`、`shadow` 是 debug-only legacy
诊断接口：保留兼容和内部排障，不作为 host-agent retrieval/navigation playbook，不应出现在
agent 面向的主流程示例中。

`nodes`、`lens`、`shadow` 不会写入或修改 journal、index、cache、attachment 或任何
durable data。`materialize` 只写 `.life-index/index-b/` 下可重建的导航文档和
`manifest.json` 哈希清单，不写 journal、attachment 或 durable truth source。
自 Index B schema `m31.index_tree.index_b.v1` 起，现役有效 day digest
（准入规则见 `docs/ARCHITECTURE.md` §4.8 *C3 现役日稿投影*）被确定性投影进
Index B：root/year/month frontmatter 携带 `entry_count`（仅用户条目，绝不被
digest 膨胀）、`digest_count`、`day_count`；月文档新增 `## Digest Pointers` 与
`## Digest Facets`；manifest 每个 scope 记录三个计数。digest 创建、纯元数据重写
或删除都会使相关 scope 的 source hash 失配并触发重建；未准入的 digest 文件不参与
投影，只在 `digest_skipped` 里逐项列出。
`freshness` 只读并比较 journal 内容哈希；`ensure` 在 Index B 缺失或陈旧时尝试刷新，
并在成功刷新后报告刷新后的 `freshness`。刷新失败则返回 journal fallback pointers。`discover` 只枚举调用方请求的 facet 值菜单；
`navigate` 只执行调用方给定的结构化谓词，不会从自然语言推断 facet、实体或关系。Journal 仍是唯一
truth source；index、lens、shadow report、Index B docs 和 manifest 都是可重建派生产物。

### 通用返回 Envelope

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.nodes",
  "generated_at": "2026-05-31T00:00:00Z",
  "data": {},
  "errors": []
}
```

错误时：

```json
{
  "success": false,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.lens",
  "generated_at": "2026-05-31T00:00:00Z",
  "data": null,
  "errors": [
    {
      "code": "INDEX_TREE_INVALID_SIGNAL",
      "message": "signal must be one of ['topic', 'people', 'project'], got 'mood'",
      "details": {"signal": "mood", "allowed": ["topic", "people", "project"]}
    }
  ]
}
```

### Debug-only legacy diagnostics

以下接口保留用于兼容、内部诊断和回归测试。Host-agent 查询流程应使用
`ensure`、`discover`、`navigate`；不要把 `nodes`、`lens`、`shadow` 当作事实检索、
facet 导航或 ranking API。

```bash
life-index index-tree nodes --level all --json
life-index index-tree nodes --level month --json
life-index index-tree lens --signal topic --json
life-index index-tree lens --signal people --json
life-index index-tree lens --signal project --json
life-index index-tree shadow --query "Alpha" --json
python -m tools index-tree nodes --level month --json
```

### `nodes`

`nodes` 是 debug-only legacy 诊断接口。它输出 root/year/month 节点摘要、
freshness、entry refs 和可导航 frontmatter 信号。所有路径均为相对
`LIFE_INDEX_DATA_DIR` 的 POSIX-style 路径；不得出现绝对路径。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.nodes",
  "data": {
    "truth_source": "journals",
    "level": "month",
    "nodes": [
      {
        "node_id": "month:2026-03",
        "level": "month",
        "relative_path": "Journals/2026/03/index_2026-03.md",
        "entry_count": 1,
        "freshness": "fresh",
        "entry_refs": [
          {
            "relative_path": "Journals/2026/03/life-index_2026-03-14_001.md",
            "signals": {"topic": ["work"]},
            "node_ref": {
              "type": "month",
              "node_id": "month:2026-03",
              "id": "Journals/2026/03",
              "path": "Journals/2026/03/index_2026-03.md"
            }
          }
        ],
        "signal_coverage": {
          "topic": {"entries_in_scope": 1, "present": 1, "parseable": 1}
        }
      }
    ]
  },
  "errors": []
}
```

### `lens`

`lens` 是 debug-only legacy 诊断接口。它输出 `topic`、`people`、`project`
三类 allowlisted frontmatter signal 的跨时间派生视图。它是 diagnostic aid，不是
事实裁决、host-agent 导航主路径或 persona/relationship judgment。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.lens",
  "data": {
    "truth_source": "journals",
    "privacy_level": "same_as_journals",
    "signal": "topic",
    "coverage": {"entries_in_scope": 2, "present": 2, "parseable": 2},
    "items": [
      {
        "value": "work",
        "count": 1,
        "node_refs": [{"type": "month", "node_id": "month:2026-03"}],
        "evidence_paths": ["Journals/2026/03/life-index_2026-03-14_001.md"],
        "freshness": ["fresh"]
      }
    ]
  },
  "errors": []
}
```

### `shadow`

`shadow` 是 debug-only legacy 诊断接口。它输出 Search Shadow Mode 诊断。它只报告
candidate narrowing、baseline subset 检查、stale/missing index disable reason 和
dropped-path evidence；不会改变 `search` 或 `smart-search` 默认 ranking / order /
output semantics，也不是 ranking API。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.shadow",
  "data": {
    "query": "Alpha",
    "enabled": true,
    "diagnostic_only": true,
    "baseline_paths": ["Journals/2026/03/life-index_2026-03-14_001.md"],
    "shadow_candidate_paths": ["Journals/2026/03/life-index_2026-03-14_001.md"],
    "recall_preserved": true,
    "dropped_paths": [],
    "default_search_mutated": false,
    "default_smart_search_mutated": false
  },
  "errors": []
}
```

### `materialize`

`materialize` 为指定月份范围写入确定性 Index B facet 导航文档。输出目录固定为
`.life-index/index-b/`，以 root/year/month 三层组织。文档包含
weather/location/topic/project/tag/people facet 的计数，以及指向下层导航文档或 journal
条目的相对路径。它同时写入 `manifest.json`，记录每个 root/year/month scope 的
journal 内容哈希和文档哈希。它不做 LLM 摘要，不改变 search / smart-search ranking。
带 `--incremental` 时，只重写陈旧 scope 及其受影响祖先，不重写仍 fresh 的 sibling
月份文档。仅含准入 digest（零条目）的月份同样会生成月文档，digest 永不缺席：root 与
year 文档的 `## Child Nodes` 表同时列出条目数与 digest 数，纯 digest 的年/月也出现在
其中。当前来源已不再产生的 scope（例如删掉最后一条 digest 的纯 digest 月）的过期
Index B 文档会被删除，路径记录在 `unlinked_docs`。渲染 Markdown 与计算 manifest
`source_hash` 使用同一份读取快照：一次读取同时带走条目字节哈希与准入 digest 的
`file_sha256`，因此渲染后的文件改动不会被误标成已刷新。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.materialize",
  "data": {
    "truth_source": "journals",
    "artifact": "index-b",
    "schema_version": "m31.index_tree.index_b.v1",
    "output_dir": ".life-index/index-b",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "entry_count": 42,
    "digest_count": 3,
    "day_count": 41,
    "digest_skipped": [],
    "year_count": 1,
    "month_count": 4,
    "facets": ["weather", "location", "topic", "project", "tag", "people"],
    "written_docs": [
      ".life-index/index-b/INDEX.md",
      ".life-index/index-b/Journals/2026/index.md",
      ".life-index/index-b/Journals/2026/03/index.md",
      ".life-index/index-b/manifest.json"
    ],
    "skipped_fresh_docs": [],
    "incremental": false,
    "freshness_before": {
      "fresh": false,
      "stale_scopes": ["root", "year:2026", "month:2026-03"],
      "fresh_scopes": [],
      "removed_scopes": [],
      "manifest_present": false
    },
    "dry_run": false
  },
  "errors": []
}
```

### `freshness`

`freshness` 只读当前 journals 和 `.life-index/index-b/manifest.json`，重算每个
root/year/month scope 的 source hash。任何 journal 或准入 digest 内容哈希、skip
ledger、manifest schema 版本、生成文档哈希、范围或 scope 缺失不匹配都会标为 stale
（原因包括 `source_hash_mismatch` 与 `schema_version_mismatch`）。manifest 里仍记录、
但当前来源已不再产生的 scope（例如删掉最后一条 digest 的纯 digest 月）同样标为 stale
（原因 `scope_removed`，并列入 `removed_scopes`），`materialize` 随后删除它的过期
文档。它不写入任何文件。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.freshness",
  "data": {
    "truth_source": "journals",
    "artifact": "index-b",
    "schema_version": "m31.index_tree.index_b.manifest.v1",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "entry_count": 42,
    "digest_count": 3,
    "day_count": 41,
    "digest_skipped": [],
    "year_count": 1,
    "month_count": 4,
    "fresh": false,
    "stale_scopes": ["root", "year:2026", "month:2026-03"],
    "fresh_scopes": ["month:2026-04", "month:2026-05", "month:2026-06"],
    "removed_scopes": [],
    "reasons": {"month:2026-03": "source_hash_mismatch"},
    "manifest_present": true
  },
  "errors": []
}
```

### `ensure`

`ensure` 是 consumer-friendly guard。它先执行 freshness check；若 Index B 陈旧或缺失，
则尝试 `materialize --incremental`。刷新成功时返回 `source: "index-b"`，
`freshness_before` 保存刷新前状态，`freshness` 保存刷新后状态。如果刷新失败，返回
`source: "journals"` 和 journal entry pointers，调用方应直接读取这些 journal 条目，
而不是把 Index B 缺失当作查询失败。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.ensure",
  "data": {
    "source": "journals",
    "artifact": "index-b-fallback",
    "date_from": "2026-03",
    "date_to": "2026-03",
    "entry_count": 1,
    "entries": [
      {
        "date": "2026-03-14",
        "title": "Fallback Work",
        "path": "Journals/2026/03/life-index_2026-03-14_001.md"
      }
    ],
    "fallback": {"used": true, "reason": "refresh failed"}
  },
  "errors": []
}
```

### `discover`

`discover` 在月份范围内返回一个紧凑的 facet 值菜单，供调用方 agent 自己选择相关值。
它只接受显式 facet 名称，不接受自然语言查询，不做相关性判断。当前支持的 facet 与
Index B 文档一致：`weather`、`location`、`topic`、`project`、`tag`、`people`。
默认菜单只包含这些前台元数据 facet。调用方也可以显式请求 `content_term`，返回指定
月份范围内 journal 标题和正文中已经出现的词项；这些值是语料观察结果，不是同义词、
概念词表或自然语言推断。遇到概念类问题时，调用方应先检查实际 facet 值菜单并从数据中
选择匹配值，不预设任何特定主题词表。

`project`、`people`、`location` 和 `tag` facet 会使用用户数据目录中的
`entity_graph.yaml` 显式 `primary_name` / `aliases` 做确定性规范化：`project` 只使用
project 实体，`people` 只使用 person 实体，`location` 只使用 place 实体，`tag` 允许所有
实体类型的精确图谱标签。`topic` 与 `weather` 不做规范化。无映射值保留 trim 后原值；
lookup key 使用 trim、空白折叠和 `casefold()`，但 canonical 输出保留图谱
`primary_name` 的原大小写。歧义 label fail-closed 为原值并在
`canonicalization.diagnostics` 中报告。图谱缺失或加载失败不会阻断导航；加载失败时
规范化降级为 no-op 并输出诊断。

顶层 `exhaustive` 由枚举事实推导而非硬编码 `true`：范围扫描完整执行
且未跳过任何候选时为 `true`；否则为 `false`，并在原生 `exhaustive_reasons` 数组中逐项
列出被跳过候选的 `{path, reason}`（digest 相关的跳过绝不混进这里，只出现在
`digest_skipped`）。

现役 day digest 以独立通道出现在菜单里：6 个元数据 facet 各自新增
`digest_values`（与用户条目 `values` 完全分开的列表，每项
`{"value", "count", "sample_digest_pointers"}`，每个准入 digest 每个 canonical
值至多计 1）；`content_term` **没有** `digest_values`——digest 正文词永不进入
`content_term` 词表。顶层另有 `scope_counts`
（`{"entry_count", "digest_count", "day_count"}`，`day_count` 是条目日期与准入
digest 日期并集的去重日历日数）、与之重复的顶层 `digest_count` / `day_count`，
以及 `digest_skipped`（全档未准入 digest 文件的 `{"path", "reason"}` 台账，reason
取 `invalid_filename_date` / `misplaced_digest` / `duplicate_day_digest` /
`unreadable_digest` / `invalid_digest` / `unreadable_directory`；与范围无关，
因为放错位置的 digest 没有明确的范围月）。同一响应还携带同语汇的 `retrieval_coverage`
（`retrieval_coverage.v1`）对象：`complete`/`partial` 与 `exhaustive` 一致，
`observed_total` 与 `returned` 均等于进入响应的范围条目数，`next_offset` 恒为 `null`
（无分页）。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.discover",
  "data": {
    "truth_source": "journals",
    "privacy_level": "same_as_journals",
    "source": "index-b",
    "artifact": "index-b",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "operation_model": "deterministic_navigation.v1",
    "selection_contract": "host_agent_selects_values; tool_executes_only",
    "exhaustive": true,
    "exhaustive_reasons": [],
    "facets": {
      "location": {
        "facet": "location",
        "value_count": 1,
        "values": [
          {
            "value": "London, United Kingdom",
            "count": 2,
            "sample_entry_pointers": [
              "Journals/2026/03/life-index_2026-03-14_001.md"
            ],
            "raw_values": ["London, United Kingdom"]
          }
        ],
        "digest_values": [
          {
            "value": "London, United Kingdom",
            "count": 1,
            "sample_digest_pointers": ["Journals/2026/03/digest_2026-03-15.md"]
          }
        ]
      }
    },
    "canonical_topics": ["create", "health", "learn", "life", "relation", "think", "work"],
    "canonicalization": {
      "status": "active",
      "canonicalization_hash": "sha256-like-hex",
      "diagnostics": []
    },
    "coverage": {"candidate_count": 2, "facet_count": 1},
    "scope_counts": {"entry_count": 2, "digest_count": 1, "day_count": 2},
    "digest_count": 1,
    "day_count": 2,
    "digest_skipped": [],
    "retrieval_coverage": {
      "schema_version": "retrieval_coverage.v1",
      "status": "complete",
      "observed_total": 2,
      "returned": 2,
      "next_offset": null,
      "partial_reasons": [],
      "limits_applied": []
    },
    "navigation_docs": [".life-index/index-b/INDEX.md"],
    "extension_points": ["entity_neighbors"]
  },
  "errors": []
}
```

### `navigate`

`navigate` 在已物化的 Index B 范围上执行确定性结构化导航。它只接受显式谓词：
`--filter facet=value`，重复 `--filter` 表示跨 facet 交集，同一个 filter 内的
`value1||value2` 表示该 facet 的确定性 OR。当前支持的 facet 与 Index B 文档一致：
`weather`、`location`、`topic`、`project`、`tag`、`people`。`content_term` 也可作为
显式过滤 facet，用于匹配调用方已从 `discover --facet content_term`、`search` 或其他
确定性读取中观察到的正文词项。工具不会从自然语言推断应该查哪个 facet；调用方 agent
负责规划和选择谓词。

facet filter 与 `discover` 使用同一套确定性规范化。调用方可以传规范名或显式 alias；
工具会在执行谓词前映射到同一 canonical value。alias lookup 大小写不敏感，显示值保留
图谱 `primary_name` 的原样大小写。规范化不改变 journal 事实来源，不猜测未写入图谱的
同义词，也不做模糊或标点启发式合并。`content_term` 是正文观察词，不使用
`entity_graph.yaml` alias 规范化。

关系型问题可使用同级确定性 op：`--entity-neighbors ENTITY`。调用方 agent 选择实体、
可选 `--entity-relation RELATION` 和 `--entity-max-hops N`；工具只遍历
`entity_graph.yaml` 中显式存在的关系边，返回相邻实体、连接边、关系类型、权重和边上
已经记录的 `supporting_journal_ids`。如果当前 graph 边没有支撑 journal id，工具不会猜测
journal 候选，`entry_pointers` 可为空；调用方可用返回的实体邻居继续规划下一步确定性读取或
搜索。

`navigate` 先执行 `ensure`。Index B fresh 或成功刷新时返回 `source: "index-b"` 和
本次范围涉及的 `navigation_docs`；刷新失败时可返回 journal fallback source。返回的
`entry_pointers` 是候选 journal 路径，调用方仍需用 `journal batch-get` 或 `journal get`
读取 journal 内容后才能引用为事实证据。

现役 day digest 作为**独立记录**参与匹配并单独返回，绝不混入
`count` / `entries` / `entry_pointers`（这三者 100% 仅用户条目，永不出现
`digest_*.md` 路径）：

- 顶层新增 `scope_counts` / `match_counts`（各含 `entry_count` / `digest_count` /
  `day_count`；`scope_counts` 描述过滤前的整个范围，`match_counts` 描述过滤后的
  匹配集，其中 `day_count` 是匹配条目与匹配 digest 的日期并集去重数），以及范围级
  `digest_count` / `day_count` / `digest_skipped`（语义同 `discover`）。
- 新增 `digest_pointers`（匹配 digest 的 rel_path 列表）与 `digests[]`：每项
  `{"kind": "digest", "date", "title", "display_label", "rel_path", "id",
  "revision", "written_by", "input_count", "input_paths", "matched_facets"}`。
  digest 的读取入口是 `digest show --date YYYY-MM-DD`（核对 `stale_reasons`），
  再用 `digests[].input_paths` → `journal batch-get` 验证用户原话——**绝不把
  digest 路径传给 `journal batch-get`**。
- 匹配规则（零泄漏 + 按记录 AND）：每个 digest 只用**自己存储的描述字段**满足
  全部 facet 条件；同一天的 write journal 与 digest 绝不合并字段凑条件；
  查询含任何 `content_term` 或 `entity_neighbors` 操作时 `digests` 与
  `digest_pointers` 必为空 `[]`（digest 永不进入正文词表或实体图）。
与 `discover` 相同，顶层 `exhaustive` 由枚举事实推导而非硬编码 `true`：
枚举完整执行且无跳过候选才为 `true`，否则为 `false` 并在原生 `exhaustive_reasons`
数组中逐项列出跳过项的 `{path, reason}`；同响应携带同语汇的 `retrieval_coverage`
对象（`complete`/`partial` 与 `exhaustive` 一致；`observed_total`=`returned`=进入响应
的范围条目数；`next_offset` 恒为 `null`）。注意区分：`entity_neighbors[]` 内每个操作
自带的 `exhaustive` 描述的是该次实体图遍历是否因 limit 截断，与本响应级枚举穷尽性是
两个不同字段。
对于干净的 facet 计数或枚举问题，当响应级 `exhaustive` 为 `true`（即
`retrieval_coverage.status` 为 `"complete"`）时，`count`、`entries` 和 `entry_pointers`
是穷尽候选源；调用方应仅读取支撑答案所需的有界 journal 条目（例如边界日期、代表条目
或用于消除日期缺口歧义的条目），不应在成功穷尽导航后默认重启宽泛搜索；
`exhaustive=false` 时应先核对 `exhaustive_reasons` 再决定下一步。

```json
{
  "success": true,
  "schema_version": "m31.index_tree.v1",
  "command": "index-tree.navigate",
  "data": {
    "truth_source": "journals",
    "privacy_level": "same_as_journals",
    "source": "index-b",
    "artifact": "index-b",
    "date_from": "2026-03",
    "date_to": "2026-06",
    "operation_model": "deterministic_navigation.v1",
    "operations": [
      {
        "type": "facet_value_filter",
        "facet": "location",
        "values": ["London, United Kingdom"],
        "match": "any"
      },
      {
        "type": "facet_value_filter",
        "facet": "project",
        "values": ["Life Index"],
        "match": "any"
      },
      {
        "type": "entity_neighbors",
        "entity": "Alice",
        "max_hops": 1,
        "relations": ["works_on"]
      }
    ],
    "implemented_extensions": ["entity_neighbors"],
    "exhaustive": true,
    "exhaustive_reasons": [],
    "count": 1,
    "entry_pointers": ["Journals/2026/03/life-index_2026-03-14_001.md"],
    "entries": [
      {
        "date": "2026-03-14",
        "title": "Facet Work",
        "path": "Journals/2026/03/life-index_2026-03-14_001.md",
        "matched_facets": {
          "location": ["London, United Kingdom"],
          "project": ["Life Index"]
        }
      }
    ],
    "entity_neighbors": [
      {
        "query": "Alice",
        "status": "ok",
        "resolved_entity": {
          "id": "person-alice",
          "type": "actor",
          "attributes": {"kind": "human"},
          "primary_name": "Alice",
          "aliases": []
        },
        "max_hops": 1,
        "relations": ["works_on"],
        "exhaustive": true,
        "neighbor_count": 1,
        "neighbors": [
          {
            "entity_id": "project-atlas",
            "entity_type": "project",
            "primary_name": "Atlas",
            "aliases": [],
            "hops": 1,
            "edges": [
              {
                "source": "person-alice",
                "target": "project-atlas",
                "relation": "works_on",
                "direction": "outgoing",
                "weight": 1.0,
                "supporting_journal_ids": [
                  "Journals/2026/03/life-index_2026-03-14_001.md"
                ]
              }
            ]
          }
        ]
      }
    ],
    "navigation_docs": [
      ".life-index/index-b/INDEX.md",
      ".life-index/index-b/Journals/2026/index.md",
      ".life-index/index-b/Journals/2026/03/index.md"
    ],
    "coverage": {
      "candidate_count_before_filters": 2,
      "candidate_count_after_filters": 1,
      "filter_count": 3,
      "facet_filter_count": 2,
      "entity_neighbor_operation_count": 1,
      "entity_neighbor_supporting_journal_count": 1
    },
    "retrieval_coverage": {
      "schema_version": "retrieval_coverage.v1",
      "status": "complete",
      "observed_total": 2,
      "returned": 2,
      "next_offset": null,
      "partial_reasons": [],
      "limits_applied": []
    },
    "fallback": {"used": false, "reason": null},
    "extension_points": ["entity_neighbors"]
  },
  "errors": []
}
```

### GUI / Consumer 边界

- GUI 只能消费 `index-tree` public JSON envelope；不得读取私有开发 artifact。
- GUI 不得把 lens / shadow diagnostic 当作 truth claim；展示时应保留 evidence paths / node refs。
- GUI 不得绕过 CLI 写入 `Journals/`、`attachments/` 或任何 durable data。
- `frontmatter_signals`、lens value、people/project/location 等 key 可能含真实人名、项目名或地点；隐私等级等同 journal。
- `shadow` 仅诊断，不是 ranking API。任何 search / smart-search ranking 变更必须另走授权和 recall-preservation gate。

### schema_version Policy

`index-tree` emits top-level `schema_version = "m31.index_tree.v1"`.
Existing fields and semantics are stable. Additive optional fields may be added
without a schema bump. Backward-incompatible shape or semantic changes require
a new schema version.

---

## timeline

<!-- M16-CONTRACT: timeline -->

### M16 Public JSON Contract: timeline

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the timeline was generated |
| `schema_version` | string | yes | `"m16.timeline.v0"` — top-level output schema version |
| `range` | array | yes | `[start_month, end_month]` as `"YYYY-MM"` strings |
| `entries` | array | yes | Timeline entry objects |
| `entries[].date` | string | yes | Entry date `"YYYY-MM-DD"` |
| `entries[].title` | string | yes | Entry title, exactly what the file says (empty for an untitled fragment) |
| `entries[].kind` | string | yes | File-name kind of the entry, e.g. `"fragment"` |
| `entries[].display_label` | string | yes | One display label (rule: `docs/ARCHITECTURE.md`, *条目标签规则*); show it when `title` is empty |
| `entries[].mood` | array | yes | Mood tags |
| `entries[].abstract` | string | yes | Entry abstract/summary |
| `entries[].path` | string | yes | Relative journal path |
| `total` | int | yes | Total number of entries |

#### Field Semantics

- `success`: whether the timeline was generated successfully.
- `range`: two-element array of the requested time range (YYYY-MM format, inclusive).
- `entries`: sorted by date ascending.
- `entries[].date`: the shared fragment date rule — frontmatter `date` text whose first
  10 characters have the shape `YYYY-MM-DD`, otherwise the date carried by the canonical
  fragment filename, otherwise `""`. A fragment whose frontmatter has no readable mapping
  root is still listed with empty metadata fields and its filename date. The rule itself
  lives in `docs/ARCHITECTURE.md` (*Metadata cache freshness*).
- `entries[].path`: relative path to the journal file.
- `total`: total count of entries in the response.

#### Error Behavior / Error Codes

**Known deviation**: `timeline` error handling is inconsistent with the unified error format.

- Invalid date format returns `{success: false, error: "Invalid date format..."}` where `error` is a **plain string**, not a structured `{code, message, details, recovery_strategy}` object.
- The `success` and `error` keys are present, but `error` does not conform to the unified error object format documented in the 通用规范.
- Runtime alignment to the structured error format is deferred to a post-M16 milestone.

#### schema_version Policy

`timeline` emits a top-level `schema_version` field set to `"m16.timeline.v0"`. Top-level field names and types are stable; new fields may be added without a version bump. A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

### 端点

```bash
life-index timeline --range <START> <END> [--topic <topic>]
python -m tools timeline --range <START> <END> [--topic <topic>]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--range` | string×2 | ✅ | — | 时间范围，两个 `YYYY-MM` 参数（起止月份，均包含） |
| `--topic` | string | ❌ | — | 按主题过滤 |

### 返回值

```json
{
  "success": true,
  "range": ["2026-01", "2026-03"],
  "entries": [
    {
      "date": "2026-01-15",
      "title": "项目启动",
      "kind": "fragment",
      "display_label": "项目启动",
      "mood": ["focused"],
      "abstract": "开始了新项目的开发...",
      "path": "Journals/2026/01/life-index_2026-01-15_001.md"
    }
  ],
  "total": 25
}
```

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- `entries` 按日期升序排列。
- `--topic` 过滤匹配 frontmatter `topic` 字段（列表中任一元素）。
- 日期格式错误时返回 `success: false`，`error` 字段含描述。

---

## on-this-day

<!-- M24-CONTRACT: on-this-day -->

### M24 Public JSON Contract: on-this-day

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the command succeeded |
| `command` | string | yes | Fixed `"on-this-day"` |
| `schema_version` | string | yes | `"m24.on_this_day.v0"` |
| `query` | object | yes | Echo of resolved query/date parameters |
| `query.date` | string | yes | Target date `"YYYY-MM-DD"` (defaults to today) |
| `query.month_day` | string | yes | Target month/day `"MM-DD"` used for matching |
| `query.years_back` | int | yes | Years lookback range used |
| `query.since_year` | int | yes | First prior year scanned |
| `query.until_year` | int | yes | Last prior year scanned; excludes target year |
| `matches` | array | yes | Array of match objects (may be empty) |
| `matches[].date` | string | yes | Entry date `"YYYY-MM-DD"` |
| `matches[].year` | int | yes | Entry year |
| `matches[].years_ago` | int | yes | How many years before target |
| `matches[].title` | string | yes | Entry title, exactly what the file says (empty for an untitled fragment) |
| `matches[].kind` | string | yes | File-name kind of the entry, e.g. `"fragment"` |
| `matches[].display_label` | string | yes | One display label (rule: `docs/ARCHITECTURE.md`, *条目标签规则*); show it when `title` is empty |
| `matches[].abstract` | string | yes | Entry abstract |
| `matches[].mood` | array | yes | Mood tags from the timeline entry |
| `matches[].path` | string | yes | Relative journal path (forward slashes only) |
| `matches[].source_command` | string | yes | Fixed `"timeline"` |
| `total` | int | yes | Count of returned matches |
| `evidence_paths` | array | yes | Array of relative paths |
| `source_contracts` | array | yes | `[{command: "timeline", contract: "M16 Public JSON Contract"}]` |
| `limitations` | array | yes | Human-readable limitation notes |
| `performance` | object | yes | `{timeline_calls, total_time_ms}` |
| `error` | object\|null | yes | Structured error on failure; `null` on success |

#### Field Semantics

- `success`: execution success. No matches is still `success: true` with `total: 0` and `matches: []`.
- `command`: always `"on-this-day"`.
- `schema_version`: `"m24.on_this_day.v0"`.
- `query.date`: the resolved target date in YYYY-MM-DD format (defaults to today).
- `query.month_day`: the same-month/day key used to filter timeline entries.
- `query.years_back`: the lookback range in years (`target_year - years_back` through `target_year - 1`).
- `query.since_year` / `query.until_year`: inclusive prior-year scan bounds.
- `matches`: sorted newest-first by date; excludes the target year.
- `matches[].path`: relative path with forward slashes only; no backslashes.
- `total`: count of matches actually returned (after `--limit` applied).
- `source_contracts`: identifies the upstream data source contract.
- `performance.timeline_calls`: number of timeline subprocess invocations.

#### Error Behavior / Error Codes

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E2401 | Invalid `--date` format | ask_user |
| E2402 | Invalid numeric bounds (`--years-back` or `--limit`) | ask_user |
| E2403 | Timeline subprocess/contract failure | retry |

#### schema_version Policy

`on-this-day` emits `schema_version = "m24.on_this_day.v0"`. Top-level field names and types are stable; new fields may be added without a version bump. A version bump will accompany any backward-incompatible change.

<!-- /M24-CONTRACT -->

### 端点

```bash
life-index on-this-day [--date YYYY-MM-DD] [--years-back N] [--limit N] [--json]
python -m tools on-this-day [--date YYYY-MM-DD] [--years-back N] [--limit N] [--json]
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--date` | string | ❌ | today | 目标日期 (YYYY-MM-DD) |
| `--years-back` | int | ❌ | 10 | 向前回溯年数 |
| `--limit` | int | ❌ | 20 | 最大返回条数 |
| `--json` | flag | ❌ | true | 输出 JSON（唯一格式） |

### 返回值

```json
{
  "success": true,
  "command": "on-this-day",
  "schema_version": "m24.on_this_day.v0",
  "query": {
    "date": "2026-05-19",
    "month_day": "05-19",
    "years_back": 10,
    "since_year": 2016,
    "until_year": 2025
  },
  "matches": [
    {
      "date": "2025-05-19",
      "year": 2025,
      "years_ago": 1,
      "title": "Example title",
      "abstract": "Example abstract",
      "mood": ["calm"],
      "path": "Journals/2025/05/life-index_2025-05-19_001.md",
      "source_command": "timeline"
    }
  ],
  "total": 1,
  "evidence_paths": [
    "Journals/2025/05/life-index_2025-05-19_001.md"
  ],
  "source_contracts": [
    {"command": "timeline", "contract": "M16 Public JSON Contract"}
  ],
  "limitations": [
    "Deterministic same-month/day recall aid; not narrative synthesis.",
    "Relies on timeline CLI subprocess for journal discovery."
  ],
  "performance": {
    "timeline_calls": 10,
    "total_time_ms": 500
  },
  "error": null
}
```

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- 通过 `timeline` CLI 子进程发现日志条目；不直接扫描 `Journals/**`。
- 排除目标年份的条目。
- `matches` 按日期降序排列（newest-first）。
- 所有路径为相对路径，仅使用正斜杠。

---

## aggregate

<!-- M16-CONTRACT: aggregate -->

### M16 Public JSON Contract: aggregate

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Command execution success (`not_measurable` is still success) |
| `schema_version` | string | yes | `"m16.aggregate.v0"` — top-level output schema version |
| `query` | string | yes | Caller-provided natural language query (may be empty string) |
| `command` | string | yes | Fixed `"aggregate"` |
| `metric` | string | yes | Computed metric name (e.g., `journal_count`, `entry_count`) |
| `unit` | string | yes | Aggregation unit: `day` / `week` / `month` / `entry` |
| `range` | object | yes | Parsed date range `{since, until}` |
| `predicate` | object | yes | Parsed predicate with `type`, `definition`, and type-specific fields |
| `result` | object | yes | `{count, denominator, exactness, confidence}` plus additive partial fields |
| `buckets` | array | yes | Per-unit group stats (empty for `entry` unit) |
| `matched_entries` | array | yes | Relative paths of entries matching the predicate |
| `excluded_entries` | array | yes | Relative paths of entries not matching |
| `unknown_entries` | array | yes | Entries that could not be evaluated (`{path, reason}`) |
| `evidence_paths` | array | yes | All participating relative paths (matched + excluded + unknown) |
| `limitations` | array | yes | Human-readable limitation notes |
| `performance` | object | yes | `{total_time_ms}` |
| `claim_envelope` | object | yes | M02/A+ evidence-based claim wrapper |
| `evidence_pack` | object | yes | M02/A+ aggregate-specific evidence pack |

#### Field Semantics

- `success`: execution success. `result.exactness = not_measurable` is still `success: true`.
- `command`: always `"aggregate"` even when invoked via the `analyze` alias.
- `result.exactness`: `exact` / `approximate` / `partial` / `not_measurable`.
- `result.confidence`: data quality signal (`high`/`medium`/`low`), not LLM opinion.
- `claim_envelope.schema_version`: `m02a.claim_envelope.v0`.
- `evidence_pack.schema_version`: `m02a.aggregate_evidence_pack.v0`.
- All output paths are relative; no absolute filesystem paths.

#### Error Behavior / Error Codes

Errors use the structured unified format with `command="aggregate"`:

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E0001 | Invalid input (bad format, unknown predicate, illegal unit) | ask_user |

For both `aggregate` and its `analyze` alias, invalid range, unit, and predicate inputs return `success: false`, `command: "aggregate"`, `error.code: "E0001"`.

#### schema_version Policy

`aggregate` emits a top-level `schema_version` field set to `"m16.aggregate.v0"`. Versioning in additive sub-structures is unchanged:
- `claim_envelope.schema_version = "m02a.claim_envelope.v0"` — stable; changes require a new version string.
- `evidence_pack.schema_version = "m02a.aggregate_evidence_pack.v0"` — stable; changes require a new version string.
- Top-level field names and types are stable; new fields may be added without a version bump.
- A `schema_version` bump will accompany any backward-incompatible change.

<!-- /M16-CONTRACT -->

> **Boundary SSOT.** `aggregate` owns deterministic counts, buckets, and claim
> envelopes over structured journal predicates. It does **not** own typed
> observation time series; use `trajectory` for field-value observations over
> time. It also does **not** replace `search` or `smart-search`; use those for
> retrieval and synthesis. Use `aggregate` only when the user question can be
> settled by a whitelisted predicate over a date range.

### 端点

```bash
life-index aggregate --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
python -m tools aggregate --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
life-index analyze --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
python -m tools analyze --range <since>..<until> --unit <unit> --predicate <predicate> [--query "..."] [--explain] [--json]
```

`analyze` is an alias for `aggregate`. It does not add a separate reasoning
engine; JSON output still uses `"command": "aggregate"` and the same
claim/evidence contract.

<!-- M16-CONTRACT: analyze -->

### M16 Public JSON Contract: analyze

#### JSON Shape / Top-Level Fields

`analyze` produces the **identical** JSON output shape as `aggregate`. The `command` field is always `"aggregate"`. See the `aggregate` M16 contract block for the full field table.

#### Field Semantics

All field semantics are identical to `aggregate`. The alias exists for user convenience; no separate processing pipeline or additional fields are involved.

#### Error Behavior / Error Codes

Error behavior is identical to `aggregate`: invalid inputs return `success: false`, `command: "aggregate"`, `error.code: "E0001"`. Error payloads always use `command: "aggregate"` even when invoked via the `analyze` alias.

#### schema_version Policy

Identical to `aggregate`: emits top-level `schema_version = "m16.aggregate.v0"`. Additive sub-structures carry their own version stamps (`m02a.claim_envelope.v0`, `m02a.aggregate_evidence_pack.v0`).

<!-- /M16-CONTRACT -->

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--range` | string | ✅ | — | 日期范围，格式 `YYYY-MM-DD..YYYY-MM-DD`（两端均包含） |
| `--unit` | enum | ✅ | — | 聚合单位：`day`、`week`、`month`、`entry` |
| `--predicate` | string | ✅ | — | 白名单谓词表达式（见下方） |
| `--query` | string | ❌ | `""` | 原始自然语言查询（仅存入输出，不参与计算） |
| `--explain` | flag | ❌ | false | 在输出中包含人类可读的谓词解释与局限性说明 |
| `--json` | flag | ❌ | false | 输出完整 JSON 契约 |

### 支持的聚合单位

| 单位 | 行为 |
|------|------|
| `day` | 按日历日聚合；同一日多条日志去重 |
| `week` | 按 ISO 周聚合（`YYYY-WNN`） |
| `month` | 按月聚合（`YYYY-MM`） |
| `entry` | 按单条日志文件计数，不做去重 |

### 支持的谓词

| 谓词 | 语法 | 数据要求 | 精确度 | 说明 |
|------|------|----------|--------|------|
| `journal_count` | `journal_count` | 仅需日期范围和日志路径 | `exact` | 统计每个聚合单位内的日志数量 |
| `entry_time_after` | `entry_time_after=HH:MM` | Frontmatter `date` 含时间部分或独立 `time` 字段 | `exact`（全部有时间字段）或 `partial`（部分缺失） | 日志时间戳晚于指定时间 |
| `term_presence` | `term_presence=TERM` | 全文检索覆盖标题、正文、摘要 | `approximate` | 日志内容中出现指定词项 |
| `entity_presence` | `entity_presence=ENTITY_ID` | Entity Graph 别名扩展 + 文本匹配 | `approximate` | 日志中出现指定实体（主名 + 别名） |
| `field_equals` | `field_equals=FIELD:VALUE` | Frontmatter 标量或列表字段 | `exact` | Frontmatter 字段值等于指定值（大小写不敏感）；列表字段匹配任一元素 |

> **⚠️ 重要**：`entry_time_after=22:00` 表示**日志写入/记录时间晚于 22:00**，不是实际入睡时间的证明。系统优先读取 frontmatter `date` 中的 ISO 8601 时间部分；若不存在，则回退到独立的 `time` 字段。若两者均缺失，对应条目进入 `unknown_entries`，精确度降为 `partial`，`count` 为确认下限而非完整计数。

### 返回值

```json
{
  "success": true,
  "query": "过去2天我有多少次晚睡",
  "command": "aggregate",
  "metric": "entry_count",
  "unit": "day",
  "range": {"since": "2026-03-14", "until": "2026-03-15"},
  "predicate": {
    "type": "entry_time_after",
    "threshold": "22:00",
    "definition": "journal timestamp later than 22:00; not proof of actual sleep time"
  },
  "result": {
    "count": 1,
    "denominator": 2,
    "exactness": "partial",
    "confidence": "high",
    "min_count": 1,
    "max_count": 2,
    "unknown_count": 1,
    "unknown_bucket_count": 1,
    "count_semantics": "partial_lower_bound"
  },
  "buckets": [],
  "matched_entries": ["Journals/2026/03/life-index_2026-03-14_001.md"],
  "excluded_entries": [],
  "unknown_entries": [
    {"path": "Journals/2026/03/life-index_2026-03-15_001.md", "reason": "no_time_field_available"}
  ],
  "evidence_paths": [
    "Journals/2026/03/life-index_2026-03-14_001.md",
    "Journals/2026/03/life-index_2026-03-15_001.md"
  ],
  "limitations": [
    "No reliable time-of-day field was available for one or more journal entries."
  ],
  "performance": {"total_time_ms": 45.2}
}
```

### 输出字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `success` | bool | 命令执行是否成功（`not_measurable` 仍视为成功） |
| `query` | string | 调用方传入的原始自然语言查询 |
| `command` | string | 固定为 `"aggregate"` |
| `metric` | string | 计算出的指标名，如 `journal_count`、`entry_count`、`term_presence_count`、`entity_presence_count`、`field_equals_count` |
| `unit` | string | 聚合单位 |
| `range` | object | 解析后的日期范围 `{"since", "until"}` |
| `predicate` | object | 解析后的谓词，含 `type`、`threshold`/`term`/`entity_id`/`field`/`value`（如适用）及 `definition` |
| `result.count` | int | 计算结果计数 |
| `result.denominator` | int | 范围内总候选单位数（如总天数） |
| `result.exactness` | enum | `exact` / `approximate` / `partial` / `not_measurable` |
| `result.confidence` | enum | `high` / `medium` / `low`；反映数据质量，非 LLM 意见 |
| `result.min_count` | int | additive；`exactness=partial` 时确认的下限计数 |
| `result.max_count` | int | additive；`exactness=partial` 时可能的上限计数（含未知条目） |
| `result.unknown_count` | int | additive；`exactness=partial` 时缺失数据字段的条目总数 |
| `result.unknown_bucket_count` | int | additive；`exactness=partial` 时仅含未知条目（无确认匹配）的桶数 |
| `result.count_semantics` | string | additive；`exactness=partial` 时为 `"partial_lower_bound"` |
| `buckets` | array | 非 `entry` 单位时的分组统计；每项含 `key`、`count`、`total`、`evidence_paths` |
| `matched_entries` | array | 谓词判定为 true 的日志相对路径 |
| `excluded_entries` | array | 谓词判定为 false 的日志相对路径 |
| `unknown_entries` | array | 无法评估的日志，每项含 `path` 和 `reason` |
| `evidence_paths` | array | 参与结果的所有相对路径（`matched` + `excluded` + `unknown`） |
| `limitations` | array | 人类可读的局限性说明 |
| `performance.total_time_ms` | float | 执行耗时 |
| `claim_envelope` | object | M02/A+ 证据化结论外壳，见下方 Claim Envelope 子节 |
| `evidence_pack` | object | M02/A+ aggregate 专用证据包，见下方 Aggregate Evidence Pack 子节 |

### Claim Envelope（`claim_envelope`）

`claim_envelope` 是 aggregate 结果的 additive 机器可读结论外壳。它不改变 `result` 字段语义，只把已有计数、精确度、谓词和局限性组织成未来 L3/L4 模块可组合的 claim。

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `m02a.claim_envelope.v0` |
| `claim_type` | enum | `measurable_exact` / `measurable_approximate` / `measurable_partial` / `not_measurable`，由 `result.exactness` 映射 |
| `source_command` | string | 固定为 `aggregate` |
| `query` | string | 原始自然语言查询（若调用方提供） |
| `metric` | string | aggregate 指标名 |
| `unit` | string | aggregate 单位 |
| `time_range` | object | 与 `range` 相同的日期范围 |
| `predicate` | object | 解析后的谓词 |
| `value` | int | 与 `result.count` 相同 |
| `denominator` | int | 与 `result.denominator` 相同 |
| `exactness` | enum | 与 `result.exactness` 相同 |
| `confidence` | enum | 与 `result.confidence` 相同 |
| `limitations` | array | 与 aggregate 局限性说明相同 |
| `evidence_pack_ref` | string | 固定为 `aggregate.evidence_pack` |
| `min_count` | int | additive；`exactness=partial` 时与 `result.min_count` 相同 |
| `max_count` | int | additive；`exactness=partial` 时与 `result.max_count` 相同 |
| `unknown_count` | int | additive；`exactness=partial` 时与 `result.unknown_count` 相同 |
| `unknown_bucket_count` | int | additive；`exactness=partial` 时与 `result.unknown_bucket_count` 相同 |
| `count_semantics` | string | additive；`exactness=partial` 时与 `result.count_semantics` 相同 |

### Aggregate Evidence Pack（`evidence_pack`）

aggregate 专用 `evidence_pack` 是 deterministic source map，不是 smart-search `--include-evidence` 的检索证据包。它列出本次 aggregate 判定涉及的日志路径、日期、角色和最小未来兼容钩子。

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | string | 固定为 `m02a.aggregate_evidence_pack.v0` |
| `source_command` | string | 固定为 `aggregate` |
| `query` | string | 原始自然语言查询（若调用方提供） |
| `time_range` | object | 与 `range` 相同的日期范围 |
| `predicate` | object | 解析后的谓词 |
| `items` | array | 证据项列表 |
| `index_scope` | object | 月度 Index Tree 导航锚点范围，见下方 `index_scope` 子节 |
| `retrieval_coverage` | object | additive：`retrieval_coverage.v1` 完整性权威对象，位于 evidence pack 内；投影规则见下 |
| `page_info` | object | 最小未来钩子，当前固定 `has_more=false`, `cursor=null`, `cursor_hint=null` |

投影规则：`status="complete"` 当且仅当（本次扫描为全树回退扫描，或导航索引月份目录与范围内实际存在的月份目录一致）**且**无可解析失败候选；否则为 `"partial"`，`partial_reasons` 仅使用闭集码（月份核对不一致 → `index_not_fresh`），可解析失败候选经既有 `limitations` 通道披露计数、不新造闭集码。`observed_total` 为本次观察到的候选路径数（`partial` 时为下界）；`returned` 为本次携带的 evidence 条数；`next_offset` 恒为 `null`。D2 注记：`page_info.has_more` 恒为 `false` 属真实性修复——aggregate 无分页，`has_more` 是 `next_offset` 的投影。

`items[]` 字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `path` | string | 日志相对路径，使用 `/`，不得为绝对路径 |
| `date` | string | 日志日期 |
| `role` | enum | `matched` / `excluded` / `unknown` |
| `bucket` | string | aggregate bucket key |
| `reason` | string | `unknown` 等状态的原因（如适用） |
| `index_node_ref` | object | 可选未来钩子，当前为月度 Index Tree 引用；不是完整 Index Tree API |

`index_node_ref` 字段（additive，月度引用）：

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | string | 固定为 `"month"` |
| `node_id` | string | 逻辑节点标识，格式 `month:YYYY-MM`（如 `"month:2026-03"`） |
| `id` | string | 物理月路径，格式 `Journals/YYYY/MM`（如 `"Journals/2026/03"`） |
| `path` | string | 月度索引文件相对路径（如 `"Journals/2026/03/index_2026-03.md"`） |

> `node_id` 与 `id` 构成月度节点的**双身份**：`node_id` 是逻辑标识（用于导航/分组/比较），`id` 是既有物理路径引用（用于文件系统定位）。`node_id` 为 additive 字段，现有消费者可忽略。

`index_scope` 字段（additive，范围级月度锚点）：

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | string | 固定为 `"month_range"` |
| `refs` | array | `since..until` 范围内所有月份的 `index_node_ref` 列表，按时间顺序排列 |
| `note` | string | 固定为 `"navigation anchors only; evidence items remain authoritative"` |

> `index_scope` 是导航辅助信息，不替代 `items[]` 中的证据路径。`refs` 列表由 `since`/`until` 日期范围确定性生成，不读取或写入文件系统，不包含 cursor/page 行为，不过滤证据。

### 精确度标签语义

| 标签 | 含义 |
|------|------|
| `exact` | 所有单元均使用可靠结构化数据完成布尔判定，无推断或启发式 |
| `approximate` | 谓词依赖检索召回（词项/实体存在），可能存在假阳性或假阴性 |
| `partial` | 部分条目有所需数据字段，部分缺失；`count` 为确认下限，附加 `min_count`/`max_count`/`unknown_count`/`unknown_bucket_count`/`count_semantics` 字段提供完整范围 |
| `not_measurable` | 所需数据字段缺失或不可靠；`count` 按惯例为 `0`，不得当作统计意义上的零 |

### 行为约束

- **只读**：`aggregate` 不创建、修改或删除任何日志、索引、Entity Graph 文件。
- **本地执行**：所有计算在用户本地完成，无内容上传。
- **沙盒兼容**：正确响应 `LIFE_INDEX_DATA_DIR` 指向临时目录的场景。
- **路径隐私**：输出路径均为相对路径，不含绝对文件系统路径。

### 限制与已知问题

- `analyze` is an alias for `aggregate`; JSON output still uses `"command": "aggregate"`。
- 复合谓词（如 `AND` / `OR`）在 MVP 中**不支持**。
- `term_presence` 和 `entity_presence` 使用大小写不敏感的简单子串匹配（`casefold()`），不做分词或语义扩展；计数为召回支撑，非现实世界行为的证明。
- `field_equals` 的 `FIELD` 限制为 `[A-Za-z_][A-Za-z0-9_]*` 模式；值为大小写不敏感的精确字符串匹配。列表字段匹配任一元素。不含目标字段的条目归入 `excluded_entries`。
- 性能目标：典型范围（< 5 年数据）< 2 秒；未针对 > 10,000 条日志做过专项优化。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E0001 | 无效输入（格式错误、未知谓词、非法单位等） | ask_user |

For both `aggregate` and its `analyze` alias, invalid range, unit, and
predicate inputs are returned as JSON error payloads with `success=false`,
`command="aggregate"`, and `error.code="E0001"`.

---

## trajectory

> **Boundary SSOT.** `trajectory` owns deterministic typed observation series:
> dated field values such as weight, sleep, mood, location, or project with
> evidence paths. It does **not** own counts, buckets, denominators, lower-bound
> semantics, or claim envelopes; use `aggregate` for those. A host agent may use
> trajectory output to interpret a trend, but the interpretation belongs to the
> host agent, not this tool.

### 端点

```bash
life-index trajectory --field {weight|sleep|mood|location|project} --range YYYY-MM..YYYY-MM
python -m tools trajectory --field weight --range 2025-01..2025-12
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| field | enum | ✅ | - | 提取字段: `weight`, `sleep`, `mood`, `location`, `project` |
| range | string | ✅ | - | 月份范围 `YYYY-MM..YYYY-MM` (含起止) |

### 返回值

```json
{
  "success": true,
  "command": "trajectory",
  "schema_version": "v1.1.1",
  "provenance": {
    "source_hash": "sha256:...",
    "tool_version": "1.1.1",
    "generated_at": "2026-05-23T10:00:00+00:00",
    "generator": "trajectory",
    "params_hash": "sha256:...",
    "fixture_version": null
  },
  "field": "weight",
  "range": ["2025-01", "2025-12"],
  "observations": [
    {
      "type": "weight",
      "value": 72.5,
      "time": "2025-01-15",
      "evidence_paths": ["Journals/2025/01/life-index_2025-01-15_001.md"]
    }
  ],
  "total": 1,
  "performance": {
    "files_scanned": 12,
    "total_time_ms": 15
  },
  "error": null
}
```

### 字段语义

- `observations`: 按时间升序排列的 typed observation 列表。
- `observations[].type`: 与 `--field` 一致。
- `observations[].value`: 提取值。`weight`/`sleep` 为数值; `mood`/`location`/`project` 为字符串。
- `observations[].time`: 来源日志的 `date` 字段 (YYYY-MM-DD)。
- `observations[].evidence_paths`: 指向来源日志文件的路径数组（相对 `LIFE_INDEX_DATA_DIR`）。
- `performance.files_scanned`: L2 `search` 返回并被 trajectory 处理的候选日志条目数；不是 trajectory 直接文件系统扫描计数。
- **只读语义**: 本命令不写入、不修改任何 L1 frontmatter 或 journal 文件。

### 错误码

| 代码 | 说明 | 恢复策略 |
|------|------|----------|
| E2601 | 无效 field | ask_user |
| E2602 | 无效 range 格式 | ask_user |

### 说明

- `trajectory` 是确定性的 typed-observation extractor，通过 L2 `search` CLI 子进程读取候选日志内容；不直接扫描 `Journals/**`，不直接读写 L1 文件。
- 各 field 的提取策略：
  - `weight`: frontmatter `weight_kg` + 正文 `体重: XX.X kg` / `weight XX.X kg` 模式。
  - `sleep`: frontmatter `sleep_hours` + 正文 `睡了 X 小时` / `slept X hours` 模式。
  - `mood`: 仅提取 frontmatter `mood` 字段，按档案原语言原样透传（不从正文或 emoji 推断或英译）。
  - `location`: frontmatter `location` + 正文 `在 XX` / `in/at XX` 模式。
  - `project`: frontmatter `project` + tags + 正文项目名模式。
- 默认路径无 LLM 调用，全部确定性提取。
- 支持 `LIFE_INDEX_DATA_DIR` 环境变量覆盖数据目录。

---

## recall

> **Deprecated compatibility wrapper**: `recall` is retained for existing
> integrations for one compatibility window. New host-agent flows should call
> `life-index search` directly. Use `life-index search --query "..." --no-semantic`
> for strict FTS-only retrieval, and `life-index search --query "..."` for the
> default deterministic search path.

<!-- GBRAIN-E-CONTRACT: recall -->

### recall Public JSON Contract

#### JSON Shape / Top-Level Fields

| Field | Type | Always Present | Description |
|-------|------|----------------|-------------|
| `success` | bool | yes | Whether the recall search succeeded |
| `schema_version` | string | yes | `"gbrain.recall.v1"` |
| `mode` | string | yes | Requested mode: `default` / `recall` / `deep` |
| `effective_mode` | string | yes | Actual mode used (may differ from `mode` on degradation) |
| `query` | string | yes | Search query string |
| `results` | array | yes | Array of search result objects from L2 (may be empty) |
| `source_command` | string | yes | L2 command used: `search --no-semantic` / `search` |
| `deprecated` | bool | yes | Always `true`; marks `recall` as a compatibility wrapper |
| `deprecation` | object | yes | Replacement guidance for new callers |
| `performance` | object | yes | `{total_time_ms}` |
| `error` | object\|null | yes | Structured error on failure; `null` on success |

#### Field Semantics

- `success`: search execution success. Empty results is still `success: true` with `results: []`.
- `mode`: the mode requested by the caller.
- `effective_mode`: the mode actually executed. `mode=deep` is retained as a compatibility alias and executes deterministic `recall`.
- `source_command`: identifies which L2 command was used — confirms subprocess boundary.
- `results`: extracted from L2 output (`merged_results` from `search`; `filtered_results` is tolerated for old internal compatibility).
- `deprecated`: marks this command as compatibility-only.
- `deprecation.replacement_command`: direct `search` command new callers should use.

#### Mode Behavior

| Mode | L2 Command | LLM? | Notes |
|------|-----------|------|-------|
| `default` | `search --no-semantic` | No | Compatibility alias for pure FTS keyword search. Use `search --no-semantic` directly in new flows. |
| `recall` | `search` | No | Compatibility alias for the default search path. Use `search` directly in new flows. |
| `deep` | `search` | No | Compatibility alias for deterministic recall. Stderr warning emitted. `effective_mode=recall`. Use `search` directly in new flows. |

#### Error Behavior / Error Codes

| Code | Meaning | Recovery Strategy |
|------|---------|-------------------|
| E2501 | Invalid mode value | ask_user |
| E2502 | Empty query | ask_user |
| E2503 | L2 subprocess failure | retry |

#### schema_version Policy

`recall` emits `schema_version = "gbrain.recall.v1"`. Top-level field names and types are stable; new fields may be added without a version bump.

<!-- /GBRAIN-E-CONTRACT -->

### 端点

```bash
life-index recall --mode {default|recall|deep} --query "..."
python -m tools recall --mode {default|recall|deep} --query "..."
```

### 参数

| 名称 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--mode` | enum | ✅ | - | 兼容模式：`default`（`search --no-semantic`）、`recall`（`search`）、`deep`（`search`，`effective_mode=recall`） |
| `--query` | string | ✅ | - | 搜索查询字符串 |

### 返回值

```json
{
  "success": true,
  "schema_version": "gbrain.recall.v1",
  "mode": "default",
  "effective_mode": "default",
  "query": "python",
  "results": [
    {
      "path": "C:/Users/.../Journals/2026/03/life-index_2026-03-01_001.md",
      "rel_path": "Journals/2026/03/life-index_2026-03-01_001.md",
      "title": "Python Learning",
      "date": "2026-03-01",
      "rrf_score": 0.85
    }
  ],
  "source_command": "search --no-semantic",
  "deprecated": true,
  "deprecation": {
    "message": "recall is a deprecated compatibility wrapper over search; new host-agent flows should call search directly.",
    "replacement_command": "life-index search --query ... --no-semantic",
    "compatibility_window": "command retained for existing integrations"
  },
  "performance": {
    "total_time_ms": 50
  },
  "error": null
}
```

### 行为约束

- **只读**：不创建、修改或删除任何文件。
- 通过 subprocess 调用 L2 `search`；不直接 import L2 内部模块。
- `recall` 是兼容壳，不是独立检索能力。新调用方应直接使用 `search`。
- `default` 和 `recall` 模式：零 LLM 调用。
- `deep` 模式：作为确定性 `recall` 兼容别名执行，stderr 输出警告。
- `--use-llm` 已退役；传入该 flag 会被 CLI 参数解析拒绝。
- 保留 `LIFE_INDEX_DATA_DIR` 环境变量传递给子进程。

---
