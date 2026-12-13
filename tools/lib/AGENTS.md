# AGENTS.md - tools/lib/

> **最后更新**: 2026-12-13

## OVERVIEW

Shared infrastructure library for all Life Index atomic tools. This file is a
navigation guide only; the authoritative rules live in:

- [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) — data formats and journal
  kinds (§4), index rebuild/freshness invariants (§5.7), and the R1/R2/R3 AST
  module boundary rules (§6.4, enforced by `tests/contract/test_layer_invariants.py`).
- [docs/API.md](../../docs/API.md) — error code format, recovery strategies, and
  the full error code list.

## WHERE TO LOOK

Task-oriented map, not an exhaustive inventory: the directory itself is the
module inventory.

| Task | Entry points |
|------|--------------|
| Parse/format YAML frontmatter, indexable metadata | `frontmatter.py`, `schema.py`, `attachment.py` |
| Resolve data-directory paths and user config | `config.py`, `paths.py` |
| Classify/enumerate files under `Journals/` | `journal_files.py` |
| Rewrite an existing journal file atomically | `journal_rewrite.py`, `file_lock.py` |
| Structured error codes and workflow signals | `errors.py`, `workflow_signals.py` |
| L2 metadata cache (SQLite) | `metadata_cache.py` |
| FTS build/update/query and freshness decisions | `search_index.py`, `fts_search.py`, `fts_update.py`, `index_freshness.py`, `fs_consistency.py` |
| Pending write-repair queue | `pending_writes.py` |
| Entity graph storage/runtime/schema/candidates/relations | `entity_graph.py`, `entity_runtime.py`, `entity_schema.py`, `entity_candidates.py`, `entity_relations.py` |
| Git worktree/remote freshness probe | `git_freshness.py` |
| Journal path normalization | `path_contract.py` |
| Topic taxonomy and search constants | `topics.py`, `search_constants.py` |
| Download remote files for attachments | `url_download.py` |

## RULES (pointers only — read them where they are owned)

- Module boundaries: `docs/ARCHITECTURE.md` §6.4 — R1 `tools/lib` depends
  downward only; R2 private names never cross packages; R3 production code
  never imports `tools.__main__`.
- Errors: every tool error carries an E-code plus a `recovery_strategy`;
  the contract lives in `docs/API.md` (错误码格式 / 恢复策略).
- Data & retrieval: user data stays plain text outside the repository
  (`CHARTER.md` §1.1/§1.2); L2 retrieval is keyword + Entity Graph, never
  vector/semantic (`CHARTER.md` §1.11).
