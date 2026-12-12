"""
Contract tests: Agent-Native write_journal default-no-LLM behavior.

Verifies that:
1. tools._optional.llm_extract is retired from this project: the checkout no
   longer contains it and it cannot be imported through the project-owned
   ``tools`` package path (never enters sys.modules either)
2. prepare_journal_metadata with default use_llm (omitted) stays deterministic
   without importing any optional LLM module
3. prepare_journal_metadata with legacy use_llm=True still stays deterministic
4. Importing tools.lib does not trigger llm_extract import
5. VALID_TOPICS is importable from a deterministic module (not llm_extract)
"""

import importlib.util
import sys
from pathlib import Path

import pytest

import tools
from tools.write_journal.prepare import prepare_journal_metadata


class TestDefaultNoLLM:
    """prepare_journal_metadata default (use_llm omitted) must not call LLM."""

    def test_default_omitted_does_not_import_optional_llm(self):
        """When use_llm is not passed, tools._optional.llm_extract must not be imported."""
        _before = {k for k in sys.modules if "tools._optional.llm_extract" in k}
        raw = {
            "content": "测试正文",
            "title": "测试标题",
            "topic": "work",
        }
        result = prepare_journal_metadata(raw)
        _after = {k for k in sys.modules if "tools._optional.llm_extract" in k}
        new_modules = _after - _before
        assert len(new_modules) == 0, f"Default path imported optional llm_extract: {new_modules}"
        assert result["field_sources"]["title"] == "user"
        assert result["topic"] == ["work"]

    def test_optional_llm_module_is_retired(self, monkeypatch):
        """tools._optional.llm_extract must be retired from this project.

        ``tools`` is a namespace package, so its ``__path__`` can also contain
        portions from an installed copy of the package outside this checkout.
        The retirement contract is about this project, so the import probe is
        restricted to the portion owned by this checkout: there the package
        must be gone (no directory, no spec, import raises).
        """
        assert "tools._optional" not in sys.modules
        assert "tools._optional.llm_extract" not in sys.modules

        repo_root = Path(__file__).resolve().parents[2]
        project_portion = next(
            Path(p) for p in tools.__path__ if Path(p).resolve() == repo_root / "tools"
        )
        assert not (project_portion / "_optional").exists()

        monkeypatch.setattr(tools, "__path__", [str(project_portion)])
        assert importlib.util.find_spec("tools._optional") is None
        # find_spec of the full dotted name raises (it imports the missing
        # parent first), so the leaf-level proof is the import itself.
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module("tools._optional.llm_extract")

    def test_default_produces_deterministic_output(self):
        """Default and legacy use_llm=True paths stay deterministic with no optional LLM import."""
        before = {k for k in sys.modules if k.startswith("tools._optional")}
        raw = {
            "content": "这是测试内容",
            "title": "User Title",
            "topic": "life",
        }
        default_result = prepare_journal_metadata(raw)
        legacy_result = prepare_journal_metadata(raw, use_llm=True)
        after = {k for k in sys.modules if k.startswith("tools._optional")}

        assert after - before == set()
        assert default_result["field_sources"]["title"] == "user"
        assert default_result["field_sources"]["topic"] == "user"
        assert default_result["llm_status"]["state"] == "disabled"
        assert legacy_result["field_sources"]["title"] == "user"
        assert legacy_result["llm_status"]["state"] == "disabled"

    def test_legacy_use_llm_true_does_not_import_optional_llm(self):
        """Legacy use_llm=True must not trigger retired tool LLM extraction."""
        _before = {k for k in sys.modules if "tools._optional.llm_extract" in k}
        raw = {
            "content": "测试内容",
            "title": "Manual Title",
            "topic": "life",
        }
        result = prepare_journal_metadata(raw, use_llm=True)
        _after = {k for k in sys.modules if "tools._optional.llm_extract" in k}

        assert _after - _before == set()
        assert result["llm_status"]["state"] == "disabled"
        assert result["field_sources"]["title"] == "user"

    def test_default_no_llm_topic_required(self):
        """When no LLM (default), topic must be provided by user."""
        raw = {"content": "测试内容", "title": "标题"}
        with pytest.raises(ValueError, match="topic"):
            prepare_journal_metadata(raw)


class TestImportIsolation:
    """tools.lib must not import llm_extract by default."""

    def test_lib_init_no_llm_extract_import(self):
        """Importing tools.lib should not bring in llm_extract module."""
        llm_modules_before = {k for k in sys.modules if "llm_extract" in k}
        import tools.lib

        importlib.reload(tools.lib)
        llm_modules_after = {k for k in sys.modules if "llm_extract" in k}
        new_llm_modules = llm_modules_after - llm_modules_before
        assert (
            len(new_llm_modules) == 0
        ), f"tools.lib import triggered llm_extract modules: {new_llm_modules}"


class TestTopicsDeterministic:
    """VALID_TOPICS must be importable from a deterministic module."""

    def test_topics_module_importable(self):
        """tools.lib.topics must exist and export VALID_TOPICS."""
        from tools.lib.topics import VALID_TOPICS

        assert isinstance(VALID_TOPICS, set)
        assert len(VALID_TOPICS) >= 7
        expected = {"work", "learn", "health", "relation", "think", "create", "life"}
        assert expected <= VALID_TOPICS

    def test_prepare_imports_topics_from_deterministic_module(self):
        """prepare.py should import VALID_TOPICS from topics.py, not llm_extract."""
        import inspect
        import tools.write_journal.prepare as prep

        source = inspect.getsource(prep)
        assert (
            "from tools.lib.topics import" in source
        ), "prepare.py must import VALID_TOPICS from tools.lib.topics, not llm_extract"
