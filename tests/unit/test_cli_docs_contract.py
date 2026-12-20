from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _contract_files() -> tuple[str, Path, Path, str]:
    api = (REPO_ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    skill_path = REPO_ROOT / "SKILL.md"
    packaged_skill_path = REPO_ROOT / "tools" / "_skill_artifacts" / "SKILL.md"
    skill = skill_path.read_text(encoding="utf-8")
    return api, skill_path, packaged_skill_path, skill


def _read(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def _default_help_output() -> str:
    from tools import __main__ as main_cli

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        main_cli.print_usage()
    return buffer.getvalue()


def test_cli_and_skill_use_official_confirm_command() -> None:
    api, _skill_path, _packaged_skill_path, skill = _contract_files()

    assert "life-index confirm --journal" in api
    assert "life-index confirm --journal" in skill
    assert "write_journal confirm" not in skill


def test_cli_and_skill_document_literal_append_content() -> None:
    api, _skill_path, _packaged_skill_path, skill = _contract_files()
    literal_append_contract = (
        "`life-index edit --append-content` receives a literal string and does not "
        "expand `@file` arguments."
    )
    assert literal_append_contract in api
    assert literal_append_contract in skill


def test_installed_skill_requires_exact_help_instead_of_guessed_options() -> None:
    _api, _skill_path, _packaged_skill_path, skill = _contract_files()
    installed_help_contract = (
        "If an installed Skill cannot access repository docs, run the exact "
        "`life-index <command> --help` for that installed command and do not guess options."
    )
    assert installed_help_contract in skill


def test_canonical_and_packaged_skill_are_byte_identical() -> None:
    _api, skill_path, packaged_skill_path, _skill = _contract_files()
    assert skill_path.read_bytes() == packaged_skill_path.read_bytes()


def test_all_canonical_skill_sources_match_packaged_mirrors_byte_for_byte() -> None:
    """Drift guard: every delivered skill source mirrors into the wheel copy."""
    sources = sorted([REPO_ROOT / "SKILL.md", *(REPO_ROOT / "references").rglob("*.md")], key=str)
    assert len(sources) > 1
    for source in sources:
        mirror = REPO_ROOT / "tools" / "_skill_artifacts" / source.relative_to(REPO_ROOT).as_posix()
        assert (
            mirror.is_file()
        ), f"packaged mirror missing for skill source: {source.relative_to(REPO_ROOT)}"
        assert (
            mirror.read_bytes() == source.read_bytes()
        ), f"packaged mirror drifted from source: {source.relative_to(REPO_ROOT)}"


def test_skill_daily_routes_stay_visible_in_default_help_menu() -> None:
    """Drift guard: every command SKILL.md routes daily or maintenance work to
    stays in the focused default `life-index --help` menu (never hidden
    behind --help-all).
    """
    out = _default_help_output()
    daily_routes = (
        "fragment",
        "write",
        "edit",
        "brief",
        "digest",
        "steward",
        "user-profile",
        "search",
        "journal",
        "index-tree",
        "entity",
        "attachment",
        "import",
        "weather",
        "index",
        "verify",
        "backup",
        "health",
        "maintenance",
    )
    for command in daily_routes:
        assert re.search(rf"^  {re.escape(command)}\b", out, re.MULTILINE) is not None, (
            f"SKILL.md daily route {command!r} is missing from the default "
            "`life-index --help` menu"
        )


def test_docs_retire_blocking_wait_and_document_save_first() -> None:
    """Drift guard: Save-First replaced the mandatory blocking confirmation ask.

    SKILL.md and references/WEATHER_FLOW.md must no longer tell the host to
    block on a confirmation reply, and must name the Save-First contract
    fields (`confirmation.persisted` / `auto_filled_fields` /
    `pending_approval_candidates`).
    """
    skill = _read("SKILL.md")
    weather = _read("references/WEATHER_FLOW.md")
    for text in (skill, weather):
        for banned in (
            '等待用户"是否正确？"',
            "等待用户“是否正确？”",
            "第三层：写入后确认（强制）",
            "必须展示并等待用户回复",
            "地点和天气是否正确？",
        ):
            assert banned not in text, f"legacy blocking-wait wording survives: {banned!r}"
        for marker in (
            "Save-First",
            "`confirmation.persisted: true`",
            "auto_filled_fields",
            "pending_approval_candidates",
        ):
            assert marker in text, f"Save-First contract marker missing: {marker!r}"
    # Silence never approves candidate links in either doc.
    for text in (skill, weather):
        assert "沉默绝不视为同意" in text


def test_docs_document_entry_kind_as_content_discriminator() -> None:
    """Drift guard: `entry_kind`, not legacy filename `kind`, is taught as the
    authoritative fragment-vs-journal discriminator.
    """
    skill = _read("SKILL.md")
    fragment = _read("references/FRAGMENT_PLAYBOOK.md")
    api = _read("docs/API.md")

    for text in (skill, fragment, api):
        assert "entry_kind" in text
    assert '`entry_kind == "fragment"`' in skill
    assert '`entry_kind == "journal"`' in skill
    assert '`entry_kind == "fragment"`' in fragment
    # The misleading legacy guidance is gone.
    assert "`kind` 由文件名决定" not in skill
