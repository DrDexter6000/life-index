"""Health cold-start reports a missing PyYAML instead of crashing on import.

``python -m tools health --json`` is the first command an owner runs, so it
must survive an environment without PyYAML: the ``pyyaml`` check exists
exactly to diagnose that dependency, and the config layer
(``tools.lib.config`` / ``search_config`` / ``yaml_utils`` / ``frontmatter``)
therefore imports ``yaml`` lazily instead of at module top level. This test
blocks ``yaml`` in a fresh subprocess and asserts the canonical health
envelope still comes out, with the structured pyyaml diagnostic.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# The blocker raises the exact message a real missing PyYAML produces, so the
# "did not crash" assertion below directly falsifies the failure it guards
# against.
SUBPROCESS_SCRIPT = """
import sys

sys.argv = ["life-index", "health", "--json"]

from tools.__main__ import main

main()
"""


def _blocked_yaml_env(tmp_path: Path, data_dir: Path) -> dict[str, str]:
    blocker = tmp_path / "blocked-yaml"
    blocker.mkdir()
    (blocker / "sitecustomize.py").write_text(
        """
import builtins

_original_import = builtins.__import__


def _block_yaml(name, globals=None, locals=None, fromlist=(), level=0):
    if name == "yaml" or name.startswith("yaml."):
        raise ModuleNotFoundError("No module named 'yaml'")
    return _original_import(name, globals, locals, fromlist, level)


builtins.__import__ = _block_yaml
""".strip(),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(blocker), str(REPO_ROOT), env.get("PYTHONPATH", "")])
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["LIFE_INDEX_NO_NET"] = "1"
    # Belt and braces: refuse to run against the real user data directory.
    env["LIFE_INDEX_VALIDATION_MODE"] = "1"
    return env


def test_health_json_reports_missing_pyyaml_instead_of_crashing(tmp_path: Path) -> None:
    data_dir = tmp_path / "Life-Index"
    result = subprocess.run(
        [sys.executable, "-c", SUBPROCESS_SCRIPT],
        cwd=REPO_ROOT,
        env=_blocked_yaml_env(tmp_path, data_dir),
        capture_output=True,
        text=True,
        timeout=45,
        encoding="utf-8",
    )

    assert "No module named 'yaml'" not in result.stderr
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["success"] is True
    checks = {check["name"]: check for check in payload["data"]["checks"]}
    pyyaml = checks["pyyaml"]
    assert pyyaml["status"] == "error"
    assert "pyyaml is not installed" in (pyyaml.get("issue") or "")
