# Grounded Query Playbook

Use this playbook for time-scoped evidence, facet/count/enumeration answers,
cross-facet questions, magazine-style analysis, or an explicit `GROUNDED` /
`PARTIAL` / `UNGROUNDED` status request.

1. Treat planning, multi-hop reasoning, interpretation, and synthesis as host
   agent work. Life Index tools provide deterministic search, navigation, read,
   and validation surfaces.
2. Classify the query shape yourself, then use deterministic tools as
   executors. The tools must not infer which facets to search from natural
   language. For time-scoped, facet, count, enumerate, or cross-facet questions,
   first ensure Index B navigation and inspect the available value menu:
   `life-index index-tree ensure --from YYYY-MM --to YYYY-MM --json`.
   `life-index index-tree discover --from YYYY-MM --to YYYY-MM --facet tag --facet topic --facet project --facet location --json`.
   For concept-style questions, inspect the actual facet value menu first and
   choose matching values from the data. Do not preload a fixed vocabulary for
   any specific topic. Project, people, location, and tag menus may show
   canonical values derived from explicit `entity_graph.yaml` aliases; use
   `raw_values` only to understand which written labels were grouped. Do not
   invent alias mappings that are not present in the graph. If the frontmatter
   facet menu does not expose useful values, request observed journal-body terms
   explicitly with
   `life-index index-tree discover --from YYYY-MM --to YYYY-MM --facet content_term --json`.
   Treat `content_term` values as exact corpus terms, not synonyms. If the menu
   still does not expose useful values, fall back to keyword/entity-weighted
   discovery.
3. Pick relevant facet values yourself from the discover menu, then use
   structured Index B navigation before journal reads:
   `life-index index-tree navigate --from YYYY-MM --to YYYY-MM --filter facet=value --json`.
   Read the reported root/year/month navigation docs and use the returned
   `entry_pointers` as the bounded candidate set. Repeated `--filter` arguments
   are intersections; `value1||value2` is a deterministic OR inside one facet.
   Use discovered canonical values where available; explicit graph aliases are
   also accepted by the navigation tool and resolve deterministically.
   For relationship-shaped questions, choose the relevant entity and optional
   relation type yourself, then call
   `life-index index-tree navigate --entity-neighbors "Entity Name" --entity-relation relation --json`.
   This operation only traverses explicit `entity_graph.yaml` edges and returns
   neighboring entities plus any edge-level supporting journal ids already
   present in the graph; it does not infer relationships or journal evidence.
   When ordinary keyword search or conversation mentions a person or nickname
   whose identity or relationship is incomplete in the retrieved text—or appears
   to be an important person not yet recorded in the graph—optionally run a
   lightweight `life-index entity profile --name "..." --json` or
   `index-tree navigate --entity-neighbors` check on demand (do not mechanically
   query the graph on every turn).
   If the response source is `journals`, use the returned fallback entry
   pointers directly.
   For clean facet count or enumeration questions, use `navigate`'s exhaustive
   `count`, `entries`, and `entry_pointers` (note the list field is `entries`,
   not `candidates`) as the candidate/count source. Read
   only the bounded journal entries needed to support the answer, such as
   boundary dates, representative rows, or entries that disambiguate a date
   gap. Do not restart with broad search after a successful exhaustive
   navigation unless the user asks for semantic facts beyond the selected
   facets.
   Do not use `index-tree nodes`, `index-tree lens`, or `index-tree shadow`
   for normal host-agent retrieval/navigation. They are debug-only legacy
   diagnostics retained for compatibility; the agent-facing navigation path is
   `ensure` -> `discover` -> `navigate`.
   Day digests travel through the same navigation as a separate, clearly
   separated record channel. `discover` exposes each metadata facet's
   `digest_values` next to the user-entry `values`; `navigate` returns matched
   digests in `digest_pointers` / `digests[]` and counts in `scope_counts` /
   `match_counts` (`entry_count` / `digest_count` / `day_count`). `entries`
   and `entry_pointers` stay 100% user-entry-only: a `digest_*.md` path never
   appears in them. A digest matches only out of its own stored descriptive
   fields (per-record AND: a write journal and a digest on the same day never
   combine fields to satisfy one AND query), and a query containing any
   `content_term` or entity operation always yields empty `digests` — digests
   never enter content-term vocabularies or the entity graph.
   To read a matched digest, run
   `life-index digest show --date YYYY-MM-DD` (check its `stale_reasons` to
   know whether the day has drifted since the digest was written), then verify
   the user's verbatim words through the digest's `inputs[]` with
   `life-index journal batch-get` on the input fragment paths. Never pass a
   digest path to `journal batch-get`; digests are read via `digest show`, and
   fragments remain the only verbatim evidence.
4. Read only bounded candidates through stable domain tools:
   `life-index journal batch-get --path Journals/YYYY/MM/name.md --path Journals/YYYY/MM/other.md`.
   Do NOT call journal get repeatedly for multiple candidates; if there are
   two or more paths, use one `journal batch-get`.
   Use `life-index journal get --path Journals/YYYY/MM/name.md` (or MCP
   `journal_get`) for a single candidate. Use `life-index smart-search` or
   `life-index search --compact` (or MCP `search(compact=true)`) for routine
   keyword/entity-weighted discovery paths so only the primary level array is
   returned without duplicated L2/L3 arrays or full metadata blobs, then feed
   discovered exact paths back into `journal batch-get` or `journal get`.
   Do not use `life-index recall` in new playbooks; it is a deprecated
   compatibility wrapper over `search`.
   Do not use ad hoc `grep` or broad full-directory reads.
5. Ordinary count, facet, enumeration, cross-facet, and time-scoped answers use
   bounded evidence and honest uncertainty without requiring `answer.insights[]` or a
   `GROUNDED` / `PARTIAL` / `UNGROUNDED` status.
6. Only for magazine-style analysis or an explicit grounded-status request,
   return the magazine answer shape:
   `answer.insights[]` where each item has `quote`, `interpretation`, and
   `evidence_refs`, plus `answer.summary` as connective prose. Every factual
   date, count, location, event, or conclusion must be covered by cited
   insights. If the answer includes an aggregate count, include a dedicated
   insight whose `interpretation` repeats the exact count and whose
   `evidence_refs` cover the counted journal entries.
7. When returning an explicit grounding status, never mark an answer `GROUNDED`
   with zero citations, missing journal IDs, or facts that only come from hidden
   session memory. If evidence is insufficient or validation fails, return
   `PARTIAL` or `UNGROUNDED` with a concrete gap.

## Search And Smart-Search Consumption

For ordinary discovery, map the user's intent to deterministic parameters:

| User intent | Recommended parameters |
|---|---|
| Work journals | `--topic work` |
| Last year's entries | `--date-from 2025-01-01 --date-to 2025-12-31` |
| Entries about a person | `--people NAME` |
| Entries containing a term | `--query "TERM"` |
| Concept / several wordings | `--query "the user's words" --also "TERM1" --also "TERM2"`: one call, one ranked list, one `retrieval_coverage` check. Wordings only add entries; the user's own words decide the order |
| Entries that must contain several words | `--query "TERM1 AND TERM2"`, only when the user set that condition; `overview` cannot show what it excluded |
| Entries with a mood | `--mood MOOD` |
| Entries for a project | `--project PROJECT` |
| Literal / exact wording claim | `--query "TERM"` to locate candidates, then verify the exact text with `life-index journal get` / `journal batch-get` (`search` expands via the Entity Graph; `--no-semantic` is a deprecated no-op and does not disable expansion) |

`search` and `smart-search` execute retrieval; they do not decide the user's
conclusion. The search procedure (understand, one call with several wordings,
read `overview`, at most three rounds, read the originals) is in `SKILL.md`.
`smart-search --include-evidence` uses the same engine as `search` and adds an
evidence pack.

The number of entries that match is not the number that answer the question:
`overview.by_match_level.partial` counts entries sharing only some of the words.
Results are ordered by match level, so when all entries containing something are
wanted, page until the first `partial` entry that has no `matched_wordings` (an entry
answering only another wording is `partial` too), then judge whether going on is
worthwhile, and say where you stopped.
Inspect `query_plan.sub_queries`, `query_plan.strategy`, `agent_instructions`,
`answer_scaffold`, `filtered_results`, and `evidence_pack`, then perform query
rewrite, multi-hop calls, interpretation, and synthesis in the host agent.
Never invent evidence or treat `entity_expansion` as a filter or adjudicator;
use it only to explain alias or relationship attribution.

Retrieval threshold and completeness: `life-index search` runs with
a fixed internal `min_relevance=0`. `min_relevance=0` is the intentional Phase 1 recall-first default: search passes an explicit zero token-match threshold and thereby bypasses the legacy high-frequency dynamic threshold; this is by design, not an omission.
`min_relevance=0` is fixed inside `search` itself; it is not a host-callable CLI flag. The host agent must never attempt `--min-relevance`, and must not pass any relevance-threshold argument when re-running or paginating a query; the identical min_relevance of the mechanical recipe below is held by that internal default.
Whether a search has seen the whole admitted set is governed by the returned
`retrieval_coverage` object (`retrieval_coverage.v1`), not by the legacy
`total_*` fields alone: `status: "complete"` is the only proof of completeness,
`next_offset` only says the same deterministic query can mechanically continue
(page forward by exactly that value; level 1/2 windows paginate
`l1_results`/`l2_results`), and any `partial_reasons` entry names the honest
gap.

`smart-search` `filtered_results` is a bounded discovery scaffold, not a completeness authority.
When the answer depends on the full set, a count, or an enumeration,
the completeness decision belongs to `search` and its `retrieval_coverage.v1` object.

`smart-search` responses also carry their own top-level `retrieval_coverage.v1`
(additive public contract as of Phase 2A): it is the single completeness
authority for that response window, and `filtered_results` is a bounded window
of at most 15 candidates — never treat it as the user's whole journal record
set.

Mechanical full-set consumption for the host agent:

1. When the full set is needed, prefer re-running the same deterministic query/filter/level/min_relevance as `search --limit 0`. If `overview.total_matches` is in the hundreds or more, page instead (step 2) with `--compact`, or narrow by year using `overview.by_year`.
2. If you paginate instead, change only `offset` to the returned `next_offset` on each call,
   deduplicate the accumulated set by the stable journal `rel_path`, and
   stop only when `next_offset` is null. If `overview.result_set` changes between pages, entries were added or moved: start again from the first page. A live cursor or any single page never proves completeness.
   For `smart-search`, continue with the same query plus the public `--offset`
   parameter set to the returned `next_offset` (identical deterministic
   query/filter/date semantics), and disclose `partial_reasons` entries such as
   `child_failed` honestly instead of treating safe partial results as the full
   record set. `has_more` only means a mechanical next page exists; it never
   encodes partial status — completeness is decided solely by
   `retrieval_coverage.status` / `partial_reasons`.
3. Only `status: "complete"` proves that one response carries the whole admitted set. If the final state is still `partial`,
   disclose `partial_reasons` and `limits_applied` to the user in natural language; never silently claim "all".
4. A `complete` on a narrowed query/filter proves only that the narrowed admitted set is complete.
   Unless the narrowing forms a provably exhaustive and non-overlapping partition of the original scope,
   multiple narrow `complete` results must not be presented as the original wide question being complete;
   disclose that the original question remains partial/unfinished.
5. `success: false` with `E0301` and `reason=retrieval_resource_bound` is not a zero-result answer.
   Narrow the date/topic/person/project/entity/facet scope, or switch to
   `index-tree ensure` -> `discover` -> `navigate`, then retry. If the request still exceeds the bound,
   report the returned `observed`/`bound` and the unfinished state honestly; do not guess a conclusion.
6. Never substitute the legacy `total_found` / `total_matches` / `total_available` / `has_more` projections for the coverage authority.

Consume `evidence_pack.diagnostics.retrieval_outcome` as follows:

| Outcome | Host-agent action |
|---|---|
| `ok` | Consume the bounded results normally. |
| `weak_results` | State low confidence and use `suggestions` to refine the query. |
| `no_confident_match` | State that no confident match was found; suggest another term or filter. |
| `zero_results` | Report an empty result and use `suggestions` to broaden the query. |

These diagnostics are deterministic and advisory. If the request is too vague
to form a meaningful query or filter, clarify first. Never disguise tool failure
as an empty result, and never claim a raw result list is the final user answer.
If the user next asks to edit, summarize, or compare, switch workflows
explicitly instead of mixing the operations implicitly.

## Aggregation And Heuristic Evidence

Use this procedure for count, compare, trend, or summary questions that cannot
be answered directly by a structured `aggregate` or `trajectory` result:

1. Extract the time window and structured filters first.
2. Prefer hard evidence: explicit frontmatter, direct journal statements, and
   deterministic index, timeline, or metadata values.
3. If more candidates are needed, use the bounded navigation/search procedure
   above and expand the query only around the same user question.
4. Classify every candidate as `MATCH`, `NO_MATCH`, or `UNCERTAIN`.
5. Return the count, comparison, trend, or summary while separating confirmed
   conclusions from heuristic inference.

Do not treat `search`'s `total_found` as the answer unless the user asks only
how many search hits were returned. Hard evidence is a structured field or
explicit statement. Soft evidence is an indirect proxy such as a late writing
time or wording like “熬夜/很困/准备睡”. Uncertain evidence cannot support a
claim by itself. Soft evidence may support only downgraded language such as
“high probability”, “possible”, or “cannot confirm”; never encode the heuristic
as a CLI rule or invent a one-off product workflow for it. The CLI supplies
evidence; the host agent owns classification, aggregation, explanation, and an
honest account of limitations.
