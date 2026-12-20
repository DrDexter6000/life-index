"""D0 contracts for the named platform authority snapshots."""

from __future__ import annotations

import difflib
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
AUTHORITY_PATHS = {
    "charter": REPO_ROOT / "CHARTER.md",
    "charter_amendments": REPO_ROOT / "docs" / "CHARTER_AMENDMENTS.md",
    "agents": REPO_ROOT / "AGENTS.md",
    "architecture": REPO_ROOT / "docs" / "ARCHITECTURE.md",
    "api": REPO_ROOT / "docs" / "API.md",
    "ci": REPO_ROOT / "docs" / "CI_HARD_CHECKS.md",
    "skill": REPO_ROOT / "SKILL.md",
    "smart_search_cli": REPO_ROOT / "tools" / "smart_search" / "__main__.py",
}

RATIFIED_CORE_DOMAINS = (
    ("C1", "Canonical journal and attachment mutation"),
    ("C2", "Schema, validation, migration, transaction, locking, and audit"),
    ("C3", "Deterministic indexing, retrieval, freshness, and evidence navigation"),
    ("C4", "Deterministic aggregation and analysis"),
    ("C5", "Entity graph"),
    ("C6", "Integrity, health, backup, restore, and recovery"),
    ("C7", "Deterministic contract and eval verification"),
    ("C8", "User-owned standing documents"),
)
EXPECTED_CHARTER_METADATA = {
    "版本": "v1.21.0",
    "批准日期": "2026-12-20",
    "修订次数": "21",
}
EXPECTED_CHARTER_DATA_SOVEREIGNTY_RULE_BLOCK = "\n".join(
    (
        "**明确禁止**：",
        "- ❌ 将用户原始日志内容、附件上传至任何云端服务",
        '- ❌ 引入任何"必须联网才能读取用户数据"的依赖',
        "- ❌ 在用户数据目录外创建第二个持久化写入点（数据库服务、在线缓存等）",
        "",
        "**明确允许**：",
        "- ✅ 用户自行决定如何备份自己的数据，产品不设阻拦",
        "- ✅ 在调用 LLM 服务时传输**必要的、最小化的**上下文片段（非全量上传）；"
        "是否使用云端模型由用户自愿决定",
        "- ✅ 本地机器间通过用户主动操作做迁移",
        "",
        "**产品立场与提醒义务**：",
        "- ⚠️ Life Index **强烈不建议**把 `~/Documents/Life-Index/` 未加密地镜像或同步到任何第三方云服务。"
        "建议的做法是离线介质备份；确需放到云端时，先在本地加密",
        "- ⚠️ Life Index 建议在条件允许时使用本地模型",
        "- ⚠️ 安装与备份文档必须写明上述两点",
    )
)
EXPECTED_CHARTER_APEX_SIX_SCOPE_NOTE = (
    "   - **范围**：本条所说的评估，是对 agent 产出质量的判断。"
    "向权威数据写入时的结构校验不在其列："
    "标明出自某条碎片的用户原话必须逐字存在于该碎片的原文中，"
    "所引的编号必须存在，文件必须合乎其种类的格式；"
    "校验不通过的写入可以被拒绝。"
    "这类校验的判据不随模型能力变化"
    "（一句话是否逐字出现在原文里，与写它的模型强弱无关），"
    '因此不属于"以当下能力标定的闸门"。'
    "除此之外的任何把关，仍适用本条。"
)
EXPECTED_CHARTER_SECTION_4_2_STRUCTURE_RULE = (
    "- ❌ `~/Documents/Life-Index/` 目录顶层结构变更（经 §5.2 实质门槛列入 §1.10 C8 "
    "清单的常设文档，及保存其旧版的 `.revisions/` 目录，属于增补，不改变既有结构，不在此列）"
)
STRUCTURED_INPUT_AUTHORITY_RULE = "\n".join(
    (
        "#### Structured Input Authority（结构化输入权威）",
        "",
        "Host Agent translates natural-language intent into structured CLI arguments; GUI",
        "device collection and user edits produce the same structured arguments. After",
        "trimming, non-empty structured `location` and `weather` values are authoritative.",
        "Blank or whitespace-only values are missing: only missing `location` may use the",
        "configured default, and only missing `weather` may trigger automatic lookup using",
        "the resolved location.",
        "",
        "Core never semantically parses journal body marker lines such as `地点` / `位置` /",
        "`location` / `天气` / `weather` to override or supply structured fields. Those lines",
        "remain verbatim ordinary journal body text.",
    )
)
INTELLIGENCE_OWNER_RULE = (
    "Host Agent + Skill own provider selection and all planning, multi-hop reasoning, "
    "orchestration, interpretation, and synthesis."
)
STABLE_DISTRIBUTION_HOST_OPERATIONS_RULE = "\n".join(
    (
        "- `Distribution/Host Operations` is the sole bounded non-Core category. It is",
        "  limited to install, version, and host-playbook lifecycle operations.",
        "  Co-packaging or shared command dispatch grants no Core authority. It cannot",
        "  own canonical journal, frontmatter, entity, or search semantics; be a Core",
        "  correctness dependency; or create Core-admission precedent.",
    )
)
STABLE_WEATHER_EXCEPTION_RULE = "\n".join(
    (
        "- `weather` is the sole named `Legacy External Adapter` compatibility exception.",
        "  It is optional and must not decide or block canonical journal-write success.",
        "  Outbound weather requests may send only the minimum location and date context",
        "  required for the lookup.",
        "  #166 tracks current runtime behavior and disposition; D0 does not claim",
        "  current runtime compliance. It creates no Core-admission precedent.",
    )
)
STABLE_OWNER_GATE_RULE = "\n".join(
    (
        "- Any new Core domain, non-Core category, or compatibility exception requires",
        "  new Human Owner substantive approval.",
    )
)
CLASSIFICATION_OWNERSHIP_NOT_CERTIFICATION_RULE = "\n".join(
    (
        "**Classification assigns ownership, not certification**:",
        "",
        "- A classification assigns constitutional ownership/admission; it does not",
        "  certify that every current route or option complies with this Charter.",
        "- A shipped or reachable route or option that violates this Charter remains",
        "  an implementation defect. Reachability grants no approval, sanction,",
        "  grandfathering, Non-Core status, compatibility exception, or Core-admission",
        "  precedent.",
    )
)
CHARTER_ARCHITECTURE_AUTHORITY_SPLIT = "\n".join(
    (
        "`CHARTER.md §1.10` is the sole authority for the stable C1–C8 and non-Core",
        "classification rules and the sole named compatibility exception.",
        "`docs/ARCHITECTURE.md` owns only the exhaustive current route mapping under",
        "those rules; it does not own or duplicate them.",
    )
)
EXPECTED_STABLE_NON_CORE_CLASSIFICATION_RULES = "\n".join(
    (
        "**Stable non-Core classification rules**:",
        "",
        STABLE_DISTRIBUTION_HOST_OPERATIONS_RULE,
        STABLE_WEATHER_EXCEPTION_RULE,
        STABLE_OWNER_GATE_RULE,
        "",
        CLASSIFICATION_OWNERSHIP_NOT_CERTIFICATION_RULE,
        "",
        CHARTER_ARCHITECTURE_AUTHORITY_SPLIT,
    )
)
ARCHITECTURE_CLASSIFICATION_POINTER = "\n".join(
    (
        "This table is the exhaustive current route mapping under the Charter-owned",
        "closed Core admission domains and stable non-Core classification rules in",
        "`CHARTER.md §1.10`.",
        "It maps current routes only; it does not own or duplicate those stable rules.",
    )
)
EXPECTED_ARCHITECTURE_EVAL_LLM_DEVIATION = "\n".join(
    (
        "### Eval language-judge compatibility boundary",
        "",
        "`eval` remains Core under C7. The public command classification is a",
        "constitutional ownership/admission map, not a certification that every current",
        "route or option complies.",
        "",
        "Production `tools/eval` contains only deterministic C7 measurement and",
        "serialization behavior; language-assisted evaluation belongs to Host Agent +",
        "Life Index Skill. The exact `life-index eval --judge llm` compatibility and",
        "error contract is owned solely by [`docs/API.md`](./API.md)",
        "(`PLATFORM-SSOT:EVAL-LLM-TRANSITION`).",
    )
)
EXPECTED_API_EVAL_LLM_TRANSITION = "\n".join(
    (
        "### `eval --judge llm` compatibility boundary",
        "",
        "`life-index eval --judge llm` remains recognizable for compatibility, but it",
        "fails before evaluation or any provider/configuration import. The stable",
        "non-success payload is:",
        "",
        "```json",
        "{",
        '  "success": false,',
        '  "error": {',
        '    "code": "EVAL_LLM_JUDGE_HOST_AGENT_REQUIRED",',
        '    "message": "Language-assisted evaluation belongs to the Host Agent + '
        'Life Index Skill."',
        "  }",
        "}",
        "```",
        "",
        "There is no fallback to keyword and no provider/model recommendation. The A5",
        "candidate removes product eval provider selection, prompts, clients, and calls",
        "while preserving deterministic C7 metrics. #163 remains open pending review;",
        "this runtime fact does not close the Issue or complete D1-A.",
    )
)

EXPECTED_CURRENT_TARGET_STATUS = """
### Platform runtime status

Direct CLI/Core is the canonical public route. An optional, lazily loaded
generic MCP projection exposes exactly `health`, `journal.get`, `search`,
`attachment.inspect`, `fragment.add`, and `brief`;
it is generated from the closed registry, remains removable and
non-authoritative, and never replaces the direct CLI/Core route. The current
bridge is non-Core and GUI-owned.

The active closed Core admission domains live in `CHARTER.md §1.10`; Host
Agent + Skill own provider selection and intelligence. Release and maturity
semantics live in [`docs/VERSIONING.md`](./VERSIONING.md) and
[`CHANGELOG.md`](../CHANGELOG.md).
"""

EXPECTED_SMART_SEARCH_CURRENT_CONTRACT = "\n".join(
    (
        "### Smart-search current contract",
        "",
        "- Default/no-flag `life-index smart-search` returns a deterministic scaffold: "
        "the product CLI constructs `SmartSearchOrchestrator()` with no LLM/provider "
        "injection surface, emits no `answer`, and preserves the ordinary deterministic "
        "domain payload.",  # noqa: E501
        "- Search/smart-search production packages contain no LLM implementation; the "
        "Tier 1 no-LLM hard check enforces the documented static structural policy over "
        "these production roots.",  # noqa: E501
        "- Host Agent + Skill own the intelligence: planning, multi-hop reasoning, "
        "orchestration, interpretation, and synthesis.",
        "- The exact `--synthesize` compatibility and deprecation-warning contract is "
        "owned solely by [`docs/API.md`](./API.md) (`PLATFORM-SSOT:SYNTHESIZE-TRANSITION`).",  # noqa: E501
    )
)

EXPECTED_CORE_ADMISSION_DOMAINS = "\n".join(
    (
        "#### Active §1.10 closed Core admission domains",
        "",
        "Host Agent + Skill own provider selection and all planning, multi-hop",
        "reasoning, orchestration, interpretation, and synthesis; Core remains",
        "deterministic; GUI remains presentation-only; and an optional Core Capability",
        "Gateway cannot own intelligence or semantics. Deprecated CLI compatibility",
        "contracts (including `--synthesize`) are owned solely by",
        "[`docs/API.md`](./docs/API.md).",
        "",
        "| ID | Active closed Core admission domain |",
        "|---|---|",
        "| C1 | Canonical journal and attachment mutation |",
        "| C2 | Schema, validation, migration, transaction, locking, and audit |",
        "| C3 | Deterministic indexing, retrieval, freshness, and evidence navigation |",
        "| C4 | Deterministic aggregation and analysis |",
        "| C5 | Entity graph |",
        "| C6 | Integrity, health, backup, restore, and recovery |",
        "| C7 | Deterministic contract and eval verification |",
        "| C8 | User-owned standing documents |",
        "",
        "The C1–C8 identifiers are additive labels; they do not rename or weaken the",
        "exact approved domain names. These eight domains are active Charter authority.",
        "CHARTER.md §1.10 is the sole list authority; lower-level documents must reference",
        "C1–C8 and must not duplicate domain descriptions. The enumeration is closed.",
        "Every added Core domain requires new Human Owner substantive approval.",
        "",
        "**Scope notes**:",
        "",
        "- C1 journals have two in-file kinds, marked by `kind`. A *fragment* is the",
        "  user's own received words together with recorded facts; every pre-existing",
        "  journal is a fragment. A *digest* is a Host-Agent-authored, attributed",
        "  day/month/year narrative. Core stores a digest verbatim, validates its",
        "  structure, lists the fragments it covers, and keeps its versions. Core never",
        "  forms, edits, or owns the interpretation a digest contains, and a digest is",
        "  never treated as the user's own words. A day digest may carry optional",
        "  Host-Agent-authored, attributed day-level descriptive fields (`title`,",
        "  `abstract`, `location`, `weather`, `project`, `topic`, `mood`, `tags`,",
        "  `people` — including proposed `mood` under `written_by`). Core validates",
        "  their closed shape, stores and reads them verbatim, and preserves prior",
        "  values in `.revisions/`; Core never infers, edits, or owns those",
        "  interpretations. A day digest may also carry optional structural",
        "  `related_entries` (one-way canonical journal/digest target links, independent",
        "  of the 9 descriptive fields and not requiring `written_by`, preserved across",
        "  `digest write` rewrites unless explicitly replaced or cleared, and updatable",
        "  via deterministic relation-only `digest link` revisions with prior bytes",
        "  preserved in `.revisions/`).",
        "- C3 may deterministically project the stored descriptive fields of a current,",
        "  structurally valid day digest into rebuildable navigation and generated time",
        "  indexes (`Index B` and monthly/yearly indexes) as attributed digest pointers",
        "  counted separately from journal entries, and may deterministically project",
        "  its `related_entries` into the rebuildable relation graph (`entry_relations`",
        "  / `backlinked_by`) and shared cross-kind `related_candidates` pool. A digest",
        "  never enters FTS5, per-fragment metadata cache rows, `content_term`",
        "  vocabularies, entity candidates/neighbors, C8 verbatim evidence, or",
        "  `journal get/batch-get` target admission (digests are read via `digest show`).",
        "  Digest staleness remains computed on read and is never materialized into",
        "  indexes.",
        "- C8 covers plain-text documents that the user owns and that must outlive any",
        "  runtime or module. Core reads and writes them, verifies that quoted user words",
        "  exist in the cited fragment, and keeps their versions; it performs no",
        "  interpretation. The documents under C8 are enumerated in",
        "  `docs/ARCHITECTURE.md`; adding one requires the §5.2 substantive gate.",
        "- These notes assign ownership. They do not claim that fragments, digests, or",
        "  any C8 document are implemented.",
        "",
        "Human Owner approval may replace only second-production-consumer evidence. It",
        "cannot waive determinism, low/zero LLM content, cross-time semantic stability,",
        "RFC/substantive-gate evidence, or any other current Charter admission constraint.",
        "",
        EXPECTED_STABLE_NON_CORE_CLASSIFICATION_RULES,
        "",
        "Historical substantive-gate ratification records for this section (closed Core",
        "admission domains, journal kinds and standing documents, and single-source",
        "pointers) are preserved verbatim in",
        "[`docs/CHARTER_AMENDMENTS.md`](./docs/CHARTER_AMENDMENTS.md).",
    )
)

EXPECTED_PLATFORM_ROLE_BOUNDARY = "\n".join(
    (
        "### Platform role boundary",
        "",
        "| Role | Authority boundary |",
        "|---|---|",
        "| Core | Deterministic tools; no planning, reasoning, orchestration, interpretation, or synthesis. |",  # noqa: E501
        "| Host Agent + Skill | Owns planning, multi-hop reasoning, orchestration, interpretation, and synthesis. |",  # noqa: E501
        "| GUI | Presentation only; no intelligence; strict adapter stays GUI-owned. |",
        "| Current bridge | Non-Core and GUI-owned. |",
        "| Core Capability Gateway | Optional implemented generic typed 1:1 projection under #164; not a second semantic API; no intelligence. |",  # noqa: E501
        "",
        "The table above is the sole normative role-assignment surface in this block.",
        "The optional Core Capability Gateway is only a contract-equivalent transport of",
        "Core operations. It cannot create a parallel semantic contract, and direct Core",
        "use does not depend on it. The active closed admission-domain catalog belongs",
        "only to `CHARTER.md §1.10`; this document references the Charter's closed Core",
        "admission domains without duplicating their domain descriptions.",
    )
)

EXPECTED_ADVANCED_ADDON_CHARTER_INVARIANT = (
    "Future advanced Addons are dual-channel consumers: deterministic data, view, and "
    "atomic operations use the canonical Core Capability Contract, while semantic "
    "understanding, multi-step retrieval or orchestration, interpretation, and synthesis "
    "use the shared Host Agent Handoff and Host Agent + Life Index Skill/Domain Skill. "
    "An Addon is presentation + Domain Skill + an optional deterministic helper; it "
    "cannot own an LLM/provider/runtime or bypass Core to read or write L1. An optional "
    "deterministic helper enters Core only under the already-ratified closed C1-C8 "
    "admission model or new Human Owner substantive approval; otherwise it remains "
    "Addon-local."
)

EXPECTED_ADVANCED_ADDON_DUAL_CHANNEL = "\n".join(
    (
        "### Future advanced Addon dual-channel boundary",
        "",
        "This is normative guidance for future advanced Addons, not an implemented Addon",
        "contract, SDK, runtime, schema, or UI. An advanced Addon is composed of a",
        "presentation layer, a Domain Skill, and, only when needed, an optional",
        "deterministic helper.",
        "",
        "```text",
        "User <-> Addon presentation",
        "           |-- deterministic data/view/atomic operation",
        "           |     -> Core Capability Contract",
        "           |        -> direct local CLI or optional Core Capability Gateway projection",
        "           |           -> Core -> L1",
        "           |-- semantic understanding/multi-step retrieval/orchestration/interpretation/synthesis",  # noqa: E501
        "                 -> shared Host Agent Handoff",
        "                    -> Host Agent + Life Index Skill + Domain Skill",
        "                       -> Core Capability Contract for deterministic evidence/operations",
        "```",
        "",
        "#### Access paths",
        "",
        "| Need | Required path | Boundary |",
        "|---|---|---|",
        "| Deterministic data, view, or atomic operation | Addon presentation/helper -> Core Capability Contract | May call the local CLI directly or use a contract-equivalent Core Capability Gateway projection; no Host Agent round trip is required. |",  # noqa: E501
        "| Semantic understanding, multi-step retrieval or orchestration, interpretation, or synthesis | Addon presentation -> shared Host Agent Handoff -> Host Agent + Life Index Skill/Domain Skill | The Host Agent owns intelligence and uses the Core Capability Contract for deterministic evidence and operations. |",  # noqa: E501
        "",
        "#### State ownership",
        "",
        "| State | Owner | Rule |",
        "|---|---|---|",
        "| Canonical durable journal, frontmatter, entity, index, and metric state | L1/L2 through Core | Addons and Host Agents never create a second truth source or bypass Core. |",  # noqa: E501
        "| Reasoning, orchestration, and agent-session state | Host Agent/runtime | It remains outside Core and is not owned by the Addon presentation or helper. |",  # noqa: E501
        "| Presentation and user-visible draft state | Addon | It is non-canonical, replaceable, and cannot become a Core correctness dependency. |",  # noqa: E501
        "| Optional deterministic-helper state | Addon unless admitted to Core | It remains local, non-canonical, clearable, and cannot read or write L1 directly. |",  # noqa: E501
        "",
        "#### Optional deterministic-helper admission",
        "",
        "| Candidate | Decision |",
        "|---|---|",
        "| Already covered by the Charter's closed Core admission domains (`CHARTER.md §1.10`) | Consume the canonical Core capability; do not duplicate it in the Addon. |",  # noqa: E501
        "| Satisfies every already-ratified admission constraint and belongs within the closed Core admission domains, or receives new Human Owner substantive approval for the required authority expansion | Propose Core admission through the existing RFC/substantive-gate process; determinism and all non-waivable constraints still apply. |",  # noqa: E501
        "| Does not satisfy those conditions | Keep it Addon-local and non-canonical. |",
        "| Performs semantic understanding, orchestration, interpretation, or synthesis | It is not a deterministic helper; route it through the shared Host Agent Handoff and Host Agent + Skills. |",  # noqa: E501
        "",
        "#### Prohibitions and gateway distinction",
        "",
        "- An Addon must not own an LLM, provider selection, API-key handling, or an agent runtime.",  # noqa: E501
        "- An Addon and its helper must not bypass Core to read or write L1, duplicate a canonical Core capability, or duplicate runtime adapters.",  # noqa: E501
        "- A Core Capability Gateway is only a typed transport projection of the canonical Core Capability Contract. It is not an Agent Runtime Gateway, Host Agent, Life Index brain, reasoning or session owner, or provider boundary.",  # noqa: E501
        "- The local CLI remains a canonical direct Core consumer surface. A Core Capability Gateway is optional and cannot become mandatory for direct Core use or replace the CLI.",  # noqa: E501
        "",
        "Advanced Addon implementation, its SDK and schemas, placeholder UI, and later",
        "program phases remain deferred. This boundary does not claim that any such runtime",
        "surface exists.",
    )
)

SYNTHESIZE_TRANSITION_SEMANTICS = "\n".join(
    (
        "Current runtime: the product CLI accepts `--synthesize` for at least two major versions and constructs `SmartSearchOrchestrator()` with no injection surface. It emits no `answer` and preserves the ordinary deterministic domain payload.",  # noqa: E501
        "",
        "Current warning: exactly one stderr line is emitted: `DEPRECATED: --synthesize is a compatibility no-op; synthesis belongs to the Host Agent + Life Index Skill.`",  # noqa: E501
        "",
        "A3/A4 implementation: search/smart-search production packages contain no dormant/injectable LLM rewrite, filter, provider, prompt, trust-gate, or synthesis implementation. The Tier 1 no-LLM hard check enforces the documented static structural policy over these production roots. A5 extends the deterministic-only boundary and structural scan to product eval; #163 remains open pending review, so D1-A is not complete.",  # noqa: E501
        "",
        "Intelligence owner: Host Agent + Skill remain responsible for planning, multi-hop reasoning, orchestration, interpretation, and synthesis.",  # noqa: E501
    )
)
EXPECTED_API_SYNTHESIZE_TRANSITION = "\n".join(
    ("### `--synthesize` transition authority", "", SYNTHESIZE_TRANSITION_SEMANTICS)
)
EXPECTED_SKILL_SYNTHESIZE_TRANSITION = "\n".join(
    (
        "**`--synthesize` transition**",
        "",
        "`--synthesize` is a deprecated compatibility no-op: it emits no `answer`, "
        "runs no LLM, and preserves the ordinary deterministic domain payload. "
        "Planning, multi-hop reasoning, orchestration, interpretation, and synthesis "
        "belong to the Host Agent + Life Index Skill — do not pass `--synthesize` "
        "expecting tool-side synthesis.",  # noqa: E501
        "",
        "For the exact flag behavior of an installed command, run "
        "`life-index smart-search --help`.",
    )
)

EXPECTED_PUBLIC_BLOCKER_EXECUTION = """
## Public blocker execution contract

A public hard blocker is green only when at least one core assertion executed.
All-skipped assertion sets are not green. Private-only assertions are advisory
and cannot be the sole evidence for a Tier 1 public blocker.

The public #163 ownership invariant is implemented: the Tier 1 no-LLM check
scans every Python AST in search/smart-search/eval for known provider imports
and aliases, normalized LLM/provider/model-client declarations and storage,
simple provider bindings, provider-specific SDK call suffixes regardless of
owner name, and generic provider verbs only with structural provider provenance.
It also rejects legacy prompt/trust/synthesis ownership and constant-string
dynamic imports supplied as the first positional argument or `name=` keyword.
Syntax/parse failure is non-green. This is a
static structural boundary, not a universal proof against computed strings or
arbitrary runtime metaprogramming.

The blocker job first runs `.github/scripts/run_public_core_assertions.py`. Its
JSON sentinel is the assertion-count authority: green requires at least one
executed public synthetic token-match assertion. Zero collected, missing,
deselected, all-skipped, or setup-skipped assertions are non-green. Private
eval and broad/noise/quality metrics remain advisory and cannot satisfy this
count or defend result deletion.
"""

EXPECTED_HOST_AGENT_ROUTING = "\n".join(
    (
        "## Host Agent / Core / Gateway routing boundary",
        "",
        "- Host Agent + Skill own planning, multi-hop reasoning, interpretation, and synthesis. They also own orchestration.",  # noqa: E501
        "- For journal writes, the Host Agent translates natural-language intent into structured CLI arguments before calling Core.",  # noqa: E501
        "- Core calls remain deterministic; Core does not plan, reason, orchestrate, interpret, or synthesize.",  # noqa: E501
        "- Non-empty trimmed structured `location` and `weather` are authoritative. Core uses defaults only for corresponding blank/missing fields and never parses body marker lines (`地点` / `位置` / `location` / `天气` / `weather`) as metadata; those lines remain verbatim ordinary content.",  # noqa: E501
        "- Gateway is an optional implemented generic typed 1:1 projection under #164. Its closed `CAPABILITY_REGISTRY` exposes `health`, `journal.get`, `search`, `attachment.inspect`, `fragment.add`, and `brief`; `search` may refresh only rebuildable `.index` state, `attachment.inspect` and `brief` are physically read-only, and `fragment.add` passes through the same canonical fragment write path as direct CLI. It is not a second semantic API and owns no intelligence.",  # noqa: E501
        "- Codex is the first consumer, not a source of Codex-specific semantics. The optional MCP projection is removable, uses the existing data-directory boundary, and never replaces the direct CLI core route.",  # noqa: E501
    )
)

EXPECTED_API_CURRENT_ROWS = {
    "`answer` / `answer.*`": (
        "`answer` / `answer.*`",
        "当前产品 CLI 不输出；`--synthesize` 不注入 LLM、不添加 `answer`，并保持普通 "
        "deterministic domain payload；see the named `--synthesize` transition authority block",
        "当前无此字段；语言合成由 Host Agent + Skill 完成",
        "**stable**",
    ),
    "`--synthesize`": (
        "`--synthesize`",
        "当前接受至少两个主版本；stderr 发出一次稳定弃用警告；不注入 LLM、不添加 `answer`，"
        "domain payload 与普通调用等价",
    ),
    "`--include-evidence --synthesize`": (
        "`--include-evidence --synthesize`",
        "添加 evidence_pack；stderr 发出一次稳定弃用警告；`--synthesize` 不改变 JSON/domain 输出",
    ),
}

EXPECTED_API_PERFORMANCE_ROWS = {
    "`rewrite_time_ms`": (
        "`rewrite_time_ms`",
        "float",
        "始终",
        "当前确定性产品 CLI 路径固定为 `0`",
    ),
    "`filter_time_ms`": (
        "`filter_time_ms`",
        "float",
        "始终",
        "当前确定性产品 CLI 路径固定为 `0`",
    ),
    "`evidence_build_ms`": (
        "`evidence_build_ms`",
        "float",
        "仅传递 `--include-evidence` 时",
        "Evidence pack 构建耗时；`--synthesize` 单独使用不触发构建",
    ),
}


def _assert_named_block_snapshot(
    text: str,
    marker: str,
    expected: str,
    source: str,
) -> str:
    start_marker = f"<!-- PLATFORM-SSOT:{marker}:START -->"
    end_marker = f"<!-- PLATFORM-SSOT:{marker}:END -->"
    assert text.count(start_marker) == text.count(end_marker) == 1
    start = text.index(start_marker) + len(start_marker)
    end = text.index(end_marker, start)
    block = text[start:end]
    actual_normalized = (
        block.replace("\r\n", "\n").replace("\r", "\n").removeprefix("\n").removesuffix("\n")
    )  # noqa: E501
    expected_normalized = (
        expected.replace("\r\n", "\n").replace("\r", "\n").removeprefix("\n").removesuffix("\n")
    )  # noqa: E501
    if actual_normalized != expected_normalized:
        diff = "\n".join(
            difflib.unified_diff(
                expected_normalized.splitlines(),
                actual_normalized.splitlines(),
                fromfile=f"{source}:{marker}:expected",
                tofile=f"{source}:{marker}:actual",
                lineterm="",
            )
        )
        raise AssertionError(f"{source} {marker} snapshot drift:\n{diff}")
    return block


def _markdown_rows(text: str) -> list[tuple[str, ...]]:
    rows: list[tuple[str, ...]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        cells = tuple(cell.strip() for cell in stripped[1:-1].split("|"))
        if not (cells and all(cell and set(cell) <= {"-", ":"} for cell in cells)):
            rows.append(cells)
    return rows


def _charter_metadata_value(charter: str, label: str) -> str:
    matches = re.findall(rf"^> \*\*{re.escape(label)}\*\*：(.+)$", charter, re.MULTILINE)
    assert len(matches) == 1, f"CHARTER metadata field {label!r} must occur exactly once"
    return str(matches[0]).strip()


def _charter_section(charter: str, start_heading: str, end_heading: str) -> str:
    assert charter.count(start_heading) == charter.count(end_heading) == 1
    start = charter.index(start_heading) + len(start_heading)
    end = charter.index(end_heading, start)
    return charter[start:end]


def test_charter_header_records_latest_owner_ratification() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    for label, expected in EXPECTED_CHARTER_METADATA.items():
        actual = _charter_metadata_value(charter, label)
        if label == "批准日期":
            actual = actual.split("（", 1)[0].strip()
        assert actual == expected

    next_review = _charter_metadata_value(charter, "下次评审")
    assert "随项目开发节奏触发（见 §5.1）" in next_review
    assert "2026-07-23" not in charter
    assert "~20ms" not in charter
    assert "31-route" not in charter

    latest_revision = _charter_metadata_value(charter, "最近修订")
    assert latest_revision.startswith("2026-12-20")
    assert "related_entries" in latest_revision
    assert "digest link" in latest_revision
    assert "docs/CHARTER_AMENDMENTS.md" in latest_revision
    assert "owner" in latest_revision.casefold()

    history_pointer = _charter_metadata_value(charter, "历史修订")
    assert "[docs/CHARTER_AMENDMENTS.md](./docs/CHARTER_AMENDMENTS.md)" in history_pointer


def test_charter_amendment_16_scope_and_revision_directory_notes() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    apex = _charter_section(
        charter,
        "## 北极星（Agent-Native 最高不变量 · APEX）",
        "## 第一章：不变量（Invariants）",
    )
    assert apex.count(EXPECTED_CHARTER_APEX_SIX_SCOPE_NOTE) == 1

    section_4_2 = _charter_section(charter, "### §4.2 数据违宪", "### §4.3 治理违宪")
    assert section_4_2.count(EXPECTED_CHARTER_SECTION_4_2_STRUCTURE_RULE) == 1
    assert "C8 清单的常设文档属于增补" not in charter


def test_charter_section_1_1_states_the_data_backup_position() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    section = _charter_section(
        charter,
        "### §1.1 数据主权（Data Sovereignty）",
        "### §1.2 纯文本永久性（Plain Text Forever）",
    )

    assert section.count(EXPECTED_CHARTER_DATA_SOVEREIGNTY_RULE_BLOCK) == 1
    assert "用户自行选择云盘" not in charter


def test_charter_records_structured_input_authority_and_substantive_gate() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    amendments = AUTHORITY_PATHS["charter_amendments"].read_text(encoding="utf-8")
    section = _charter_section(
        charter,
        "### §2.3 L2 · CLI Core Layer（确定性原子操作）",
        "### §2.4 L1 · Data Layer（纯文本 + 机器索引）",
    )

    assert section.count(STRUCTURED_INPUT_AUTHORITY_RULE) == 1
    assert "[`docs/CHARTER_AMENDMENTS.md`](./docs/CHARTER_AMENDMENTS.md)" in section

    structured_record = amendments.split("### 修订 12 · Structured Input Authority", 1)[1].split(
        "### 修订 13 ·", 1
    )[0]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-07-21",
    ):
        assert gate_record in structured_record
    for rev in (
        "*修订 12：2026-07-21",
        "*修订 13：2026-11-12",
        "*修订 14：2026-11-12",
        "*修订 15：2026-12-10",
        "*修订 16：2026-12-11",
        "*修订 17：2026-12-13",
        "*修订 18：2026-12-14",
        "*修订 19：2026-12-15",
        "*修订 20：2026-12-18",
        "*修订 21：2026-12-20",
    ):
        assert rev in amendments


def test_admission_block_records_c8_and_journal_kinds_gate_record() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    amendments = AUTHORITY_PATHS["charter_amendments"].read_text(encoding="utf-8")
    start_marker = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:START -->"
    end_marker = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:END -->"
    assert charter.count(start_marker) == charter.count(end_marker) == 1
    block = charter[charter.index(start_marker) + len(start_marker) : charter.index(end_marker)]
    assert "[`docs/CHARTER_AMENDMENTS.md`](./docs/CHARTER_AMENDMENTS.md)" in block

    record_heading = "**Substantive-gate ratification record (C8 and journal kinds)**:"
    assert amendments.count(record_heading) == 1
    record = amendments[amendments.index(record_heading) + len(record_heading) :].split(
        "### 修订 14 ·", 1
    )[0]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-11-12",
    ):
        assert gate_record in record


def test_admission_block_records_single_source_pointers_gate_record() -> None:
    amendments = AUTHORITY_PATHS["charter_amendments"].read_text(encoding="utf-8")
    record_heading = "**Substantive-gate ratification record (single-source pointers)**:"
    assert amendments.count(record_heading) == 1
    record = amendments[amendments.index(record_heading) + len(record_heading) :].split(
        "### 修订 17 ·", 1
    )[0]
    for gate_record in (
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-11-12",
    ):
        assert gate_record in record

    # Revision 17 itself carries a complete §5.2 ratification record in the register.
    rev17_heading = (
        "**Substantive-gate ratification record "
        "(Charter slimming and amendment register split)**:"
    )
    assert amendments.count(rev17_heading) == 1
    rev17_record = amendments[amendments.index(rev17_heading) + len(rev17_heading) :].split(
        "### 修订 18 ·", 1
    )[0]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-12-13",
    ):
        assert gate_record in rev17_record

    # Revision 18 admits user_profile.md to C8 (pending implementation).
    rev18_heading = "**Substantive-gate ratification record " "(C8 admission of user_profile.md)**:"
    assert amendments.count(rev18_heading) == 1
    rev18_record = amendments[amendments.index(rev18_heading) + len(rev18_heading) :]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-12-14",
    ):
        assert gate_record in rev18_record

    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    assert "`user_profile.md`" in architecture
    row = next(line for line in architecture.splitlines() if line.startswith("| `user_profile.md`"))
    assert "已实现" in row

    # Revision 19 approves C1/C3 day-digest descriptive metadata and rebuildable index projection.
    rev19_heading = (
        "**Substantive-gate ratification record "
        "(C1/C3 day-digest descriptive metadata and rebuildable index projection)**:"
    )
    assert amendments.count(rev19_heading) == 1
    rev19_record = amendments[amendments.index(rev19_heading) + len(rev19_heading) :]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-12-15",
    ):
        assert gate_record in rev19_record

    # Revision 20 approves the bounded Delegated Human Edit (Break-Glass SOP) exception.
    rev20_heading = (
        "**Substantive-gate ratification record "
        "(bounded Delegated Human Edit / Break-Glass Direct-Edit SOP)**:"
    )
    assert amendments.count(rev20_heading) == 1
    rev20_record = amendments[amendments.index(rev20_heading) + len(rev20_heading) :]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-12-18",
    ):
        assert gate_record in rev20_record
    rev20_flat = " ".join(rev20_record.split())
    for objection in (
        "Convenience Bypass / weak-model slippery slope",
        "Derived index/hash/schema corruption",
        "Irreversible deletion risk",
    ):
        assert objection in rev20_flat

    # Revision 21 approves C1/C3 day-digest structural related_entries and relation-graph parity.
    rev21_heading = (
        "**Substantive-gate ratification record "
        "(C1/C3 day-digest structural `related_entries` and relation-graph parity)**:"
    )
    assert amendments.count(rev21_heading) == 1
    rev21_record = amendments[amendments.index(rev21_heading) + len(rev21_heading) :]
    for gate_record in (
        "**Current rule**:",
        "**Target rule**:",
        "**Triggering real scenario and evidence**:",
        "**Executed deterministic verification**:",
        "**Rationale**:",
        "**Opposition addressed**:",
        "**Impact**:",
        "**Rollback**:",
        "**Human Owner ack**: COMPLETE — 2026-12-20",
    ):
        assert gate_record in rev21_record


def test_charter_records_bounded_delegated_human_edit_exception() -> None:
    """Amendment 20 is a narrow bounded note in §1.3 / §1.5 / §2.2 / §4.1."""
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    sections = (
        _charter_section(
            charter,
            "### §1.3 CLI 作为 SSOT（Single Source of Truth）",
            "### §1.4 层级隔离（Layer Isolation）",
        ),
        _charter_section(
            charter,
            "### §1.5 确定性与智能的边界（The Deterministic/Intelligent Divide）",
            "### §1.6 向下兼容（Backward Compatibility）",
        ),
        _charter_section(
            charter,
            "### §2.2 L3 · Intelligence Layer（Agent 编排 / LLM 调用）",
            "### §2.3 L2 · CLI Core Layer（确定性原子操作）",
        ),
        _charter_section(charter, "### §4.1 架构违宪", "### §4.2 数据违宪"),
    )
    for section in sections:
        assert "Delegated Human Edit / Break-Glass SOP" in section
        assert "`references/DIRECT_EDIT_SOP.md`" in section
        assert "`.trash/direct-edit/<timestamp>/`" in section
        assert "`alfred.md`" in section
        assert "`user_profile.md`" in section
        assert "`.index/`" in section
        assert "`.life-index/index-b/`" in section
        assert "`life-index index`" in section
        assert "`life-index verify --json`" in section
        assert "回滚" in section


def test_charter_protected_clauses_and_amendment_register_are_verbatim_and_ordered() -> None:
    """Pin §5.3-protected clauses in CHARTER.md and append-only register history."""
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    amendments = AUTHORITY_PATHS["charter_amendments"].read_text(encoding="utf-8")

    # §1.6 Backward Compatibility (§5.3 protected)
    sec_1_6 = _charter_section(
        charter,
        "### §1.6 向下兼容（Backward Compatibility）",
        "### §1.7 三条设计底线（Three Bottom Lines）",
    )
    for clause in (
        "20 年后的 Life Index 必须仍能读取",
        "（`Journals/YYYY/MM/`、`by-topic/`、`attachments/`、`INDEX.md`）永不变动",
        "（`title`、`date`、`content`）永远支持读取",
        "不得删除旧子命令（可标记 deprecated，至少保留两个主版本）",
    ):
        assert clause in sec_1_6

    # §1.11 Recall-First Retrieval Truthfulness Model (§5.3 protected)
    sec_1_11 = _charter_section(
        charter,
        "### §1.11 召回优先检索真实模型（Recall-First Retrieval Truthfulness Model）",
        "### §1.12 运行时/平台可移植性（Runtime & Platform Portability）",
    )
    for clause in (
        '不得在 retrieval 层做"相关度阈值截断"',
        "L2 search core 返回**完整** ranked result set + `total_matches` count",
        "L2 retrieval 路径不调用向量检索，不构建向量索引，也不要求 embedding 模型。",
        "本条 §1.11 加入 §5.3 不可弱化清单 —— 只允许变得更严，不允许变得更松。",
    ):
        assert clause in sec_1_11

    # §5.3 Non-Weakening Protection (§5.3 protects itself)
    sec_5_3 = _charter_section(charter, "### §5.3 不可修订的章节", "## 附录 A：术语定义")
    assert (
        "**本条（§5.3）本身、§1.1（数据主权）、§1.2（纯文本永久性）、§1.6（向下兼容）、"
        "§1.11（召回优先检索真实模型）** 不得被修订为更弱的约束。"
        "**只允许变得更严、不允许变得更松**。"
    ) in sec_5_3

    # Append-only amendment register preserves revisions 1..17 verbatim and in order.
    ordered_markers = (
        "*本宪章首次批准于 Round 17 · Task 1*",
        "*修订 1：Round 17 Phase 6-B — §4.5 搜索性能 SLO（2026-05-01）*",
        "*修订 2：Round 19 Phase 1-C — §1.8 长期主义原则（2026-05-02）*",
        "*修订 3：Round 20 — §1.9 Agent-Native 模块原则（2026-05-14，作者授权跳过 §5.2 24h cooldown）*",
        "*修订 4：Round 20 — §1.10 模块-基础层契约边界"
        "（2026-05-14，记录的三方评审覆盖 §5.2 24h cooldown，详见 RFC）*",
        "*修订 5：2026-05-20 — §5 修订流程改为 substantive gate"
        "（废除 24h cooldown 与三方评审覆盖机制；过程记录已归档到本地私有治理层）*",
        "*修订 6：2026-05-23 — §1.11 召回优先检索真实模型"
        "（RFC-2026-05-23-l2-recall-first-truthfulness-model；§1.11 加入 §5.3 不可弱化清单）*",
        "*修订 7：2026-06-14 — §1.12 运行时/平台可移植性"
        "（RFC-2026-06-14-runtime-platform-portability；§4.1 追加 3 条镜像反模式）*",
        "*修订 8：2026-06-18 — 新增「北极星（Agent-Native 最高不变量 · APEX）」"
        "最高实质原则（RFC-2026-06-18-agent-native-north-star-apex；owner 亲签）*",
        "*修订 9：2026-06-19 — 新增 APEX 第 6 点"
        "「评估即咨询，非闸门（Evaluation is Advisory, not a Gate）」"
        "（RFC-2026-06-19-evaluation-advisory-not-gate；owner 亲签）*",
        "*修订 10：2026-07-10 — Owner 批准 C1–C7 闭合 Core 准入域，"
        "取代 §1.9 Core provider fallback，并完成 §5.2 D0 ratification record*",
        "*修订 11：2026-07-11 — Owner 批准未来 advanced Addon 双通道边界；"
        "本修订仅落宪法级架构指导，不授权 Addon 实现*",
        "*修订 12：2026-07-21 — Owner 批准 Structured Input Authority；"
        "结构化地点/天气为权威，正文 marker 行保持普通原文*",
        "*修订 13：2026-11-12 — Owner 批准日志分碎片与整理稿两个种类、"
        "用户拥有的常设文档属于用户数据、Core 准入域新增 C8；本修订仅落条文，不授权任何实现*",
        "*修订 14：2026-11-12 — 路由数量与准入域范围只在其归属文档中陈述，"
        "其余文档改用指针；不改变任何规则、路由或分类*",
        "*修订 15：2026-12-10 — §1.1 把云盘镜像从「明确允许」改为用户自行决定"
        "（数据归用户，镜像未被禁止；原表述读作背书），新增产品立场与提醒义务，"
        "安装与备份文档须写明；方向更严：新增产品义务，未移除禁止*",
        "*修订 16：2026-12-11 — APEX 第 6 点新增「范围」说明："
        "向权威数据写入时的结构校验（标明出自某条碎片的用户原话必须逐字存在于该碎片的原文中、"
        "所引的编号必须存在、文件必须合乎其种类的格式）不属于评估，校验不通过的写入可以被拒绝；"
        "除此之外的任何把关仍适用第 6 点；§4.2 明确保存 C8 常设文档旧版的 `.revisions/` "
        "目录属于增补；本修订仅落条文，不授权任何实现*",
        "*修订 17：2026-12-13 —",
        "*修订 18：2026-12-14 —",
        "*修订 19：2026-12-15 —",
        "*修订 20：2026-12-18 —",
        "**触发场景与起源**：v1.2.0 cycle2 absorption 跑出 eval baseline 后",
        "### 修订 10 · C1–C7 闭合 Core 准入域（2026-07-10）",
        "- **Human Owner ack**: COMPLETE — on 2026-07-10 the Human Owner substantively",
        "### 修订 12 · Structured Input Authority（2026-07-21）",
        "### 修订 13 · C8 常设文档与日志种类（2026-11-12）",
        "### 修订 14 · 单一事实源指针原则（2026-11-12）",
        "### 修订 17 · 宪章瘦身与历史修订登记册分离（2026-12-13）",
        "### 修订 18 · C8 增补 user_profile.md（2026-12-14）",
        "### 修订 19 · C1/C3 日整理稿元数据与导航投影范围说明（2026-12-15）",
        "### 修订 20 · 受控用户授权代操例外"
        "（Delegated Human Edit / Break-Glass Direct-Edit SOP）（2026-12-18）",
    )
    cursor = -1
    for marker in ordered_markers:
        pos = amendments.find(marker)
        assert pos != -1, f"missing verbatim historical entry in CHARTER_AMENDMENTS.md: {marker}"
        assert pos > cursor, f"out-of-order historical entry in CHARTER_AMENDMENTS.md: {marker}"
        cursor = pos


def test_section_1_9_supersedes_direct_provider_fallback_without_overclaiming_runtime() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    section = _charter_section(
        charter,
        "### §1.9 Agent-Native 模块原则（Agent-Native Module Principle）",
        "### §1.10 模块-基础层契约边界（Module-Foundation Contract Boundary）",
    )

    assert "P0→P1→P2→deterministic-only" not in section
    assert "provider opt-in fallback" not in section
    assert INTELLIGENCE_OWNER_RULE in section
    assert "[`docs/API.md`](./docs/API.md)" in section
    assert "[`docs/CHARTER_AMENDMENTS.md`](./docs/CHARTER_AMENDMENTS.md)" in section
    assert "DEPRECATED: --synthesize is a compatibility no-op" not in charter
    assert "A3/A4" not in charter
    assert "#163" not in charter


def test_authority_surfaces_distinguish_current_behavior_from_ratified_target() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    agents = AUTHORITY_PATHS["agents"].read_text(encoding="utf-8")
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    smart_search_cli = AUTHORITY_PATHS["smart_search_cli"].read_text(encoding="utf-8")

    assert "本宪章是 Life Index 项目的**最高治理文件**" in charter
    assert "1. `CHARTER.md` owns constitutional invariants." in agents
    current_target_block = _assert_named_block_snapshot(
        architecture,
        "CURRENT-TARGET-STATUS",
        EXPECTED_CURRENT_TARGET_STATUS,
        "docs/ARCHITECTURE.md",
    )
    current_target_flat = " ".join(current_target_block.split())
    assert "Direct CLI/Core is the canonical public route." in current_target_flat
    assert (
        "exposes exactly `health`, `journal.get`, `search`, `attachment.inspect`, "
        "`fragment.add`, and `brief`" in current_target_flat
    )
    assert "remains removable and non-authoritative" in current_target_flat
    assert "never replaces the direct CLI/Core route" in current_target_flat
    assert "bridge is non-Core and GUI-owned" in current_target_flat
    assert "`CHARTER.md §1.10`" in current_target_flat
    assert "Host Agent + Skill own provider selection and intelligence" in current_target_flat
    assert "[`docs/VERSIONING.md`](./VERSIONING.md)" in current_target_flat
    assert "[`CHANGELOG.md`](../CHANGELOG.md)" in current_target_flat
    for stale_status in (
        "#163 remains open",
        "D1 phase remains IN_PROGRESS",
        "#162 — transactional write, side-effect, and freshness repair: unimplemented",
        "#165 — backup, restore, and recovery proof: unimplemented",
        "pending independent review",
    ):
        assert stale_status not in current_target_block
    smart_search_block = _assert_named_block_snapshot(
        architecture,
        "SMART-SEARCH-CURRENT-CONTRACT",
        EXPECTED_SMART_SEARCH_CURRENT_CONTRACT,
        "docs/ARCHITECTURE.md",
    )
    smart_search_flat = " ".join(smart_search_block.split())
    assert (
        "constructs `SmartSearchOrchestrator()` with no LLM/provider injection surface"
        in smart_search_flat
    )
    assert "contain no LLM implementation" in smart_search_flat
    assert "Tier 1 no-LLM hard check" in smart_search_flat
    assert "Host Agent + Skill own the intelligence" in smart_search_flat
    assert (
        "owned solely by [`docs/API.md`](./API.md) (`PLATFORM-SSOT:SYNTHESIZE-TRANSITION`)"
        in smart_search_flat
    )
    assert "SmartSearchOrchestrator()" in smart_search_cli

    smart_search_end = "<!-- PLATFORM-SSOT:SMART-SEARCH-CURRENT-CONTRACT:END -->"
    provider_backed_drift = architecture.replace(
        smart_search_end,
        "- Current `--synthesize` also requests provider-backed LLM synthesis.\n"
        + smart_search_end,
        1,
    )
    assert (
        "constructs `SmartSearchOrchestrator()` with no LLM/provider injection surface"
        in provider_backed_drift
    )
    with pytest.raises(AssertionError) as exc_info:
        _assert_named_block_snapshot(
            provider_backed_drift,
            "SMART-SEARCH-CURRENT-CONTRACT",
            EXPECTED_SMART_SEARCH_CURRENT_CONTRACT,
            "docs/ARCHITECTURE.md",
        )
    assert "provider-backed LLM synthesis" in str(exc_info.value)

    end_marker = "<!-- PLATFORM-SSOT:CURRENT-TARGET-STATUS:END -->"
    drifted = architecture.replace(
        end_marker,
        "The #163 target is already implemented.\n" + end_marker,
        1,
    )
    with pytest.raises(AssertionError) as exc_info:
        _assert_named_block_snapshot(
            drifted,
            "CURRENT-TARGET-STATUS",
            EXPECTED_CURRENT_TARGET_STATUS,
            "docs/ARCHITECTURE.md",
        )
    assert "snapshot drift" in str(exc_info.value)
    assert "already implemented" in str(exc_info.value)


def test_ratified_core_admission_domains_are_exact_active_and_owner_gated() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    block = _assert_named_block_snapshot(
        charter,
        "CORE-ADMISSION-DOMAINS",
        EXPECTED_CORE_ADMISSION_DOMAINS,
        "CHARTER.md §1.10",
    )
    expected_rows = [
        ("ID", "Active closed Core admission domain"),
        *RATIFIED_CORE_DOMAINS,
    ]
    assert _markdown_rows(block) == expected_rows
    assert "PENDING" not in block
    assert "not active" not in block
    assert "not land-ready" not in block
    assert "GO-AFTER-DECISION" not in block

    first_id, first_domain = RATIFIED_CORE_DOMAINS[0]
    last_id, last_domain = RATIFIED_CORE_DOMAINS[-1]
    first_row = f"| {first_id} | {first_domain} |"
    last_row = f"| {last_id} | {last_domain} |"
    end_marker = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:END -->"
    drifted_documents = (
        charter.replace(first_row + "\n", "", 1),
        charter.replace(
            last_row,
            last_row + "\n| C8 | Workflow orchestration |",
            1,
        ),
        charter.replace(first_row, f"| {first_id} | Journal mutation |", 1),
        charter.replace(first_row, f"| C8 | {first_domain} |", 1),
        charter.replace(
            end_marker,
            "Human Owner approval is authorized to waive determinism.\n" + end_marker,
            1,
        ),
    )
    for drifted in drifted_documents:
        with pytest.raises(AssertionError):
            _assert_named_block_snapshot(
                drifted,
                "CORE-ADMISSION-DOMAINS",
                EXPECTED_CORE_ADMISSION_DOMAINS,
                "CHARTER.md §1.10",
            )


def test_charter_owns_stable_non_core_rules_and_architecture_only_maps_routes() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")

    charter_start = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:START -->"
    charter_end = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:END -->"
    assert charter.count(charter_start) == charter.count(charter_end) == 1
    charter_block = charter[
        charter.index(charter_start) + len(charter_start) : charter.index(charter_end)
    ]

    for stable_rule in (
        STABLE_DISTRIBUTION_HOST_OPERATIONS_RULE,
        STABLE_WEATHER_EXCEPTION_RULE,
        STABLE_OWNER_GATE_RULE,
    ):
        assert stable_rule in charter_block
    assert EXPECTED_STABLE_NON_CORE_CLASSIFICATION_RULES in charter_block
    assert charter_block.count("`Distribution/Host Operations`") == 1
    assert charter_block.count("`Legacy External Adapter`") == 1
    assert "| Command | Classification | Authority refs |" not in charter_block

    architecture_start = "<!-- PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION:START -->"
    architecture_end = "<!-- PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION:END -->"
    assert architecture.count(architecture_start) == architecture.count(architecture_end) == 1
    architecture_block = architecture[
        architecture.index(architecture_start)
        + len(architecture_start) : architecture.index(architecture_end)
    ]

    assert ARCHITECTURE_CLASSIFICATION_POINTER in architecture_block
    for stable_rule in (
        STABLE_DISTRIBUTION_HOST_OPERATIONS_RULE,
        STABLE_WEATHER_EXCEPTION_RULE,
        STABLE_OWNER_GATE_RULE,
    ):
        assert stable_rule not in architecture_block
    assert (
        "Distribution/Host Operations are non-Core even when co-packaged" not in architecture_block
    )
    assert (
        "Any new Core domain, non-Core category, or compatibility exception"
        not in architecture_block
    )

    minimum_weather_context = "\n".join(
        (
            "Outbound weather requests may send only the minimum location and date context",
            "  required for the lookup.",
        )
    )
    overbroad_weather_contexts = (
        "Outbound weather requests may send journal content and frontmatter when useful.",
        "Outbound weather requests may send necessary context for the lookup.",
    )
    for overbroad_context in overbroad_weather_contexts:
        drifted = charter.replace(minimum_weather_context, overbroad_context, 1)
        assert drifted != charter
        with pytest.raises(AssertionError):
            _assert_named_block_snapshot(
                drifted,
                "CORE-ADMISSION-DOMAINS",
                EXPECTED_CORE_ADMISSION_DOMAINS,
                "CHARTER.md §1.10",
            )


def test_classification_assigns_ownership_without_certifying_runtime_compliance() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")

    charter_start = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:START -->"
    charter_end = "<!-- PLATFORM-SSOT:CORE-ADMISSION-DOMAINS:END -->"
    charter_block = charter[
        charter.index(charter_start) + len(charter_start) : charter.index(charter_end)
    ]
    assert CLASSIFICATION_OWNERSHIP_NOT_CERTIFICATION_RULE in charter_block
    assert "| Command | Classification | Authority refs |" not in charter_block

    classification_start = "<!-- PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION:START -->"
    classification_end = "<!-- PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION:END -->"
    classification_block = architecture[
        architecture.index(classification_start)
        + len(classification_start) : architecture.index(classification_end)
    ]
    assert "### Public command constitutional ownership/admission mapping" in classification_block
    assert classification_block.count("| eval | Core | C7 |") == 1

    drifted = charter.replace(
        "Reachability grants no approval, sanction,\n"
        "  grandfathering, Non-Core status, compatibility exception, or Core-admission\n"
        "  precedent.",
        "Reachability makes violating options grandfathered and approved.",
        1,
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            drifted,
            "CORE-ADMISSION-DOMAINS",
            EXPECTED_CORE_ADMISSION_DOMAINS,
            "CHARTER.md §1.10",
        )


def test_eval_language_judge_fails_before_provider_ownership() -> None:
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    api = AUTHORITY_PATHS["api"].read_text(encoding="utf-8")

    _assert_named_block_snapshot(
        architecture,
        "EVAL-LLM-DEVIATION",
        EXPECTED_ARCHITECTURE_EVAL_LLM_DEVIATION,
        "docs/ARCHITECTURE.md",
    )
    _assert_named_block_snapshot(
        api,
        "EVAL-LLM-TRANSITION",
        EXPECTED_API_EVAL_LLM_TRANSITION,
        "docs/API.md",
    )
    assert architecture.count("| eval | Core | C7 |") == 1

    forbidden_drifts = (
        (
            "`eval` remains Core under C7.",
            "`eval` is moved out of Core.",
        ),
        (
            "language-assisted evaluation belongs to Host Agent +",
            "language-assisted evaluation belongs to Core +",
        ),
        (
            "owned solely by [`docs/API.md`](./API.md)",
            "owned by this document",
        ),
    )
    for current, forbidden in forbidden_drifts:
        drifted = architecture.replace(current, forbidden, 1)
        assert drifted != architecture
        with pytest.raises(AssertionError):
            _assert_named_block_snapshot(
                drifted,
                "EVAL-LLM-DEVIATION",
                EXPECTED_ARCHITECTURE_EVAL_LLM_DEVIATION,
                "docs/ARCHITECTURE.md",
            )


@pytest.mark.parametrize(
    "path",
    (
        REPO_ROOT / "CHARTER.md",
        REPO_ROOT / "docs" / "CHARTER_AMENDMENTS.md",
        REPO_ROOT / "docs" / "API.md",
        REPO_ROOT / "docs" / "ARCHITECTURE.md",
        REPO_ROOT / "docs" / "CI_HARD_CHECKS.md",
        REPO_ROOT / "SKILL.md",
        REPO_ROOT / "tools" / "_skill_artifacts" / "SKILL.md",
    ),
)
def test_public_eval_authorities_do_not_publish_private_corpus_fingerprints(
    path: Path,
) -> None:
    text = path.read_text(encoding="utf-8")
    private_fingerprints = (
        "Round 17 冻结基线",
        "实测基线（Round 17",
        "85 queries",
        "0.3836",
        "0.3565",
        "0.2716",
        "golden_queries.yaml",
        "golden_rejection_queries.yaml",
        "15 个 broad recall",
        "precision < 0.8",
        "68 篇日志",
        "108-query",
        "tests/eval/baselines/",
        "65 篇日志",
        "晴岚",
        "王某某",
        "wife-001",
        "C:/Users/example/Documents/Life-Index",
    )

    matches = [item for item in private_fingerprints if item in text]
    matches.extend(re.findall(r"\b(?:GQ|AGQ|SAGQ)\d+\b", text))
    assert matches == []


def test_public_aggregate_eval_contract_has_no_private_case_values() -> None:
    api = AUTHORITY_PATHS["api"].read_text(encoding="utf-8")
    aggregate_eval_section = api.split(
        "### Aggregate Evaluation Coverage (Internal Developer Tooling)", 1
    )[1].split("#### Diagnostic-Only Mode", 1)[0]

    concrete_measurements = re.findall(
        r'"(?:total_queries|passed_queries|failed_queries|query_count|count|pass_rate)"'
        r"\s*:\s*-?\d+(?:\.\d+)?",
        aggregate_eval_section,
    )
    private_case_ids = re.findall(
        r"\b(?:GQ|AGQ|SAGQ)\d+\b",
        aggregate_eval_section,
    )

    assert concrete_measurements == []
    assert private_case_ids == []
    assert '"late sleep"' not in aggregate_eval_section
    assert "entry_time_after=22:00" not in aggregate_eval_section


def test_architecture_describes_broad_private_eval_as_advisory_only() -> None:
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    assert (
        "Broad/private quality metrics remain observable and advisory; weak or errored "
        "broad metrics do not enter blocking failures or override exact Core results."
        in architecture
    )


def test_no_authority_surface_assigns_intelligence_to_core_gui_or_gateway() -> None:
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    _assert_named_block_snapshot(
        architecture,
        "PLATFORM-ROLE-BOUNDARY",
        EXPECTED_PLATFORM_ROLE_BOUNDARY,
        "docs/ARCHITECTURE.md",
    )
    collapsed_boundary = architecture.replace(
        "### Platform role boundary\n\n| Role | Authority boundary |",
        "### Platform role boundary | Role | Authority boundary |",
        1,
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            collapsed_boundary,
            "PLATFORM-ROLE-BOUNDARY",
            EXPECTED_PLATFORM_ROLE_BOUNDARY,
            "docs/ARCHITECTURE.md",
        )
    drifted = architecture.replace(
        "Deterministic tools; no planning, reasoning, orchestration, interpretation, or synthesis.",
        "Deterministic tools; no planning, reasoning, orchestration, interpretation, "
        "or synthesis. Also owns synthesis.",
        1,
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            drifted,
            "PLATFORM-ROLE-BOUNDARY",
            EXPECTED_PLATFORM_ROLE_BOUNDARY,
            "docs/ARCHITECTURE.md",
        )

    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    assert "编排 / 多跳 / 推理 / 叙述合成由**宿主 agent**完成" in charter
    assert "GUI 的价值在终端做不到的**呈现与交互**，零智能、零编排" in charter


def test_advanced_addon_dual_channel_boundary_has_one_constitutional_owner() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")

    assert charter.count(EXPECTED_ADVANCED_ADDON_CHARTER_INVARIANT) == 1
    block = _assert_named_block_snapshot(
        architecture,
        "ADVANCED-ADDON-DUAL-CHANNEL",
        EXPECTED_ADVANCED_ADDON_DUAL_CHANNEL,
        "docs/ARCHITECTURE.md",
    )

    assert "Charter's closed Core admission domains" in block
    assert "| C1 |" not in block
    for _, domain_name in RATIFIED_CORE_DOMAINS:
        assert domain_name not in block


def test_role_contract_rejects_appended_contradictions_and_external_duty_verbs() -> None:
    skill = AUTHORITY_PATHS["skill"].read_text(encoding="utf-8")
    _assert_named_block_snapshot(
        skill,
        "HOST-AGENT-ROUTING",
        EXPECTED_HOST_AGENT_ROUTING,
        "SKILL.md",
    )

    merged_bullets = skill.replace(
        "They also own orchestration.\n- For journal writes",
        "They also own orchestration. - For journal writes",
        1,
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            merged_bullets,
            "HOST-AGENT-ROUTING",
            EXPECTED_HOST_AGENT_ROUTING,
            "SKILL.md",
        )

    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    end_marker = "<!-- PLATFORM-SSOT:PLATFORM-ROLE-BOUNDARY:END -->"
    plural_drift = architecture.replace(
        end_marker,
        "Core and GUI are the planners and orchestrators.\n" + end_marker,
        1,
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            plural_drift,
            "PLATFORM-ROLE-BOUNDARY",
            EXPECTED_PLATFORM_ROLE_BOUNDARY,
            "docs/ARCHITECTURE.md",
        )


def test_deprecation_text_names_owner_issue_and_runtime_state() -> None:
    api = AUTHORITY_PATHS["api"].read_text(encoding="utf-8")
    skill = AUTHORITY_PATHS["skill"].read_text(encoding="utf-8")
    _assert_named_block_snapshot(
        api,
        "SYNTHESIZE-TRANSITION",
        EXPECTED_API_SYNTHESIZE_TRANSITION,
        "docs/API.md",
    )
    _assert_named_block_snapshot(
        skill,
        "SYNTHESIZE-TRANSITION",
        EXPECTED_SKILL_SYNTHESIZE_TRANSITION,
        "SKILL.md",
    )
    for jargon in (
        "#163",
        "D1-A",
        "A3/A4",
        "SmartSearchOrchestrator",
        "DEPRECATED: --synthesize is a compatibility no-op",
    ):
        assert jargon not in skill, f"SKILL.md must not carry internal jargon: {jargon}"

    api_rows = _markdown_rows(api)
    for key, expected_row in EXPECTED_API_CURRENT_ROWS.items():
        matches = [row for row in api_rows if row and row[0] == key]
        assert matches == [expected_row], f"docs/API.md current contract row drift for {key}"

    end_marker = "<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:END -->"
    drifted = api.replace(
        end_marker,
        "The #163 target is already implemented.\n" + end_marker,
        1,
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            drifted,
            "SYNTHESIZE-TRANSITION",
            EXPECTED_API_SYNTHESIZE_TRANSITION,
            "docs/API.md",
        )


def _extract_markdown_section(text: str, start_heading: str, end_heading: str) -> str:
    start = text.index(start_heading)
    end = text.index(end_heading, start)
    return text[start:end]


def test_deduplicated_facts_have_single_owner_without_progress_prose() -> None:
    """Deduplicated blocks point at their single owner and carry no stale prose.

    `docs/API.md` solely owns the `--synthesize` and `eval --judge llm`
    transition contracts as well as JSON response shapes, so
    `docs/ARCHITECTURE.md` must point to those owners rather than duplicating
    contracts, directory trees, topic lists, or retired progress prose.
    """
    architecture = AUTHORITY_PATHS["architecture"].read_text(encoding="utf-8")
    skill = AUTHORITY_PATHS["skill"].read_text(encoding="utf-8")

    duplicated_warning = "DEPRECATED: --synthesize is a compatibility no-op"
    assert duplicated_warning not in architecture
    assert duplicated_warning not in skill

    for stale_prose in (
        "D6-A",
        "A5 candidate",
        "#163",
        "D1-A",
        "A3/A4",
        "historical design memo",
    ):
        assert stale_prose not in architecture, f"stale progress prose: {stale_prose}"
        assert stale_prose not in skill, f"stale progress prose: {stale_prose}"

    # Installed host agents read SKILL.md standalone: no internal jargon there.
    assert "SmartSearchOrchestrator" not in skill

    # `docs/API.md` solely owns the `eval --judge llm` non-success payload.
    for eval_contract_detail in (
        "EVAL_LLM_JUDGE_HOST_AGENT_REQUIRED",
        "fails before evaluation",
        "no fallback to keyword",
    ):
        assert eval_contract_detail not in architecture, (
            f"docs/ARCHITECTURE.md must point to docs/API.md instead of restating: "
            f"{eval_contract_detail}"
        )

    # §6.1 points to docs/API.md without inventing a universal wrapper or flat shape.
    sec_6_1 = _extract_markdown_section(architecture, "### 6.1 代码风格指南", "### 6.2 模块结构")
    assert "[`docs/API.md`](./API.md)" in sec_6_1
    for forbidden in ('"data":', "平铺领域字段", "无统一 `data` wrapper"):
        assert forbidden not in sec_6_1, f"§6.1 regressed response-shape text: {forbidden}"

    # §6.2 points to live SSOT surfaces without duplicating a stale tools/ tree.
    sec_6_2 = _extract_markdown_section(architecture, "### 6.2 模块结构", "### 6.3 日志文件格式")
    assert "PLATFORM-SSOT:PUBLIC-COMMAND-CLASSIFICATION" in sec_6_2
    assert "tools/__main__.py" in sec_6_2
    assert "tools/lib/AGENTS.md" in sec_6_2
    assert "├── " not in sec_6_2 and "└── " not in sec_6_2

    # §6.3 Topic subsection points to tools/lib/topics.py instead of hardcoding topics.
    sec_6_3_topic = _extract_markdown_section(
        architecture, "#### Topic 分类", "### 6.4 静态模块边界不变量"
    )
    assert "tools/lib/topics.py" in sec_6_3_topic
    assert "VALID_TOPICS" in sec_6_3_topic
    for hardcoded_topic in ("| `work`", "- `work`", "`think`"):
        assert (
            hardcoded_topic not in sec_6_3_topic
        ), f"§6.3 regressed hardcoded topic enum: {hardcoded_topic}"


def test_api_performance_rows_match_current_deterministic_cli_truth() -> None:
    api = AUTHORITY_PATHS["api"].read_text(encoding="utf-8")
    api_rows = _markdown_rows(api)
    for key, expected_row in EXPECTED_API_PERFORMANCE_ROWS.items():
        matches = [row for row in api_rows if row and row[0] == key]
        assert matches == [expected_row], f"docs/API.md performance row drift for {key}"


def test_public_eval_facts_describe_current_deterministic_and_advisory_truth() -> None:
    charter = AUTHORITY_PATHS["charter"].read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    runner = (REPO_ROOT / "tools" / "eval" / "run_eval.py").read_text(encoding="utf-8")

    assert "待测（依赖 LLM API）" not in charter
    assert "108-query" not in readme
    assert "semantic/vector RAG 无四位小数增益" not in readme
    assert "Run a second eval pass" not in runner


def test_public_authority_never_promotes_quality_evaluation_to_a_merge_gate() -> None:
    documents = {
        "CHARTER.md": AUTHORITY_PATHS["charter"].read_text(encoding="utf-8"),
        "README.md": (REPO_ROOT / "README.md").read_text(encoding="utf-8"),
        "README.en.md": (REPO_ROOT / "README.en.md").read_text(encoding="utf-8"),
        "docs/API.md": AUTHORITY_PATHS["api"].read_text(encoding="utf-8"),
    }
    stale_claims = {
        "CHARTER.md": (
            "在没有 Gold Set 回归通过的情况下合入搜索相关 PR",
            "任何 PR 导致指标下降 ≥3%",
            "指标下降 ≥3% →",
            "指标下降 ≥10% →",
            "运行完整的 Gold Set 测试，确认修订不导致退化",
        ),
        "README.md": (
            "Cycle 2 多信号 fixture",
            "2026-05-25 完整 integrity audit PASS",
            "recall-first 质量门控",
        ),
        "README.en.md": (
            "Cycle 2 multi-signal fixture",
            "full integrity audit PASS on 2026-05-25",
            "recall-first quality gate",
        ),
        "docs/API.md": (
            "explicitly provided (fixture/CI eval)",
            "remain a **hard gate**",
        ),
    }

    violations = [
        f"{name}: {claim}"
        for name, claims in stale_claims.items()
        for claim in claims
        if claim in documents[name]
    ]
    assert not violations, "stale public evaluation authority:\n" + "\n".join(violations)


def test_ci_hard_check_inventory_cannot_call_all_skipped_private_assertions_green() -> None:
    ci = AUTHORITY_PATHS["ci"].read_text(encoding="utf-8")
    _assert_named_block_snapshot(
        ci,
        "PUBLIC-BLOCKER-EXECUTION",
        EXPECTED_PUBLIC_BLOCKER_EXECUTION,
        "docs/CI_HARD_CHECKS.md",
    )
    drifted = ci.replace(
        "All-skipped assertion sets are not green", "All-skipped sets are green", 1
    )
    with pytest.raises(AssertionError):
        _assert_named_block_snapshot(
            drifted,
            "PUBLIC-BLOCKER-EXECUTION",
            EXPECTED_PUBLIC_BLOCKER_EXECUTION,
            "docs/CI_HARD_CHECKS.md",
        )


# Historical, append-only public registers are exempt from active-doc restatement scans.
GUARDED_PUBLIC_DOC_EXCLUSIONS = frozenset({"CHANGELOG.md", "docs/CHARTER_AMENDMENTS.md"})
# Historical, non-authoritative subdirectories under docs/: any active
# docs/ subdirectory stays guarded, these never do.
GUARDED_PUBLIC_DOC_DIR_EXCLUSIONS = ("docs/archive/",)
RESTATED_PUBLIC_FACT_PATTERNS = (
    # Route-count restatements; the count is owned by the mapping table itself.
    re.compile(r"\b\d+[- ]route\b"),
    re.compile(r"\d+ 条 public route"),
    # Admission-domain range restatements; the range is owned by CHARTER.md §1.10.
    re.compile(r"C1[–-]C\d"),
)


def _public_doc_guard_paths() -> list[Path]:
    candidates = [
        REPO_ROOT / "SKILL.md",
        REPO_ROOT / "tools" / "_skill_artifacts" / "SKILL.md",
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "AGENT_ONBOARDING.md",
        *REPO_ROOT.glob("README*.md"),
        *(REPO_ROOT / "docs").rglob("*.md"),
        *(REPO_ROOT / "references").rglob("*.md"),
    ]
    guarded = {
        path
        for path in candidates
        if path.is_file()
        and not path.relative_to(REPO_ROOT).as_posix().startswith(GUARDED_PUBLIC_DOC_DIR_EXCLUSIONS)
        and path.relative_to(REPO_ROOT).as_posix() not in GUARDED_PUBLIC_DOC_EXCLUSIONS
    }
    return sorted(guarded)


def test_public_docs_do_not_restate_route_count_or_admission_domain_range() -> None:
    offenders: list[str] = []
    for path in _public_doc_guard_paths():
        text = path.read_text(encoding="utf-8")
        for pattern in RESTATED_PUBLIC_FACT_PATTERNS:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                offenders.append(
                    f"{path.relative_to(REPO_ROOT).as_posix()}:{line}: {match.group()}"
                )
    assert not offenders, (
        "Public docs must point to, not restate, the route count owned by the "
        "docs/ARCHITECTURE.md mapping and the admission-domain range owned by "
        "CHARTER.md §1.10:\n" + "\n".join(offenders)
    )
