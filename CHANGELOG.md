# Life Index Changelog

This changelog records user-visible releases for the Life Index CLI line.

Versioning follows [`docs/VERSIONING.md`](docs/VERSIONING.md). Earlier exploratory tags are treated as pre-contract history and no longer define formal release semantics.

## [Unreleased]

## [2.1.0] - 2027-01-01

### What users get

- **Recall-first search rebuilt from the ground up.** Search now indexes single characters, treats every query term as ranking evidence (`OR`) ordered by `match_level` (`literal`, `all_terms`, `partial`) and BM25, keeps original Chinese punctuation and line breaks in lossless FTS previews (`TOKENIZER_VERSION=3`, automatic one-time rebuild), puts a single day's own entries first for date-only questions, opens every response with an `overview` (totals, next page, outside-filter counts), and supports `--also` for alternative wordings.
- **Deterministic attachment search & counts in one call.** `life-index search --has-attachments` and MCP `search(has_attachments=true)` return every entry with attachments in a single fast call (even without `--query` and without the 100-item unfiltered cap), while `search`, `smart-search`, and `journal get/batch-get/list` all project the same deduplicated `attachment_count` (cache auto-upgrades to `v2.4.0`).
- **Incremental attachment add/remove on raw fragments.** `life-index edit --add-attachment` and `--remove-attachment` now work on raw fragments (`kind: fragment`) as well as structured journals, keeping the fragment's original words and `fragment note` region byte-for-byte untouched while automatically extracting compact photo EXIF facts.
- **Recoverable delete and restore.** `life-index journal delete` (`--dry-run` + `--apply --expected-sha256`), `journal restore`, and `journal list --deleted` move entries and their unshared attachments out of the live archive safely, leave referring entries untouched (flagging removed links in `deleted_related_entries`), and restore everything byte for byte.
- **Hardened archive integrity and GUI/Host-Agent interoperability.** Malformed `entity_graph.yaml` or alias overlaps never crash writes or searches, out-of-vocabulary topics save with an in-place fix warning, `search --entry-kind`, read-only `digest list`, single-entry `backlinked_by_items`, MCP `_meta`, session `file_sha256`, standing-document `--dry-run` diffs, and structured `SKILL.md` slices make GUI 2.0 and host agents faster and safer.

### Included in this release

#### Added

- **Incremental attachment add/remove on raw fragments (`edit --add-attachment` / `--remove-attachment`):** New-form raw fragments (`kind: fragment` + durable `id`) now accept `--add-attachment` and `--remove-attachment` alongside factual `--set-location` / `--set-date` / `--set-links`, keeping the fragment's original body and `fragment note` region strictly byte-immutable (`content_modified: false`) while still refusing raw bulk `attachments` overwrite, body edits, identity fields, interpretation fields, and `weather` with `E0505`. Added shared read-only EXIF extraction parity (`compact_attachment_exif`) so photos attached via `edit --add-attachment` populate compact `attachments[].exif` and `attachment_exif`, and refreshed `SKILL.md`, `references/FRAGMENT_PLAYBOOK.md`, and `docs/GUI_2_0_CONTRACT.md` §4.7 so both GUI and Host Agents (Alfred) can attach/detach on fragments directly.
- **Deterministic attachment search & `attachment_count` projection (`search`, MCP `search`, `journal get/batch-get/list`, `smart-search`):** Added `--has-attachments` to `life-index search` and `has_attachments: true | null` to MCP `SearchParams` (`false` is rejected to protect recall-first semantics; supports filter-only enumeration without `query`, full L1/L2/L3 AND intersection, and `retrieval_coverage.v1` without the 100-item unfiltered cap). Every search result item (both default and `--compact`) and every `journal get`/`batch-get`/`list` item now carries the shared zero-disk-IO `attachment_count` (deduplicated local archive refs across frontmatter `attachments` and original body, excluding external URLs, bare folder mentions, and notes). Bumped `metadata_cache` schema to `v2.4.0` (`attachment_count INTEGER`, automatic one-time rebuild), made `source_safe=True` (MCP) read live files for window annotations instead of stale cache rows, and hardened `normalize_attachment_entries()` against malformed frontmatter scalars.
- **Delete an entry, and get it back:** `life-index journal delete` takes one journal or fragment out of the archive together with the attachments only it uses; `journal restore` returns everything byte for byte, and `journal list --deleted` shows what can be restored. `--dry-run` reports what is affected, and `--apply` needs the `file_sha256` it returned, so an entry that changed in between is never removed. Entries that link to a deleted one are not rewritten; reading them names the link in `deleted_related_entries`. A deleted number is never given to another entry, and a late retry of a deleted fragment answers `deleted: true` instead of writing it again.
- **A question that is only a day shows that day first:** For "12月21日", `2026/12/21` and other spellings of one calendar day, entries of that day come before entries that merely mention it.
- **Search finds everything it contains:** Search used to depend on how a Chinese sentence was cut into words, required several words to match at once, and dropped the rest, so an entry could stay invisible even when its exact words were typed. The index now holds single characters, and every word of a question is evidence that ranks entries instead of a condition that excludes them. Results are ordered by how much of the query they contain (`match_level`: `literal`, `all_terms`, `partial`) and by standard BM25 relevance within each level; `search_rank` always equals the listed position. The index is rebuilt automatically once.
- **A time in a question ranks, it no longer filters:** "第一天上学" was read as a date and hid every other entry. Entries of a named time now come first and the others follow. Explicit date options still filter.
- **Every search response opens with an `overview`:** The number of matching entries, how to get the next page, how they spread over match levels and years, and how many matches lie outside the given filters now come before any result, so a page of 20 can no longer pass for the whole answer. `result_set` shows when the archive changed between two pages.
- **`--also` for other wordings (`search`, `smart-search`, MCP `search`):** Synonyms, colloquial names or another language can be searched together with the user's own words in one call. They only add entries; the user's words still decide the order.
- **`smart-search` searches the whole question:** It used to search the first three extracted words separately and to turn a guessed time into a filter. It now asks the same engine as `search` the whole question, once.
- **Search says what it cannot do instead of guessing:** `NOT` with nothing before it used to be dropped, which returned exactly the entries it excluded; it is now refused with the correct form, and `AND NOT` works. Date, year and month filters go by the date in the entry, also after it was corrected, and `--year` / `--month` work without a query. Full-width letters, half-width kana, Korean, dates such as `2026/3/1` and emoji are found as typed. The built-in lists of particular words (spelling, translation, and a warning that called ordinary queries such as "猫" or "过年" too short) are gone; wordings come from the caller through `--also`.
- **The default `search` output carries only the current page:** `l2_results` and `l3_results` used to hold every match whatever the page size. They now hold the entries of the page; totals are in `overview`.
- **Equal matches come newest first** instead of oldest first.
- **Text may start with a dash:** `search`, `smart-search` and `edit` accept values such as `-5度` or a `---` line on the command line instead of failing as an unknown option.
- **Counting questions in `smart-search` keep their results:** `aggregate_result` is added to the normal response, which now always carries `overview` and `retrieval_coverage`.
- **Topic vocabulary warning on `write` / `edit`:** A topic outside the vocabulary (including a case variant such as `Work`) used to be saved silently and then missed by topic filters. The entry is still saved as given, and the result now carries a `warnings` item with the valid topics and a `life-index edit --set-topic` command that corrects it in place. Existing entries are untouched.
- **Per-session setup check in `SKILL.md`:** Every new session, including on a new agent host, now starts with a short check of the launcher, skill installation, and optional MCP registration. Missing pieces are offered to the user and installed only with consent; the CLI remains fully usable without MCP.
- **Structured `SKILL.md` slices & pre-injected session-brief compatibility (P0-1):** Added stable HTML comment slice markers (`SKILL_SLICE:STEWARD`, `SKILL_SLICE:CAPTURE`, `SKILL_SLICE:RETRIEVAL`, `SKILL_SLICE:CONSTRAINTS_AND_WORKFLOWS`, `SKILL_SLICE:REFERENCE_INDEX`) alongside existing routing markers so harnesses can compose minimal prompt slices without duplicating rules, plus an L0 note that a host-pre-injected `brief --view session` snapshot satisfies the opening briefing without a redundant tool call. Also added a host-agnostic Daily Digest prompt template and minimal-permission reference to `references/ONBOARDING_PLAYBOOK.md`.
- **Canonical MCP tool `_meta` & `index-tree discover` `canonical_topics` (P0-2):** Every projected MCP tool now carries standard `_meta` (`method_id`, `operation_class`, `derived_state_effect`, `derived_state_paths`, `derived_state_rebuildable`) derived from `CAPABILITY_REGISTRY` while keeping `annotations.readOnlyHint` physically honest (`search` remains `readOnlyHint=false` because it may refresh rebuildable `.index` state, with `_meta.operation_class == "read"`). `life-index index-tree discover --json` now also exposes sorted read-only `canonical_topics` (`VALID_TOPICS`) even on an empty archive.
- **O(1) `file_sha256` on standing-document session views (P1-4):** `life-index steward show --view session`, `life-index user-profile show --view session`, and `life-index brief --view session|day` now include `file_sha256` (`null` when the file does not exist) so callers can verify standing-document freshness without being disturbed by per-second `as_of` / `current_time` changes.
- **Read-only `--dry-run` diff preview for standing-document writes (P2-5):** Added `--dry-run` to `life-index steward write` and `life-index user-profile write`: runs the full `expected_sha256` optimistic-concurrency precondition, grammar, quote-source, and `withdrawn` validation without creating directories, locks, files, or `.revisions/`, returning `dry_run: true`, `write_outcome: "preview"`, predicted `file_sha256`, `previous_sha256`, and a structured `diff` (`added`, `changed`, `withdrawn`).
- **Search `--entry-kind` filtering & constitutional read-only `life-index digest list`:** Added `--entry-kind journal|fragment` (repeatable or comma-separated, active even without `--query`/`--date`, applied before pagination, rejecting `digest` with `E0001` per `CHARTER.md §1.10` C3) to `life-index search`, and added strictly read-only paginated `life-index digest list [--limit N] [--offset M] [--date-from YYYY-MM-DD] [--date-to YYYY-MM-DD]` scanning `Journals/` via `scan_digest_admission()` without touching SQLite/FTS5/`metadata_cache`.
- **Additive `backlinked_by_items` on single-entry readers & `display_label` parity:** Added strictly additive 4-field `backlinked_by_items` (`{rel_path, display_label, date, entry_kind}`) to single-entry `life-index journal get` and `life-index digest show` (deliberately excluded from `journal batch-get` to avoid 50×N payload bloat; digest backlink sources derive `entry_kind: "digest"` and `date` from filename with `display_label: null` and never enter `metadata_cache`), while adding lightweight `display_label` to both `journal get` and `journal batch-get` without altering `content` or metadata-only `edit`.

#### Fixed

- **Attachment links in every standard notation:** `![](<a b.png>)` and links with a title are now recognised by `verify`, `maintenance audit` and `journal delete`; they used to be reported as missing files.
- **Strict L0/L3 metadata AND intersection & Entity Graph person-alias parity:** Wired `people`, `mood`, `location`, `weather`, and `entry_kind` into `build_l0_candidate_set()` with immutable `candidate_paths` (preventing `_augment_with_structured_metadata` from re-widening filtered candidate sets), upgraded `--people` to repeatable `append`, and aligned both SQL prefilter and Python matching in `l2_metadata` to `FacetCanonicalizer` so alias counts match `index-tree discover`.
- **Fail-closed common-root path contract for `related_candidates`:** Hardened `safe_relative_path()` with `normcase` and `resolve()` fallbacks (preserving POSIX lexical rules) and enforced fail-closed common-root validation in `normalize_candidate_rel_path()` so relocated/foreign-root cache rows are dropped rather than guessed or leaked as host absolute paths.
- **Clean CJK FTS snippets & accurate `display_label` cache lookup:** Added tag-aware CJK tokenizer-space cleanup (`_clean_fts_snippet`) to FTS primary and legacy queries (preserving Latin/digit spacing and newlines), and fixed relative-path cache key resolution in `annotate_kind_and_display_label()` plus case/slash fallback in read-only `get_display_labels_for_keys()`.
- **Maintenance `layout` alignment with Index B & corrupt FTS probe/self-heal:** Replaced obsolete legacy Markdown `layout.missing_generated_index` findings in `maintenance audit/plan/repair` with read-only Index B freshness (`layout.stale_index_b:.life-index/index-b`, repaired cleanly via `index-tree materialize`), added a strictly read-only SQLite probe (`immutable=1` when no WAL content) to `life-index health`, fixed `life-index index --rebuild` to remove and recreate genuinely corrupt `.index/journals_fts.db` files automatically, and fixed `build_index` lock-timeout CLI/`--explain` error reporting.
- **Full-document `min_hits` accounting & lossless FTS previews (`TOKENIZER_VERSION=3`):** Fixed `keyword_pipeline` `min_hits` and literal matching to evaluate against the full indexed document body on a throwaway copy (preventing far-apart multi-term queries such as `重庆火锅` from returning 0 results when only one word falls inside the 32-token display snippet, while guaranteeing `_indexed_content` never leaks to output). Added `segment_for_fts_lossless()` storing original text with invisible `U+001F` word boundaries in the FTS body column (`TOKENIZER_VERSION` bumped `2 → 3` for transparent automatic one-time rebuild), restoring all Chinese punctuation, parentheses, original spacing, and newlines in FTS snippets and making literal matching punctuation-insensitive.
- **Entity graph fault isolation, honest `invalid` status & Save-First protection:** Wrapped YAML syntax errors and non-mapping roots in `load_entity_graph()` into `EntityGraphValidationError` (and hardened `entity --check`) so a broken `entity_graph.yaml` can never crash `write` (preserving Save-First) or `search`. Kept `save_entity_graph()` strictly fail-closed with unified cross-entity `primary_name`/`alias` overlap checks (still allowing shared `primary_name`), added read-only search projection `load_entity_graph_for_search()` + `EntityRuntimeView.ambiguous_lookups` to quarantine only conflicting aliases while innocent entities keep serving, and split honest `entity_graph_status.status == "invalid"` (pointing to `life-index entity audit --json`, with `serving_status: "degraded"` when partially serving) from `"not_initialized"`.
- **Exact leading H1 non-duplication & lazy legacy hygiene:** `format_journal_content()` now omits its auto-generated `# <title>` heading when the user's first non-blank content line is already byte-identical to `# <title>` (keeping user `content` untouched and never altering non-exact headings), `ensure_dirs()` no longer pre-creates an empty `by-topic/` directory (lazy-created only by `generate-index`), `entity_profiles_stale` fires only once `Entities/` has been opted into, read-only `metadata_cache` lookups use `immutable=1` when no non-empty WAL exists (zero `-wal`/`-shm` sidecars), `smart-search`/`trajectory`/`edit` accept `--json`, `smart-search` suppresses `jieba` stderr logs and attaches `entry_kind`, and `timeline` emits POSIX forward-slash paths.

## [2.0.0] - 2026-12-20

### What users get

- **Always-fresh two-projection indexing with one repair command.** Every recording or editing command now keeps both active search projections current — the SQLite index (`.index/`) and Index B (`.life-index/index-b/`). The human-readable Markdown indexes (`INDEX.md`, `index_YYYY.md`, `index_YYYY-MM.md`, `by-topic/*.md`) are no longer rewritten on every save: generate them any time with `life-index generate-index`, and they are never auto-deleted. `life-index health` reports Index B freshness, and a single `life-index index` repairs both stores at once.
- **One-call read-only briefing.** `life-index brief --view session|day [--date YYYY-MM-DD] --json` hands the host agent a session-start or end-of-day snapshot of pure deterministic facts — zero writes, zero locks, zero subprocesses — including `digest_status.recently_touched` (`pending ∪ stale` days with raw-fragment `ingested_at`/`noted_at` activity in `[date-1, date]`) and `ingested_today_count` so freshly backfilled historical days are visible without breaking `backlog_*` counts. It is also the sixth read-only capability of the optional thin MCP projection.
- **Logical backlinks between day digests and journals.** Day digests can carry structural `related_entries`, maintained with `life-index digest link --add/--remove` under optimistic concurrency with prior bytes kept in `.revisions/`. Read-only `backlinked_by` queries surface across `digest show`, `journal get` / `batch-get`, and uncached `search`; `life-index digest candidates` proposes cross-kind links; `life-index verify` checks link-target integrity.
- **A leaner agent playbook.** `SKILL.md` is ~60% smaller via a cold/hot split that moves low-frequency install, upgrade, index-maintenance, migration, and backup/restore operations into a lazily loaded operations playbook while keeping every safety brake on the first page; digest mood guidance now follows the archive's primary language.
- **An executable GUI 2.0 consumer contract.** [`docs/GUI_2_0_CONTRACT.md`](docs/GUI_2_0_CONTRACT.md) plus an end-to-end contract suite define how GUI 2.0 consumes the CLI: the `version` / `health` startup handshake, reader-first gating, and the CLI/GUI responsibility split.
- **Safer derived-data maintenance and modular docs.** Derived-index regeneration no longer deletes files (empty periods rewrite empty derived sections, user-written review prose is preserved, and a missing `Journals/` fails closed); `search --level 1` reads live fragments so edited topics can no longer be resurrected from stale pointers; scoped Index B queries can no longer clobber the full-archive manifest; `docs/API.md` is split into a short root index plus 5 domain pages; and the local gate gains bounded parallelism and bounded report retention.

### Included in this release

- **Two-projection write hot paths & unified repair:** Default `write`, `edit`, `fragment add`, `fragment note`, `digest write`, and `digest link` maintain the two active rebuildable projections — SQLite (`.index/`) and Index B (`.life-index/index-b/`) — while demoting legacy human-readable Markdown indices (`INDEX.md`, `index_YYYY.md`, `index_YYYY-MM.md`, `by-topic/*.md`) to explicit on-demand generation via `life-index generate-index` (reporting honest `status: "skipped"`, `reason: "legacy_markdown_on_demand"` in post-commit `side_effects` without degrading writes). `life-index health` now checks Index B freshness (`suggested_command: "life-index index"`), and `life-index index` (without `--fts-only`/`--vec-only`) repairs both SQLite and Index B in one command (exiting non-zero on failure in both text and `--json` modes).
- **Data-safety & freshness hardening:** Removed all `unlink()` deletion paths from `tools/generate_index` (empty months/years/root rewrite empty derived sections while preserving user-written review prose, and missing `Journals/` fails closed without touching `INDEX.md`); added live `by-topic/*.md` row reconstruction to `generate-index --rebuild`; fixed Index B temp-file races and scoped `freshness`/`materialize` so scoped queries never clobber a full-archive manifest or trigger false `range_mismatch`; backed `search --level 1` by live fragments (preventing stale frozen `by-topic/` pointers from resurrecting edited topics); updated `migrate --apply` to archive exact pre-migration bytes into `.revisions/` via `save_revision_bytes` before replacing (rolling back the unused revision if replacement fails); updated `backup --restore` legacy/incremental restore to also preserve `entity_graph.yaml`, standing documents (`alfred.md`, `user_profile.md`), and `.revisions/` whenever present; updated MCP `fragment.add` `derived_state_paths` to `(".index", ".life-index/index-b")`; and unregistered obsolete `monthly_review_due` from default piggyback events.
- **Dead-stub & legacy cleanup:** Removed the obsolete `tools/mcp_discovery/` stub, fixed `trajectory` mood extraction to faithfully preserve explicit frontmatter `mood` values in the archive's original language (removing hardcoded English emoji/substring matching), dropped `--no-semantic` and added `stdin=subprocess.DEVNULL` in `tools/trajectory/data_provider.py`, and canonicalized internal `life-index abstract` recommendations to `life-index generate-index` (while retaining backward-compatible legacy profile recognition and public `--help-all` aliases).
- **Agent-efficiency & briefing upgrade:** Added strictly physical read-only `life-index brief --view session|day [--date YYYY-MM-DD] --json` (`brief.v1`, pure deterministic facts only, zero writes/locks/subprocesses) and projected it as the 6th capability (`brief`, `readOnlyHint=true`) in the optional MCP gateway (`CAPABILITY_REGISTRY`). Slimmed `SKILL.md` by ~60% (from 45.8 KB / 290 lines down to ~18.2 KB / 126 lines) via cold/hot split, moving low-frequency installation, upgrade, index maintenance, migration, and backup/restore operations into lazy-loaded `references/OPS_PLAYBOOK.md` while keeping all L0 brakes and migrating every protective contract assertion to its canonical playbook home. Unified `DIGEST_PLAYBOOK.md` `mood` language guidance to follow the archive's primary language (without rewriting stored historical digests), updated `tools/__main__.py` `digest` help to include `candidates` / `link`, converted `tools/on_this_day/core.py` from per-year subprocess calls to direct pure-read `run_timeline`, and fixed `process_attachments(..., dry_run=True)` so `source_url` previews perform zero network downloads and zero disk writes.
- **Day-digest logical bidirectional links & relation-graph parity (`CHARTER.md` v1.21.0 Revision 21):** Day digests now support optional structural `related_entries` (independent of the 9 descriptive fields and not requiring `written_by`, three-state preserved across `digest write` rewrites, and updatable without rewriting body prose via `life-index digest link --date ... --add/--remove` with optimistic concurrency `--expected-revision` / `--expected-file-sha256`, `.revisions/` archiving, and three-way non-blocking `post_commit` index refreshes). `entry_relations` rebuilds atomically across both journals and admitted day digests (on both full and incremental `life-index index`) while keeping digests strictly isolated from FTS5, per-fragment `metadata_cache` rows, `content_term`, entity candidate edges, and `journal get/batch-get` target admission. Strictly read-only `backlinked_by` queries (zero DB/directory creation; `null` + explicit `relation_index_status` when absent) are now surfaced across `digest show` (`backlinked_by_scope: "current_live_sources"`), `journal get` / `batch-get`, and uncached `search` fallback. Added read-only `life-index digest candidates` (`--date`, `--data`/`--data-file`, `--all-missing`) and upgraded shared `related_candidates` to a unified cross-kind pool (journals + admitted digests, folding only digest-covered raw fragments) with evidence-first anti-crowding ranking, single/boundary-root tag matching, and CJK+English lexical concept recall (preserving rare standalone/low-DF single-character concepts such as `"熵"`). `write --compact` and confirmation snapshots now preserve `entry_kind`. Added non-destructive `related_entries` target integrity check to `life-index verify` and fixed `maintenance` `orphan_related_entries` to audit real journal/digest file targets instead of entity names.
- **Modular API docs & faster local gate:** Split `docs/API.md` (9,651 lines → ~734-line root index) into 5 domain subpages under `docs/api/` with synchronized `check_doc_sync.py`, allowlist, and gate docs-tier checks; added bounded `pytest-xdist` parallelism (`-n 4 --dist loadscope`) and fail-closed 30-minute fresh PASS verdict reuse in `scripts/gate.py` (fixing 4 latent test-isolation issues exposed by parallel execution).
- **GUI 2.0 Integration Contract:** Added [`docs/GUI_2_0_CONTRACT.md`](docs/GUI_2_0_CONTRACT.md) — the executable GUI 2.0 consumer contract covering the `version` / `health` startup handshake, reader-first gating, capability projection, and the CLI/GUI responsibility split — together with the end-to-end contract suite `tests/contract/test_gui_2_0_integration_contract.py`, registered in the gate docs-tier inventory.

**Upgrade & Compatibility Note**

- **Zero migration, zero deletion.** No canonical journal or digest file is migrated or deleted by this release. `INDEX.md`, `index_YYYY.md`, `index_YYYY-MM.md`, and `by-topic/` are preserved untouched; they simply stop being auto-regenerated and become on-demand output of `life-index generate-index`.
- **Optional one-time sync.** Run `life-index index` once after upgrading to bring both derived stores (`.index/` + `.life-index/index-b/`) immediately up to date; ongoing writes keep them fresh automatically.
- **Two version numbers mean different things.** The product release version `2.0.0` (`pyproject.toml` and `bootstrap-manifest.json` `repo_version`) is distinct from `bootstrap-manifest.json`'s `onboarding_schema_version: "2.0"`, which versions the onboarding manifest schema, not the CLI release.
- **Reader-first for `related_entries`.** Upgrade every local `life-index` reader before enabling `digest link` or `digest write` with `related_entries`: pre-2.0 binaries enforce a closed digest frontmatter allowlist and fail closed (`E0905`, `unexpected_fields`) on digests carrying `related_entries`.

## [1.7.0] - 2026-12-19

### What users get

- **Agent-native daily workflow, slimmed playbooks, and tiered `--help`.**
  `SKILL.md` now opens with a concise Hot-Path Card, `life-index --help`
  groups commands into clean tiers (with `maintenance` promoted into the
  default Integrity & index menu), and `WEATHER_FLOW.md` is slimmed to a
  compact Save-First workflow aligned across all playbooks and `docs/API.md`.
- **Save-First `write`, fail-closed attachment validation, and uniform CLI
  JSON + `--compact` support.** `write` now sets `needs_confirmation`
  conditionally (only when location/weather were auto-filled or missing, or
  when `related_candidates` await review), exposes `confirmation.persisted`,
  `auto_filled_fields`, and `pending_approval_candidates`, validates
  `attachments` fail-closed at the input boundary (rejecting malformed items
  such as `{"path": ...}` or directories with `E0001` before any write or
  download, while isolating `--dry-run` URL downloads in a temp dir), and
  adds opt-in `--compact` (auto-expanding on failure, degraded status, or
  attachment error) alongside uniform `--json` / `--data-file` support
  across `write`, `confirm`, `enrich`, `search`, and `timeline`.
- **Opt-in `search --compact` / `SearchParams.compact`.** Eliminates 3×
  duplicate L2/L3 result arrays and raw metadata bloat for routine discovery
  by returning only the primary level array (`merged_results` /
  `l2_results` / `l1_results`) with slim identity/snippet/attribution fields
  (including `entry_kind` and `matched_in`), while leaving default full
  output, `--explain`, `--read-top`, `--limit 0`, and error envelopes
  untouched.
- **Content-aware `entry_kind` with zero-disk-read L2 cache (`v2.3.0`).**
  `journal get/list`, `search`, `timeline`, and `on-this-day` now emit
  `entry_kind` (`"fragment"` vs `"journal"`) while keeping the legacy
  filename `kind` field intact. `metadata_cache` (`v2.3.0`) stores
  `entry_kind` per row so cached L2 and FTS searches never re-open journal
  files; existing installations rebuild the cache automatically once.
- **Native iPhone HEIC/HEIF photos, EXIF/GPS inspection, and explicit
  fragment archive dates.** `attachment inspect` supports single paths,
  multiple paths, and folders with bounded read-only EXIF/GPS extraction;
  `fragment add` accepts explicit archive `date`, `--compact`, SHA-256
  content-aware dedupe warnings for unapplied attachments, and surfaces
  per-photo EXIF/GPS facts into `digest prepare`.
- **Optional thin stdio MCP projection (`life-index[mcp]`).** Exposes the
  closed 5-tool registry under host-compatible underscore wire names
  (`health`, `journal_get`, `search`, `attachment_inspect`, `fragment_add`,
  mapped 1:1 to canonical `CAPABILITY_REGISTRY` IDs) with pre-coercion
  parameter validation, compact single-line JSON `TextContent` responses,
  structured JSON `ToolError` envelopes, and detached-stdin
  (`stdin=DEVNULL`) git probes safe for Windows stdio transports.
- **Attachment governance, safe quarantine/restore, and richer entity
  maintenance.** `verify` and `maintenance audit` share a single link
  parser (`tools/lib/attachment_links.py`, handling `#`, balanced `(1)`,
  spaces, and `.md#anchor`), `maintenance` adds acknowledged orphan
  quarantine + restore, `edit` adds in-place attachment reuse and
  `--add-attachment` / `--remove-attachment`, and `entity maintain` adds
  atomic `--update-attributes`, dynamic relation `--help`, and
  `caregiver_of` / `neighbor_of` / `employed_by`.
- **Local gate reports no longer grow without bound.** Every gate run now
  automatically prunes its older report artifacts under the git-ignored
  gate report directory to a bounded retention (the newest 20 run
  evidence directories, the newest 20 failed run directories, and bounded
  per-SHA latest verdict JSONs), always preserving the current run and never
  touching anything else in that directory, so a long-lived clone's report
  directory stays small without any manual cleanup.
- **Pushes get the same guarantees faster: the slow benchmark suite no longer
  runs in the push gate or the online backstop.** Both now run the test suite
  with `--ignore=tests/benchmark`; the performance baselines stay runnable on
  demand through `pytest tests/benchmark` and the weekly `benchmark.yml`
  workflow. The malformed-fragment contract suite keeps covering all 41
  shapes in-process and now exercises the CLI command surface once per
  behavior class (14 representatives) instead of once per shape, cutting the
  subprocess cost of the same contract. The private rejection-query eval is
  consolidated into a single advisory test under `tests/eval/` that runs only
  with an explicit opt-in (`LIFE_INDEX_RUN_PRIVATE_EVAL=1`, wired into
  `scripts/run_eval_advisory.sh`), so a push never blocks on private eval
  data and the shared test environment is no longer mutated by it.

- **Automated tests, gate candidate/test legs, and the online backstop are
  offline by default (`LIFE_INDEX_NO_NET=1`), and weather lookup honors the
  same explicit offline opt-in.** Automated test runs and gate child
  processes no longer reach Open-Meteo or GitHub: the pytest session sets
  the variable by default (a non-loopback outbound socket guard fails fast
  if anything tries), the gate's sanitized environment and Linux leg force
  it, and the backstop workflow sets it for its whole job. The full gate's
  advisory `gh run list` preflight reads the caller's environment and is
  skipped when the caller sets `LIFE_INDEX_NO_NET=1`. `weather` returns its
  existing top-level `E0400` failure with `details.reason: "offline"` for
  both `--location` and `--lat/--lon` and `write` reports
  `weather_auto_filled: false` instead of spawning a weather subprocess —
  and without the variable set, real-world online weather and location
  lookup are 100% unchanged.
- **Dormant LLM plumbing is gone from Core.** The retired, zero-production-caller
  `tools/_optional/llm_extract.py` package and the unused core `get_llm_config` /
  `save_llm_config` helpers (and their `LIFE_INDEX_LLM_*` environment variables)
  were removed. Legacy `use_llm` flags stay deterministic no-ops, error codes
  `E0703` / `E0704` are unchanged, and an existing `config.yaml` that still
  contains a `llm:` section keeps loading normally and is never rewritten.
- **The eight fragment/digest/steward subcommand `--help` texts now teach the
  whole call.** `fragment add` / `fragment note` / `digest pending` /
  `digest prepare` / `digest write` / `digest show` / `steward show` /
  `steward write` each describe in `--help` what the command does (and whether
  it is read-only), one row per JSON payload field with type, required-ness,
  and the rule (nested keys indented), a runnable `life-index …` example, the
  error codes the command itself returns with what to do on each, and — for
  the read-only commands — the response fields a caller most needs. The field
  names are not a second hand-copied list: each command's validator derives
  its accepted-key set from the same table `--help` renders
  (`tools/lib/help_fields.py`), and a contract test pins both directions, so
  the help and the validator cannot drift apart. `docs/API.md` now states in
  the fragment / digest / steward sections that fields and error codes are
  authoritative in the commands' own `--help`, with the section as an
  expansion of the same contract.
- **The host agent can find the command that was actually installed.** Every
  real `sync-skill` delivery (`--install`, or a sync with `delivered=true`)
  now writes a `LAUNCHER.json` locator next to the delivered `SKILL.md`:
  the absolute path of the `life-index` console command that performed the
  delivery, the package version, the git commit of the program checkout, and
  the write time. Re-delivery does not rewrite the file when nothing but the
  timestamp changed; `--dry-run` writes nothing, and uninstall removes it
  with the directory. `life-index --version` / `version` / `-V` expose the
  same `commit` (null outside a git checkout) so the host can confirm which
  program it is calling. The host-agent manual follows: `SKILL.md` and the
  playbooks now state every command as a bare `life-index <subcommand>` with
  a short "how to find the command" rule built on `LAUNCHER.json`,
  replacing the venv-relative and `python -m` spellings that could not run
  from the delivered skill directory, and dropping the examples that pointed
  at another machine's installation. The top-level `--help` command list now
  includes `steward`, and `write --help` / `confirm --help` no longer repeat
  the subcommand in their usage line.
- **A standing personal file the assistant can actually keep.** The new
  `steward` route manages `alfred.md`, a user-owned document at the data
  directory root with five fixed sections (persona, about, watch, rules,
  open) that a host agent reads at the start of every session with
  `life-index steward show` — a read-only command that creates nothing and,
  when no item cites a fragment, opens no fragment file at all. Item lines
  cite the user's own words verbatim and point back at the fragment that
  carries them; a paraphrase is refused (`E1002 quote_not_found`) with the
  same verbatim rule `fragment note` and digests already use.
  `life-index steward write` replaces the whole file from the caller's last
  read: it refuses a stale fingerprint (`E1000`), a file whose stored grammar
  is broken — and never repairs or rewrites one (`E1001`), an unnamed removal
  (`E1003`) and a quote it cannot verify; an identical retry is a no-write
  replay (`deduplicated: true`). Hand edits are a first-class path, not an
  error: a hand-written list line without an id is valid stored grammar
  (reported as a bare line, adoptable by giving it a fresh id and the `hand`
  source), a lost or hand-bumped revision number never blocks a write, and a
  file edited outside the commands is reported file-level
  (`written_bytes_verified` on `show`, `replaced_hand_edited` on the next
  write). Every rewrite stores the previous bytes create-only under
  `.revisions/alfred.rev<N>.md`; `backup --full` carries the file and its
  stored revisions as canonical source through manifest-verified restore;
  `verify` gains a `steward_file` structure check (a missing file is the
  normal pre-first-write state and never an issue). The JSON emitter every
  JSON-per-invocation command uses now lives in one shared helper
  (`tools/lib/json_output.py`; digest output is unchanged). The host-agent
  manual is `references/STEWARD_PLAYBOOK.md`.
- **Day digests can be prepared and written, read back and listed.** The new
  `digest` route ships its four subcommands. `life-index digest prepare --date
  YYYY-MM-DD` is read-only — no lock, no writes, no directory creation — and
  returns `snapshot` (the object `digest write` accepts *verbatim*), `fragments`
  (the day's fragments in attribution order: `id`, `rel_path`, raw-byte
  `sha256`, original text, notes, `reply_to`, and how each file was attributed),
  the day's structural `problems`, and the day's `existing` digest.
  `life-index digest write` publishes or rewrites `Journals/<YYYY>/<MM>/
  digest_<YYYY-MM-DD>.md` from that snapshot: it refuses a day it cannot see
  completely (`E0900`), a day that changed since `prepare` (`E0901`), a second
  first write (`E0902`), a stale expected revision (`E0903`) and a claimed
  quote that is not verbatim text of the cited fragment (`E0904`); it survives
  interrupted rewrites (the previous revision is published byte-identically
  first, then the file is atomically replaced) and an identical retry is a
  no-write replay (`deduplicated: true`). `life-index digest show` serves a
  stored digest by `--date` or `--id`, optionally one stored `--revision N`, with
  its claimed quotes and the fragments that replied to it (with the revision
  each reply answered); `life-index digest pending` is the archive-wide work
  list — days still missing a digest, digests the day has outgrown (staleness is
  computed on read, never stored), and fragments filed in a month folder their
  attributed day never scans (reported, never moved). A day boundary is
  configured by `digest.day_boundary` (default `"04:00"`, canonical `HH:MM`); a
  blockquote that does not end in a source marker of exactly 8–32 lowercase hex
  characters is ordinary Markdown and is reported in `unchecked_blockquotes`
  instead of being refused, and a marker alone on the block's last line quotes
  the lines above it. `verify` gains a `digest_files` check (a digest whose
  stored form is broken or whose `date` disagrees with its filename is an
  issue) and `total_digests`, and still counts only fragments as journals.
  A correction pass after review fixed the quote grammar's code fences (a
  backtick fence whose info string holds a backtick no longer swallows the
  rest of the body; closing fences follow CommonMark) and made a valid source
  marker outside a checked claim explicit: a marker a reader would see inside a
  quote the tool cannot check (a blockquote nested in a list item, or a lazy
  continuation) is refused with `E0904 marker_outside_quote`, and a marker in
  ordinary prose is accepted and listed in `unchecked_markers`. A tab after `>`
  is container syntax, so a tab-indented multi-line quote is quoted verbatim.
  `--data -` now reads stdin's bytes as UTF-8 for both `fragment add`/`note` and
  `digest write` (a GBK console no longer turns a piped UTF-8 payload into
  mojibake), `digest pending` reports the same problems `digest prepare` does
  and never lets a misfiled fragment make a day permanently stale,
  `digest show --revision N` serves the stored file the revision listing found
  (a renamed copy works; two files claiming one revision are both reported),
  `digest show` reads each fragment and stored revision at most once, and a
  fragment-shaped file with an impossible date is reported (`unattributable`)
  instead of crashing any digest command.
  A day digest is never indexed or searched. The playbook is
  `references/DIGEST_PLAYBOOK.md`.
- **Fragments can record the question they answer, and digest-era guards are in
  place.** `fragment add` accepts a second `reply_to` entry form,
  `{"prompt": "<question as asked>", "by": "<who asked>"}`, for an answer to a
  question the host agent asked in conversation that has no stored entry; the
  existing `{"id": ...}` form and the shape-only rule are unchanged, and both
  forms are read back verbatim (`journal get` / `batch-get`). A retry under the
  same `source.channel` + `source.message_id` must carry the same `reply_to`,
  otherwise it is the same key conflict as different text. `edit` now refuses
  any target that is not a live fragment — a digest, a derived index, a
  `.revisions/` copy or any other file — with `E0001` and `details.kind`,
  writing nothing and creating no revision. Search (default, levels 1–3,
  `--no-index`, the metadata cache and FTS rows, `journal list --recent`) never
  returns a non-fragment, including when an explicit candidate path list or a
  stale by-topic page points at one.
- **The charter now separates structural checks from evaluation.** APEX §6
  ("Evaluation is Advisory, not a Gate") gains a scope note: structural
  validation on writes to authoritative data — a user quote must exist verbatim
  in the cited fragment, a cited id must exist, and a file must match the format
  of its kind — is not an evaluation of agent output and may refuse a write;
  every other gate still falls under §6. `CHARTER.md` §4.2 now also states that
  the `.revisions/` directory keeping a C8 document's old versions is an
  addition, not a top-level structure change. Charter v1.15.0 → v1.16.0
  (revision 16), Owner-approved 2026-12-11; no runtime, CLI, data, route, or
  implementation change.

- **A search no longer walks the whole metadata cache.** The cached L2 layer now
  narrows candidates in SQL (date range, `query` substring over title/abstract/
  tags/location, and the topic/project/tags/mood/people/location/weather
  filters) and builds path fields and decoded JSON only for the rows that can
  still match; the existing Python filter stays the decider, so the result set,
  its order and every field are unchanged. Incremental `life-index index` (not
  just `--rebuild`) now also leaves a current metadata-cache row for every live
  fragment, so the first search after it no longer re-parses the archive. On
  synthetic archives (median of 5; whole-process wall clock / in-process
  pipeline): 10,000 fragments 2.55s / 1.46s → 1.35s / 0.36s for a warm rare-word
  search; 100,000 fragments 17.4s / 15.1s → 5.9s / 3.7s, with the L2 metadata
  part 13.0s → 1.9s. What remains at that size is the per-search per-fragment
  `(mtime, size)` freshness reconciliation — one directory walk for the FTS
  index and one for the metadata cache — plus interpreter start-up and
  tokenizer loading.

- **The docs now state where Life Index stands on cloud backups.** Mirroring the
  data directory to a cloud drive is no longer listed under `CHARTER.md` §1.1
  "explicitly allowed": the charter now states the user's freedom to decide how
  to back up their own data (mirroring is not forbidden), Life Index's position
  (strongly against unencrypted mirroring or syncing to any third-party cloud
  service; prefer offline media and encrypt locally first; a local model is
  recommended where conditions allow), and the obligation that the install and
  backup documents say so. `AGENT_ONBOARDING.md` and the `backup` section of
  `docs/API.md` now carry the two points. Charter v1.14.0 → v1.15.0
  (revision 15), Owner-approved 2026-12-10; no runtime, CLI, data, or route
  change.

- The installed Skill records in one step by default: when you want something kept,
  the host agent stores your own words verbatim with `fragment add` — no title, no
  summary, no topic/mood/tags, no location default, no weather lookup, and no
  confirmation question afterwards. The seven-step `write` flow is unchanged and is
  used only when you explicitly ask for a titled journal entry. `SKILL.md` now
  documents the fragment workflow as 工作流1 and the explicit-request `write` flow as
  工作流1B; `references/FRAGMENT_PLAYBOOK.md` says the same. Skill/playbook change
  only — the CLI surface and its contracts are unchanged.

- Search now returns what literally matches, filters by what the entries
  themselves say, and says what it could not read. An entry whose title or text
  literally contains the query is never dropped by the FTS token-hit floor or
  by the no-index content scan's relevance floor (for example a Chinese phrase
  the tokenizer splits differently, or a word on a single body line), and that
  scan — and every candidate set — now walks the same live-entry set as every
  other reader instead of only `Journals/<year>/<month>/`. `--topic` /
  `--project` / `--tags` filter by the entries' own frontmatter fields instead
  of a derived by-topic-style page: a missing, stale or hand-edited page no
  longer turns the filter off, a topic no entry has returns zero results
  instead of an unfiltered list, and a level-3 search is never widened with
  entries taken from such a page (a `--level 1` response still reports what the
  index pages say). A file
  the index scan cannot `stat`, or a directory it cannot list, is no longer
  treated as deleted: its existing row and signature are kept, it is named in
  the additive `unreadable` / `unreadable_paths` output, and the index stays
  honestly not-current. A search result whose fragment carries notes now says
  `matched_in` (`"original"`, `"note"`, or `"both"`) — when it is `"note"`, the
  matching words are an annotation, not the user's own words, and the words are
  compared as index tokens (not substrings), so a stop word, a substring inside
  a longer word, or an accent does not mislabel a match.

- **Breaking change of the `journal` read payload** (`schema_version` is now
  `m16.journal.v1`): in `journal get`, every `journal batch-get` item and every
  `journal list` item, `id` used to be the entry's file path and is now the
  durable entry id stored in the file's own frontmatter (`null` when the file
  has none). `rel_path` still carries the path, unchanged. A consumer that
  used `id` as a path must read `rel_path` instead.
- `journal get --id <id>` now finds an entry by its durable id — wherever the
  file currently lives. The files themselves are the only authority: one
  read-only scan of the live entries (no cache, no index, no lock) reads each
  file once; the returned entry is built from the bytes of that scan. Moving
  or renaming a file (e.g. to another month directory) does not break id
  lookup.
- Id lookup never guesses. If two files carry the same id the read fails with
  `JOURNAL_ID_AMBIGUOUS` naming every file; if no file carries the id and the
  scan could not read something, the read fails with
  `JOURNAL_LOOKUP_INCOMPLETE` naming how many paths stayed unread — never a
  plain "not found"; and when the id is found despite unreadable strays, the
  entry is returned with `data.lookup.unread_paths` so one broken stray file
  cannot disable id lookup for the whole archive.
- A `--id` value starting with `Journals/` is still treated as a path,
  permanently; anything that is neither a durable id nor such a path is
  refused as invalid input. `batch-get` accepts mixed path and id selectors,
  resolves all id selectors of one call in a single scan, and two selectors
  that resolve to the same file return one item.
- Everything that tells an agent which id to use now points at the same
  value: the channel registry/MCP tool description for `journal.get`, the
  `fragment note` `E0208` recovery text, and the fragment playbook all say
  the id to send (`expect_id`, `based_on[].id`) is the `id` field of
  `journal get` output — omit it when it is `null`.
- Every entry file now carries a durable `id` in its own frontmatter: new
  entries (from `write`, `fragment add`, and both import publish paths) get
  one when they are created, and old entries get one from `life-index migrate`
  — nothing can change it afterwards (`edit` refuses every form of `id`
  update, and a caller-supplied `id` to `write` is rejected). The id is
  stored, returned by `write`, and never rewritten; the read contract now
  speaks it too (next bullet).
- `write` returns the new entry's `id` whenever a journal was committed
  (including degraded post-commit outcomes); a dry run returns `id: null`.
- `life-index migrate` assigns missing ids: a file at the current schema
  version without an id is picked up too, the id is added in the same single
  rewrite as any schema step (body bytes stay identical), and a second run
  changes nothing. Two copies of an archive holding a byte-identical file at
  the same path get the same id when migrated separately.
- `migrate --dry-run` now tells the whole story: it computes the same
  prospective rewrite as `--apply` (publishing nothing) and names every file
  that will not be migrated with its reason — unreadable, rewrite blockers, a
  missing frontmatter block, not replaceable (symlink or read-only), a refused
  outgoing check, a malformed id, or a duplicated id. Malformed and
  duplicated ids are never replaced: those files are left exactly as they are
  and reported.
- `life-index verify` gains an `entry_ids` check (live entry files only): an
  issue per file with a malformed id, and one issue per duplicated id naming
  every file that carries it. Entries without an id are counted
  (`without_id`, with a `note` naming `migrate`) but are not an issue: an
  archive that has not been migrated yet still verifies.

- When the user confirms that something in a fragment was wrong ("it was
  Tuesday, not Monday"), the host agent can now record the correction with
  `life-index fragment note` — the correction lands **beside** the fragment's
  words, never inside them. The original words stay byte-for-byte; readers get
  the original text and the notes as separate things (`journal get` returns
  `content` = original text plus a `notes` array); and searching for the
  corrected word now finds the fragment.
- Corrections are evidence-carrying: each note records who wrote it, when, and
  the exact quoted words in the fragment where the user confirmed the
  correction (with the fragment's content hash), so a later reader can see
  what was corrected and on what basis.
- Retrying the same correction is safe: an identical text + author + basis
  list returns `deduplicated: true` and writes nothing (and refreshes the
  search rows again, healing a previously failed index update).
- Notes never leak where they must not: titles, display labels and word counts
  come from the original words only; full-text search indexes the original
  plus the note texts but never note headers, markers, authors, ids or quotes;
  `edit` cannot set, change or remove `notes_boundary`, and metadata edits and
  migrations keep the notes region byte-for-byte.
- A damaged notes region is visible, not silent: readers still return the
  original text but flag `notes_malformed`, `verify` reports it as an issue,
  and `fragment note` refuses to append after it.

- A host agent can now store what the user just said as a **fragment** with
  `life-index fragment add` (`--data '<json>'`, `--data-file <path>`, or
  `--data -` for stdin): the user's own words, verbatim — no title, no
  summary, no interpretation, no confirmation step, no network. The moment the
  command returns success the fragment is on disk, findable by `search`, and
  readable through `journal get` with the returned `rel_path`.
- Retries are safe: when `source.channel` + `source.message_id` are supplied, a
  retry within one calendar month of the stored fragment is recognized from the
  files themselves (never the metadata cache) and returns `deduplicated: true`
  without writing anything; the same key with different text fails with a
  clear `FRAGMENT_KEY_CONFLICT` error instead of silently duplicating.
- Fragments are published without ever overwriting an existing file
  (create-only hard link, next-sequence retry on collision), written as UTF-8
  LF bytes on every platform including Windows, and land in the search index
  immediately via the same FTS/metadata-cache write-through `write` uses.
- Journal `write` now has the same no-overwrite guarantee: if a concurrent
  writer takes the allocated name, the journal moves to the next free number
  and the returned `journal_path`, confirmation, and indexes name the file
  actually created. Persistent collisions fail safely without replacing data.
- Editing a journal's metadata no longer touches its words. A metadata-only
  `edit` (or `confirm`) rewrites only the YAML header and leaves every body
  byte — line endings (CRLF included), indentation, whitespace, the presence
  or absence of a final newline — exactly as stored. Previously such an edit
  silently reformatted the body and, on Windows, rewrote LF journals as CRLF.
- Editing a legacy journal's body (`--replace-content` / `--append-content`)
  now writes the body region without any CR on every platform: CRLF and lone
  CR are normalized to LF both in the text carried forward and in the text
  supplied, instead of leaving mixed line endings behind.
- A journal the current user cannot write (a read-only attribute on Windows,
  a 0444 mode for a non-root user on POSIX) is now refused cleanly with the
  standard write-failure envelope on both platforms: the bytes and the file's
  mode/attribute are unchanged and no temporary file is left behind
  (previously Windows left a temp file next to the journal and POSIX silently
  replaced the file).
- An edit that changes no field value (and touches no body text) now returns
  success without rewriting the file and without saving a revision: same-value
  metadata edits no longer reformat the header or accumulate revision copies.
- Journals are never truncated mid-write anymore. Every rewrite of an
  existing journal (`edit`, `migrate`, `confirm`'s underlying edit) writes a
  complete temporary file and swaps it in atomically while keeping the file's
  permissions, so a crash or a full disk leaves the previous file intact and a
  concurrent reader never sees a half-written journal.
- The revision copy taken before an edit is now byte-identical to the file it
  preserves (mixed line endings included), and a failed revision save stops
  the edit instead of replacing the journal.
- A fragment's own words can no longer be changed through `edit`:
  `--replace-content` / `--append-content` and updates to `id`, `kind`,
  `ingested_at`, `schema_version` or `content` on a new-form fragment are
  refused with the new `E0505` error; a correction is added as a note
  (`fragment note`, landing in the next package). A `location` change on such
  a fragment no longer requires a simultaneous `weather` update; legacy
  journals keep the coupled rule.
- Files whose frontmatter physically holds a `content:` key whose stored value
  is a string (or the malformed recoverable `content:` shape), and journal
  files without a readable frontmatter block at all, are now refused (`E0202`)
  instead of being rewritten at the cost of that text or of every body byte.
- Every rewrite of an existing journal is verified before it is committed: the
  outgoing file is read back with the same reader every tool uses, and unless
  it reads exactly as intended — the metadata equals the intended mapping,
  a metadata-only change keeps the body byte-identical, a body edit's text
  reads back as computed — nothing is written at all (`E0202`), so a partial
  rule elsewhere can no longer delete or forge stored words.
- `edit` now rejects update keys that cannot be written safely (non-string,
  empty, padded with whitespace, or containing a line break or `:`) up front
  with `E0001`; such keys could previously forge the stored frontmatter or
  body through the Python API.
- Editing a journal that is a symbolic link is now refused (`E0200`) instead
  of silently replacing the link with a regular file; the link, its target
  and the target's bytes stay exactly as they were, and no revision or temp
  file is left behind. Read-only journals are likewise refused before any
  revision copy is taken.
- A committed `edit` (or `confirm`) no longer reports a failed edit when a
  derived step fails after the journal file has been replaced. The command
  answers `success: true`; if a later step (by-topic page, search row,
  metadata cache, index tree) fails, the result is the same `success_degraded`
  outcome `write` uses — the failed step, its error and the repair command are
  named in `side_effects`, and nothing suggests retrying the edit. A failure
  before the file is replaced still returns the existing error envelope, and
  the journal's content is unchanged by this fix.
- `migrate --apply` now runs under the journals lock, so a journal change
  committed while a migration is running can no longer be silently overwritten
  by it; per-file rewrites keep each file's body bytes verbatim.
- `write` journals contain no `\r` on any platform: the file is written as
  UTF-8 LF bytes, and CRLF or lone CR in the supplied content is normalized to
  LF. Existing files are left alone.
- Health checks and generated indexes stop reporting and writing wrong things.
  `verify` resolves a body attachment reference relative to the entry file (the
  `../../../attachments/...` form `write` stores is no longer reported
  missing), checks frontmatter `attachments` entries too, does not count links
  with a URL scheme, and its `suggestion` names what repairs each failing
  check (`index --rebuild`, `generate-index --rebuild`, `migrate`) or says the
  issue needs a look by the user or host agent. `generate-index` no longer
  trusts a month summary whose entry count disagrees with the month's files,
  `--rebuild` drops stale `by-topic` writer rows, refuses to touch pages that
  resolve outside the derived area, and reports how many pages and rows changed
  and which pages it skipped, the root `INDEX.md` links `Entities/index.md`
  only while it exists, and `journal list --recent` skips a file that is not
  valid UTF-8 (reported in `unreadable_paths` / `unreadable_count`) while
  `journal get --path` returns the normal `JOURNAL_READ_FAILED` envelope
  instead of a traceback. `health --data-audit` resolves attachment references
  the same way `verify` does, resolves `by-topic` links from the data root, and
  keeps the frontmatter domain alive when one entry has an impossible date.

### Included in this release

- feat(journal): the read contract speaks durable ids (`m16.journal.v1`):
  `id` from the file's frontmatter, `--id <durable id>` lookup through one
  strict read-only scan (`tools/lib/entry_id_lookup.py`), mixed selectors in
  `batch-get`, and the registry/playbook/E0208 guidance repointed.
- feat(fragment): add `fragment add` Core route (C1, C2) with no-overwrite
  publish and file-authority dedupe.
- fix(write): publish journals create-only and propagate the committed path
  after a filename collision.
- feat(edit): lossless metadata-only rewrites, atomic locked replacement
  through the new shared primitive `tools/lib/journal_rewrite.py`, and the
  fragment-words guard (`E0505`).
- fix(edit): body edits write LF-only bytes; an unwritable journal is refused
  before any temp file exists; a no-change metadata edit rewrites nothing.
- feat(edit): commit-time read-back verification of every rewrite, up-front
  rejection of unwritable update keys, and symlink/refusal-before-revision
  handling; `update_frontmatter_fields()` removed (no production caller).
- fix(migrate): run `--apply` under the journals lock and rewrite through the
  shared atomic primitive (body suffix byte-identical).
- fix(write): write journals as UTF-8 LF bytes on every platform.
- fix(revisions): revision snapshots are byte-exact copies of the original.
- fix(index queue): the pending-writes queue file is replaced with the same
  bounded retry journal rewrites use, so a reader or scanner holding it for
  an instant on Windows no longer fails a write's index queueing or an import
  rollback with "access denied".

## [1.6.2] - 2026-08-04

### What users get

- On Windows, a historical photo `import run` now succeeds on the first attempt
  even when a transient share/access lock briefly holds the rollback-manifest
  file during its atomic replace. Such momentary locks are absorbed internally
  with a tiny bounded retry, so the user no longer has to hand-retry a failure
  that would otherwise surface as a write error on the very first import run.
- A genuine write failure is still zero-half-product, recoverable, and never
  mutates the source photo: once the bounded retry is exhausted the existing
  `IMPORT_WRITE_FAILURE` / compensation path runs unchanged.

### Included in this release

- fix(import): absorb Windows transient rollback-manifest `os.replace` locks.

## [1.6.1] - 2026-08-04

### What users get

- Historical photo imports are now a review-first lifecycle:
  `life-index import plan` produces a dry-run plan, `confirm` persists chosen
  journals and attachments into a review queue, `run` executes only confirmed
  plans, `status` reports job progress, and `rollback` removes a child batch
  while the parent job stays intact.
- The confirmed review queue is resumable: staging, confirm, and edit decisions
  are persisted with queue-revision tokens, so an interrupted session can be
  picked up again, and stale edits fail closed with zero writes.
- Imports are recorded in a durable, cross-process locked ledger with
  hash/size-verified committed manifests. Rollback is deterministic: a
  rolled-back journal no longer appears in subsequent searches.
- Confirmed journals preserve normal topic and search behavior: only the
  taxonomy-valid topic from the confirmed proposal is written, and imported
  journals flow through the regular search path.

### Included in this release

- feat(import): add historical photo review queue (#187).

## [1.5.3] - 2026-07-21

### Changed

- Journal writes now treat non-empty structured location and weather arguments
  as authoritative. Blank fields alone invoke defaults or weather lookup, while
  marker-like location/weather lines remain verbatim ordinary body text.

## [1.5.2] - 2026-07-19

### Changed

- `life-index upgrade --plan/--apply --json` is now read-only: update or
  program inconsistency reports `UPGRADE_REINSTALL_REQUIRED` and points to a
  fresh dedicated install, while healthy/current apply is a truthful no-op.
- Upgrade guidance preserves user data and leaves shared/global environments
  and developer/user-owned checkouts untouched instead of attempting in-place
  git, pip, or skill repair.

### Fixed

- Search keeps embedded or suffixed date-like identifiers as keywords instead
  of misreading them as date filters, while standalone calendar dates continue
  to produce deterministic date ranges.
- `life-index confirm` now reaches the confirmation handler and rejects invalid
  or out-of-tree journal paths with a non-zero, zero-write failure.
- `life-index verify` excludes `.revisions/` history from the canonical journal
  inventory while preserving real missing and orphaned index detection.

## [1.5.1] - 2026-07-17

### What users get

- Safer writes and recovery: a write either rolls back safely before commit or
  preserves the journal and reports follow-up failures honestly after commit.
  Recovery refuses unsafe or incomplete restores, and rolled-back imports do
  not remain searchable.
- The separate GUI's first-use write, search, and detail flows continue through
  the CLI data authority, rather than creating a second data path.
- Optional host-agent integration stays narrow: approved host agents can use
  exactly `health`, `journal.get`, and `search`. Search may refresh only
  rebuildable indexes; it cannot edit journals, attachments, or entities.
- Clearer licensing and maturity: clarifies why Life Index is AGPL-3.0-only.
  The CLI remains Production/Stable; GUI maturity is separate and pre-1.0.

### Included in this release

- Safe write, restore, and rolled-back-import cleanup.
- GUI/Core first-use interoperability and the optional three-tool MCP bridge.
- AGPL and CLI/GUI maturity clarification.

## [1.4.5] - 2026-07-08

### Fixed

- Added and hardened `life-index upgrade --plan/--apply --json` as a
  deterministic host-agent upgrade atom.
- Completed editable/source upgrade loops: safe git fast-forward,
  `python -m pip install -e <repo>`, version consistency check,
  `sync-skill` delivery, and health verification.
- Kept current states quiet: when code, package metadata, health, and skill
  delivery are current, `recommended_next_step.id` is `none`.
- Preserved fail-closed behavior for dirty/ahead/diverged checkouts, unknown
  installs, and unreachable git remotes.

### Notes

- `upgrade` is for host-agent CLI upgrades only. It does not replace the
  developer release workflow and does not operate the GUI repository.

## [1.4.4] - 2026-07-08

### What users get

- Entity review queue actions now expose stable GUI/host-agent payloads and
  structured `action_choices[]` data for review cards.
- `entity --review --action preview` can preview a specific review action with
  explicit `--review-action` and `--source-id`.
- Review queue items now carry stable `source_id` and `target_id` fields so
  GUI review consent cards do not need private guessing rules.

### Included in this release

- feat(entity): stabilize review action contract (#155).

## [1.4.3] - 2026-07-08

### What users get

- Fix `sync-skill --install` canonical host skill slot.
- Recover safely from the `1.4.2` parent-slot bad state.
- `1.4.3` supersedes `1.4.2` for skill delivery.

### Included in this release

- fix(sync-skill): enforce canonical host skill slot (#153).

## [1.4.2] - 2026-07-07

### What users get

- Fix PyPI wheel `sync-skill --install` delivery by packaging `SKILL.md` and
  `references/` into wheel-accessible package data.
- `1.4.2` supersedes `1.4.1` for PyPI clean installs.

### Included in this release

- fix(sync-skill): package skill artifacts in wheels (#151).

## [1.4.1] - 2026-07-07

### What users get

- JSON stdout is clean for Entity profile materialization:
  `life-index abstract --entities --json` can be parsed directly with
  `json.loads(stdout)`.
- User-confirmed relationship facts now have a preview-first primitive:
  `life-index entity maintain --add-relationship --preview/--apply --json`.
- `health --help` is real help; health suggested commands include side-effect
  metadata; green Entity maintenance no longer suggests unnecessary review.
- `v1.4.0` was tagged on GitHub but intentionally skipped on PyPI. `v1.4.1`
  is the first PyPI release carrying the 1.4 Entity Graph payoff surface.

### Included in this release

- fix(abstract): keep `abstract --entities --json` stdout pure JSON (#147).
- feat(entity): add `maintain --add-relationship` preview/apply primitive
  (#148).
- fix(health): harden pre-release help and side-effect metadata (#149).

## [1.4.0] - 2026-07-07

### What users get

- Entity Graph now pays visible rent in retrieval: search JSON explains entity
  expansion attribution, relationship-aware queries can expand from confirmed
  graph edges, and standard "my + relationship" queries resolve from an
  explicit self anchor.
- Entity profiles are first-class deterministic views. Agents can ask for
  `entity profile`, then read materialized `Entities/<entity_id>.md` profile
  documents and follow recent mention pointers before falling back to search.
- Entity outputs have a deterministic name floor: stats, audit/review,
  candidates, search hints, and evidence-pack entity matches carry
  `primary_name` beside opaque entity IDs so weaker host agents do not
  reconstruct names from IDs.
- Agent-facing maintenance signals are cleaner: read-only entity primitives
  advertise workflow hints, profile freshness appears in `health`, dirty host
  checkouts are warned during upgrade freshness checks, and JSON stdout remains
  directly parseable even when Chinese tokenization dependencies log while
  loading.
- License changed to AGPL-3.0-only from this release. Local use is unaffected;
  hosted derivative services must publish corresponding source.

### Breaking and migration

- BREAKING: Entity Graph uses the cutover L1 type vocabulary
  `actor`, `place`, `project`, `event`, `artifact`, and `concept`, with
  `attributes.kind` for finer distinctions. Legacy graphs containing
  `type: person` fail closed with `ENTITY_SCHEMA_LEGACY`; migrate with
  `life-index entity maintain --normalize --preview --json`, then apply after
  reviewing the plan.
- BREAKING: The project license is AGPL-3.0-only starting with v1.4.0. Existing
  local personal use is unchanged; hosted derivative services need to comply
  with AGPL source-sharing obligations.

### Added

- Entity Graph self anchors via `entity --set-self` / `entity --unset-self`;
  search can deterministically expand standard "my + relationship" queries
  such as "my mother" or "我妈妈" from the confirmed self entity.
- `entity profile` assembles identity, confirmed relationships, mentions,
  evidence, and stats for one entity.
- `life-index abstract --entities` materializes deterministic profile
  documents under `Entities/` and links them from the root Index.

### Changed

- License changed to AGPL-3.0-only from v1.4.0. Local use is unaffected; hosted
  derivative services must publish corresponding source.
- Entity-facing JSON now carries deterministic `primary_name` fields beside
  entity IDs across stats, audit/review, write-time candidates, search hints,
  and evidence-pack entity matches.
- Search JSON now exposes entity expansion attribution so agents can explain
  whether a query expanded through aliases or confirmed relationships.

### Fixed

- JSON-mode search stdout is pure JSON; dependency loading messages are kept
  off stdout so callers can use `json.loads(stdout)` directly.

### Included in this release

- docs: switch project license to AGPL-3.0-only and preserve owner relicense
  terms (#134, #135).
- docs(entity): tighten signal hygiene playbook (#136).
- feat(search): expose entity expansion attribution (#138).
- feat(entity): add profile assembly primitive (#139).
- feat(health): warn on dirty host checkouts (#140).
- feat(search): add relation-aware entity expansion (#141).
- feat(entity): materialize profile docs (#142).
- feat(entity): signal stale profile docs (#143).
- feat(entity): add self anchor and name floor (#144).
- fix(cli): keep JSON stdout pure (#145).

## [1.3.7] - 2026-07-06

### What users get

- Entity Graph is now a human-in-the-loop maintenance surface: review items
  carry `why`, `evidence`, and action choices; relationship edges carry
  provenance; merge decisions are reversible; keep-separate judgments persist;
  and host-agent proposals stay in the candidate lane until a user confirms
  them.
- Entity maintenance is easier to operate through three workflow gates:
  `entity build`, `entity audit`, and `entity maintain`. Cold-start journal
  scanning is preview-only, batch imports are preview/apply and idempotent, and
  destructive deletion now requires the maintain facade plus backup.
- Entity schema has cut over to the stable `type` +
  `attributes.kind` model. Active entities now use
  `actor`, `place`, `project`, `event`, `artifact`, or `concept`; legacy graphs
  fail closed with a clear normalize command instead of being silently guessed.
- Agent-facing signals are cleaner: read-only entity commands emit
  `workflow_hint`, `health` exposes the entity maintenance light, zero journal
  references are marked as neutral facts, and monthly review prompts point at
  the real `life-index abstract --month YYYY-MM` artifact generator.
- Upgrade delivery is smoother because `sync-skill --install` can auto-converge
  the managed nested `skills/life-index/life-index` duplicate into the
  canonical single skill slot while leaving unrelated ambiguities fail-closed.

### Breaking

- BREAKING: Entity Graph schema now accepts only the cutover L1 types
  `actor`, `place`, `project`, `event`, `artifact`, and `concept`. Legacy graphs
  containing `type: person` fail closed with `ENTITY_SCHEMA_LEGACY` and point
  agents to `entity maintain --normalize --preview --json`; normalize migrates
  active entities and merge tombstones before apply.
- BREAKING: Removed the top-level Entity Graph primitives `--seed`, `--update`,
  `--merge`, and `--delete` by owner decision on 2026-07-05. Replacements:
  `entity build --from-journals --preview --json`, `entity --add-alias`,
  `entity --review --action preview/merge_as_alias`, and
  `entity maintain --delete --preview/--apply --backup`. Calls to removed flags
  return `ENTITY_PRIMITIVE_REMOVED` with the replacement command.

### Included in this release

- fix(sync-skill): auto-converge managed nested duplicates (#114).
- feat(entity): add HITL relationship provenance, reversible merge tombstones,
  and the interview playbook (#116).
- feat(entity): add source-authority audit semantics, candidate dual lane,
  `--propose`, batch apply, and entity maintenance rhythm (#118).
- fix(entity): persist and undo keep-separate decisions (#120).
- docs(entity): specify the build/audit/maintain UX surface (#121).
- feat(entity): add audit, normalize, build-batch, and journal-build facades
  (#122, #123, #124, #125).
- fix(entity): harden normalize migration and keep family-role records human
  (#126, #128).
- feat(entity): remove retired primitive surface and cut over schema types
  (#127, #129).
- feat(entity): add workflow hints and signal hygiene for host agents (#130).

## [1.3.6] - 2026-07-03

### What users get

- More trustworthy journal linking: confirming a related-entry association now
  binds to the entry you saw at write time, even if the candidate list changes
  before you confirm — no more silent mis-association.
- Clearer upgrades: `health --json` surfaces an `upgrade_freshness` signal your
  host agent can read each session, and `sync-skill --install` repairs nested
  skill duplicates.
- A migration section documenting the removal of legacy semantic/vector search.

### Migration

- Semantic/vector compatibility switches are now documentation-only migration
  surfaces. `search --semantic`, `search --no-semantic`,
  `search --semantic-policy`, `search --semantic-weight`, `index --vec-only`,
  `index --with-semantic`, `eval --semantic`, and `eval --semantic-report`
  are accepted for old scripts but do not build, read, or rank with a vector
  index. `health` reports `semantic_status: "disabled"`.
- Scripts, skills, or dashboards that depended on in-tool semantic/vector
  behavior should migrate to deterministic `smart-search --include-evidence`
  plus host-agent query rewriting, multi-pass retrieval, and synthesis.

### Included in this release

- fix(confirm): resolve related ids from a write-time snapshot (#109).
- fix(upgrade): expose freshness and repair skill install (#107); host-env test
  isolation + semantic/vector purge migration doc (#110).
- chore(search): purge the legacy hybrid ranking dead-code tail (#105).

## [1.3.5] - 2026-07-02

### Removed

- Purged the retired semantic/vector runtime implementation and old
  vector-specific tests after the 108-query golden set showed no four-decimal
  gain from in-tool semantic retrieval. Deprecated `--semantic*` and vector
  flags remain accepted as no-op compatibility inputs.
- Removed `numpy` from the core install path now that the legacy vector runtime
  is gone.

### Fixed

- Corrected the top-level `smart-search` help text so it describes deterministic
  host-agent evidence scaffolding instead of claiming in-tool LLM orchestration.
- Stopped writing new `semantic_baseline_p25` index metadata; existing old
  databases are left untouched because no active read path consumes it.
- Relaxed entity-graph benchmark hard assertions to shared-runner-safe
  fail-safes while keeping printed measurements for trend review.

### Documentation

- Added the MCP architecture boundary: a future MCP layer is constitutional only
  as a 1:1 CLI JSON projection with zero new capability and zero new write path.
- Split the full grounded query playbook into `references/` so ordinary host
  agents keep a smaller always-loaded `SKILL.md` and load the detailed query
  playbook only when needed.
- Updated README metrics to the 108-query `Recall@5 = 0.9231` baseline and
  current pytest-collected scale.

## [1.3.4] - 2026-06-21

### Improved

- Clearer tool surface for agents: `recall` 降为 `search` 的弃用兼容壳(改用 `search`/`smart-search`);`aggregate`(计数/分桶/claim envelope)与 `trajectory`(typed observation series)边界明确;`index-tree nodes/lens/shadow` 降为 debug-only legacy,宿主导航主路径为 `ensure → discover → navigate`。受影响命令均保留,仅指引/呈现变化。
- Single data-doctor surface: `maintenance audit` 成为数据完整性问题检测的唯一来源,`health --data-audit` 改为指向它的摘要;`verify` 保留为只读完整性检查。data doctor 现可检出并安全归档散落的 `entity_graph.yaml.backup*` 副本(移入 `.trash`,canonical 图谱不动)。

## [1.3.3] - 2026-06-21

### Improved

- **Install / upgrade update awareness**: `bootstrap` now checks the release
  channel, reports whether a newer version is available, and suggests the
  matching refresh step for editable and PyPI installs. Offline environments
  degrade cleanly with `freshness: "unknown"` and can disable the check with
  `LIFE_INDEX_NO_NET=1`.
- **Simplified onboarding**: the installation / upgrade guide is now a
  one-page bootstrap-driven script. `bootstrap --json` emits a structured
  `execution_policy`, so host agents execute a deterministic plan instead of
  reconstructing decisions from prose.

## [1.3.2] - 2026-06-21

### Fixed

- **Reliable agent playbook delivery**: upgrades now reliably deliver the
  current `SKILL.md` and references to the host skill library. `sync-skill`
  automatically recognizes nested host layouts such as
  `.hermes/skills/<category>/life-index` and
  `.claude/skills/<category>/life-index`, and reports `delivered: false`
  explicitly when no host directory is found instead of silently skipping
  playbook delivery.

## [1.3.1] - 2026-06-21

### What users get

- **Topic navigation**: index-tree now exposes the `topic` facet, so agents can
  navigate journals by topic (work/learn/health/relation/think/create/life);
  the write-schema `topic` field was previously not navigable.
- **Runnable health guidance**: when the index needs rebuilding, `health` now
  suggests a command that actually runs (`generate-index --all-months`) instead
  of an erroring hint.
- **Entity-aware facet values**: facet values are canonicalized through the
  entity graph, so variants like `Life Index` / `Life-Index` / `life-index`
  collapse into one navigable bucket (case-insensitive lookup; canonical
  display preserves your naming).
- **Upgrade delivers the agent playbook**: upgrading now rebuilds the
  search/navigation indexes and syncs the current `SKILL.md` + references to
  the host agent (`sync-skill`), so tools and their usage playbook stay in sync.
- **Data-doctor archive**: `maintenance` can detect and safely archive stray
  timestamped journal copies (moved to `.trash`, never deleting the canonical
  entry).
- **Correct agent playbook**: `SKILL.md` no longer references a removed command;
  it points to `life-index abstract` / `generate-index`.

### Maintenance / internal

- Evaluation data is now local-only; the public test suite skips quality-gate
  checks when the private evaluation corpus is absent.
- Repository hygiene: development-process surfaces removed from the public tree;
  a public-surface allowlist check and a retired-flag check now guard the public
  surface.

## [1.3.0] - 2026-06-20

### What users get

- **Agent-native grounded query generation**: grounded answers now run through
  host-agent ACP sessions with deterministic evidence validation and advisory
  labels, so answers can be shown with `GROUNDED`, `PARTIAL`, `UNGROUNDED`, or
  `UNVERIFIABLE` status instead of being hidden behind a blocking gate.
- **Index B navigation and freshness**: materialized index-tree documents now
  expose deterministic facet navigation, freshness checks, stale-subtree
  regeneration, and safe fallback when navigation artifacts are missing or
  stale.
- **Deterministic narrowing tools**: agents can discover facet values, combine
  selected values into bounded intersections, batch-read journal candidates, and
  traverse entity-neighbor relationships without moving reasoning into tools.
- **Tool boundary hardening**: core CLI tools no longer expose embedded LLM modes;
  `smart-search` and related helpers remain deterministic scaffolds for host
  agents, guarded by a CI no-LLM check.

### Included in this release

- Index-tree materialization, navigation, freshness manifest, stale detection,
  incremental regeneration, and deletion fallback coverage.
- Deterministic facet discovery, multi-signal navigation, bounded batch journal
  reads, and entity-neighbor navigation with qrels/eval coverage.
- Retirement of core tool LLM flags and helpers, with `_optional` and eval-only
  LLM code kept isolated from default tool paths.
- Public docs for the upgraded install/sync flow so existing installations can
  detect the newer manifest and reinstall the refreshed package.

## [1.2.5] - 2026-06-08

### What users get

- **Non-blocking onboarding**: `life-index health` and bootstrap flow now complete
  without waiting for semantic index builds. FTS5 keyword search is available
  immediately after install; semantic vector indexing runs in background and
  degrades gracefully when unavailable. This fixes onboarding timeouts on fresh
  installs and machines without sentence-transformer models.
- **Lightweight base install**: `pip install life-index` no longer pulls the
  heavy ML stack (torch + CUDA, ~1.3 GB / ~16 min). Semantic search is now an
  opt-in extra: `pip install 'life-index[semantic]'`. When not installed,
  `life-index health` degrades gracefully with a warning and install hint.
- **Explicit httpx dependency**: Declared `httpx` as a core dependency
  (previously an undeclared transitive of the ML stack exposed by the
  `[semantic]` split).
- **Bootstrap manifest in wheel**: `bootstrap-manifest.json` is now included in
  the built wheel package, so `life-index bootstrap --json` works correctly from
  a `pip install` without a source checkout.
### Included in this release

- P0 non-blocking onboarding: FTS-first index with async semantic fallback.
- CI tiered gate hardening: PR-level blocker/contract/eval gates plus post-merge
  full-suite and package smoke.
- CJK word-count fix for `word_count` metadata (previously undercounted CJK
  characters).
- Write-journal flow refactoring and enforced coverage gate.
- Vector index storage split and SimpleVectorIndex search vectorization.

## [1.2.4] - 2026-06-04

### What users get

- `bootstrap --json` adds a read-only onboarding state detector for agents and
  maintainers. It reports existing data, installed and manifest versions,
  route decisions, human-needed blockers, and safe next steps without mutating
  user data.
- Agent onboarding and README prompts now route fresh agents through the
  bootstrap gate and clarify existing-data protection during install, upgrade,
  and clean-context onboarding tests.
- Search result metadata now includes `word_count` from the L2 metadata cache,
  giving GUI and agent consumers a stable word-count field without re-reading
  journal files.

### Included in this release

- Public schema `m34.bootstrap.v0` and API documentation for
  `life-index bootstrap --json`.
- Bootstrap unit and contract coverage for data detection, checkout assessment,
  route decisions, temp data-dir read-only behavior, and CLI exposure.
- Onboarding safety guidance aligned with `bootstrap-manifest.json` and the
  project data/code separation rules.

## [1.2.3] - 2026-06-01

### What users get

- `maintenance` adds the Data Doctor command family for deterministic user-data
  maintenance: `audit`, `plan`, `repair`, and `proposal validate`.
- `maintenance audit --json` emits complete `m33.maintenance_audit.v0` issue
  inventories with per-domain counts, detector status, non-truncation metadata,
  stable issue IDs, relative evidence paths, and redacted secret/path output.
- `maintenance repair --apply` is limited to rebuildable derived artifacts
  such as generated Markdown indexes, `.index/`, `.cache/`, and
  `.life-index/cache/`; journals, attachments, entity graph, import sources,
  config secrets, migrations, and human-curated Markdown are not auto-mutated.
- `maintenance proposal validate --file ... --json` gives GUI/L3/user flows a
  deterministic validator for metadata/entity/relation repair proposals without
  calling an LLM or applying changes.

### Included in this release

- Public schema family `m33.maintenance_audit.v0`,
  `m33.maintenance_plan.v0`, `m33.maintenance_repair.v0`, and
  `m33.maintenance_proposal.v0`.
- Legacy `m16.maintenance.v0` and `m16.health.v0` compatibility preserved.

## [1.2.2] - 2026-05-31

### What users get

- `index-tree` adds read-only Index Tree Evidence Navigation JSON envelopes for
  node summaries, derived frontmatter lenses, and Search Shadow Mode diagnostics.
  The new surface is local-first, journal-derived, and designed for GUI,
  `on-this-day`, `smart-search` diagnostics, and approved advanced modules.
- `index-tree shadow` is diagnostic-only: it reports candidate paths,
  recall-preservation status, freshness blockers, and dropped-path evidence
  without changing default `search` or `smart-search` ranking/output semantics.

### Included in this release

- Public schema family `m31.index_tree.v1` with `nodes`, `lens`, and `shadow`
  subcommands.
- GUI/consumer constraints: no private artifact consumption, no durable writes
  outside CLI owner commands, and all derived lenses remain
  rebuildable navigation aids rather than truth claims.

## [1.2.1] - 2026-05-26

### What users get

- README, README.en, and API docs now show the exact Recall@5 measurement
  `0.7857` (keyword-only honest floor) instead of the rounded `0.79`, with
  explicit notation that this is a marginal miss versus the 0.79 target and
  that C2 paraphrase remains a known gap.
- Search tool docstrings and CLI help text corrected to reflect the actual
  default behavior: keyword-only retrieval with `--semantic` as explicit
  opt-in for dual-pipeline parallel search.
- `edit_journal` append-only revision history has passing contract tests
  enforcing that `save_revision()` is called before every write, backing the
  P1 Growth Rings promise.
- MCP discovery-only layer accepted as a read-only capability discovery surface.

## [1.2.0] - 2026-05-24

### What users get

- Search System Upgrade: v1.2.0 now combines the recall-first deterministic
  retrieval foundation with an agent-ready `smart-search` v1 contract.
- Search defaults now preserve recall-first truthfulness: L2 search remains
  keyword-only by default, semantic/vector retrieval stays explicit opt-in, and
  ranking changes are evaluated against a frozen Cycle 2 multi-signal fixture.
- `smart-search` default output is now a provider-free scaffold for agents:
  `agent_instructions`, `answer_scaffold`, and `query_plan` tell the calling
  agent how to synthesize, cite, and diagnose the returned evidence without
  hidden LLM calls.
- `smart-search --use-llm` now consumes LLM query decomposition as a bounded
  outer loop: up to three sub-queries are run through keyword-first search,
  fused, deduplicated, and marked with `source_queries` provenance before
  optional filtering/synthesis.
- `smart-search --use-llm` now also consumes rewrite metadata: `expanded_terms`
  can fill bounded sub-queries, `time_range` can become deterministic
  `date_from` / `date_to` filters for exact ISO-like ranges, and `intent_type`
  is reflected in the truthful `query_plan.strategy`.
- Pure temporal Chinese queries such as date-only or month-only requests now
  return journal entries from the requested date range instead of falling
  through to empty-keyword BM25 and returning zero results.
- Search result truncation is separated from retrieval, so internal candidate
  pools remain available for evaluation and review while the user-facing
  presentation layer still controls display limits.

### Included in this release

- B-A reset default search semantics to the CHARTER §1.11 recall-first model.
- B-B decoupled presentation truncation from retrieval/evaluation surfaces.
- B-C added the date-only branch for fully temporal queries and covered it with
  unit tests.
- smart-search v1 added the default agent scaffold contract plus explicit
  `--use-llm` bounded multi-query orchestration. Default mode remains
  deterministic and does not initialize a provider client.
- smart-search rewrite metadata consumption now covers `expanded_terms`,
  `intent_type`, and deterministic `time_range` filters within the v1 contract.
- Cycle 2 final eval on `tests/fixtures/eval/gold/cycle2-multi-signal/`:
  overall R@5 `0.7857`, MRR@5 `0.7417`; C1 `1.0`, C2 `0.1429`,
  C3 `1.0`, C4 `1.0`. Overall R@5 is a marginal miss versus the
  `0.79` target; release owner accepted it because C1/C3/C4 gates passed,
  C2 matched the baseline floor, and the recall-first precision trade-off is
  intentional under CHARTER §1.11.
- C3 temporal R@5 reached `1.0000`, exceeding the `0.95` target.
- Gold Set Recall@5 improved `0.7957` to `0.8172`; Precision@5 moved from
  `0.4628` to `0.4468`, a disclosed boundary trade-off of the recall-first
  retrieval model.
- The local pre-push gate contract timeout is calibrated to 1800 seconds after
  measured contract-suite runtime showed distributed slowness rather than a
  single outlier test.
- GitHub Actions Tests / Quality / Benchmark were green on pushed main
  `0408590`.

## [1.1.1] - 2026-05-23

### What users get

- Six generating commands (`search`, `index`, `eval`, `entity`, `maintenance`, `trajectory`) now emit a top-level `schema_version: "v1.1.1"` and a `provenance` envelope with stable source hash, tool version, timestamp, and generator identity. This makes every JSON output auditable and reproducible without changing any result semantics.
- `search --explain`, `smart-search --explain`, and `index --explain` now include a deterministic `diagnostics` block showing input count, cache hits/misses, latency breakdown, and fallback path — zero LLM calls, purely additive.
- `index --cache-dry-run` lets you preview whether a cache rebuild would be triggered before any write happens.
- `health --cache-audit --json` provides a read-only cache version status check.
- Four intermediate structures (`QueryPlan`, `SearchPlan`, `IndexManifest`, `EntityExpansion`) now carry an explicit `schema_version: "v1.1.1"` so downstream consumers can recognize field semantics forward-compatibly. No behavior changes.
- Entity Graph aliases now support optional metadata (`source`, `confidence`, `created_at`) while remaining fully backward-compatible with old string-only alias lists.
- `entity --audit` and `entity --stats` echo a `boost_decay` placeholder formula as a v1.2.0 calibration preview. This is metadata-only and does not affect search ranking.

### Included in this release

- Provenance envelope: `schema_version`, `source_hash`, `tool_version`, `generated_at`, `generator`, `params_hash`, `fixture_version` (Sub-PRD-1, A1-A2).
- Step diagnostics for `--explain`: `input_count`, `filter_drops`, `cache_hits`, `cache_misses`, `latency_ms`, `fallback_path` (Sub-PRD-1, A3).
- Cache version governance: `.life-index/cache/_version.json` sidecar with `invalidation_history`; `index --cache-dry-run` and `health --cache-audit` read-only audit surfaces (Sub-PRD-1, A4).
- Intermediate contract schema versioning: `QueryPlan`, `SearchPlan`, `IndexManifest`, `EntityExpansion` all expose `schema_version: "v1.1.1"` (Sub-PRD-3, B3.1-B3.2).
- Entity Graph alias metadata backcompat: aliases accept string or `{name, source, confidence, created_at}` objects; defaults `source=system`, `confidence=1.0` (Sub-PRD-4, B4.1).
- `boost_decay` schema placeholder: echo-only metadata in `entity --audit/--stats` with `formula`, `k`, and calibration note; no search ranking effect (Sub-PRD-4, B4.2).
- Contract tests: 28+ provenance envelope tests, 13 diagnostics contract tests, 20 cache version contract tests, 20+ intermediate contract tests, 15+ entity graph schema tests (Gate 1 + Gate 2).
- docs/API.md: v1.1.1 Observability Contract section (provenance, diagnostics, cache governance) plus Phase B Intermediate Contracts section (QueryPlan, SearchPlan, IndexManifest, EntityExpansion, alias metadata, boost_decay).
- Version metadata alignment: `pyproject.toml`, `bootstrap-manifest.json`, `docs/VERSIONING.md`, and version unit tests aligned to `1.1.1`.

## [1.1.0] - 2026-05-21

### What users get

- Six new CLI capabilities matured into stable contract surface: graph ablation eval, opt-in source-tier ranking, candidate edge discovery, dry-run maintenance cycle, recall search modes, and trajectory observation extraction. All default paths remain deterministic — zero LLM imports — preserving Life Index's local-first privacy stance.
- All public CLI commands now expose a top-level `schema_version` field for forward-compatible contract evolution.
- New L3 recall and trajectory modules follow a strict subprocess-to-L2 boundary, codified by hard layer-invariant tests.

### Included in this release

- `entity-graph-eval` command: graph ablation evaluation across 8 pipeline combinations (entity_graph × semantic × hybrid) reporting P@5 / R@5 / MRR@5 deltas. Output schema `gbrain-ablation.v1`. (gbrain absorption Phase A)
- `search --enable-source-tier`: opt-in source-tier ranking boost using evidence-quality multipliers (`journal_rich` 1.08× / `journal_standard` 1.04× / `journal_basic` 1.00×). Default off to preserve exact backward compatibility. Ablation eval shows flat delta on current fixture; documented in `.strategy/cli/2026-05-21-source-tier-eval-result.md`. (Phase B)
- `entity --candidate-edges --output=json`: read-only candidate relationship edge report scanning journal `people` co-occurrence, `related_entries`, wikilinks, and body co-occurrence. Outputs deduplicated JSON with evidence paths, confidence scores, and suggested actions. Zero production graph writes. (Phase C)
- `maintenance` command: dry-run/report-only maintenance cycle aggregating six health checks (index freshness, entity audit, orphan related entries, search eval smoke, backup verification, candidate edges count) without production writes. All external CLI calls delegated via subprocess. Default path is fully deterministic — zero LLM imports. (Phase D)
- `recall` command: L3 recall module providing three search modes (`default` / `recall` / `deep`) via subprocess delegation to L2 search/smart-search. `default` uses pure FTS; `recall` uses hybrid search; `deep` requires explicit `--use-llm` opt-in (degrades to `recall` without it). Zero default LLM calls. (Phase E)
- `trajectory` command: read-only typed observation extraction for `weight`, `sleep`, `mood`, `location`, and `project` across a month range. Consumes the L2 `search` CLI via subprocess, returns traceable `evidence_paths`, performs zero L1 schema writes, and has no default LLM calls. (Phase F)
- Public JSON outputs for `search`, `smart-search`, `aggregate`, `entity`, `timeline`, and `health` now include a top-level `schema_version` field for forward-compatible contract tracking.
- `on-this-day` command is now discoverable in agent navigation docs (`AGENTS.md`, `SKILL.md`).
- L3 boundary invariant tests for `trajectory` and `candidate-edges` modules.
- `docs/API.md` contract documentation aligned with current CLI parameter defaults, error-code classifications, and M16 `schema_version` policy.

## [1.0.1] - 2026-05-20

### What users get

- Historical same-day recall is now available through a stable CLI command.
- The public CLI contract and layer-boundary gates have a Foundation Freeze v1 checkpoint behind this release.

### Included in this release

- `on-this-day` command: deterministic same-month/day recall aid that finds prior-year journal entries sharing today's (or a specified) date. Consumes the existing `timeline` CLI via subprocess. Supports `--date`, `--years-back`, `--limit`, and `--json` flags.
- Public JSON contract documentation and contract tests for core CLI surfaces, including search, smart-search, aggregate, analyze, entity, timeline, health, and generate-index.
- Hard layer-invariant CI guard preventing the L2 default path from importing LLM clients or depending on L3 orchestrators.

## [1.0.0] - 2026-05-06

### What users get

- Life Index CLI Core reaches the first formal stable baseline under the conservative versioning contract.
- The public repository history has been privacy-cleaned and normalized for future public maintenance.
- The CLI remains the product source of truth for local-first journal writing, search, eval, and Entity Graph workflows.

### Included in this release

- **Local-first journal archive**: Markdown + YAML frontmatter stored outside the code repository in the user's Life Index data directory.
- **Agent-native CLI workflow**: structured commands for write, confirm, search, smart-search, edit, abstract, index, backup, verify, migrate, eval, entity, health, and version operations.
- **Search and eval quality gates**: keyword/hybrid search evaluation, broad-eval soft gate, frozen eval anchors, and regression tests for retrieval behavior.
- **Entity Graph baseline**: operating contract, alias expansion, observer-scoped family role labels, relationship phrase search, and production validation workflow.
- **CI hard gates**: blocker tests, contract checks, quality checks, benchmark workflow, and search eval quality gate.
- **Versioning contract**: conservative product SemVer with long-lived `1.0.x` patch cadence, cautious `1.x.0` minor bumps, and `2.0.0` reserved for product-generation changes such as mobile or multi-device form factors.
