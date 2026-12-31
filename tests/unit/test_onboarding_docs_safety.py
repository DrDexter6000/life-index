"""Safety checks for agent-facing onboarding instructions."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from tests._api_docs import read_api_docs

REPO_ROOT = Path(__file__).resolve().parents[2]

# The delivered skill bundle is SKILL.md plus the delivered playbooks; host
# guidance inside it must stay self-contained and repo-doc neutral.
SKILL_BUNDLE_PATHS = (REPO_ROOT / "SKILL.md", *sorted((REPO_ROOT / "references").rglob("*.md")))
SKILL_BUNDLE_TARGETS = {path.relative_to(REPO_ROOT).as_posix() for path in SKILL_BUNDLE_PATHS}

# Plain-text `docs/` pointers allowed inside SKILL.md (repo-authority pointers
# used during onboarding/upgrade); references/*.md must stay repo-doc free.
SKILL_DOC_ALLOWLIST = frozenset({"docs/ARCHITECTURE.md", "docs/AGENT_UPDATE_PLAYBOOK.md"})

# Non-executable Python module/function spellings must not appear in
# host-facing skill docs; the host invokes bare `life-index` CLI commands.
NON_EXECUTABLE_PYTHON_SPELLINGS = (
    "tools.generate_index",
    "write_journal",
    "edit_journal",
    "query_weather",
    "search_journals",
    "smart_search",
    "on_this_day",
)


def _read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def test_onboarding_is_bootstrap_driven_one_page() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")

    assert len(onboarding.splitlines()) <= 145
    assert "life-index bootstrap --json" in onboarding
    assert "safe_next_steps" in onboarding
    assert "needs_human" in onboarding
    assert "Step 4.1" not in onboarding
    assert "Step 5.3" not in onboarding
    assert "CLI Quick Reference" not in onboarding


def test_onboarding_forbids_waiting_for_semantic_ready() -> None:
    # whitespace-normalized so assertions survive doc line-wrapping
    onboarding = " ".join(_read("AGENT_ONBOARDING.md").split())

    assert "no semantic/vector indexing to wait for" in onboarding
    assert "keyword readiness is all onboarding needs" in onboarding


def test_onboarding_data_safety_rule_stays_visible() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")

    assert "Never delete" in onboarding
    assert "~/Documents/Life-Index" in onboarding
    assert "fresh install" in onboarding


def test_onboarding_states_charter_backup_and_local_model_position() -> None:
    onboarding = " ".join(_read("AGENT_ONBOARDING.md").split())

    assert "strongly recommends against mirroring or syncing the data directory" in onboarding
    assert "third-party cloud service" in onboarding
    assert "offline media" in onboarding
    assert "encrypt it locally first" in onboarding
    assert "A local model is recommended" in onboarding
    assert "`CHARTER.md` §1.1 owns this rule" in onboarding


def test_api_backup_section_states_charter_backup_and_local_model_position() -> None:
    api = read_api_docs()
    backup = api.split("\n## backup\n", 1)[1].split("\n## ", 1)[0]

    assert "强烈不建议" in backup
    assert "第三方云服务" in backup
    assert "离线介质备份" in backup
    assert "本地加密" in backup
    assert "本地模型" in backup
    assert "[`CHARTER.md` §1.1](../../CHARTER.md)" in backup


def test_clean_replacement_validation_uses_exact_new_venv_entries() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")
    assert "### 3A. Program replacement validation" in onboarding
    assert "### 3B. Host integration and skill delivery" in onboarding
    validation = onboarding.split("### 3A. Program replacement validation", 1)[1].split(
        "### 3B. Host integration and skill delivery", 1
    )[0]

    assert '"$NEW_ROOT/.venv/bin/python" -m pip install -e "$NEW_ROOT"' in validation
    assert '"$NEW_ROOT/.venv/bin/life-index" bootstrap --json' in validation
    assert (
        '& (Join-Path $NewRoot ".venv\\Scripts\\python.exe") -m pip install -e $NewRoot'
        in validation
    )
    assert '& (Join-Path $NewRoot ".venv\\Scripts\\life-index.exe") bootstrap --json' in validation
    assert "python -m tools bootstrap --json" not in validation


def test_clean_replacement_validation_isolates_cwd_pythonpath_and_data() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")
    assert "### 3A. Program replacement validation" in onboarding
    assert "### 3B. Host integration and skill delivery" in onboarding
    validation = onboarding.split("### 3A. Program replacement validation", 1)[1].split(
        "### 3B. Host integration and skill delivery", 1
    )[0]

    assert 'NEUTRAL_CWD="$(mktemp -d)"' in validation
    assert 'cd "$NEUTRAL_CWD"' in validation
    assert 'env -u PYTHONPATH LIFE_INDEX_DATA_DIR="$SANDBOX_DATA"' in validation
    assert "$NeutralCwd = Join-Path" in validation
    assert "Set-Location $NeutralCwd" in validation
    assert "Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue" in validation
    assert "$env:LIFE_INDEX_DATA_DIR = $SandboxData" in validation


def test_clean_replacement_uses_stable_operator_selected_program_root() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")
    validation = onboarding.split("### 3A. Program replacement validation", 1)[1].split(
        "### 3B. Host integration and skill delivery", 1
    )[0]

    assert 'NEW_ROOT="<new-target>/life-index"' in validation
    assert 'NEW_ROOT="$(mktemp -d)/life-index"' not in validation
    assert '$NewRoot = Join-Path "<new-target>" "life-index"' in validation
    assert "$NewRoot = Join-Path ([IO.Path]::GetTempPath())" not in validation
    assert validation.count('="$(mktemp -d)"') == 2
    assert validation.count("[IO.Path]::GetTempPath()") == 2
    assert validation.count("[guid]::NewGuid()") == 2


def test_windows_replacement_uses_operator_selected_supported_python_launcher() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")
    validation = onboarding.split("### 3A. Program replacement validation", 1)[1].split(
        "### 3B. Host integration and skill delivery", 1
    )[0]

    assert '$PythonExe = "<path-to-supported-python.exe>"' in validation
    assert (
        "& $PythonExe -c 'import sys; assert sys.version_info >= (3, 11), "
        'f"Python >=3.11 required, got {sys.version}"\''
    ) in validation
    assert '& $PythonExe -m venv (Join-Path $NewRoot ".venv")' in validation
    assert "py -3.11" not in validation


def test_host_integration_is_standalone_and_uses_isolated_posix_launcher() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")
    host_integration = onboarding.split("### 3B. Host integration and skill delivery", 1)[1].split(
        "### 3C. Owner-authorized data maintenance", 1
    )[0]
    posix = host_integration.split("Windows PowerShell:", 1)[0]

    assert 'NEW_ROOT="<new-target>/life-index"' in posix
    assert 'HOST_HOME="<host-home>"' in posix
    commands = (
        'env -u PYTHONPATH "$NEW_ROOT/.venv/bin/life-index" sync-skill --list --json',
        'env -u PYTHONPATH "$NEW_ROOT/.venv/bin/life-index" sync-skill --install '
        '--host-home "$HOST_HOME" --dry-run --json',
        'env -u PYTHONPATH "$NEW_ROOT/.venv/bin/life-index" sync-skill --install '
        '--host-home "$HOST_HOME" --json',
        'env -u PYTHONPATH "$NEW_ROOT/.venv/bin/life-index" sync-skill --uninstall '
        '--host-home "$HOST_HOME" --json',
    )
    for command in commands:
        assert command in posix
    assert posix.count('env -u PYTHONPATH "$NEW_ROOT/.venv/bin/life-index" sync-skill') == 4


def test_host_integration_is_standalone_and_uses_isolated_windows_launcher() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")
    host_integration = onboarding.split("### 3B. Host integration and skill delivery", 1)[1].split(
        "### 3C. Owner-authorized data maintenance", 1
    )[0]
    windows = host_integration.split("Windows PowerShell:", 1)[1]

    assert '$NewRoot = Join-Path "<new-target>" "life-index"' in windows
    assert '$HostHome = "<host-home>"' in windows
    assert '$LifeIndex = Join-Path $NewRoot ".venv\\Scripts\\life-index.exe"' in windows
    assert "Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue" in windows
    commands = (
        "& $LifeIndex sync-skill --list --json",
        "& $LifeIndex sync-skill --install --host-home $HostHome --dry-run --json",
        "& $LifeIndex sync-skill --install --host-home $HostHome --json",
        "& $LifeIndex sync-skill --uninstall --host-home $HostHome --json",
    )
    for command in commands:
        assert command in windows
    assert windows.count("& $LifeIndex sync-skill") == 4


def test_onboarding_separates_program_host_and_data_lifecycles() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")

    assert "### 3A. Program replacement validation" in onboarding
    assert "### 3B. Host integration and skill delivery" in onboarding
    assert "### 3C. Owner-authorized data maintenance" in onboarding
    assert (
        "Host integration is a separate cutover action and is not evidence that program "
        "replacement is valid."
    ) in " ".join(onboarding.split())
    assert (
        "A bootstrap plan obtained against a real data root is a separate "
        "data-maintenance plan. Never execute it merely to accept program replacement."
    ) in " ".join(onboarding.split())
    maintenance = onboarding.split("### 3C. Owner-authorized data maintenance", 1)[1].split(
        "## 4. Execute The Bootstrap Plan", 1
    )[0]
    assert "migrate" in maintenance
    assert "index --rebuild" in maintenance


def test_onboarding_and_bootstrap_forbid_destructive_recovery_guidance() -> None:
    public_guidance = "\n".join((_read("AGENT_ONBOARDING.md"), _read("SKILL.md"), read_api_docs()))
    api = read_api_docs()
    bootstrap_source = _read("tools/bootstrap/__init__.py")

    assert "git checkout -- ." not in public_guidance
    assert "Delete and reclone" not in public_guidance
    assert 'suggested_command: "git --no-optional-locks status --short"' in api
    assert 'suggested_command: "git status --short"' not in api
    assert '["fetch"' not in bootstrap_source
    assert "git fetch --quiet" not in public_guidance


def test_onboarding_documents_reversible_skill_install_safety() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")

    assert "sync-skill --list --json" in onboarding
    assert "sync-skill --uninstall" in onboarding
    assert "only removes agent skill artifacts" in onboarding
    assert "never deletes journals" in onboarding


def test_onboarding_explains_cli_gui_host_agent_relationship() -> None:
    onboarding = _read("AGENT_ONBOARDING.md")

    assert "System Overview" in onboarding
    assert (
        "Life Index is a deterministic toolset for a host agent, not a standalone "
        "human-facing intelligent app."
    ) in onboarding
    assert "CLI (life-index) is the deterministic tool layer" in onboarding
    assert "Host agent (for example, Hermes) is the intelligence layer." in onboarding
    assert "GUI is the optional UX layer over the same CLI-backed capabilities." in onboarding
    assert "Data stays separate from program code." in onboarding


def test_readme_does_not_reference_real_first_entry_smoke_file() -> None:
    readme = _read("README.md")
    readme_en = _read("README.en.md")
    skill = _read("SKILL.md")
    onboarding = _read("AGENT_ONBOARDING.md")

    assert "first-entry.json" not in readme
    assert "first-entry.json" not in readme_en
    assert "first-entry.json" not in skill
    assert "sandbox" in onboarding.lower()
    assert "LIFE_INDEX_DATA_DIR" in onboarding


def test_readme_uses_public_synthetic_and_advisory_eval_truth() -> None:
    readme = _read("README.md")
    readme_en = _read("README.en.md")

    for text in (readme, readme_en):
        assert "2,400+ unit tests" not in text
        assert "keyword-only Recall@5 = **0.7857**" not in text
        assert "4,200+ pytest-collected tests" not in text
        assert "108-query" not in text
        assert "Recall@5 = **0.9231**" not in text
        assert "synthetic token-match blocker" in text
        assert "advisory evidence" in text


def test_readme_current_version_points_to_release_ssot() -> None:
    readme = _read("README.md")
    readme_en = _read("README.en.md")

    assert "当前稳定线（" not in readme
    assert "current stable line (" not in readme_en
    assert "life-index --version" in readme
    assert "life-index --version" in readme_en
    assert "CHANGELOG.md" in readme
    assert "CHANGELOG.md" in readme_en


def test_skill_uses_progressive_disclosure_for_grounded_query_playbook() -> None:
    skill = _read("SKILL.md")
    playbook = _read("references/GROUNDED_QUERY_PLAYBOOK.md")
    playbook_link = "[Full grounded query playbook](references/GROUNDED_QUERY_PLAYBOOK.md)"

    assert len(skill.splitlines()) <= 290
    assert "references/GROUNDED_QUERY_PLAYBOOK.md" in skill
    assert "Full grounded query playbook" in skill
    assert skill.count(playbook_link) == 2
    assert "`references/GROUNDED_QUERY_PLAYBOOK.md`" not in skill
    assert "life-index journal batch-get" in playbook
    assert "answer.insights[]" in playbook
    assert "ensure` -> `discover` -> `navigate" in playbook


def test_delivered_skill_files_only_link_within_delivered_bundle_and_stay_neutral() -> None:
    """The delivered skill bundle is self-contained and doc-SSOT neutral.

    (a) every relative Markdown link — inline `[text](target)` or
        reference-style `[text]: target` — resolves to a file inside the
        delivered bundle (SKILL.md or references/*.md);
    (b) references/*.md never mention repo `docs/` paths at all;
    (c) SKILL.md mentions repo `docs/` paths only from the narrow allowlist;
    (d) WEATHER_FLOW.md stays free of a hardcoded default city.
    """
    skill = _read("SKILL.md")
    references_dir = REPO_ROOT / "references"

    link_pattern = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
    reference_definition_pattern = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.MULTILINE)
    for path in SKILL_BUNDLE_PATHS:
        text = path.read_text(encoding="utf-8")
        targets = [match.group(1).strip() for match in link_pattern.finditer(text)]
        targets.extend(
            match.group(1).strip() for match in reference_definition_pattern.finditer(text)
        )
        for target in targets:
            if target.startswith(("http://", "https://", "#")):
                continue
            resolved = (path.parent / target.split("#", 1)[0]).resolve()
            assert resolved.is_file(), f"{path.name} links to a missing file: {target}"
            resolved_rel = resolved.relative_to(REPO_ROOT).as_posix()
            assert (
                resolved_rel in SKILL_BUNDLE_TARGETS
            ), f"{path.name} links outside the delivered skill bundle: {target}"

    for path in sorted(references_dir.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "docs/" not in text, f"references/{path.name} must not point at repo docs/"

    skill_docs = set(re.findall(r"docs/[\w./-]+", skill))
    offenders = skill_docs - SKILL_DOC_ALLOWLIST
    assert not offenders, f"SKILL.md points at repo docs outside the allowlist: {sorted(offenders)}"

    for token in ("tools/lib/topics.py",):
        assert token not in skill, f"SKILL.md must not point at {token}"

    weather = _read("references/WEATHER_FLOW.md")
    for token in ("Chongqing", "重庆"):
        assert (
            token not in weather
        ), f"references/WEATHER_FLOW.md must not hardcode a default city: {token}"


def test_skill_and_references_use_bare_life_index_commands() -> None:
    """Skill-facing docs must not send the host into venv paths or dev-mode modules."""
    forbidden = (".venv/", ".venv\\", "python -m tools", *NON_EXECUTABLE_PYTHON_SPELLINGS)
    skill = _read("SKILL.md")
    for token in forbidden:
        assert token not in skill, f"forbidden command spelling {token!r} in SKILL.md"

    references_dir = REPO_ROOT / "references"
    for path in sorted(references_dir.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"forbidden command spelling {token!r} in {path.name}"


def test_skill_keeps_backup_restore_verification_and_fail_closed_reasons() -> None:
    """Regression: SKILL.md + OPS_PLAYBOOK.md keep the safety/recovery guardrails.

    Covers the backup canonical-source list and restore verification modes
    (housed in lazy-loaded OPS_PLAYBOOK.md with an L0 brake pointer in
    SKILL.md), all four E0202 fail-closed reasons, durable-commit
    success_degraded semantics, relationship query routing, and the attachment
    media pointer.
    """
    skill = _read("SKILL.md")
    ops = _read("references/OPS_PLAYBOOK.md")

    # L0 keeps the backup safety brake and points to OPS_PLAYBOOK.md.
    assert "references/OPS_PLAYBOOK.md" in skill
    assert "只恢复到空目标目录" in skill
    assert "校验 manifest" in skill

    # OPS_PLAYBOOK.md owns the full backup canonical sources and restore
    # verification modes.
    for token in (
        "manifest_verified",
        "recovery_manifest_verified=true",
        "legacy_unverified",
        "alfred.md",
        ".revisions/",
        "Journals/",
        "attachments/",
        "entity_graph.yaml",
    ):
        assert token in ops, f"OPS_PLAYBOOK.md lost backup guardrail token: {token}"
    assert "把目标完全清空后才允许重试" in ops
    assert "绝不把旧 `.index/` 当真相来源" in ops

    # Workflow 3: all four E0202 fail-closed reasons plus the dated
    # location-correction weather lookup.
    for reason in (
        "unreadable",
        "not_round_trippable",
        "content_key_in_frontmatter",
        "no_frontmatter_block",
    ):
        assert reason in skill, f"SKILL.md lost E0202 fail-closed reason: {reason}"
    assert "life-index weather --location" in skill
    assert "--date" in skill

    # Workflow 1B: durable commit vs degraded side effects.
    assert "success_degraded" in skill
    assert "side_effects[].recovery_strategy" in skill

    # Relationship queries reach the entity-neighbors navigation; attachment
    # media delivery points at its own --help contract.
    assert "index-tree navigate --entity-neighbors" in skill
    assert "life-index attachment media --help" in skill


def test_readmes_do_not_imply_agent_onboarding_is_in_host_skill_directory() -> None:
    """Regression: AGENT_ONBOARDING.md is repo-only, never inside the skill dir."""
    readme = _read("README.md")
    readme_en = _read("README.en.md")

    # The retired phrasing claimed the onboarding doc sits next to LAUNCHER.json.
    assert "先读该目录的 `LAUNCHER.json` 与 `AGENT_ONBOARDING.md`" not in readme
    assert "`AGENT_ONBOARDING.md` 在仓库里" in readme
    assert "不在技能目录内" in readme

    assert "read its `LAUNCHER.json` and `AGENT_ONBOARDING.md`" not in readme_en
    assert "lives in the repository, not the skill directory" in readme_en


def test_weather_flow_scopes_to_write_and_correction_lookup_carries_date() -> None:
    """Regression: WEATHER_FLOW.md covers `life-index write` only.

    Default fragment capture never applies a default location and never
    queries weather, and the location-correction weather lookup passes
    `--date`.
    """
    weather = _read("references/WEATHER_FLOW.md")

    assert "永不施加默认地点、永不查询天气" in weather
    assert "fragment add" in weather
    assert "本文档详细说明 `life-index write` 的天气处理机制" in weather
    # The opening example must be an explicit titled write, not a bare record.
    assert "写一篇日志，地点是" in weather
    assert "记录日志，地点是" not in weather
    assert "用户显式要求写标题日志" in weather

    # Every correction weather lookup invocation carries --date.
    for invocation in re.findall(r"life-index weather[^\n`]*", weather):
        if "--location" in invocation:
            assert "--date" in invocation, f"weather lookup missing --date: {invocation}"


def test_weather_flow_fallback_order_puts_env_var_first() -> None:
    """Regression: the default-location fallback order matches the runtime.

    `load_user_config` deep-merges env config over the file config, so the
    environment variable overrides `config.yaml`, and with both unconfigured
    the location is simply empty — no built-in code default exists. The doc
    must also state the empty-location consequences (no auto-fill claim,
    weather lookup skipped).
    """
    weather = _read("references/WEATHER_FLOW.md")

    env_pos = weather.index("环境变量 `LIFE_INDEX_DEFAULT_LOCATION`")
    config_pos = weather.index("`config.yaml` 的 `defaults.location`")
    empty_pos = weather.index("均未配置 → 空地点")
    profile_pos = weather.index("`user_profile.md` 常驻城市")
    assert profile_pos < env_pos < config_pos < empty_pos
    assert "工具内置代码默认值" not in weather
    assert "不使用任何内置城市默认值" in weather
    assert "`location_auto_filled: false`" in weather
    assert "跳过天气查询" in weather


def test_weather_flow_edit_invocations_carry_journal_flag() -> None:
    """Regression: every valid `life-index edit` invocation passes --journal.

    `edit --journal` is a required CLI argument; only the fenced block that is
    explicitly marked 错误示例 may show a truncated invocation.
    """
    weather = _read("references/WEATHER_FLOW.md")
    lines = weather.splitlines()
    fence_starts = [i for i, line in enumerate(lines) if line.strip().startswith("```")]
    for start, end in zip(fence_starts[::2], fence_starts[1::2]):
        intro = next((lines[j] for j in range(start - 1, -1, -1) if lines[j].strip()), "")
        if "错误示例" in intro:
            continue
        for line in lines[start + 1 : end]:
            if line.strip().startswith("life-index edit"):
                assert "--journal" in line, f"edit invocation missing --journal: {line}"


def test_skill_and_playbook_do_not_label_search_as_strict_fts() -> None:
    """Regression: `search` expands via the Entity Graph, so no host-facing
    route may label `search` (or the deprecated `--no-semantic` no-op) as a
    strict keyword/FTS-only matcher; literal claims must verify the original
    text with journal get / journal batch-get instead.
    """
    for path in ("SKILL.md", "references/GROUNDED_QUERY_PLAYBOOK.md"):
        text = _read(path)
        for banned in ("Strict keyword / FTS-only", "Strict keyword match"):
            assert banned not in text, f"{path} still labels search as {banned!r}"
        assert "Literal / exact wording claim" in text, f"{path} lost the literal-claim route"


def test_entity_playbook_documents_profile_name_lookup_and_user_only_direct_edit() -> None:
    """Regression: profile --name lookup and user-only direct entity_graph edits."""
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")
    flattened = " ".join(playbook.split())

    assert "life-index entity profile --id ENTITY_ID --json" in playbook
    assert "life-index entity profile --name NAME --json" in playbook
    assert "ENTITY_PROFILE_AMBIGUOUS_NAME" in playbook

    # Minimal payload examples matching `life-index entity --help`.
    assert '{"id":"actor-alice","type":"actor","primary_name":"Alice"}' in playbook
    assert '{"kind":"entity","primary_name":"...","entity_type":"actor","reason":"..."}' in playbook
    assert "entities: [{id, type, primary_name, aliases?, attributes?}]" in flattened
    assert "relationships: [{source, target, relation}]" in flattened

    # Direct entity_graph.yaml editing is user-only; the host agent must use
    # CLI primitives.
    assert "user-only" in flattened
    assert "the host agent must NEVER edit `entity_graph.yaml` directly" in flattened
    assert "must always use CLI primitives" in flattened


def test_grounded_query_playbook_keeps_magazine_output_conditional() -> None:
    playbook = " ".join(_read("references/GROUNDED_QUERY_PLAYBOOK.md").split())

    assert (
        "time-scoped evidence, facet/count/enumeration answers, cross-facet questions, "
        "magazine-style analysis" in playbook
    )
    assert "Only for magazine-style analysis or an explicit grounded-status request" in playbook
    assert (
        "Ordinary count, facet, enumeration, cross-facet, and time-scoped answers use "
        "bounded evidence and honest uncertainty without requiring `answer.insights[]` or a "
        "`GROUNDED` / `PARTIAL` / `UNGROUNDED` status." in playbook
    )


def test_skill_session_surface_mentions_upgrade_freshness_signal() -> None:
    skill = _read("SKILL.md")

    assert "life-index health --json" in skill
    assert "upgrade_freshness" in skill
    assert "只运行该只读 `life-index upgrade --plan --json` 指针" in skill


def test_skill_teaches_upgrade_atom_before_apply() -> None:
    skill = _read("SKILL.md")
    ops = _read("references/OPS_PLAYBOOK.md")

    assert "references/OPS_PLAYBOOK.md" in skill
    assert "life-index upgrade --plan --json" in ops
    assert "UPGRADE_REINSTALL_REQUIRED" in ops
    assert "AGENT_ONBOARDING.md" in ops
    assert "现有环境、checkout 与用户数据不动" in ops


def test_skill_teaches_host_agent_ops_discipline() -> None:
    skill = _read("SKILL.md")
    ops = _read("references/OPS_PLAYBOOK.md")
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")

    assert "references/OPS_PLAYBOOK.md" in skill
    assert "运维纪律" in ops
    assert "dedicated install" in ops
    assert "只读诊断" in ops
    assert "运维纪律" in playbook


def test_skill_entity_interview_teaches_agent_recommend_user_confirm_write() -> None:
    skill = _read("SKILL.md")
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")

    # The detailed interview procedure lives in the entity maintenance playbook.
    assert "筛 → 荐 → 问 → 写" in playbook
    assert "按 `evidence` 指针读原文" in playbook
    assert "带理由建议" in playbook
    assert "批量授权" in playbook
    assert "队列外" in playbook
    assert "写入必须有人判" in playbook
    assert "life-index entity --review --action add_relationship" in playbook
    assert "life-index entity --unmerge" in playbook

    # SKILL.md stays a router: it keeps the health-first entry, the
    # human-judgment red line, and a pointer to the playbook.
    assert "references/ENTITY_MAINTENANCE_PLAYBOOK.md" in skill
    assert "life-index health --json" in skill
    assert "life-index entity audit --json" in skill
    assert "写入必须有人判" in skill


def test_skill_entity_reference_teaches_workflow_facades_not_update_shortcut() -> None:
    skill = _read("SKILL.md")
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")

    for command in (
        "life-index entity build --from-journals --preview --json",
        "life-index entity profile --id ENTITY_ID --json",
        "life-index generate-index --entities --json",
        "life-index generate-index --entities --id ENTITY_ID --json",
        "life-index entity audit --json",
        "life-index entity maintain --normalize --preview --json",
        "life-index entity maintain --delete --id ENTITY_ID --preview --json",
    ):
        assert command in playbook
    assert "references/ENTITY_MAINTENANCE_PLAYBOOK.md" in skill
    assert "life-index entity --list|--add|--resolve|--update" not in skill
    assert "life-index entity --list|--add|--resolve|--update" not in playbook
    for retired in (
        "life-index entity --seed",
        "life-index entity --merge",
        "life-index entity --delete",
        "life-index entity --update",
    ):
        assert retired not in skill
        assert retired not in playbook


def test_skill_and_entity_playbook_teach_profile_docs_payoff_path() -> None:
    skill = _read("SKILL.md")
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")

    # The profile payoff path is taught in the playbook; SKILL.md only routes.
    for marker in ("Entities/<entity_id>.md", "mentions", "search", "entity_expansion"):
        assert marker in playbook
    assert "references/ENTITY_MAINTENANCE_PLAYBOOK.md" in skill


def test_skill_teaches_self_anchor_and_proactive_relationship_updates() -> None:
    skill = _read("SKILL.md")
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")

    assert "life-index entity --set-self --id ENTITY_ID --json" in playbook
    assert "哪个实体是你本人" in playbook
    assert "用户口述/纠正人物关系事实" in playbook
    assert "主动复述并提议写入图谱" in playbook
    assert "references/ENTITY_MAINTENANCE_PLAYBOOK.md" in skill


def test_api_documents_entity_profiles_stale_event() -> None:
    api = read_api_docs()

    assert "`entity_profiles_stale`" in api
    assert "life-index generate-index --entities" in api


def test_api_marks_retired_entity_primitives_as_removed_with_replacements() -> None:
    api = read_api_docs()

    assert "Retired top-level primitives" in api
    assert "profile --id ENTITY_ID --json" in api
    assert "life-index generate-index --entities --json" in api
    assert "`Entities/<entity_id>.md`" in api
    assert "candidate entities fail closed" in api.lower()
    assert "`--seed`" in api
    assert "`entity build --from-journals --preview --json`" in api
    assert "`--update`" in api
    assert "`entity --add-alias ALIAS --id ENTITY_ID`" in api
    assert "`--merge`" in api
    assert "`entity --review --action preview`" in api
    assert "`--delete`" in api
    assert "`entity maintain --delete --id ENTITY_ID --preview --json`" in api


def test_skill_and_alfred_archive_chat_attachments_by_default_without_asking() -> None:
    """Chat attachments are archived by default; `--add-attachment` backfills."""
    alfred = _read("references/ALFRED_ROLE.md")
    skill = _read("SKILL.md")

    assert "随消息附带的文件默认直接归档（禁反问要不要加附件）" in alfred
    assert "严禁反问“要不要加附件 / 要不要收进档案库”" in alfred
    assert "life-index edit --journal" in alfred
    assert "--add-attachment" in alfred
    assert "增删附件（日志与碎片均支持）" in skill
    assert "--add-attachment" in skill
    assert "E0505" in skill


def test_skill_keeps_l0_role_card_with_all_safety_brakes() -> None:
    """M2: SKILL.md opens with the 6-line L0 Role Card carrying every brake.

    The card sits right after the pinned HOST-AGENT-ROUTING SSOT block and
    links the two new playbooks; the stale abstract command surface and the
    deprecated `--semantic*` route row are gone while the pinned SSOT blocks,
    the grounded-query link count, and the generate-index rebuild row stay.
    """
    skill = _read("SKILL.md")
    lines = skill.splitlines()

    assert len(lines) <= 290
    card = _skill_section(skill, "## L0 角色卡（默认管家 Alfred · 全部刹车在 L0）")
    numbered = [line for line in card.splitlines() if re.match(r"^[1-6]\. \*\*", line)]
    assert len(numbered) == 6, "L0 Role Card must carry exactly 6 brake lines"

    assert "steward show --view session" in numbered[0]
    assert "user-profile show --view session" in numbered[0]
    assert "[Onboarding playbook](references/ONBOARDING_PLAYBOOK.md)" in numbered[0]

    assert "`相处模式：`" in numbered[1]
    assert "克制模式" in numbered[1]
    assert "`相处模式：保守`" in numbered[1]

    assert "`fragment add`" in numbered[2]
    assert "高频记录热路径卡" in numbered[2]
    assert "[ALFRED_ROLE.md](references/ALFRED_ROLE.md)" in numbered[2]
    assert "既不刻意禁止聊起或询问，也不刻意要求必问" in numbered[2]
    assert "必须先读 [ALFRED_ROLE.md](references/ALFRED_ROLE.md) 第 3 节唯一判尺" not in skill

    assert "`相处模式：亲密`" in numbered[3]
    assert "原则上不主动终结话题" in numbered[3]
    assert "1–2 个" in numbered[3]
    assert "豁免选项卡片" in numbered[3]
    assert "别问了" in numbered[3]

    assert "推荐默认项" in numbered[4]
    assert "选项卡片" in numbered[4]
    assert "自主回答" in numbered[4]
    assert "严禁标推荐" in numbered[4]

    assert "[Alfred role playbook](references/ALFRED_ROLE.md)" in numbered[5]

    # The questioning guardrail bullet stays consistent with the L0 card while
    # keeping its pinned tokens.
    assert "提问必给选项与推荐" in skill
    assert "推荐默认项" in skill
    assert "选项卡片" in skill
    assert "自主回答" in skill
    assert "严禁标推荐" in skill

    # Stale abstract-command surface is removed; index rebuilds and
    # host-authored narrative summaries are named explicitly.
    assert "auto weather" not in skill
    assert "### 工作流4: 生成摘要" not in skill
    assert "`life-index abstract`" not in skill
    assert "`life-index generate-index`" in skill
    assert "确定性证据撰写" in skill

    # Pinned SSOT blocks and the grounded-query progressive disclosure count.
    for marker in (
        "<!-- PLATFORM-SSOT:HOST-AGENT-ROUTING:START -->",
        "<!-- PLATFORM-SSOT:HOST-AGENT-ROUTING:END -->",
        "<!-- GROUNDED_QUERY_SKILL_START -->",
        "<!-- GROUNDED_QUERY_SKILL_END -->",
        "<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:START -->",
        "<!-- PLATFORM-SSOT:SYNTHESIZE-TRANSITION:END -->",
    ):
        assert marker in skill, f"SKILL.md lost pinned SSOT marker: {marker}"
    playbook_link = "[Full grounded query playbook](references/GROUNDED_QUERY_PLAYBOOK.md)"
    assert skill.count(playbook_link) == 2

    # The two new playbooks are linked from SKILL.md and exist on disk.
    assert "references/ALFRED_ROLE.md" in skill
    assert "references/ONBOARDING_PLAYBOOK.md" in skill
    assert (REPO_ROOT / "references" / "ALFRED_ROLE.md").is_file()
    assert (REPO_ROOT / "references" / "ONBOARDING_PLAYBOOK.md").is_file()


def test_skill_hot_path_card_is_self_contained_with_orthogonal_routing() -> None:
    """The hot-path card lets routine capture skip the two-hop playbook read."""
    skill = _read("SKILL.md")
    card = _skill_section(skill, "## 高频记录热路径卡（默认必读，免二次跳读）")

    assert "正交分流" in card
    # Orthogonal form / time / batch-split routing.
    assert "用户原话" in card and "`fragment add`" in card
    assert "写日志 / 写日记 / 写复盘" in card and "`write`" in card
    assert "拿不准默认 `fragment add`" in card
    assert "日期参数" in card
    assert "多天成批" in card and "`import`" in card
    assert "不再按 ≤3/4+ 张硬切" in card
    # Windows UTF-8 payload discipline.
    assert "PowerShell 管道（`--data -`）传中文" in card
    assert "`--data-file <file>`" in card
    assert "`success: true`" in card
    # Photo EXIF/GPS discipline and lightweight image viewing (subagent/thumbnail).
    assert 'life-index attachment inspect "<path>" --json' in card
    assert "照片 GPS 归该附件事实" in card
    assert "子代理看图" in card
    # Routine capture skips per-item repo-wide verify and busywork checklists.
    assert "不必每条都跑全库 `verify --json`" in card
    assert "不要**为单步记录建多步进度清单空转" in card
    # Direct-edit pointer stays a one-line pointer in the hot path.
    assert "[授权代操 SOP](references/DIRECT_EDIT_SOP.md)" in card
    assert "仅当现有 CLI 明确不支持" in card
    assert "先读 [授权代操 SOP](references/DIRECT_EDIT_SOP.md)" in card
    assert "references/ALFRED_ROLE.md" in card
    # Triggers no longer force a mandatory pre-tool two-hop read for normal capture.
    assert "必须先按 [ALFRED_ROLE.md](references/ALFRED_ROLE.md) 第 3 节唯一判尺分流" not in skill
    assert "references/DIRECT_EDIT_SOP.md" in skill
    assert (REPO_ROOT / "references" / "DIRECT_EDIT_SOP.md").is_file()
    assert skill.count("[Direct edit SOP](references/DIRECT_EDIT_SOP.md)") == 1


def test_direct_edit_sop_codifies_five_iron_rules_and_mirror() -> None:
    """Break-Glass direct-edit SOP is bundled, mirrored, and repo-doc free."""
    sop = _read("references/DIRECT_EDIT_SOP.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "DIRECT_EDIT_SOP.md"
    assert mirror.read_bytes() == sop.encode("utf-8")

    assert 55 <= len(sop.splitlines()) <= 80
    assert "docs/" not in sop
    for marker in (
        "双门槛触发（缺一不可）",
        "文件黑名单（即使授权也不直改）",
        ".trash/direct-edit/<YYYYMMDD-HHMMSS>/",
        "严禁任何物理删除（`rm` / `unlink` / `Remove-Item`）",
        "最小改动与原文红线",
        "`input_modified` / `changed`",
        "`life-index index`",
        "`life-index verify --json`",
        "字节级还原",
        "alfred.md",
        "`steward write`",
        "user_profile.md",
        "`user-profile write`",
        ".index/",
        ".life-index/index-b/",
        "`E0202` / `E0505`",
        "如实告知用户无法执行本 SOP",
    ):
        assert marker in sop, f"DIRECT_EDIT_SOP.md missing marker: {marker}"


def test_alfred_role_playbook_is_the_sole_behavioral_ssot() -> None:
    """M2: references/ALFRED_ROLE.md is the sole Alfred behavioral SSOT.

    It must stay <=120 lines, ship byte-identical in the packaged mirror, own
    the three-file subject table, the record-routing ruler, the write-complete
    vs light-interview brakes, the no-recommendation neutrality rule, the
    single intimacy/conservative mode matrix, the stateless silence-care
    cadence (never a day-28 knock), the home-city rule, and the host
    degradation table.
    """
    alfred = _read("references/ALFRED_ROLE.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "ALFRED_ROLE.md"
    assert mirror.read_bytes() == alfred.encode("utf-8")

    assert len(alfred.splitlines()) <= 120

    # Three-file subject ownership table (repo-wide SSOT).
    for token in (
        "**用户这个人**",
        "**管家如何服务与当前待办**",
        "**硬身份、稳定别名与人际/项目/地点关系网**",
        "user_profile.md",
        "alfred.md",
        "entity_graph.yaml",
        "`Entities/<entity_id>.md`",
        "is_self",
        "`life-index user-profile`",
        "`life-index steward`",
        "`life-index entity profile`",
    ):
        assert token in alfred, f"ALFRED_ROLE.md missing subject-split token: {token}"

    # Record routing ruler (repo-wide SSOT): check recording intent first, then
    # route explicit journal writing and historical-date backfills to `write`.
    assert "全仓唯一权威" in alfred
    assert "先判记录意图" in alfred
    assert "不静默归档" in alfred
    assert "一律 `fragment add`" in alfred
    assert "写日志 / 写日记 / 写一篇日志 / 写复盘" in alfred
    assert "补写 / 补记某个历史日期的日志" in alfred
    assert "**默认 `fragment add`**" in alfred
    assert "绝不反问" in alfred

    # Write-complete brake (natural location/weather) vs intimate anchor
    # proactivity (option-card exempt), plus anti-customer-service closing and
    # on-demand entity graph lookup.
    assert "既不刻意禁止聊起或询问，也不刻意要求必问" in alfred
    assert "亲密主动引导与关怀（豁免选项卡片）" in alfred
    assert "原则上不主动终结话题" in alfred
    assert "多说两句" in alfred
    assert "别问了" in alfred
    assert "禁客服模板收尾" in alfred
    assert "人物/昵称按需轻查图谱（不每回合硬查）" in alfred
    assert "index-tree navigate --entity-neighbors" in alfred

    # Questioning neutrality for relation/privacy/identity choices.
    assert "推荐默认项" in alfred
    assert "严禁标“推荐”" in alfred

    # The single mode matrix with restrained fallback (and legacy conservative compat).
    assert "`相处模式：亲密`" in alfred
    assert "`相处模式：克制`" in alfred
    assert "`相处模式：保守`" in alfred
    assert "未设置或读不到时一律按克制模式退化" in alfred
    for scenario in (
        "记录与对话回应",
        "连发消息",
        "晚间整理稿",
        "沉默期关怀",
        "沉默后回归",
        "用户画像维护",
    ):
        assert scenario in alfred, f"ALFRED_ROLE.md mode matrix missing scenario: {scenario}"

    # Both modes share the same digest material boundary and always pass
    # written_by; pending items live in the review reply, not the digest body.
    digest_row = next(line for line in alfred.splitlines() if line.startswith("| 晚间整理稿"))
    assert digest_row.count("`written_by`") >= 2
    assert "绝不把 `open` 待办写进整理稿" in digest_row

    # Stateless silence-care cadence: 1-7 daily, 14/21 weekly, 30/60/90
    # monthly; day 28 must never appear as a knock day.
    cadence = alfred.split("## 6. 无状态沉默期关怀节奏表", 1)[1].split("## 7.", 1)[0]
    for day in ("第 `1–7` 天", "第 `14、21` 天", "第 `30、60、90…` 天"):
        assert day in cadence, f"silence cadence missing tier: {day}"
    day_cells = [row.split("|")[1] for row in cadence.splitlines() if row.startswith("| 第")]
    mentioned_days = set()
    for cell in day_cells:
        mentioned_days.update(int(value) for value in re.findall(r"\d+", cell))
    assert mentioned_days == {1, 7, 14, 21, 30, 60, 90}
    assert 28 not in mentioned_days, "day 28 must not be a silence-care knock day"
    assert "days_since_last_journal" in cadence

    # Home city is user data in user_profile.md, never a config edit; fragment
    # add never smuggles a default location; digest proposes day-level location
    # via the 3-tier priority + default on-demand weather (persist first, confirm
    # naturally, rewrite on correction), and evening replies ban report headings.
    assert "常驻城市" in alfred
    assert "user-profile write" in alfred
    assert "绝不给 `fragment add` 偷渡默认地点" in alfred
    assert "三档地点提案与按需天气" in alfred
    assert "先主动落盘" in alfred
    assert "公文汇报体" in alfred

    # Orthogonal routing (form / time / batch split), photo GPS decoupling,
    # description-on-request, batch preferences in alfred.md rules, and the
    # narrow direct-edit SOP pointer.
    assert "三维正交判尺" in alfred
    assert "**形态（决定 `fragment add` 还是 `write`）**" in alfred
    assert "**时间**" in alfred
    assert "**批拆**" in alfred
    assert "不再按 ≤3/4+ 张硬切" in alfred
    assert "照片 GPS 与地点解耦" in alfred
    assert "不**自动升格为碎片说话地点" in alfred
    assert "子代理看图" in alfred
    assert "存入 `alfred.md` 的 `rules`" in alfred
    assert "[Direct edit SOP](DIRECT_EDIT_SOP.md)" in alfred
    assert "所有读写必须走 `life-index` CLI" in alfred

    # Host degradation table.
    for token in ("无定时调度能力", "无结构化选项卡片", "宁可静音"):
        assert token in alfred


def test_onboarding_playbook_structural_contract() -> None:
    """M2: references/ONBOARDING_PLAYBOOK.md owns first-meeting/new-host flow.

    Business-first Scenario B, at most 2 opening questions (mode question
    strictly equal-standing, schedule question operational), deferred optional
    items, the no-fake-fragment evidence red line, all four scheduler safety
    red lines, and the natural calendar day with zero config-file reading.
    """
    onboarding = _read("references/ONBOARDING_PLAYBOOK.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "ONBOARDING_PLAYBOOK.md"
    assert mirror.read_bytes() == onboarding.encode("utf-8")

    # Business-first Scenario B.
    assert "先 100% 认真办完当次请求" in onboarding

    # Scenario A: strictly <=2 opening questions, no mandatory-prerequisite claim.
    assert "严格最多 2 问" in onboarding
    assert "绝不塞进首轮 2 问" in onboarding
    assert "必须前提" not in onboarding

    # Mode question is equal-standing; schedule question may carry a default.
    assert "相处模式（严格平权，严禁标“推荐”）" in onboarding
    assert "`相处模式：亲密`" in onboarding
    assert "`相处模式：克制`" in onboarding
    assert "`相处模式：保守`" in onboarding
    assert "每日回顾节奏（操作类，可标推荐默认项）" in onboarding
    assert "21:00" in onboarding
    assert "轻量快速模型" in onboarding
    assert "不要提前预读后续步骤才用到的手册" in onboarding

    # Deferred optional items stay out of the first round (including full
    # executable `--set-self --id <ENTITY_ID> --json` spelling, never bare
    # `--set-self`).
    for token in (
        "称呼与沟通语气",
        "常驻城市",
        "`life-index entity --set-self --id <ENTITY_ID> --json`",
        "冷启动画像草案",
        "journal_count >= 5",
        "轻量可选邀请",
        "10–15 篇",
        "≤12 条",
    ):
        assert token in onboarding, f"ONBOARDING_PLAYBOOK.md missing deferred item: {token}"
    assert "新库（`journal_count < 5`）或克制模式不主动推送" in onboarding
    assert "`life-index entity --set-self`" not in onboarding
    mode_line = next(line for line in onboarding.splitlines() if "相处模式（严格平权" in line)
    assert "称呼" not in mode_line

    # Quiet read-only pre-flight uses the real `data.checks` array paths and
    # treats `scan_complete == false` as unknown archive state.
    for token in (
        'data.checks[name="data_directory"]',
        'data.checks[name="entity_graph"]',
        "scan_complete",
        "unreadable_paths",
        "has_self_anchor",
        "self_entity_id",
        "life-index entity profile --id <self_entity_id> --json",
        "exists: false",
        "life-index health --json",
        "user-profile show --view session",
    ):
        assert token in onboarding, f"ONBOARDING_PLAYBOOK.md missing pre-flight token: {token}"
    assert "entity_graph.self_entity_id" not in onboarding
    assert "data_directory.journal_count" not in onboarding

    # New-host scheduler handoff prevents duplicate daily reviews across hosts.
    assert "定时任务交接" in onboarding
    assert "只有确认旧宿主的定时已停用或已迁移，才启用新宿主的定时任务" in onboarding

    # Option-card picks never synthesize fake user fragments.
    assert "严禁拼凑或合成一条假的用户原话塞进 `fragment add`" in onboarding
    assert "inferred" in onboarding

    # All four scheduler safety red lines.
    for token in (
        "绝不硬编码带版本号或临时提交哈希的可执行路径",
        "严格限定每日整理范围",
        "最多近 1–2 天",
        "试跑方式必须与定时落盘配置完全一致",
        "由用户本人确认启用",
        "`LAUNCHER.json`",
    ):
        assert token in onboarding, f"ONBOARDING_PLAYBOOK.md missing scheduler red line: {token}"

    # Natural calendar day; zero config-file reading or legacy boundary hints.
    assert "自然日历日" in onboarding
    assert "`00:00`" in onboarding
    assert "无需设置任何 `day_boundary`" in onboarding
    assert "config.yaml" not in onboarding
    assert ".life-index" not in onboarding
    assert "04:00" not in onboarding


def test_steward_playbook_delegates_onboarding_and_role_policy() -> None:
    """M2 anti-duplication: STEWARD_PLAYBOOK.md is the pure alfred.md contract.

    Onboarding, scheduler red lines and role policy are delegated to
    ONBOARDING_PLAYBOOK.md / ALFRED_ROLE.md via a pointer section instead of
    the retired duplication, while the storage/transaction contract stays
    100% intact.
    """
    steward = _read("references/STEWARD_PLAYBOOK.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "STEWARD_PLAYBOOK.md"
    assert mirror.read_bytes() == steward.encode("utf-8")

    # The retired duplication is gone; delegation pointers are in.
    assert "## 首次见面与新宿主检查" not in steward
    assert "每日回顾定时任务配置红线" not in steward
    assert "场景 A" not in steward
    assert "场景 B" not in steward
    assert "## 角色、首次见面与分工指针" in steward
    assert "[Onboarding playbook](ONBOARDING_PLAYBOOK.md)" in steward
    assert "[Alfred role playbook](ALFRED_ROLE.md)" in steward
    assert "[Profile playbook](PROFILE_PLAYBOOK.md)" in steward

    # Pure alfred.md storage/transaction contract stays intact, including the
    # pure option-card -> inferred rule (no fake fragments).
    for token in (
        "steward show --view session",
        "user-profile show --view session",
        "严禁为纯点选合成假碎片塞进 `fragment add`",
        "`expected_sha256`",
        "`withdrawn`",
        "E1000",
        "E1001",
        "E1002",
        "E1003",
        "`source_state`",
        "hand_created",
        " ⤷ ",
    ):
        assert token in steward, f"STEWARD_PLAYBOOK.md lost storage token: {token}"

    # No config reading, no legacy boundary hint, runtime neutral.
    assert "config.yaml" not in steward
    assert ".life-index" not in steward
    assert "04:00" not in steward


def test_fragment_and_digest_playbooks_point_to_role_and_onboarding() -> None:
    """M2: FRAGMENT/DIGEST playbooks stay pure and delegate behavior by pointer."""
    fragment = _read("references/FRAGMENT_PLAYBOOK.md")
    digest = _read("references/DIGEST_PLAYBOOK.md")
    artifacts = REPO_ROOT / "tools" / "_skill_artifacts" / "references"
    assert (artifacts / "FRAGMENT_PLAYBOOK.md").read_bytes() == fragment.encode("utf-8")
    assert (artifacts / "DIGEST_PLAYBOOK.md").read_bytes() == digest.encode("utf-8")

    # Fragment: post-write behavior, intent routing SSOT, and the no-fake-fragment
    # rule are pure pointers (no duplicated routing criteria); the fragment note
    # contract stays pinned.
    assert "[Alfred role playbook](ALFRED_ROLE.md)" in fragment
    assert "必须先读并按 [Alfred role playbook](ALFRED_ROLE.md) 第 3 节唯一判尺执行" in fragment
    assert "成品长文" not in fragment
    assert "[Onboarding playbook](ONBOARDING_PLAYBOOK.md)" in fragment
    assert "严禁合成假碎片" in fragment
    assert "`journal get` 输出顶层的 `id`" in fragment
    assert "metadata.id" not in fragment

    # Digest: tone/attribution and scheduler-scope pointers; the 1-2-day
    # scheduler scope and the scan contract stay intact.
    assert "[Alfred role playbook](ALFRED_ROLE.md)" in digest
    assert "[Onboarding playbook](ONBOARDING_PLAYBOOK.md)" in digest
    assert "`written_by`" in digest
    assert "最多近 1–2 天" in digest
    assert "conflict_scan_incomplete" in digest


def test_all_reference_playbooks_stay_runtime_neutral() -> None:
    """M2: runtime neutrality covers every delivered reference, new ones too."""
    for path in sorted((REPO_ROOT / "references").rglob("*.md")):
        lowered = path.read_text(encoding="utf-8").lower()
        for host_specific in ("agentapi", "sidecars", "crontab", "hermes", "openclaw"):
            assert (
                host_specific not in lowered
            ), f"references/{path.name} must stay runtime-neutral (found {host_specific!r})"


def _skill_section(text: str, heading: str) -> str:
    """Return one SKILL.md section: from `heading` to the next heading or rule."""
    start = text.index(heading)
    ends = [
        pos for pos in (text.find("\n## ", start + 1), text.find("\n---", start + 1)) if pos != -1
    ]
    end = min(ends) if ends else len(text)
    return text[start:end]


def test_profile_playbook_documents_user_profile_surface_and_stays_neutral() -> None:
    """Regression (M2): PROFILE_PLAYBOOK.md is the pure user_profile.md contract.

    The playbook keeps the short section-subject boundary note, the four entry
    sections, the pending date slot and the 80-item long_reference cap, the
    mode recognition prefixes with CLI non-interception plus behavioral
    delegation to ALFRED_ROLE.md, the home-city storage rule, and the legacy
    cold-start draft flow — with no duplicated subject table or mode-matrix
    prose — while staying runtime-neutral like every delivered reference.
    """
    profile = _read("references/PROFILE_PLAYBOOK.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "PROFILE_PLAYBOOK.md"
    assert mirror.read_bytes() == profile.encode("utf-8")
    flattened = " ".join(profile.split())

    # Short subject-boundary note keeps the three standing docs distinct and
    # delegates the repo-wide table to the Alfred role playbook.
    for token in (
        "user_profile.md",
        "alfred.md",
        "entity_graph.yaml",
        "self_entity_id",
        "entity_graph_hint",
        "is_self",
    ):
        assert token in profile, f"PROFILE_PLAYBOOK.md missing subject-split token: {token}"
    assert "**用户这个人**" in profile
    assert "全仓唯一主语分工表见" in profile
    assert "[Alfred role playbook](ALFRED_ROLE.md)" in profile
    assert "**管家如何服务与当前待办**：" not in profile  # full table duplicated no more
    assert "**硬身份、稳定别名与人际/项目关系网**" not in profile

    # Four entry sections, the habit-vs-condition routing rule, and the
    # home-city storage rule (identity/preferences, never a config edit).
    for section in ("`identity`", "`preferences`", "`wellbeing`", "`focus`"):
        assert section in profile, f"PROFILE_PLAYBOOK.md missing section: {section}"
    assert "是习惯进 `preferences`，是状况进 `wellbeing`" in flattened
    assert "常驻城市" in profile
    assert "user-profile write" in profile
    assert "不改配置文件" in profile

    # Line grammar: pending date slot, four sources, 80-item soft cap.
    assert "- <8位小写hex> <文本> ⤷ <日期槽> ⤷ <来源>" in profile
    assert "必须传 `-`" in profile
    assert "date_must_be_pending" in profile
    assert "long_reference: 80" in profile
    assert "long: true" in profile
    assert ".revisions/" in profile

    # Mode handling: recognition prefixes + CLI non-interception, and the
    # behavioral matrix delegated to the Alfred role playbook.
    for token in ("`相处模式：亲密`", "`相处模式：克制`", "`相处模式：保守`", "不做语义或模式拦截"):
        assert token in profile, f"PROFILE_PLAYBOOK.md missing mode token: {token}"
    assert "由宿主按" in profile
    assert "[Alfred role playbook](ALFRED_ROLE.md) 执行" in profile
    assert "允许全面感知并记录用户的脾性特征" not in profile  # matrix prose delegated

    # Shared baseline: real evidence only; the Fast pulse is never persisted.
    assert "绝不编造" in profile
    assert "永不落盘" in profile
    assert "life-index health --json" in profile
    assert "life-index aggregate" in profile

    # Legacy cold-start: bounded light read via real data.checks array paths,
    # scan_complete guard, <=12-item draft, user confirmation, and no fake
    # fragments on pure option-card picks.
    assert "冷启动" in profile
    assert 'data.checks[name="data_directory"]' in profile
    assert 'data.checks[name="entity_graph"]' in profile
    assert "scan_complete" in profile
    assert "绝不合成假碎片" in profile
    assert "≤12 条" in profile
    assert "life-index entity profile --id <self_entity_id> --json" in profile
    assert "life-index journal batch-get" in profile
    assert "10–15 篇" in profile
    assert "先给用户修改/确认再写入" in profile

    # Runtime neutrality (CHARTER §1.12) and repo-doc / dev-mode freedom.
    lowered = profile.lower()
    for host_specific in ("agentapi", "sidecars", "crontab", "hermes", "openclaw"):
        assert (
            host_specific not in lowered
        ), f"PROFILE_PLAYBOOK.md must stay runtime-neutral (found {host_specific!r})"
    forbidden = (".venv/", ".venv\\", "python -m tools", *NON_EXECUTABLE_PYTHON_SPELLINGS)
    for token in forbidden:
        assert token not in profile, f"forbidden command spelling {token!r} in PROFILE_PLAYBOOK.md"


def test_skill_and_playbooks_route_user_profile_session_view() -> None:
    """Regression (M2): session start routes through the profile session view.

    SKILL.md keeps its line budget and carries the session-start pairing, the
    backup canonical-source list, and the playbook links; STEWARD_PLAYBOOK.md
    keeps the session pairing, and ONBOARDING_PLAYBOOK.md owns the equal-
    standing mode question plus the entity-profile recognition check.
    """
    skill = _read("SKILL.md")
    steward = _read("references/STEWARD_PLAYBOOK.md")
    onboarding = _read("references/ONBOARDING_PLAYBOOK.md")

    assert (REPO_ROOT / "references" / "PROFILE_PLAYBOOK.md").is_file()
    assert len(skill.splitlines()) <= 290
    assert "user-profile show --view session" in skill
    assert "references/PROFILE_PLAYBOOK.md" in skill

    # OPS_PLAYBOOK.md backup canonical sources include the profile between
    # alfred.md and the revision directory.
    ops = _read("references/OPS_PLAYBOOK.md")
    canonical_line = next(line for line in ops.splitlines() if "canonical sources" in line)
    for source in (
        "Journals/",
        "attachments/",
        "entity_graph.yaml",
        "alfred.md",
        "user_profile.md",
        ".revisions/",
    ):
        assert f"`{source}`" in canonical_line
    assert (
        canonical_line.index("`alfred.md`")
        < canonical_line.index("`user_profile.md`")
        < canonical_line.index("`.revisions/`")
    )

    # Steward playbook: session pairing stays; role policy is delegated.
    assert "life-index steward show --view session" in steward
    assert "life-index user-profile show --view session" in steward
    assert "PROFILE_PLAYBOOK.md" in steward
    assert "ALFRED_ROLE.md" in steward

    # Onboarding playbook: equal-standing mode choice, model/session options,
    # cold-start recognition.
    for token in ("亲密模式", "克制模式", "相处模式", "严禁标“推荐”", "轻量快速模型"):
        assert token in onboarding, f"ONBOARDING_PLAYBOOK.md missing onboarding token: {token}"
    grounded = _read("references/GROUNDED_QUERY_PLAYBOOK.md")
    assert '--also "TERM1" --also "TERM2"' in grounded
    assert "not `candidates`" in grounded
    assert "life-index entity profile --id <self_entity_id> --json" in onboarding
    assert "冷启动" in onboarding
    assert 'data.checks[name="entity_graph"]' in onboarding
    assert "self_entity_id" in onboarding

    # Regression for friction 2026-12-14_1625: PROFILE_PLAYBOOK index-tree flags
    # must match the real CLI (--from/--to), never non-existent --level/--range.
    profile = _read("references/PROFILE_PLAYBOOK.md")
    assert "life-index index-tree ensure --from YYYY-MM --to YYYY-MM --json" in profile
    assert "life-index index-tree discover --from YYYY-MM --to YYYY-MM --json" in profile
    assert "life-index index-tree navigate --from YYYY-MM --to YYYY-MM --json" in profile
    assert "--level month" not in profile
    assert "discover --range" not in profile


def test_digest_and_onboarding_playbooks_teach_natural_day_and_no_config_reading() -> None:
    """Regression (sol audit 3, M2-migrated): natural calendar day only.

    DIGEST_PLAYBOOK.md no longer describes a default ``04:00`` day boundary
    and its ``pending`` / ``digest_problems`` bullets match the tool's actual
    triggers; the natural-day / zero-config teaching now lives in
    ONBOARDING_PLAYBOOK.md, and STEWARD_PLAYBOOK.md neither reads config files
    nor recommends a boundary. Delivered mirrors stay byte-identical.
    """
    digest_playbook = _read("references/DIGEST_PLAYBOOK.md")
    onboarding = _read("references/ONBOARDING_PLAYBOOK.md")
    steward = _read("references/STEWARD_PLAYBOOK.md")
    artifacts = REPO_ROOT / "tools" / "_skill_artifacts" / "references"
    assert (artifacts / "DIGEST_PLAYBOOK.md").read_bytes() == digest_playbook.encode("utf-8")
    assert (artifacts / "ONBOARDING_PLAYBOOK.md").read_bytes() == onboarding.encode("utf-8")
    assert (artifacts / "STEWARD_PLAYBOOK.md").read_bytes() == steward.encode("utf-8")

    # No default 04:00 boundary: new digests use the natural calendar day,
    # legacy digests keep their own stored boundary.
    assert "默认 `04:00`" not in digest_playbook
    assert "自然日历日" in digest_playbook
    assert "`00:00`" in digest_playbook
    assert "自己存储的日界" in digest_playbook

    # pending fires only on uncovered raw fragments; structured write
    # journals alone never trigger it.
    flattened_digest = " ".join(digest_playbook.split())
    assert "未覆盖的原始碎片" in flattened_digest
    assert "不进" in flattened_digest

    # digest_problems covers unreadable, misplaced and duplicate digests.
    assert "digest_problems" in digest_playbook
    assert "放错位置" in digest_playbook
    assert "同一天多份" in digest_playbook

    # Onboarding owns the natural-day teaching: no config-file reading, no
    # 04:00 recommendation, an explicit "no day-boundary setup needed" note.
    assert "自然日历日" in onboarding
    assert "无需设置任何 `day_boundary`" in onboarding
    assert "config.yaml" not in onboarding
    assert ".life-index" not in onboarding
    assert "04:00" not in onboarding

    # Steward stays config-free too.
    assert "config.yaml" not in steward
    assert ".life-index" not in steward
    assert "04:00" not in steward


def test_skill_documents_raw_fragment_edit_rules_with_byte_identical_mirror() -> None:
    """M1-fix2: SKILL.md tells the host how `edit` differs per file kind.

    Workflow 3 must separate structured journals (coupled location+weather)
    from raw fragments (factual fields only, `--set-weather` refused with
    E0505, corrections via `fragment note`), and the delivered mirror stays
    byte-identical to the canonical SKILL.md while the line budget holds.
    """
    skill = _read("SKILL.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "SKILL.md"

    assert mirror.read_bytes() == skill.encode("utf-8")
    assert len(skill.splitlines()) <= 290

    flattened = " ".join(skill.split())
    assert "原始碎片（`kind: fragment`）" in skill
    assert "`--set-location` / `--set-date` / `--set-links`" in flattened
    assert "禁止传 `--set-weather`" in flattened
    assert "E0505" in flattened
    assert "`life-index fragment note`" in flattened
    # The structured-journal coupling rule is kept for write-generated journals.
    assert "结构化日志（`write` 生成，无 `kind: fragment`）" in skill


def test_digest_playbook_documents_scan_problems_with_byte_identical_mirror() -> None:
    """M1-fix2: DIGEST_PLAYBOOK.md teaches the host to read the scan report.

    `digest pending` must surface `scan.complete` / `scan.problems` /
    `scan.unreadable_paths` (incomplete coverage is never "nothing pending"),
    and `digest prepare` must treat `conflict_scan_incomplete` as not safely
    writable. The delivered mirror stays byte-identical.
    """
    digest_playbook = _read("references/DIGEST_PLAYBOOK.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "DIGEST_PLAYBOOK.md"

    assert mirror.read_bytes() == digest_playbook.encode("utf-8")

    flattened = " ".join(digest_playbook.split())
    assert "`scan`（`scan.complete` / `scan.problems` / `scan.unreadable_paths`）" in flattened
    assert "unreadable_directory" in flattened
    assert "raw_fragment_invalid_id" in flattened
    assert "orphaned_by_legacy_boundary" in flattened
    assert "绝不把缺失的覆盖面当成" in flattened
    assert "conflict_scan_incomplete" in flattened
    assert "这一天不处于可安全写入状态" in flattened


def test_digest_projection_is_documented_with_byte_identical_mirrors() -> None:
    """M3 Slice B: both playbooks teach the C3 projection and its boundaries.

    GROUNDED_QUERY_PLAYBOOK.md must route matched digests through
    `digest show` -> `inputs[]` -> `journal batch-get` (never digest paths into
    batch-get); DIGEST_PLAYBOOK.md must teach the non-blocking post-commit
    refresh and the on-demand evening weather fetch. Both delivered mirrors
    stay byte-identical to the canonical files.
    """
    grounded = _read("references/GROUNDED_QUERY_PLAYBOOK.md")
    grounded_mirror = (
        REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "GROUNDED_QUERY_PLAYBOOK.md"
    )
    assert grounded_mirror.read_bytes() == grounded.encode("utf-8")
    flattened_grounded = " ".join(grounded.split())
    assert "digest_pointers" in flattened_grounded
    assert "`digests[]`" in flattened_grounded
    assert "scope_counts" in flattened_grounded
    assert "match_counts" in flattened_grounded
    assert "`digest_values`" in flattened_grounded
    assert "`life-index digest show --date YYYY-MM-DD`" in flattened_grounded
    assert "`stale_reasons`" in flattened_grounded
    assert "Never pass a" in flattened_grounded
    assert "digest path to `journal batch-get`" in flattened_grounded

    digest_playbook = _read("references/DIGEST_PLAYBOOK.md")
    digest_mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "DIGEST_PLAYBOOK.md"
    assert digest_mirror.read_bytes() == digest_playbook.encode("utf-8")
    flattened_digest = " ".join(digest_playbook.split())
    assert "success_degraded" in flattened_digest
    assert "`legacy_indices`" in flattened_digest
    assert "`index_b`" in flattened_digest
    assert "life-index generate-index --rebuild" in flattened_digest
    assert "life-index index-tree ensure --json" in flattened_digest
    # The replay promise: a deduplicated replay never refreshes anything.
    assert "不做任何刷新" in flattened_digest
    # Evening weather may also be fetched on demand when the location is known.
    assert "WEATHER_FLOW.md" in flattened_digest
    assert "fragments[].weather" in flattened_digest


# ── Docs gate inventory guard: every repo Markdown reader is registered ──────

GATE_PATH = REPO_ROOT / "scripts" / "gate.py"
DOCS_READER_SCAN_EXCLUDED = frozenset({"tests/conftest.py", "tests/unit/test_gate.py"})
DOCS_MARKDOWN_DIRS = ("docs/", "references/", "tools/_skill_artifacts/references/")
_REPO_ROOT_TEXT_RE = re.compile(
    r"^Path\(__file__\)(?:\.resolve\(\))?(?:\.parents\[2\]|\.parent\.parent\.parent)$"
)


@dataclass(frozen=True)
class _RepoPath:
    kind: str = "other"  # "repo" | "relative" | "other"
    parts: tuple[str, ...] = ()


def _load_gate_module():
    spec = importlib.util.spec_from_file_location("life_index_gate_docs_inventory", GATE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations via sys.modules
    spec.loader.exec_module(module)
    return module


def _is_path_ctor(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "Path"
    return isinstance(func, ast.Attribute) and func.attr == "Path"


def _is_repo_root_anchor(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id in {"REPO_ROOT", "repo_root"}
    if isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        return bool(_REPO_ROOT_TEXT_RE.fullmatch(ast.unparse(node)))
    return False


def _path_info(node: ast.AST, env: dict[str, _RepoPath]) -> _RepoPath:
    if _is_repo_root_anchor(node):
        return _RepoPath("repo")
    if isinstance(node, ast.Name):
        return env.get(node.id, _RepoPath())
    if isinstance(node, ast.Attribute):
        base = _path_info(node.value, env)
        if base.kind in ("repo", "relative"):
            return _RepoPath(base.kind, base.parts + (node.attr,))
        return _RepoPath()
    if isinstance(node, ast.Call):
        if _is_path_ctor(node) and len(node.args) == 1:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                return _RepoPath("relative", (arg.value,))
            if isinstance(arg, ast.Name):
                return env.get(arg.id, _RepoPath())
        return _RepoPath()
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _path_info(node.left, env)
        if left.kind not in ("repo", "relative"):
            return _RepoPath()
        right = node.right
        if isinstance(right, ast.Constant) and isinstance(right.value, str):
            return _RepoPath(left.kind, left.parts + (right.value,))
        if isinstance(right, ast.Name):
            info = env.get(right.id, _RepoPath())
            if info.kind == "relative":
                return _RepoPath(left.kind, left.parts + info.parts)
        return _RepoPath()
    return _RepoPath()


def _is_repo_markdown_doc(relative: str, is_docs_tier_path) -> bool:
    if is_docs_tier_path(relative):
        return True
    for prefix in DOCS_MARKDOWN_DIRS:
        if not relative.startswith(prefix):
            continue
        name = relative[len(prefix) :]
        return bool(name) and "/" not in name and name.endswith(".md")
    return False


def _doc_relative(info: _RepoPath, is_docs_tier_path) -> str | None:
    if info.kind not in ("repo", "relative") or not info.parts:
        return None
    relative = "/".join(info.parts)
    if relative.startswith("./"):
        relative = relative[2:]
    if relative.startswith(("/", "\\", "../")) or "\\" in relative:
        return None
    if _is_repo_markdown_doc(relative, is_docs_tier_path):
        return relative
    return None


def _call_doc_read(node: ast.Call, env, is_docs_tier_path) -> str | None:
    func = node.func
    if isinstance(func, ast.Name) and func.id == "_read":
        if node.args and isinstance(node.args[0], ast.Constant):
            arg = node.args[0].value
            if isinstance(arg, str) and _is_repo_markdown_doc(arg, is_docs_tier_path):
                return arg
        return None
    if isinstance(func, ast.Attribute) and func.attr in {"read_text", "read_bytes", "open"}:
        return _doc_relative(_path_info(func.value, env), is_docs_tier_path)
    if isinstance(func, ast.Name) and func.id == "open" and node.args:
        return _doc_relative(_path_info(node.args[0], env), is_docs_tier_path)
    return None


def _iter_scope_nodes(body: list[ast.stmt]):
    ordered: list[ast.AST] = []
    stack: list[ast.AST] = list(reversed(body))
    while stack:
        node = stack.pop()
        ordered.append(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        children = list(ast.iter_child_nodes(node))
        stack.extend(reversed(children))
    return ordered


def _apply_assignment(node: ast.AST, env: dict[str, _RepoPath]) -> None:
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name):
                env[target.id] = _path_info(node.value, env)
    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
        env[node.target.id] = _path_info(node.value, env)


def _scope_doc_reads(nodes, env, is_docs_tier_path) -> list[str]:
    hits = []
    for node in nodes:
        if isinstance(node, ast.Call):
            hit = _call_doc_read(node, env, is_docs_tier_path)
            if hit:
                hits.append(hit)
    return hits


def _function_local_env(node, base_env) -> dict[str, _RepoPath]:
    env = dict(base_env)
    args = node.args
    for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
        env[arg.arg] = _RepoPath()
    local_nodes: list[ast.AST] = []
    for statement in node.body:
        local_nodes.extend(_iter_scope_nodes([statement]))
    for child in local_nodes:
        _apply_assignment(child, env)
    return env


def _repo_markdown_reads(path: Path, is_docs_tier_path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    module_env: dict[str, _RepoPath] = {
        "REPO_ROOT": _RepoPath("repo"),
        "repo_root": _RepoPath("repo"),
    }
    module_nodes = _iter_scope_nodes(tree.body)
    for node in module_nodes:
        _apply_assignment(node, module_env)
    hits = _scope_doc_reads(module_nodes, module_env, is_docs_tier_path)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local_env = _function_local_env(node, module_env)
        local_nodes: list[ast.AST] = []
        for statement in node.body:
            local_nodes.extend(_iter_scope_nodes([statement]))
        hits.extend(_scope_doc_reads(local_nodes, local_env, is_docs_tier_path))
    return hits


def test_docs_gate_inventory_covers_every_repo_markdown_reader() -> None:
    gate = _load_gate_module()
    registered: set[str] = set()
    for target in gate.DOCS_TEST_TARGETS:
        relative = target.split("::", 1)[0]
        assert (
            REPO_ROOT / relative
        ).is_file(), f"DOCS_TEST_TARGETS entry does not exist under REPO_ROOT: {target}"
        registered.add(relative)

    readers: dict[str, list[str]] = {}
    for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        if relative.startswith("tests/benchmark/") or relative in DOCS_READER_SCAN_EXCLUDED:
            continue
        hits = _repo_markdown_reads(path, gate.is_docs_tier_path)
        if hits:
            readers[relative] = hits

    unregistered = sorted(relative for relative in readers if relative not in registered)
    assert not unregistered, (
        "Unregistered repository Markdown doc readers in tests: "
        + ", ".join(
            f"{relative} ({', '.join(sorted(set(readers[relative]))[:3])})"
            for relative in unregistered
        )
        + ". Register each file in DOCS_TEST_TARGETS in scripts/gate.py so the "
        "strict docs gate tier runs it."
    )


def test_skill_cold_hot_split_stays_lean_wires_brief_and_unifies_mood() -> None:
    """Phase 1B regression guard: lean SKILL.md, bundled OPS_PLAYBOOK, brief wiring,
    and unified archive-primary-language mood convention in DIGEST_PLAYBOOK.
    """
    skill = _read("SKILL.md")
    ops = _read("references/OPS_PLAYBOOK.md")
    alfred = _read("references/ALFRED_ROLE.md")
    digest = _read("references/DIGEST_PLAYBOOK.md")
    onboarding = _read("references/ONBOARDING_PLAYBOOK.md")

    # SKILL.md stays lean after cold/hot split (<= 22 KB UTF-8, <= 180 lines).
    assert len(skill.encode("utf-8")) <= 22000
    assert len(skill.splitlines()) <= 180

    # OPS_PLAYBOOK.md is bundled byte-identical and repo-docs-free.
    ops_mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "references" / "OPS_PLAYBOOK.md"
    assert ops_mirror.read_bytes() == ops.encode("utf-8")
    assert "docs/" not in ops

    # Session start and evening review wire `life-index brief`.
    assert "life-index brief --view session --json" in skill
    assert "life-index brief --view day --json" in alfred
    assert "life-index brief --view day --json" in digest
    assert "life-index brief --view day --json" in onboarding

    # Digest mood language follows the archive's primary language (no English mood recommendation).
    assert "一律跟随用户原话/档案的主语言" in digest
    assert '["warm", "focused"]' not in digest


def test_p0_1_skill_md_slice_markers_and_preinject_note() -> None:
    """P0-1 contract: SKILL.md slice anchors & pre-injected session-brief compatibility."""
    skill = _read("SKILL.md")
    mirror = REPO_ROOT / "tools" / "_skill_artifacts" / "SKILL.md"
    assert mirror.read_bytes() == skill.encode("utf-8")
    assert len(skill.encode("utf-8")) <= 22000
    assert len(skill.splitlines()) <= 180

    assert "预注入本次 `brief --view session` 快照" in skill
    for slice_name in (
        "STEWARD",
        "CAPTURE",
        "RETRIEVAL",
        "CONSTRAINTS_AND_WORKFLOWS",
        "REFERENCE_INDEX",
    ):
        start_tag = f"<!-- SKILL_SLICE:{slice_name}:START -->"
        end_tag = f"<!-- SKILL_SLICE:{slice_name}:END -->"
        assert start_tag in skill
        assert end_tag in skill
        assert skill.index(start_tag) < skill.index(end_tag)
