"""Safety checks for agent-facing onboarding instructions."""

from __future__ import annotations

import re
from pathlib import Path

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
    api = _read("docs/API.md")
    backup = api.split("\n## backup\n", 1)[1].split("\n## ", 1)[0]

    assert "强烈不建议" in backup
    assert "第三方云服务" in backup
    assert "离线介质备份" in backup
    assert "本地加密" in backup
    assert "本地模型" in backup
    assert "[`CHARTER.md` §1.1](../CHARTER.md)" in backup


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
    public_guidance = "\n".join(
        _read(path) for path in ("AGENT_ONBOARDING.md", "SKILL.md", "docs/API.md")
    )
    api = _read("docs/API.md")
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
        assert "4,200+ pytest-collected tests" in text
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
    """Regression: SKILL.md keeps the safety/recovery guardrails.

    Covers the backup canonical-source list and restore verification modes,
    all four E0202 fail-closed reasons, durable-commit success_degraded
    semantics, relationship query routing, and the attachment media pointer.
    """
    skill = _read("SKILL.md")

    # Workflow 8: backup canonical sources and restore verification modes.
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
        assert token in skill, f"SKILL.md lost backup guardrail token: {token}"
    assert "把目标完全清空后才允许重试" in skill
    assert "绝不把旧 `.index/` 当真相来源" in skill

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
    assert env_pos < config_pos < empty_pos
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

    assert "life-index upgrade --plan --json" in skill
    assert "UPGRADE_REINSTALL_REQUIRED" in skill
    assert "AGENT_ONBOARDING.md" in skill
    assert "现有环境、checkout 与用户数据不动" in skill


def test_skill_teaches_host_agent_ops_discipline() -> None:
    skill = _read("SKILL.md")
    playbook = _read("references/ENTITY_MAINTENANCE_PLAYBOOK.md")

    assert "运维纪律" in skill
    assert "dedicated install" in skill
    assert "只读诊断" in skill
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
        "life-index abstract --entities --json",
        "life-index abstract --entities --id ENTITY_ID --json",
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
    api = _read("docs/API.md")

    assert "`entity_profiles_stale`" in api
    assert "life-index abstract --entities" in api


def test_api_marks_retired_entity_primitives_as_removed_with_replacements() -> None:
    api = _read("docs/API.md")

    assert "Retired top-level primitives" in api
    assert "profile --id ENTITY_ID --json" in api
    assert "life-index abstract --entities --json" in api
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


def test_steward_playbook_covers_first_time_onboarding_schedule_and_entity_split() -> None:
    """Regression: Steward playbook guides first-time onboarding, global
    options-with-recommendation questioning, safe runtime-neutral scheduler
    setup, new-host schedule readiness, and the soft-profile vs Entity Graph
    collaboration split without hardcoding host-specific schedulers.
    """
    skill = _read("SKILL.md")
    playbook = _read("references/STEWARD_PLAYBOOK.md")
    digest_playbook = _read("references/DIGEST_PLAYBOOK.md")

    assert len(skill.splitlines()) <= 290
    assert "Onboarding 与定时前提检查" in skill
    assert "提问必给选项与推荐" in skill
    assert "推荐默认项" in skill
    assert "选项卡片" in skill
    assert "自主回答" in skill

    for token in (
        "## 首次见面与新宿主检查（Onboarding & Schedule Readiness）",
        "### 通用提问风格（适用所有互动，不限于首次见面）",
        "非开放性问题必给选项与推荐",
        "不问机器已经知道的事",
        "has_self_anchor",
        "exists: false",
        "场景 A",
        "场景 B",
        "先 100% 认真办完当次请求",
        "21:00",
        "day_boundary",
        "### 2. 每日回顾定时任务配置红线（适用所有支持定时的宿主）",
        "绝不硬编码带版本号或临时提交哈希的可执行路径",
        "严格限定每日整理范围",
        "试跑方式必须与定时落盘配置完全一致",
        "life-index digest pending",
        "life-index health --json",
        "life-index entity --set-self",
        "life-index entity profile",
        "Entities/<entity_id>.md",
        "entity_graph.yaml",
        "ENTITY_MAINTENANCE_PLAYBOOK.md",
    ):
        assert token in playbook, f"STEWARD_PLAYBOOK.md missing onboarding token: {token}"

    assert "最多近 1–2 天" in digest_playbook

    # Runtime portability (CHARTER §1.12): never hardcode host-specific scheduler commands.
    lowered = playbook.lower()
    for host_specific in ("agentapi", "sidecars", "crontab", "hermes", "openclaw"):
        assert (
            host_specific not in lowered
        ), f"STEWARD_PLAYBOOK.md must stay runtime-neutral (found {host_specific!r})"


def test_profile_playbook_documents_user_profile_surface_and_stays_neutral() -> None:
    """Regression: PROFILE_PLAYBOOK.md covers the user-profile command surface.

    The playbook documents the three-file subject split, the four entry
    sections, the pending date slot and the 80-item long_reference cap, both
    user-chosen intimacy modes, and the legacy cold-start draft flow, while
    staying runtime-neutral (no host-specific names, dev-mode command
    spellings, or repo docs/ pointers) like every delivered reference.
    """
    profile = _read("references/PROFILE_PLAYBOOK.md")
    flattened = " ".join(profile.split())

    # Three-file subject split: profile vs steward vs entity graph, plus the
    # runtime-derived pointers that must never be hand-copied into the file.
    for token in (
        "user_profile.md",
        "alfred.md",
        "entity_graph.yaml",
        "self_entity_id",
        "entity_graph_hint",
    ):
        assert token in profile, f"PROFILE_PLAYBOOK.md missing subject-split token: {token}"
    assert "**用户这个人**" in profile
    assert "**管家如何服务与当前待办**" in profile
    assert "**硬身份、稳定别名与人际/项目关系网**" in profile

    # Four entry sections and the habit-vs-condition routing rule.
    for section in ("`identity`", "`preferences`", "`wellbeing`", "`focus`"):
        assert section in profile, f"PROFILE_PLAYBOOK.md missing section: {section}"
    assert "是习惯进 `preferences`，是状况进 `wellbeing`" in flattened

    # Line grammar: pending date slot, four sources, 80-item soft cap.
    assert "- <8位小写hex> <文本> ⤷ <日期槽> ⤷ <来源>" in profile
    assert "必须传 `-`" in profile
    assert "date_must_be_pending" in profile
    assert "long_reference: 80" in profile
    assert "long: true" in profile
    assert ".revisions/" in profile

    # Both user-chosen intimacy modes plus the fixed recognition prefixes.
    for token in (
        "亲密模式",
        "保守模式",
        "`相处模式：亲密`",
        "`相处模式：保守`",
        "平权",
    ):
        assert token in profile, f"PROFILE_PLAYBOOK.md missing intimacy-mode token: {token}"

    # Shared baseline: real evidence only; the Fast pulse is never persisted.
    assert "绝不编造" in profile
    assert "永不落盘" in profile
    assert "life-index health --json" in profile
    assert "life-index aggregate" in profile

    # Legacy cold-start: bounded light read, <=12-item draft, user confirmation.
    assert "冷启动" in profile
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


def test_skill_and_steward_playbook_route_user_profile_session_view() -> None:
    """Regression: SKILL.md and STEWARD_PLAYBOOK.md route session start and
    onboarding through the user-profile session view.

    SKILL.md keeps its line budget and carries the session-start pairing, the
    backup canonical-source list, and the playbook link; STEWARD_PLAYBOOK.md
    pairs session start with the profile session view and asks the intimacy
    mode (equal standing) plus the entity-profile cold-start recognition
    check during onboarding.
    """
    skill = _read("SKILL.md")
    steward = _read("references/STEWARD_PLAYBOOK.md")

    assert (REPO_ROOT / "references" / "PROFILE_PLAYBOOK.md").is_file()
    assert len(skill.splitlines()) <= 290
    assert "user-profile show --view session" in skill
    assert "references/PROFILE_PLAYBOOK.md" in skill

    # Workflow 8 canonical sources include the profile between alfred.md and
    # the revision directory.
    canonical_line = next(line for line in skill.splitlines() if "canonical sources" in line)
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

    # Steward playbook: session pairing, onboarding mode choice, cold start.
    assert "life-index steward show --view session" in steward
    assert "life-index user-profile show --view session" in steward
    assert "PROFILE_PLAYBOOK.md" in steward
    for token in ("亲密模式", "保守模式", "相处模式", "平权自选", "轻量快速模型"):
        assert token in steward, f"STEWARD_PLAYBOOK.md missing onboarding token: {token}"
    assert "life-index entity profile --id <self_entity_id> --json" in steward
    assert "冷启动" in steward
    assert "entity_graph.self_entity_id" in steward
    assert "返回里的 `self_entity_id` 供下一项使用" not in steward

    # Regression for friction 2026-12-14_1625: PROFILE_PLAYBOOK index-tree flags
    # must match the real CLI (--from/--to), never non-existent --level/--range.
    profile = _read("references/PROFILE_PLAYBOOK.md")
    assert "life-index index-tree ensure --from YYYY-MM --to YYYY-MM --json" in profile
    assert "life-index index-tree discover --from YYYY-MM --to YYYY-MM --json" in profile
    assert "life-index index-tree navigate --from YYYY-MM --to YYYY-MM --json" in profile
    assert "--level month" not in profile
    assert "discover --range" not in profile


def test_digest_and_steward_playbooks_teach_natural_day_and_no_config_reading() -> None:
    """Regression (sol audit 3): day digests use the natural calendar day.

    DIGEST_PLAYBOOK.md no longer describes a default ``04:00`` day boundary
    and its ``pending`` / ``digest_problems`` bullets match the tool's actual
    triggers; STEWARD_PLAYBOOK.md neither recommends ``digest.day_boundary``
    nor tells the agent to read ``.life-index/config.yaml`` during onboarding.
    Both delivered mirrors stay byte-identical to their canonical references.
    """
    digest_playbook = _read("references/DIGEST_PLAYBOOK.md")
    steward = _read("references/STEWARD_PLAYBOOK.md")
    artifacts = REPO_ROOT / "tools" / "_skill_artifacts" / "references"
    assert (artifacts / "DIGEST_PLAYBOOK.md").read_bytes() == digest_playbook.encode("utf-8")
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

    # Steward onboarding: no direct config-file reading, no 04:00
    # recommendation, and an explicit "no day-boundary setup needed" note.
    assert "config.yaml" not in steward
    assert ".life-index" not in steward
    assert "04:00" not in steward
    assert "自然日历日" in steward
    assert "无需设置任何 `day_boundary`" in steward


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
