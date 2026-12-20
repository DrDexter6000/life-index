"""Unit tests for the local gate (scripts/gate.py).

Subprocess execution is replaced by a recorder: every external command the
gate spawns (git, the static checks, pytest, wsl.exe, gh) goes through the
``run_process`` seam, which these tests swap for a scripted recorder. No
real subprocess, no real data directory, no real WSL is touched. The tests
are platform-independent (C6): native-leg assertions work on Windows and
Linux, Windows-only cases are explicitly marked, and one test pins that
``--no-linux`` is refused elsewhere.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE_PATH = REPO_ROOT / "scripts" / "gate.py"

HEAD_SHA = "a" * 40
MAIN_SHA = "b" * 40
C_OLD = "1" * 40  # the older of the two outgoing commits
FEATURE_SHA = "d" * 40
TAG_SHA = "e" * 40
REMOTE_SHA = "f" * 40
ZERO_SHA = "0" * 40

EXPORT_PYPROJECT = (
    "[project]\n"
    'name = "life-index"\n'
    'version = "9.9.9"\n'
    'dependencies = ["pyyaml>=6.0"]\n'
    "\n"
    "[project.optional-dependencies]\n"
    'dev = ["pytest>=7.4.0"]\n'
)

STATIC_KEYS = [
    "static:black",
    "static:flake8",
    "static:mypy",
    "static:bandit",
    "static:doc-sync",
    "static:l2-no-llm",
    "static:public-diff-names",
    "static:public-surface-allowlist",
    "static:skill-mirror",
]

# The pinned argv of every non-scan static check: what would be executed,
# not the label it runs under.
PINNED_STATIC_ARGV = {
    "static:black": ("-m", "black", "--check", "--diff", "tools/"),
    "static:flake8": (
        "-m",
        "flake8",
        "tools/",
        "--count",
        "--max-complexity=40",
        "--max-line-length=100",
        "--show-source",
        "--statistics",
    ),
    "static:mypy": ("-m", "mypy", "tools/", "--ignore-missing-imports"),
    "static:bandit": ("-m", "bandit", "-r", "tools/", "-ll", "-c", "pyproject.toml"),
    "static:doc-sync": (".github/scripts/check_doc_sync.py",),
    "static:l2-no-llm": (".github/scripts/check_l2_no_llm.py",),
    "static:skill-mirror": ("scripts/sync_skill_artifacts.py", "--check"),
}

HOOK_STDIN_MAIN = f"refs/heads/main {HEAD_SHA} refs/heads/main {REMOTE_SHA}\n"


def native_platform() -> str:
    return "windows" if os.name == "nt" else "native"


def raw_diff_entry(
    path: str,
    *,
    old_mode: str = "100644",
    new_mode: str = "100644",
    status: str = "M",
    old_oid: str | None = None,
    new_oid: str | None = None,
) -> str:
    """One ``git diff-tree --raw -z`` entry for the mocked recorder."""
    if old_oid is None:
        old_oid = ZERO_SHA if old_mode == "000000" else "1" * 40
    if new_oid is None:
        new_oid = ZERO_SHA if new_mode == "000000" else "2" * 40
    return f":{old_mode} {new_mode} {old_oid} {new_oid} {status}\x00{path}\x00"


def _full_native_run(gate):
    """A full run whose only test leg is the native one (platform-independent)."""
    if os.name == "nt":
        return run_gate(gate, "--no-linux")
    return gate.module.main(["--head", "HEAD"])


# ── The recorder: subprocess execution replaced ─────────────────────────────


@dataclass
class RecordedCall:
    argv: tuple[str, ...]
    cwd: str | None
    env: dict[str, str] | None


@dataclass
class GateRecorder:
    gate: object
    calls: list[RecordedCall] = field(default_factory=list)
    shas: dict[str, str] = field(
        default_factory=lambda: {"HEAD": HEAD_SHA, "origin/main": MAIN_SHA}
    )
    rev_lists: dict[str, list[str]] = field(default_factory=lambda: {None: [C_OLD, HEAD_SHA]})
    parents: dict[str, str] = field(default_factory=lambda: {C_OLD: MAIN_SHA, HEAD_SHA: C_OLD})
    ancestor_ok: bool = True
    rev_list_error: bool = False
    diff_tree_outputs: dict[str, str] = field(default_factory=dict)
    diff_tree_errors: set[str] = field(default_factory=set)
    status_output: str = ""
    fail_black: bool = False
    interrupt_on_black: bool = False
    pytest_rc: int = 0
    junit: dict[str, int] = field(
        default_factory=lambda: {"tests": 3, "errors": 0, "failures": 0, "skipped": 0}
    )
    wsl_missing_venv: bool = False
    wsl_wrong_python: str | None = None
    wsl_recorded_hash: str | None = None  # None: answer with the hash the gate expects
    wsl_probe_rc: int = 0
    wsl_probe_stderr: str = ""
    linux_rc: int = 0
    linux_tripwire: str = "unchanged (files=7:abc123)"
    linux_result: dict[str, int] | None = None
    gh_output: str = ""
    gh_rc: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _export_dir: Path | None = None

    # -- recording ---------------------------------------------------------

    def __call__(self, argv, *, cwd=None, env=None, timeout=None, capture=True):  # noqa: ARG002
        argv = tuple(str(part) for part in argv)
        with self._lock:
            self.calls.append(RecordedCall(argv, None if cwd is None else str(cwd), env))
        return self._dispatch(argv)

    def with_argv(self, *fragments: str) -> list[RecordedCall]:
        wanted = [tuple(fragment.split()) for fragment in fragments]
        return [
            call
            for call in self.calls
            if any(all(part in call.argv for part in frag) for frag in wanted)
        ]

    # -- scripted answers ----------------------------------------------------

    def _dispatch(self, argv):
        gate = self.gate
        if argv[0] == "git":
            return self._git(argv)
        if argv[0] == "gh":
            return gate.ProcResult(self.gh_rc, self.gh_output)
        if argv[0] == "wsl.exe":
            return self._wsl(argv[2:])
        if self.interrupt_on_black and "-m" in argv and "black" in argv:
            raise KeyboardInterrupt
        if self.fail_black and "-m" in argv and "black" in argv:
            return gate.ProcResult(1, "", "would reformat tools/example.py")
        if "-m" in argv and "pytest" in argv:
            return self._pytest(argv)
        return gate.ProcResult(0)

    def _git(self, argv):
        gate = self.gate
        if argv[1] == "rev-parse":
            if "--verify" in argv:
                ref = argv[-1].removesuffix("^{commit}")
                if ref.endswith("^"):
                    parent = self.parents.get(ref[:-1])
                    if parent is None:
                        return gate.ProcResult(1)  # root commit: no first parent
                    return gate.ProcResult(0, parent + "\n")
                sha = self._resolve_ref(ref)
                if sha is None:
                    return gate.ProcResult(1)
                return gate.ProcResult(0, sha + "\n")
            if "--git-path" in argv:
                return gate.ProcResult(0, ".git/hooks\n")
            if "--git-common-dir" in argv:
                return gate.ProcResult(0, "D:/fake/repo/.git\n")
            return gate.ProcResult(0)
        if argv[1] == "rev-list":
            if self.rev_list_error:
                return gate.ProcResult(1, "", "fatal: bad revision")
            head = argv[3]  # after "rev-list --reverse"
            commits = self.rev_lists.get(head, self.rev_lists.get(None, []))
            return gate.ProcResult(0, "".join(commit + "\n" for commit in commits))
        if argv[1] == "merge-base" and "--is-ancestor" in argv:
            return gate.ProcResult(0 if self.ancestor_ok else 1)
        if argv[1] == "diff-tree":
            commit = argv[-1]
            if commit in self.diff_tree_errors:
                return gate.ProcResult(128, "", "fatal: bad object")
            return gate.ProcResult(0, self.diff_tree_outputs.get(commit, ""))
        if argv[1] == "status":
            return gate.ProcResult(0, self.status_output)
        if argv[1] == "worktree" and argv[2] == "add":
            export = Path(argv[4])
            export.mkdir(parents=True, exist_ok=True)
            (export / "pyproject.toml").write_text(EXPORT_PYPROJECT, encoding="utf-8")
            self._export_dir = export
            return gate.ProcResult(0)
        return gate.ProcResult(0)

    def _resolve_ref(self, ref):
        if ref in self.shas:
            return self.shas[ref]
        if re.fullmatch(r"[0-9a-f]{40}", ref):
            return ref
        return None

    def _pytest(self, argv):
        gate = self.gate
        junit_path = next(
            part.removeprefix("--junitxml=") for part in argv if part.startswith("--junitxml=")
        )
        counts = self.junit
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            "<testsuites>"
            f'<testsuite name="tests" tests="{counts["tests"]}" '
            f'errors="{counts["errors"]}" failures="{counts["failures"]}" '
            f'skipped="{counts["skipped"]}" time="1">'
            "</testsuite></testsuites>"
        )
        Path(junit_path).write_text(body, encoding="utf-8")
        return gate.ProcResult(self.pytest_rc, "3 passed in 0.1s\n")

    def _wsl(self, args):
        gate = self.gate
        if args[0] == "wslpath":
            return gate.ProcResult(0, "/mnt/c/fake/repo/.git\n")
        script = args[2]
        if "mktemp" in script:  # the Linux leg run script
            counts = self.linux_result or {
                "tests": 5,
                "errors": 0,
                "failures": 0,
                "skipped": 0,
                "passed": 5,
            }
            payload = dict(counts)
            payload.setdefault("passed", payload["tests"])
            stdout = (
                "GATE-LEG-PYTHON Python 3.11.9\n"
                + gate.TRIPWIRE_PREFIX
                + self.linux_tripwire
                + "\n"
                + gate.RESULT_PREFIX
                + json.dumps(payload)
                + "\n"
            )
            return gate.ProcResult(self.linux_rc, stdout)
        # the environment probe
        if self.wsl_probe_rc != 0:
            return gate.ProcResult(self.wsl_probe_rc, "", self.wsl_probe_stderr)
        if self.wsl_missing_venv:
            return gate.ProcResult(0, "MISSING-VENV\n")
        if self.wsl_wrong_python:
            return gate.ProcResult(0, f"WRONG-PYTHON {self.wsl_wrong_python}\n")
        recorded = self.wsl_recorded_hash
        if recorded is None and self._export_dir is not None:
            recorded = self.gate.dependency_hash(self._export_dir / "pyproject.toml")
        return gate.ProcResult(0, (recorded or "") + "\n")


@pytest.fixture
def gate(tmp_path, monkeypatch):
    """The gate module with subprocess execution replaced by the recorder."""
    spec = importlib.util.spec_from_file_location("life_index_gate_under_test", GATE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations via sys.modules
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "REPORT_DIR", tmp_path / "reports")
    recorder = GateRecorder(gate=module)
    real_run_process = module.run_process
    monkeypatch.setattr(module, "run_process", recorder)
    return SimpleNamespace(module=module, rec=recorder, tmp=tmp_path, real_run=real_run_process)


def run_gate(gate, *extra):
    return gate.module.main(["--base", MAIN_SHA, "--head", HEAD_SHA, *extra])


def latest_report(gate):
    reports = sorted((gate.tmp / "reports").glob("*.json"))
    assert reports, "no verdict JSON was written"
    return json.loads(reports[-1].read_text(encoding="utf-8"))


def run_stage(gate, key, report=None):
    report = report or latest_report(gate)
    stages = {stage["key"]: stage for stage in report["stages"]}
    return stages[key]


def feed_stdin(monkeypatch, text):
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


def _expected_hash(gate):
    export = gate.tmp / "export"
    export.mkdir()
    (export / "pyproject.toml").write_text(EXPORT_PYPROJECT, encoding="utf-8")
    gate.rec._export_dir = export
    expected = gate.module.dependency_hash(export / "pyproject.toml")
    assert expected is not None
    return expected


# ── The inventory: pinned on what would be executed ─────────────────────────


def test_static_inventory_argv_is_pinned(gate):
    checks = gate.module.static_checks(())
    assert [check.key for check in checks] == STATIC_KEYS
    by_key = {check.key: check.argv for check in checks}
    for key, pinned in PINNED_STATIC_ARGV.items():
        assert by_key[key][0] == sys.executable, key
        assert by_key[key][1:] == pinned, key
    # The scans are per-commit markers; their real argv is pinned below.
    assert by_key["static:public-diff-names"][1] == ".github/scripts/check_public_diff_names.py"
    assert by_key["static:public-surface-allowlist"][1] == (
        ".github/scripts/check_public_surface_allowlist.py"
    )
    sentinel = gate.module.sentinel_check()
    assert sentinel.argv == (sys.executable, ".github/scripts/run_public_core_assertions.py")


def test_scan_argv_pins_first_parent_and_commit(gate):
    argv = gate.module.scan_check("check_public_diff_names.py", HEAD_SHA, C_OLD)
    assert argv == [
        sys.executable,
        ".github/scripts/check_public_diff_names.py",
        "--base",
        C_OLD,
        "--head",
        HEAD_SHA,
    ]


def test_list_prints_the_full_inventory_in_order(gate, capsys):
    assert gate.module.main(["--list"]) == 0
    out = capsys.readouterr().out
    keys = ["preflight", "export", *STATIC_KEYS, "sentinel", f"tests:{native_platform()}"]
    if os.name == "nt":
        keys += ["tests:linux"]
    keys += ["verdict"]
    positions = [out.find(key) for key in keys]
    assert all(position != -1 for position in positions), out
    assert positions == sorted(positions), out


def test_fast_list_omits_the_test_legs(gate, capsys):
    gate.module.main(["--fast", "--list"])
    out = capsys.readouterr().out
    assert "static:black" in out
    assert "sentinel" not in out
    assert "tests:" not in out


# ── The checks run on the committed candidate, with per-commit scans (C2) ───


def test_checks_run_in_the_exported_worktree(gate):
    assert run_gate(gate, "--fast") == 0
    add_calls = gate.rec.with_argv("worktree add --detach")
    assert len(add_calls) == 1
    export_dir = Path(add_calls[0].argv[4])
    assert add_calls[0].argv[5] == HEAD_SHA
    assert export_dir != gate.module.REPO_ROOT
    static_calls = gate.rec.with_argv("black --check", "flake8", "mypy", "bandit")
    assert static_calls
    assert all(Path(call.cwd) == export_dir for call in static_calls)


def test_scans_run_once_per_outgoing_commit_with_first_parent_bases(gate):
    assert run_gate(gate, "--fast") == 0
    for script in (
        ".github/scripts/check_public_diff_names.py",
        ".github/scripts/check_public_surface_allowlist.py",
    ):
        calls = gate.rec.with_argv(script)
        assert len(calls) == 2, script  # one per outgoing commit
        bases = [call.argv[call.argv.index("--base") + 1] for call in calls]
        heads = [call.argv[call.argv.index("--head") + 1] for call in calls]
        assert heads == [C_OLD, HEAD_SHA]  # oldest first
        assert bases == [MAIN_SHA, C_OLD]  # each commit's first parent
    assert "2 commits scanned" in run_stage(gate, "static:public-diff-names")["detail"]


def test_root_commit_is_scanned_against_the_empty_tree(gate):
    gate.rec.rev_lists[None] = [HEAD_SHA]
    gate.rec.parents.pop(HEAD_SHA)  # HEAD_SHA is now a root commit
    assert run_gate(gate, "--fast") == 0
    call = gate.rec.with_argv(".github/scripts/check_public_diff_names.py")[0]
    assert call.argv[call.argv.index("--base") + 1] == gate.module.EMPTY_TREE_SHA


def test_hook_records_scan_the_commits_the_push_adds(gate, monkeypatch):
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin", "https://example/repo.git"]) == 0
    rev_list = gate.rec.with_argv("rev-list --reverse")[0]
    assert rev_list.argv[3] == HEAD_SHA
    assert rev_list.argv[-1] == REMOTE_SHA  # --not <remote sha>


def test_new_remote_ref_scans_against_the_remote_tracking_refs(gate, monkeypatch):
    feed_stdin(
        monkeypatch,
        f"refs/heads/feature {FEATURE_SHA} refs/heads/feature {ZERO_SHA}\n",
    )
    assert gate.module.main(["--from-hook", "upstream"]) == 0
    rev_list = gate.rec.with_argv("rev-list --reverse")[0]
    assert rev_list.argv[-1] == "--remotes=upstream"


def test_manual_run_scans_against_origin_main(gate):
    assert gate.module.main(["--fast", "--head", "HEAD"]) == 0
    rev_list = gate.rec.with_argv("rev-list --reverse")[0]
    assert rev_list.argv[-1] == MAIN_SHA


def test_empty_outgoing_list_is_a_failure(gate, capsys):
    gate.rec.rev_lists[None] = []
    assert run_gate(gate, "--fast") == 1
    assert "--base" in capsys.readouterr().out
    assert run_stage(gate, "preflight")["status"] == "fail"


def test_base_must_be_an_ancestor(gate, capsys):
    gate.rec.ancestor_ok = False
    assert run_gate(gate, "--fast") == 1
    assert "not an ancestor" in capsys.readouterr().out


def test_static_stage_stops_at_the_first_failure(gate):
    gate.rec.fail_black = True
    assert run_gate(gate, "--fast") == 1
    assert gate.rec.with_argv("black --check")
    assert not gate.rec.with_argv("flake8")  # never reached
    assert not gate.rec.with_argv("pytest")


# ── F1: Git's own environment never reaches candidate code ──────────────────


def test_gates_own_git_calls_keep_the_callers_environment(gate, monkeypatch):
    """The git() seam addresses the pushing repository on purpose: its calls
    run without a stripped environment, while candidate code gets the
    sanitized one."""
    for name, value in HOSTILE_VARS.items():
        monkeypatch.setenv(name, value)
    assert run_gate(gate, "--fast") == 0
    for fragment in ("rev-list --reverse", "worktree add --detach", "worktree remove"):
        calls = gate.rec.with_argv(fragment)
        assert calls, fragment
        assert all(call.env is None for call in calls), fragment


# ── F2: the per-commit scans run the candidate's scripts and allowlist ──────


def test_scans_run_inside_the_exported_candidate(gate):
    """cwd must be the export, so the scripts and the public-surface
    allowlist they load come from the candidate, not the working tree."""
    assert run_gate(gate, "--fast") == 0
    export_dir = Path(gate.rec.with_argv("worktree add --detach")[0].argv[4])
    scans = gate.rec.with_argv(
        ".github/scripts/check_public_diff_names.py",
        ".github/scripts/check_public_surface_allowlist.py",
    )
    assert len(scans) == 4  # two scripts x two outgoing commits
    assert all(Path(call.cwd) == export_dir for call in scans)
    assert all(Path(call.cwd) != gate.module.REPO_ROOT for call in scans)


# ── F3: a ref that publishes no new commit must not block the push ──────────


def test_hook_tag_on_a_published_commit_is_allowed_without_a_gate_run(gate, monkeypatch, capsys):
    gate.rec.rev_lists[TAG_SHA] = []  # the tag points at an already-published commit
    feed_stdin(monkeypatch, f"refs/tags/v1 {TAG_SHA} refs/tags/v1 {ZERO_SHA}\n")
    assert gate.module.main(["--from-hook", "origin"]) == 0
    out = capsys.readouterr().out
    assert "publish no new commit; allowing without a gate run" in out
    assert not gate.rec.with_argv("worktree add --detach")


def test_hook_new_branch_at_a_published_commit_is_allowed_without_a_gate_run(
    gate, monkeypatch, capsys
):
    gate.rec.rev_lists[FEATURE_SHA] = []
    feed_stdin(monkeypatch, f"refs/heads/release {FEATURE_SHA} refs/heads/release {ZERO_SHA}\n")
    assert gate.module.main(["--from-hook", "origin"]) == 0
    out = capsys.readouterr().out
    assert "publish no new commit; allowing without a gate run" in out
    assert not gate.rec.with_argv("worktree add --detach")


def test_hook_tag_with_a_new_commit_still_gets_the_fast_gate(gate, monkeypatch):
    gate.rec.rev_lists[TAG_SHA] = [TAG_SHA]
    feed_stdin(monkeypatch, f"refs/tags/v2 {TAG_SHA} refs/tags/v2 {ZERO_SHA}\n")
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert gate.rec.with_argv("worktree add --detach")  # the gate really ran
    assert latest_report(gate)["mode"] == "fast"


def test_hook_main_with_no_new_commits_runs_the_full_gate(gate, monkeypatch, capsys):
    gate.rec.rev_lists[HEAD_SHA] = []  # main publishes nothing new
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert gate.rec.with_argv("worktree add --detach")
    report = latest_report(gate)
    assert report["mode"] == "full"
    assert report["outgoing_commits"] == []
    assert report["complete"] is True
    assert "0 commits scanned (nothing new is published)" in capsys.readouterr().out


def test_rev_list_failure_is_an_error_that_names_the_fix(gate, monkeypatch, capsys):
    gate.rec.rev_list_error = True
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 1
    assert "fetch the remote first" in capsys.readouterr().out

    gate.rec.calls.clear()
    assert run_gate(gate, "--fast") == 1  # a manual run fails the same way
    assert "fetch the remote first" in capsys.readouterr().out


# ── Push records and hook mode (C1) ─────────────────────────────────────────


def test_parse_push_records_from_real_stdin_text(gate):
    text = (
        f"refs/heads/feature {FEATURE_SHA} refs/heads/feature {REMOTE_SHA}\n"
        f"refs/heads/main {HEAD_SHA} refs/heads/main {REMOTE_SHA}\n"
        f"refs/tags/v1 {TAG_SHA} refs/tags/v1 {ZERO_SHA}\n"
        f"refs/heads/gone {ZERO_SHA} refs/heads/gone {REMOTE_SHA}\n"
        "\n"
    )
    records = gate.module.parse_push_records(text)
    assert len(records) == 4
    assert records[0].local_sha == FEATURE_SHA
    assert records[3].is_deletion is True
    assert records[2].is_new_remote_ref is True
    with pytest.raises(ValueError):
        gate.module.parse_push_records("this is not a record\n")


def test_hook_with_one_main_record_runs_the_full_gate(gate, monkeypatch):
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin", "https://example/repo.git"]) == 0
    assert gate.rec.with_argv("pytest")
    assert gate.rec.with_argv(".github/scripts/run_public_core_assertions.py")
    assert latest_report(gate)["mode"] == "full"


def test_hook_feature_then_main_gates_each_candidate_at_its_mode(gate, monkeypatch):
    gate.rec.rev_lists[FEATURE_SHA] = [FEATURE_SHA]
    feed_stdin(
        monkeypatch,
        f"refs/heads/feature {FEATURE_SHA} refs/heads/feature {REMOTE_SHA}\n"
        f"refs/heads/main {HEAD_SHA} refs/heads/main {REMOTE_SHA}\n",
    )
    assert gate.module.main(["--from-hook", "origin"]) == 0
    adds = gate.rec.with_argv("worktree add --detach")
    assert sorted(call.argv[5] for call in adds) == sorted([FEATURE_SHA, HEAD_SHA])
    # The feature candidate ran fast (no tests); the main candidate ran full.
    pytest_calls = gate.rec.with_argv("pytest")
    assert len(pytest_calls) == 1
    reports = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((gate.tmp / "reports").glob("*.json"))
    ]
    modes = {report["candidate_sha"]: report["mode"] for report in reports}
    assert modes == {FEATURE_SHA: "fast", HEAD_SHA: "full"}


def test_hook_tag_then_main_gates_main_in_full_mode(gate, monkeypatch):
    gate.rec.rev_lists[TAG_SHA] = [TAG_SHA]
    feed_stdin(
        monkeypatch,
        f"refs/tags/v1 {TAG_SHA} refs/tags/v1 {ZERO_SHA}\n"
        f"refs/heads/main {HEAD_SHA} refs/heads/main {REMOTE_SHA}\n",
    )
    assert gate.module.main(["--from-hook", "origin"]) == 0
    reports = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((gate.tmp / "reports").glob("*.json"))
    ]
    modes = {report["candidate_sha"]: report["mode"] for report in reports}
    assert modes == {TAG_SHA: "fast", HEAD_SHA: "full"}


def test_hook_blocks_the_push_when_any_candidate_fails(gate, monkeypatch):
    gate.rec.fail_black = True
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 1


def test_hook_deletion_records_are_ignored(gate, monkeypatch, capsys):
    feed_stdin(monkeypatch, f"refs/heads/gone {ZERO_SHA} refs/heads/gone {REMOTE_SHA}\n")
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert "nothing to push" in capsys.readouterr().out
    assert not gate.rec.with_argv("worktree add --detach")


def test_hook_with_no_records_allows_the_push(gate, monkeypatch, capsys):
    feed_stdin(monkeypatch, "")
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert "nothing to push" in capsys.readouterr().out


def test_hook_mode_ignores_pre_commit_variables_and_range_args(gate, monkeypatch, capsys):
    monkeypatch.setenv("PRE_COMMIT_FROM_REF", "f" * 41)  # garbage on purpose
    monkeypatch.setenv("PRE_COMMIT_TO_REF", "e" * 41)
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 0
    rev_list = gate.rec.with_argv("rev-list --reverse")[0]
    assert rev_list.argv[-1] == REMOTE_SHA  # the record's remote sha, not the env

    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin", "--base", MAIN_SHA]) == 2
    assert "do not pass --base" in capsys.readouterr().out


# ── The hook file itself (C1) ───────────────────────────────────────────────


def test_hook_template_delegates_stdin_to_the_gate(gate):
    template = gate.module.HOOK_TEMPLATE
    assert template.startswith("#!/bin/sh\n")
    assert "git rev-parse --show-toplevel" in template
    assert 'exec python "$toplevel/scripts/gate.py" --from-hook "$@"' in template


def test_install_hook_writes_the_template_and_check_hook_compares_content(
    gate, tmp_path, monkeypatch
):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    monkeypatch.setattr(gate.module, "hooks_dir", lambda: hooks)
    hook = hooks / "pre-push"

    assert gate.module.main(["--install-hook"]) == 0
    assert hook.read_text(encoding="utf-8") == gate.module.HOOK_TEMPLATE
    assert gate.module.main(["--check-hook"]) == 0

    hook.write_text("#!/bin/sh\nsome other hook\n", encoding="utf-8")
    assert gate.module.main(["--check-hook"]) == 1  # content must match exactly
    assert gate.module.main(["--install-hook"]) == 2  # refuses a foreign hook
    assert gate.module.main(["--install-hook", "--force"]) == 0
    assert gate.module.main(["--check-hook"]) == 0


def test_preflight_warns_when_the_gate_hook_is_not_installed(gate, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gate.module, "hooks_dir", lambda: tmp_path / "absent")
    assert run_gate(gate, "--fast") == 0  # a warning, never a failure
    assert "pre-push hook is not installed" in capsys.readouterr().out


def test_pre_commit_config_owns_no_push_gate():
    """pre-commit must not run the push gate: it collapses a multi-ref push."""
    import yaml

    config_text = (REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    config = yaml.safe_load(config_text)
    assert "default_install_hook_types" not in config
    entries = [
        str(hook.get("entry", "")) for repo in config["repos"] for hook in repo.get("hooks", [])
    ]
    assert not any("gate.py" in entry for entry in entries)
    assert "scripts/gate.py --install-hook" in config_text  # points at the native hook


# ── One sanitized environment for everything that runs code (C3) ────────────


HOSTILE_VARS = {
    "LIFE_INDEX_EVAL_DATA_DIR": "C:/somewhere/else",
    "PYTHONPATH": "C:/uncommitted/package",
    "PYTHONHOME": "C:/wrong/home",
    "PYTEST_ADDOPTS": "-p no:cacheprovider --basetemp=C:/hostile",
    "COVERAGE_RCFILE": "C:/no-threshold.ini",
    "COV_CORE_CONFIG": "x",
    "PIP_INDEX_URL": "http://hostile/simple",
    "PRE_COMMIT_FROM_REF": "f" * 40,
    "VIRTUAL_ENV": "C:/hostile/venv",
    # Git exports these to the pre-push hook (F1); candidate code must
    # never inherit them, or a test's `git init` acts on the wrong repo.
    "GIT_DIR": "C:/real/repo/.git/worktrees/pushing",
    "GIT_WORK_TREE": "C:/real/repo",
    "GIT_INDEX_FILE": "C:/real/repo/.git/index",
    "GIT_PREFIX": "sub/dir/",
}


def _hostile_environment(monkeypatch):
    for name, value in HOSTILE_VARS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("APPDATA", "C:/keep/appdata")


def test_sanitized_env_drops_every_dangerous_variable(gate, monkeypatch):
    _hostile_environment(monkeypatch)
    env = gate.module.sanitized_env(
        gate.tmp / "home", gate.tmp / "data", Path("C:/export/candidate")
    )
    for name in HOSTILE_VARS:
        if name == "PYTHONPATH":
            continue  # re-forced to the candidate below, not dropped
        assert name not in env, name
    assert env["APPDATA"] == "C:/keep/appdata"  # untouched, per contract


def test_sanitized_env_forces_home_data_and_candidate(gate, monkeypatch):
    _hostile_environment(monkeypatch)
    env = gate.module.sanitized_env(
        gate.tmp / "home",
        gate.tmp / "data",
        Path("C:/export/candidate"),
        coverage_file=Path("C:/run/.coverage"),
    )
    assert env["HOME"] == str(gate.tmp / "home")
    assert env["USERPROFILE"] == str(gate.tmp / "home")
    assert env["LIFE_INDEX_DATA_DIR"] == str(gate.tmp / "data")
    assert env["LIFE_INDEX_NO_NET"] == "1"  # tests never hit Open-Meteo or GitHub
    assert Path(env["PYTHONPATH"]) == Path("C:/export/candidate")
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["LIFE_INDEX_INDEX_FTS_ONLY"] == "1"
    assert Path(env["COVERAGE_FILE"]) == Path("C:/run/.coverage")  # set where relevant


def test_static_checks_and_sentinel_run_in_the_sanitized_environment(gate, monkeypatch):
    _hostile_environment(monkeypatch)
    assert _full_native_run(gate) == 0
    for fragment in ("black --check", ".github/scripts/run_public_core_assertions.py"):
        call = gate.rec.with_argv(fragment)[0]
        assert call.env is not None, fragment
        for name in HOSTILE_VARS:
            if name == "PYTHONPATH":
                continue  # forced to the exported candidate, not dropped
            assert name not in call.env, (fragment, name)


def test_native_leg_runs_in_the_sanitized_environment(gate, monkeypatch):
    _hostile_environment(monkeypatch)
    hostile_data = str(gate.tmp / "hostile-real-data")
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", hostile_data)  # re-forced, not kept
    assert _full_native_run(gate) == 0
    pytest_call = gate.rec.with_argv("pytest")[0]
    env = pytest_call.env
    for name in HOSTILE_VARS:
        if name == "PYTHONPATH":
            continue  # re-forced to the exported candidate below
        assert name not in env, name
    add_call = gate.rec.with_argv("worktree add --detach")[0]
    assert env["PYTHONPATH"] == add_call.argv[4]  # the exported candidate
    assert env["LIFE_INDEX_DATA_DIR"] != hostile_data
    assert Path(env["LIFE_INDEX_DATA_DIR"]).name == "data"
    assert env["COVERAGE_FILE"].endswith(".coverage")


def test_native_leg_isolates_a_throwaway_home(gate, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(gate.tmp / "real-home"))
    monkeypatch.setenv("HOME", str(gate.tmp / "real-home"))
    assert _full_native_run(gate) == 0
    env = gate.rec.with_argv("pytest")[0].env
    assert env["HOME"] != str(gate.tmp / "real-home")
    assert env["USERPROFILE"] != str(gate.tmp / "real-home")


def test_linux_leg_test_process_cannot_reach_the_real_home(gate):
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git")
    pytest_line = next(line for line in script.splitlines() if " -m pytest tests " in line)

    assert pytest_line.startswith("env -i ")  # nothing inherited from the caller
    assert 'HOME="$TMP/home"' in pytest_line
    assert 'LIFE_INDEX_DATA_DIR="$TMP/data"' in pytest_line
    assert "LIFE_INDEX_NO_NET=1" in pytest_line
    assert "PYTHONUTF8=1" in pytest_line
    assert "LIFE_INDEX_INDEX_FTS_ONLY=1" in pytest_line
    assert 'PYTHONPATH="$TMP/repo"' in pytest_line  # the clone, not a shared install
    assert "timeout --kill-after=30 " in pytest_line
    assert 'mkdir -p "$TMP/home" "$TMP/data" "$TMP/basetemp"' in script


def test_linux_leg_changes_into_the_clone_before_running_pytest(gate):
    """The Linux leg runs pytest from inside the clone it just created.

    wsl.exe --exec starts in the Windows caller's directory translated to
    /mnt/c/..., so without the cd the relative ``tests`` argument and
    ``python -m``'s sys.path[0] resolve against the live working tree of the
    checkout the gate was started from — and the clone is never used."""
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git")
    checkout_pos = script.index("--detach")
    cd_pos = script.index('cd "$TMP/repo"')
    pytest_pos = script.index('"$VENV/bin/python" -m pytest tests')

    assert checkout_pos < cd_pos < pytest_pos
    # Exactly one cd, before pytest and never undone: the pytest line's
    # working directory is the clone, not inherited from the wsl.exe caller.
    assert script.count('cd "$TMP/repo"') == 1


def test_linux_leg_writes_no_bytecode_outside_its_temp_dir(gate):
    """The leg's pytest must not leave ``__pycache__`` behind: bytecode
    writing is disabled, so nothing escapes outside $TMP (which the trap
    removes), not even into a clone were the cd ever lost again."""
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git")
    pytest_line = next(line for line in script.splitlines() if " -m pytest tests " in line)

    assert "PYTHONDONTWRITEBYTECODE=1" in pytest_line


def test_linux_leg_never_mutates_the_shared_environment(gate):
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git")
    assert "pip install" not in script  # no per-run install into the cached venv
    assert "pip uninstall" not in script


def test_setup_linux_installs_dependencies_and_leaves_the_project_uninstalled(gate):
    source = GATE_PATH.read_text(encoding="utf-8")
    assert '"${PIP[@]}" -e "$SRC/repo[dev]"' in source  # dependencies via the project
    assert "pip uninstall --yes life-index" in source  # the project itself removed
    assert "bandit" in source  # the gate's own required tool is installed


def test_linux_leg_paths_expand_and_stay_out_of_dot_directories(gate):
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git")
    # A tilde inside double quotes does not expand in bash.
    assert "~" not in script
    assert 'VENV="$HOME/.cache/life-index-gate/venv-py311"' in script
    assert 'TMP="$(mktemp -d /var/tmp/life-index-gate.XXXXXX)"' in script
    assert "~" not in gate.module.linux_env_probe_script()


def test_probe_script_checks_for_python_3_11(gate):
    script = gate.module.linux_env_probe_script()
    assert "platform.python_version()" in script
    assert "WRONG-PYTHON" in script
    assert "3.11.*" in script


def test_probe_rejects_a_wrong_python(gate):
    gate.rec.wsl_wrong_python = "3.12.4"
    leg = gate.module.run_linux_leg(HEAD_SHA, gate.tmp / "linux", "0" * 64, gate.tmp / "l.log")
    assert not leg.ran and not leg.passed
    assert "not Python 3.11" in leg.detail
    assert "python scripts/gate.py --setup-linux" in leg.detail


# ── The real-data tripwire (C3) ─────────────────────────────────────────────


def run_embedded_tripwire(gate, root: Path) -> str:
    proc = subprocess.run(
        [sys.executable, "-c", gate.module.TRIPWIRE_CODE, str(root)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def test_fingerprint_tree_matches_the_embedded_twin(gate, tmp_path):
    tree = tmp_path / "Life-Index"
    (tree / "Journals" / "2026").mkdir(parents=True)
    (tree / "Journals" / "2026" / "a.md").write_bytes(b"entry")
    (tree / "index.db").write_bytes(b"cache")
    native = gate.module.fingerprint_tree(tree)
    assert native == run_embedded_tripwire(gate, tree)
    assert native.startswith("files=2:")
    assert gate.module.fingerprint_tree(tmp_path / "absent") == "absent"


def test_fingerprint_changes_when_a_file_appears_or_mtime_moves(gate, tmp_path):
    tree = tmp_path / "Life-Index"
    tree.mkdir()
    first = gate.module.fingerprint_tree(tree)
    (tree / "journal.md").write_bytes(b"entry")
    second = gate.module.fingerprint_tree(tree)
    assert first != second
    os.utime(tree / "journal.md", (1, 1))
    assert gate.module.fingerprint_tree(tree) != second


def test_native_leg_fails_when_the_tripwire_fires(gate, tmp_path, monkeypatch):
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(gate.module, "real_data_root", lambda: watched)
    real_fingerprint = gate.module.fingerprint_tree
    state = {"calls": 0}

    def changing_fingerprint(path):
        state["calls"] += 1
        if state["calls"] == 1:
            return "files=1:before"
        return real_fingerprint(path)

    monkeypatch.setattr(gate.module, "fingerprint_tree", changing_fingerprint)
    (watched / "touched.txt").write_text("simulated real-data touch", encoding="utf-8")

    assert _full_native_run(gate) == 1
    report = latest_report(gate)
    leg = next(leg for leg in report["legs"] if leg["platform"] == native_platform())
    assert leg["passed"] is False
    assert leg["tripwire"].startswith("CHANGED")


def test_native_leg_reports_an_unchanged_tripwire(gate, tmp_path, monkeypatch):
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(gate.module, "real_data_root", lambda: watched)
    assert _full_native_run(gate) == 0
    report = latest_report(gate)
    leg = next(leg for leg in report["legs"] if leg["platform"] == native_platform())
    assert leg["passed"] is True
    assert leg["tripwire"].startswith("unchanged")


def test_linux_leg_fails_when_the_tripwire_fires(gate):
    gate.rec.linux_tripwire = "CHANGED: files=1:x -> files=2:y"
    gate.rec.linux_rc = 201
    leg = gate.module.run_linux_leg(
        HEAD_SHA, gate.tmp / "linux", _expected_hash(gate), gate.tmp / "l.log"
    )
    assert not leg.passed
    assert leg.tripwire.startswith("CHANGED")


# ── Test legs ────────────────────────────────────────────────────────────────


def test_one_pytest_invocation_per_leg_coverage_only_on_the_native_leg(gate):
    assert run_gate(gate) == 0  # full run
    pytest_calls = [call for call in gate.rec.calls if "-m" in call.argv and "pytest" in call.argv]
    assert len(pytest_calls) == 1  # the native leg runs pytest exactly once
    native = pytest_calls[0]
    assert "--cov=tools" in native.argv
    assert "--timeout=600" in native.argv
    assert "--ignore=tests/benchmark" in native.argv  # benchmarks stay out of the gate
    assert "tests" in native.argv

    if os.name == "nt":
        leg_scripts = [
            call
            for call in gate.rec.calls
            if call.argv[:1] == ("wsl.exe",) and "mktemp" in call.argv[-1]
        ]
        assert len(leg_scripts) == 1
        script = leg_scripts[0].argv[-1]
        assert script.count("-m pytest tests") == 1  # one invocation in the Linux leg
        assert "--ignore=tests/benchmark" in script
        assert "--cov" not in script  # and it collects no coverage


def test_leg_with_zero_collected_tests_is_a_failure(gate):
    gate.rec.junit = {"tests": 0, "errors": 0, "failures": 0, "skipped": 0}
    assert _full_native_run(gate) == 1
    stage = run_stage(gate, f"tests:{native_platform()}")
    assert stage["status"] == "fail"
    assert "collected zero tests" in stage["detail"]


def test_all_skipped_leg_is_a_failure(gate):
    gate.rec.junit = {"tests": 4, "errors": 0, "failures": 0, "skipped": 4}
    gate.rec.pytest_rc = 0
    assert _full_native_run(gate) == 1
    stage = run_stage(gate, f"tests:{native_platform()}")
    assert stage["status"] == "fail"
    assert "no test passed" in stage["detail"]


def test_failing_tests_fail_the_leg_and_the_gate(gate):
    gate.rec.junit = {"tests": 4, "errors": 0, "failures": 1, "skipped": 0}
    gate.rec.pytest_rc = 1
    assert _full_native_run(gate) == 1
    stage = run_stage(gate, f"tests:{native_platform()}")
    assert stage["status"] == "fail"
    assert "3 passed, 1 failed, 0 skipped" in stage["detail"]


def test_leg_without_junit_is_a_failure(gate, monkeypatch):
    monkeypatch.setattr(
        gate.rec, "_pytest", lambda argv: gate.module.ProcResult(0, "ok"), raising=False
    )
    assert _full_native_run(gate) == 1
    assert "no junit result was produced" in run_stage(gate, f"tests:{native_platform()}")["detail"]


@pytest.mark.skipif(os.name != "nt", reason="--no-linux only exists on Windows")
def test_no_linux_is_loud_and_never_complete(gate, capsys):
    assert run_gate(gate, "--no-linux") == 0
    out = capsys.readouterr().out
    assert "SKIPPED (--no-linux)" in out
    assert "NOT tested on Linux" in out
    report = latest_report(gate)
    assert report["complete"] is False  # a skipped leg is never complete
    assert report["linux_leg"] == "skipped"


@pytest.mark.skipif(os.name == "nt", reason="on Windows --no-linux is legal")
def test_no_linux_is_refused_on_non_windows_hosts(gate, capsys):
    assert gate.module.main(["--no-linux"]) == 2
    assert "no second leg" in capsys.readouterr().out


@pytest.mark.skipif(os.name != "nt", reason="the WSL leg only exists on Windows")
def test_unhashable_pyproject_fails_the_linux_leg_stage(gate, monkeypatch):
    monkeypatch.setattr(gate.module, "dependency_hash", lambda pyproject: None)
    assert run_gate(gate) == 1
    stage = run_stage(gate, "tests:linux")
    assert stage["status"] == "fail"  # a failed stage, never a silent skip
    assert "cannot hash" in stage["detail"]
    report = latest_report(gate)
    assert report["linux_leg"] == "failed"
    assert report["complete"] is False


def test_full_pass_reports_complete(gate):
    if os.name == "nt":
        assert run_gate(gate) == 0  # both legs, recorder-scripted
        legs = {leg["platform"]: leg for leg in latest_report(gate)["legs"]}
        assert set(legs) == {"windows", "linux"}
    else:
        assert gate.module.main(["--head", "HEAD"]) == 0
        legs = {leg["platform"]: leg for leg in latest_report(gate)["legs"]}
        assert set(legs) == {"native"}
    assert latest_report(gate)["complete"] is True


# ── The Linux environment hash check ─────────────────────────────────────────


def test_linux_leg_fails_with_the_setup_command_when_the_venv_is_missing(gate):
    gate.rec.wsl_missing_venv = True
    leg = gate.module.run_linux_leg(HEAD_SHA, gate.tmp / "linux", "0" * 64, gate.tmp / "l.log")
    assert not leg.ran and not leg.passed
    assert "python scripts/gate.py --setup-linux" in leg.detail


def test_linux_leg_fails_with_the_setup_command_when_the_hash_is_stale(gate):
    gate.rec.wsl_recorded_hash = "e" * 64
    leg = gate.module.run_linux_leg(HEAD_SHA, gate.tmp / "linux", "0" * 64, gate.tmp / "l.log")
    assert not leg.ran and not leg.passed
    assert "stale (dependency hash mismatch)" in leg.detail


def test_linux_leg_runs_when_the_hash_matches(gate):
    expected = _expected_hash(gate)
    leg = gate.module.run_linux_leg(HEAD_SHA, gate.tmp / "linux", expected, gate.tmp / "l.log")
    assert leg.ran and leg.passed, leg.detail
    assert leg.python_version == "3.11.9"
    assert leg.tests == 5
    assert leg.tripwire.startswith("unchanged")


def test_dependency_hash_tracks_the_dependency_sections(gate, tmp_path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(EXPORT_PYPROJECT, encoding="utf-8")
    first = gate.module.dependency_hash(pyproject)
    assert first is not None and re.fullmatch(r"[0-9a-f]{64}", first)

    pyproject.write_text(
        EXPORT_PYPROJECT.replace('dev = ["pytest>=7.4.0"]', 'dev = ["pytest>=8.0.0"]'),
        encoding="utf-8",
    )
    assert gate.module.dependency_hash(pyproject) != first

    pyproject.write_text(
        EXPORT_PYPROJECT.replace('version = "9.9.9"', 'version = "8.8.8"'), encoding="utf-8"
    )
    assert gate.module.dependency_hash(pyproject) == first  # non-dependency edits ignored


# ── The Linux result parser runs under a real bash (C5) ─────────────────────


def _real_bash() -> str | None:
    """A real bash, avoiding Windows System32\\bash.exe (the WSL launcher,
    which re-quotes argv and mangles the script text)."""
    candidates: list[str] = []
    git = shutil.which("git")
    if git:
        for parent in Path(git).resolve().parents:
            candidate = parent / "bin" / "bash.exe"
            if candidate.is_file():
                candidates.append(str(candidate))
    bash = shutil.which("bash")
    if bash and Path(bash).resolve().parent.name.lower() != "system32":
        candidates.append(bash)
    if os.name != "nt" and bash:
        candidates.append(bash)
    return candidates[0] if candidates else None


def test_linux_result_fragment_runs_under_real_bash(gate, tmp_path):
    bash = _real_bash()
    if bash is None:
        pytest.skip("no real bash on PATH")
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/repo/.git")
    start = script.index('cat > "$TMP/leg_result.py"')
    end = script.index("\nPY\n", start) + len("\nPY\n")
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<?xml version="1.0"?><testsuites><testsuite name="t" tests="4" errors="0" '
        'failures="1" skipped="1"></testsuite></testsuites>',
        encoding="utf-8",
    )
    # Run the generated fragment as-is: its own TMP dir, and the interpreter
    # and junit path spelled with forward slashes so bash never mangles them.
    interpreter = sys.executable.replace("\\", "/")
    fragment = (
        'TMP="$(mktemp -d)"\n'
        + script[start:end]
        + f'\n"{interpreter}" "$TMP/leg_result.py" "{junit.as_posix()}"\n'
    )
    proc = subprocess.run(
        [bash, "-c", fragment],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    marker = next(line for line in proc.stdout.splitlines() if line.startswith("GATE-LEG-RESULT "))
    payload = json.loads(marker.removeprefix("GATE-LEG-RESULT "))
    assert payload == {"tests": 4, "errors": 0, "failures": 1, "skipped": 1, "passed": 2}


# ── Exported worktree lifecycle and evidence (C7) ───────────────────────────


def assert_worktree_cleaned_up(gate):
    add = gate.rec.with_argv("worktree add --detach")[0]
    export_dir = add.argv[4]
    removed = gate.rec.with_argv("worktree remove --force")
    assert any(call.argv[-1] == export_dir for call in removed)
    assert not gate.rec.with_argv("worktree prune")  # never a repository-wide prune


def test_worktree_is_removed_after_a_successful_run(gate):
    assert run_gate(gate, "--fast") == 0
    assert_worktree_cleaned_up(gate)


def test_worktree_is_removed_after_a_failing_run(gate):
    gate.rec.fail_black = True
    assert run_gate(gate, "--fast") == 1
    assert_worktree_cleaned_up(gate)


def test_worktree_is_removed_after_an_interruption(gate):
    gate.rec.interrupt_on_black = True
    assert run_gate(gate, "--fast") == 130
    assert_worktree_cleaned_up(gate)


def test_each_run_gets_its_own_evidence_directory(gate):
    assert run_gate(gate, "--fast") == 0
    assert run_gate(gate, "--fast") == 0
    runs = sorted(p.name for p in (gate.tmp / "reports").iterdir() if p.is_dir())
    assert len(runs) == 2
    assert all(re.fullmatch(rf"{HEAD_SHA}-\d{{8}}T\d{{6}}\d*Z-\d+", name) for name in runs), runs
    for run in runs:
        assert ((gate.tmp / "reports") / run / "verdict.json").is_file()
    assert latest_report(gate)["candidate_sha"] == HEAD_SHA  # <sha>.json latest copy


# ── Verdict JSON and reporting ───────────────────────────────────────────────


def test_verdict_json_records_stages_legs_and_outgoing_commits(gate):
    assert _full_native_run(gate) == 0
    report = latest_report(gate)
    assert report["outcome"] == "pass"
    assert report["candidate_sha"] == HEAD_SHA
    assert report["outgoing_commits"] == [C_OLD, HEAD_SHA]
    keys = [stage["key"] for stage in report["stages"]]
    assert keys[:2] == ["preflight", "export"]
    assert keys[2:11] == STATIC_KEYS
    assert keys[11] == "sentinel"
    assert keys[12] == f"tests:{native_platform()}"
    legs = {leg["platform"]: leg for leg in report["legs"]}
    assert legs[native_platform()]["ran"] is True
    assert legs[native_platform()]["passed_count"] == 3
    assert legs[native_platform()]["tripwire"].startswith("unchanged")
    if os.name == "nt":
        assert legs["linux"]["ran"] is False  # never reported as passed
        assert legs["linux"]["passed"] is False


def test_uncommitted_changes_are_noted_but_not_fatal(gate, capsys):
    gate.rec.status_output = " M scripts/gate.py\n"
    assert run_gate(gate, "--fast") == 0
    assert "uncommitted changes" in capsys.readouterr().out


def test_red_backstop_is_reported_loudly_but_never_fails_the_gate(gate, monkeypatch, capsys):
    monkeypatch.delenv("LIFE_INDEX_NO_NET", raising=False)  # these tests exercise the gh path
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/gh" if name == "gh" else None)
    gate.rec.gh_rc = 0
    gate.rec.gh_output = json.dumps(
        [{"status": "completed", "conclusion": "failure", "url": "https://example/run/1"}]
    )
    assert _full_native_run(gate) == 0
    assert "WARNING: the latest backstop run" in capsys.readouterr().out


def test_backstop_conclusion_is_read_from_json_not_the_table(gate, monkeypatch, capsys):
    monkeypatch.delenv("LIFE_INDEX_NO_NET", raising=False)  # these tests exercise the gh path
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/gh" if name == "gh" else None)
    gate.rec.gh_rc = 0
    # The old text form started with "completed"; the gate must not call that
    # a success. With --json this input is unusable, never a false all-clear.
    gate.rec.gh_output = "completed  Backstop  main  push  1  2h ago"
    assert _full_native_run(gate) == 0
    out = capsys.readouterr().out
    assert "WARNING" not in out
    assert "unknown" in out or "no backstop runs" in out


def test_in_progress_backstop_is_reported_as_such(gate, monkeypatch, capsys):
    monkeypatch.delenv("LIFE_INDEX_NO_NET", raising=False)  # these tests exercise the gh path
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/gh" if name == "gh" else None)
    gate.rec.gh_output = json.dumps(
        [{"status": "in_progress", "conclusion": None, "url": "https://example/run/2"}]
    )
    assert _full_native_run(gate) == 0
    assert "in progress" in capsys.readouterr().out


def test_missing_gh_is_not_an_error(gate, monkeypatch, capsys):
    monkeypatch.delenv("LIFE_INDEX_NO_NET", raising=False)  # these tests exercise the gh path
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert _full_native_run(gate) == 0
    assert "backstop status is unknown" in capsys.readouterr().out


def test_no_net_skips_the_online_backstop_check(gate, monkeypatch, capsys):
    """LIFE_INDEX_NO_NET=1 must not reach GitHub even for the advisory check."""
    monkeypatch.setenv("LIFE_INDEX_NO_NET", "1")
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/gh" if name == "gh" else None)
    gate.rec.gh_rc = 0
    gate.rec.gh_output = json.dumps(
        [{"status": "completed", "conclusion": "failure", "url": "https://example/run/3"}]
    )
    assert _full_native_run(gate) == 0
    out = capsys.readouterr().out
    assert "skipped online backstop check (LIFE_INDEX_NO_NET=1)" in out
    assert "WARNING" not in out
    assert not gate.rec.with_argv("gh run list")  # gh was never invoked


def test_missing_gate_dependencies_fail_preflight(gate, monkeypatch, capsys):
    real_spec = importlib.util.find_spec

    def fake_find_spec(name, *args, **kwargs):
        if name == "bandit":
            return None
        return real_spec(name, *args, **kwargs)

    monkeypatch.setattr("importlib.util.find_spec", fake_find_spec)
    assert run_gate(gate, "--fast") == 1
    assert "bandit" in capsys.readouterr().out


# ── Timeouts kill the process tree (C7) ─────────────────────────────────────


def test_timeout_kills_the_child_and_reports_it(gate):
    started = time.monotonic()
    result = gate.real_run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=2)
    elapsed = time.monotonic() - started
    assert result.returncode == 124
    assert result.detail.startswith("timed out after")
    assert elapsed < 30  # the tree was killed, not waited out


def test_taskkill_is_used_on_windows_timeouts(gate, monkeypatch):
    if os.name != "nt":
        pytest.skip("taskkill is the Windows timeout path")
    seen = []

    def fake_taskkill(argv, **kwargs):
        seen.append(tuple(argv))
        return None

    monkeypatch.setattr(subprocess, "run", fake_taskkill, raising=False)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        gate.module._kill_tree(proc)
    finally:
        proc.kill()
        proc.communicate(timeout=30)
    assert seen and "/PID" in seen[0] and "/T" in seen[0] and "/F" in seen[0]


# ── Report retention: bounded gate report artifacts ─────────────────────────


def sha_hex(n):
    """A deterministic 40-hex sha for retention fixtures."""
    return f"{n:040x}"


def retention_stamp(index):
    """A deterministic run stamp; a larger index sorts newer by name."""
    return f"20260101T0000{index:03d}Z"


def make_run_dir(report, index, *, sha=None, outcome="pass", verdict="ok"):
    """A gate-owned run evidence directory.

    ``verdict="ok"`` writes ``{"outcome": outcome}``; ``"corrupt"`` writes
    invalid JSON; ``"missing"`` writes no verdict at all.
    """
    run_dir = report / f"{sha or sha_hex(index)}-{retention_stamp(index)}-1"
    run_dir.mkdir(parents=True)
    if verdict == "ok":
        (run_dir / "verdict.json").write_text(json.dumps({"outcome": outcome}), encoding="utf-8")
    elif verdict == "corrupt":
        (run_dir / "verdict.json").write_text("{not json", encoding="utf-8")
    return run_dir


def make_latest_verdict(report, sha, *, mtime_index=0):
    """A gate-owned per-SHA latest verdict JSON with a deterministic mtime."""
    path = report / f"{sha}.json"
    path.write_text(json.dumps({"outcome": "pass"}), encoding="utf-8")
    stamp_ns = (1_700_000_000 + mtime_index) * 1_000_000_000
    os.utime(path, ns=(stamp_ns, stamp_ns))
    return path


def test_prune_retention_keeps_the_newest_run_dirs_and_removes_older_ones(gate, tmp_path):
    report = tmp_path / "reports"
    report.mkdir()
    for index in range(5):
        make_run_dir(report, index)

    removed = gate.module.prune_gate_reports(report, max_run_dirs=2)

    assert removed == 3
    assert sorted(p.name for p in report.iterdir()) == [
        f"{sha_hex(3)}-{retention_stamp(3)}-1",
        f"{sha_hex(4)}-{retention_stamp(4)}-1",
    ]


def test_prune_retention_keeps_failed_run_dirs_beyond_the_newest_window(gate, tmp_path):
    """Failed runs earn extra retention even when newer passing runs crowd them out."""
    report = tmp_path / "reports"
    report.mkdir()
    make_run_dir(report, 0, outcome="fail")
    make_run_dir(report, 1, verdict="missing")
    make_run_dir(report, 2, verdict="corrupt")
    make_run_dir(report, 3)  # the newest run passes

    removed = gate.module.prune_gate_reports(report, max_run_dirs=1, max_failed_run_dirs=1)

    # Newest-first: the passing run is kept by rank, the corrupt-verdict run is
    # the newest failed run and is kept by the failed budget; the missing- and
    # fail-verdict runs are older failed runs beyond that budget.
    assert removed == 2
    assert not (report / f"{sha_hex(0)}-{retention_stamp(0)}-1").exists()
    assert not (report / f"{sha_hex(1)}-{retention_stamp(1)}-1").exists()
    assert (report / f"{sha_hex(2)}-{retention_stamp(2)}-1").is_dir()
    assert (report / f"{sha_hex(3)}-{retention_stamp(3)}-1").is_dir()


def test_prune_protects_the_current_run_dir_and_latest_verdict_at_zero_limits(gate, tmp_path):
    report = tmp_path / "reports"
    report.mkdir()
    keep_dir = make_run_dir(report, 1)
    keep_file = make_latest_verdict(report, sha_hex(1))
    drop_dir = make_run_dir(report, 2)
    drop_file = make_latest_verdict(report, sha_hex(2))

    removed = gate.module.prune_gate_reports(
        report,
        protect={keep_dir, keep_file},
        max_run_dirs=0,
        max_failed_run_dirs=0,
        max_latest_verdicts=0,
    )

    assert removed == 2
    assert keep_dir.is_dir()
    assert keep_file.is_file()
    assert not drop_dir.exists()
    assert not drop_file.exists()


def test_prune_never_touches_unrelated_entries_in_the_report_dir(gate, tmp_path):
    report = tmp_path / "reports"
    report.mkdir()
    unrelated_dir = report / "scratch-space"
    unrelated_dir.mkdir()
    unrelated_file = report / "operator-notes.txt"
    unrelated_file.write_text("keep me", encoding="utf-8")
    verdict_shaped_dir = report / f"{sha_hex(9)}.json"  # a directory, not a verdict file
    verdict_shaped_dir.mkdir()
    run_dir = make_run_dir(report, 0)
    nested = run_dir / "native.log"
    nested.write_text("evidence", encoding="utf-8")

    removed = gate.module.prune_gate_reports(report, max_run_dirs=5, max_latest_verdicts=5)

    assert removed == 0
    assert unrelated_dir.is_dir()
    assert unrelated_file.read_text(encoding="utf-8") == "keep me"
    assert verdict_shaped_dir.is_dir()
    assert nested.read_text(encoding="utf-8") == "evidence"


def test_prune_bounds_latest_verdict_files_but_keeps_retained_run_dir_shas(gate, tmp_path):
    report = tmp_path / "reports"
    report.mkdir()
    retained_dir = make_run_dir(report, 0)
    for mtime_index, sha in enumerate([sha_hex(1), sha_hex(2), sha_hex(0), sha_hex(3)]):
        make_latest_verdict(report, sha, mtime_index=mtime_index)

    removed = gate.module.prune_gate_reports(report, max_run_dirs=1, max_latest_verdicts=1)

    # sha_hex(3).json is the newest and fits the bound; sha_hex(0).json is the
    # oldest but is pinned by its retained run dir; the other two are pruned.
    assert removed == 2
    assert retained_dir.is_dir()
    assert (report / f"{sha_hex(0)}.json").is_file()
    assert (report / f"{sha_hex(3)}.json").is_file()
    assert not (report / f"{sha_hex(1)}.json").exists()
    assert not (report / f"{sha_hex(2)}.json").exists()


def test_gate_run_prunes_the_report_dir_and_keeps_its_own_artifacts(gate):
    """A real (recorded) gate run prunes REPORT_DIR and never drops its own verdict."""
    report = gate.tmp / "reports"
    report.mkdir()
    for index in range(25):
        make_run_dir(report, index)
    for index in range(45):
        make_latest_verdict(report, sha_hex(1000 + index), mtime_index=index)

    assert _full_native_run(gate) == 0

    module = gate.module
    run_dirs = [p for p in report.iterdir() if module._RUN_DIR_RE.match(p.name)]
    latest = [p for p in report.iterdir() if module._LATEST_VERDICT_RE.match(p.name)]
    # The current run dir is the newest, so it is one of the 20 retained:
    # 19 stale run dirs survive with it. The bound on the per-SHA latest
    # JSONs likewise includes HEAD's own file: 39 stale ones survive with it.
    assert len(run_dirs) == 20
    assert len(latest) == 40
    assert (report / f"{HEAD_SHA}.json").is_file()
    current = [p for p in run_dirs if p.name.startswith(HEAD_SHA)]
    assert len(current) == 1
    verdict = json.loads(current[0].joinpath("verdict.json").read_text(encoding="utf-8"))
    assert verdict["outcome"] == "pass"
    # The oldest stale artifacts beyond the retention bounds were pruned.
    assert not (report / f"{sha_hex(5)}-{retention_stamp(5)}-1").exists()
    assert (report / f"{sha_hex(6)}-{retention_stamp(6)}-1").is_dir()
    assert not (report / f"{sha_hex(1005)}.json").is_file()
    assert (report / f"{sha_hex(1006)}.json").is_file()


# ── Docs tier: path allowlist, classification, and CLI selection ─────────────


def _docs_range(gate):
    """Mock a two-commit outgoing range that only edits allowlisted Markdown."""
    gate.rec.diff_tree_outputs[C_OLD] = raw_diff_entry("docs/API.md")
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("SKILL.md") + raw_diff_entry(
        "tools/_skill_artifacts/SKILL.md"
    )


def _native_pytest_call(gate):
    calls = [call for call in gate.rec.calls if "-m" in call.argv and "pytest" in call.argv]
    assert len(calls) == 1, calls
    return calls[0]


def _assert_docs_pytest_argv(argv, targets):
    assert "--no-cov" in argv
    assert "--cov=tools" not in argv
    assert "--ignore=tests/benchmark" not in argv
    assert "tests" not in argv
    for target in targets:
        assert target in argv


def test_is_docs_tier_path_accepts_the_exact_allowlist(gate):
    allowed = (
        "SKILL.md",
        "AGENT_ONBOARDING.md",
        "README.md",
        "README.en.md",
        "CHANGELOG.md",
        "docs/API.md",
        "docs/ARCHITECTURE.md",
        "docs/ENTITY_GRAPH.md",
        "docs/NEW_GUIDE.md",
        "docs/api/entities.md",
        "docs/api/capture-and-archive.md",
        "docs/api/retrieval-and-navigation.md",
        "docs/api/indexing-and-maintenance.md",
        "docs/api/ops-and-platform.md",
        "references/GROUNDED_QUERY_PLAYBOOK.md",
        "references/ALFRED_ROLE.md",
        "references/ANY_NAME.md",
        "tools/_skill_artifacts/SKILL.md",
        "tools/_skill_artifacts/references/ALFRED_ROLE.md",
        "tools/_skill_artifacts/references/ANY_NAME.md",
    )
    for path in allowed:
        assert gate.module.is_docs_tier_path(path), path


def test_is_docs_tier_path_rejects_everything_outside_the_allowlist(gate):
    rejected = (
        "",
        "CHARTER.md",
        "AGENTS.md",
        "docs/CI_HARD_CHECKS.md",
        "docs/CHARTER_AMENDMENTS.md",
        "docs/VERSIONING.md",
        "docs/nested/API.md",
        "docs/api/nested/entities.md",
        "docs/api/sub/page.md",
        "references/nested/PLAYBOOK.md",
        "tools/_skill_artifacts/references/nested/PLAYBOOK.md",
        "tools/_skill_artifacts/README.md",
        "tools/_skill_artifacts/references/.md",
        "docs/.md",
        "docs/",
        "references/",
        "docs/API.txt",
        "docs/API.md.py",
        "tools/example.py",
        "scripts/gate.py",
        "pyproject.toml",
        "workflow.yaml",
        "data.json",
        "config.toml",
        "skill.md",
        "README.MD",
        "Docs/API.md",
        "docs/api.MD",
        "tools/_skill_artifacts/skill.md",
        "docs\\API.md",
        "docs/API.md/",
    )
    for path in rejected:
        assert not gate.module.is_docs_tier_path(path), path


def test_classify_docs_only_accepts_content_only_allowlisted_edits(gate):
    _docs_range(gate)
    main_record = gate.module.PushRecord("refs/heads/main", HEAD_SHA, "refs/heads/main", REMOTE_SHA)
    eligible, reason = gate.module.classify_docs_only([C_OLD, HEAD_SHA], push_records=[main_record])
    assert eligible is True
    assert reason == "all 2 outgoing commit(s) modify only allowlisted docs"
    calls = gate.rec.with_argv("diff-tree --root --no-commit-id -r -m --no-renames --raw -z")
    assert [call.argv[-1] for call in calls] == [C_OLD, HEAD_SHA]


def test_classify_docs_only_rejects_non_content_only_records(gate):
    cases = (
        raw_diff_entry("docs/NEW.md", old_mode="000000", status="A"),
        raw_diff_entry("docs/API.md", new_mode="000000", status="D"),
        raw_diff_entry("docs/API.md", status="R100"),
        raw_diff_entry("docs/API.md", status="C100"),
        raw_diff_entry("docs/API.md", status="T"),
        raw_diff_entry("docs/LINK.md", old_mode="120000", new_mode="120000"),
        raw_diff_entry("docs/SCRIPT.md", old_mode="100755", new_mode="100755"),
        raw_diff_entry("docs/API.md", new_mode="100755"),
        raw_diff_entry("docs/SUBMODULE.md", old_mode="160000", new_mode="160000"),
    )
    for output in cases:
        gate.rec.diff_tree_outputs[HEAD_SHA] = output
        eligible, reason = gate.module.classify_docs_only([HEAD_SHA])
        assert not eligible, output
        assert "non-content-only" in reason, reason


def test_classify_docs_only_rejects_ineligible_paths(gate):
    for path in ("tools/example.py", "CHARTER.md", "docs/CI_HARD_CHECKS.md"):
        gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry(path)
        eligible, reason = gate.module.classify_docs_only([HEAD_SHA])
        assert not eligible, path
        assert reason == f"ineligible path {path} in {HEAD_SHA[:12]}"


def test_classify_docs_only_fails_closed_on_empty_diff_and_git_error(gate):
    eligible, reason = gate.module.classify_docs_only([HEAD_SHA])
    assert not eligible
    assert reason == f"empty diff for {HEAD_SHA[:12]}"
    gate.rec.diff_tree_errors.add(HEAD_SHA)
    eligible, reason = gate.module.classify_docs_only([HEAD_SHA])
    assert not eligible
    assert reason == f"git diff-tree failed for {HEAD_SHA[:12]}"


def test_classify_docs_only_rejects_malformed_diff_output(gate):
    valid = raw_diff_entry("docs/API.md")
    header = ":100644 100644 " + "1" * 40 + " " + "2" * 40
    malformed = (
        valid.rstrip("\x00") + "\x00garbage",
        valid[:-1],
        "100644 100644 " + "1" * 40 + " " + "2" * 40 + " M\x00docs/API.md\x00",
        header + "\x00docs/API.md\x00",
        header + " M\x00\x00",
        ":abcdef 100644 " + "1" * 40 + " " + "2" * 40 + " M\x00docs/API.md\x00",
        ":100644 100644 " + "z" * 40 + " " + "2" * 40 + " M\x00docs/API.md\x00",
        "\x00\x00",
    )
    for output in malformed:
        gate.rec.diff_tree_outputs[HEAD_SHA] = output
        eligible, reason = gate.module.classify_docs_only([HEAD_SHA])
        assert not eligible, repr(output)
        assert "malformed" in reason, (repr(output), reason)


def test_classify_docs_only_rejects_mixed_commits(gate):
    gate.rec.diff_tree_outputs[C_OLD] = raw_diff_entry("docs/API.md")
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("tools/example.py")
    eligible, reason = gate.module.classify_docs_only([C_OLD, HEAD_SHA])
    assert not eligible
    assert reason == f"ineligible path tools/example.py in {HEAD_SHA[:12]}"


def test_classify_docs_only_rejects_new_or_non_fast_forward_main(gate):
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("docs/API.md")
    new_main = gate.module.PushRecord("refs/heads/main", HEAD_SHA, "refs/heads/main", ZERO_SHA)
    eligible, reason = gate.module.classify_docs_only([HEAD_SHA], push_records=[new_main])
    assert not eligible
    assert reason == "new main ref requires full gate"

    gate.rec.ancestor_ok = False
    non_ff = gate.module.PushRecord("refs/heads/main", HEAD_SHA, "refs/heads/main", REMOTE_SHA)
    eligible, reason = gate.module.classify_docs_only([HEAD_SHA], push_records=[non_ff])
    assert not eligible
    assert reason == "non-fast-forward main push requires full gate"

    other_ref = gate.module.PushRecord(
        "refs/heads/feature", HEAD_SHA, "refs/heads/feature", ZERO_SHA
    )
    eligible, _ = gate.module.classify_docs_only([HEAD_SHA], push_records=[other_ref])
    assert eligible is True


def test_classify_docs_only_empty_commits_is_rejected(gate):
    eligible, reason = gate.module.classify_docs_only([])
    assert not eligible
    assert reason == "no outgoing commits"


def test_hook_main_docs_only_push_selects_docs_mode(gate, monkeypatch, capsys):
    gate.rec.rev_lists[HEAD_SHA] = [HEAD_SHA]
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("docs/API.md")
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert "(mode: docs)" in capsys.readouterr().out
    report = latest_report(gate)
    assert report["mode"] == "docs"
    assert report["test_scope"] == "docs-contract"
    assert report["pytest_targets"] == list(gate.module.DOCS_TEST_TARGETS)
    assert report["coverage"] == {"enabled": False}
    assert report["complete"] is True
    assert report["outgoing_commits"] == [HEAD_SHA]
    assert any("docs mode selected" in note for note in report["notes"])
    assert any("allowlisted docs" in note for note in report["notes"])
    keys = [stage["key"] for stage in report["stages"]]
    assert all(key in keys for key in STATIC_KEYS)
    assert keys[keys.index("export") + 1 : keys.index("sentinel")] == STATIC_KEYS
    assert "sentinel" in keys
    native = _native_pytest_call(gate)
    _assert_docs_pytest_argv(native.argv, gate.module.DOCS_TEST_TARGETS)
    assert gate.rec.with_argv(".github/scripts/run_public_core_assertions.py")
    if os.name == "nt":
        scripts = [
            call
            for call in gate.rec.calls
            if call.argv[:1] == ("wsl.exe",) and "mktemp" in call.argv[-1]
        ]
        assert len(scripts) == 1
        script = scripts[0].argv[-1]
        assert "--no-cov" in script
        assert "--cov=tools" not in script
        assert "--ignore=tests/benchmark" not in script
        for target in gate.module.DOCS_TEST_TARGETS:
            assert target in script


def test_hook_main_ineligible_docs_range_falls_back_to_full(gate, monkeypatch):
    gate.rec.rev_lists[HEAD_SHA] = [HEAD_SHA]
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("tools/example.py")
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 0
    report = latest_report(gate)
    assert report["mode"] == "full"
    assert report["test_scope"] == "full"
    assert report["pytest_targets"] == ["tests"]
    assert report["coverage"] == {"enabled": True}
    assert not any("docs mode selected" in note for note in report["notes"])
    native = _native_pytest_call(gate)
    assert "--cov=tools" in native.argv
    assert "tests" in native.argv
    assert "--ignore=tests/benchmark" in native.argv
    assert "--no-cov" not in native.argv


def test_hook_main_non_fast_forward_falls_back_to_full(gate, monkeypatch):
    gate.rec.rev_lists[HEAD_SHA] = [HEAD_SHA]
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("docs/API.md")
    gate.rec.ancestor_ok = False
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert latest_report(gate)["mode"] == "full"


def test_hook_main_new_ref_falls_back_to_full(gate, monkeypatch):
    gate.rec.rev_lists[HEAD_SHA] = [HEAD_SHA]
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("docs/API.md")
    feed_stdin(monkeypatch, f"refs/heads/main {HEAD_SHA} refs/heads/main {ZERO_SHA}\n")
    assert gate.module.main(["--from-hook", "origin"]) == 0
    assert latest_report(gate)["mode"] == "full"


def test_hook_full_flag_forces_full_mode_on_docs_only_push(gate, monkeypatch):
    gate.rec.rev_lists[HEAD_SHA] = [HEAD_SHA]
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("docs/API.md")
    feed_stdin(monkeypatch, HOOK_STDIN_MAIN)
    assert gate.module.main(["--from-hook", "origin", "--full"]) == 0
    report = latest_report(gate)
    assert report["mode"] == "full"
    assert report["test_scope"] == "full"
    assert report["coverage"] == {"enabled": True}
    assert not any("docs mode selected" in note for note in report["notes"])
    assert not gate.rec.with_argv("diff-tree")


def test_manual_docs_eligible_range_runs_static_sentinel_and_dual_leg_docs(gate):
    _docs_range(gate)
    assert run_gate(gate, "--docs") == 0
    report = latest_report(gate)
    assert report["outcome"] == "pass"
    assert report["mode"] == "docs"
    assert report["test_scope"] == "docs-contract"
    assert report["pytest_targets"] == list(gate.module.DOCS_TEST_TARGETS)
    assert report["coverage"] == {"enabled": False}
    assert report["complete"] is True
    keys = [stage["key"] for stage in report["stages"]]
    assert keys[:2] == ["preflight", "export"]
    assert keys[2:11] == STATIC_KEYS
    assert keys[11] == "sentinel"
    assert keys[12] == f"tests:{native_platform()}"
    if os.name == "nt":
        assert keys[13] == "tests:linux"
        assert {leg["platform"] for leg in report["legs"]} == {"windows", "linux"}
        assert all(leg["passed"] for leg in report["legs"])
    else:
        assert {leg["platform"] for leg in report["legs"]} == {"native"}
    native = _native_pytest_call(gate)
    _assert_docs_pytest_argv(native.argv, gate.module.DOCS_TEST_TARGETS)
    if os.name == "nt":
        scripts = [
            call
            for call in gate.rec.calls
            if call.argv[:1] == ("wsl.exe",) and "mktemp" in call.argv[-1]
        ]
        assert len(scripts) == 1
        script = scripts[0].argv[-1]
        assert "--no-cov" in script
        assert "--cov=tools" not in script
        assert "--ignore=tests/benchmark" not in script
        for target in gate.module.DOCS_TEST_TARGETS:
            assert target in script


def test_manual_docs_ineligible_range_fails_preflight_loudly(gate, capsys):
    gate.rec.diff_tree_outputs[C_OLD] = raw_diff_entry("docs/API.md")
    gate.rec.diff_tree_outputs[HEAD_SHA] = raw_diff_entry("tools/example.py")
    assert run_gate(gate, "--docs") == 1
    out = capsys.readouterr().out
    assert "--full" in out
    assert "ineligible path tools/example.py" in out
    report = latest_report(gate)
    assert report["mode"] == "docs"
    assert report["complete"] is False
    assert run_stage(gate, "preflight", report)["status"] == "fail"
    assert not gate.rec.with_argv("worktree add --detach")
    assert not gate.rec.with_argv("pytest")


def test_manual_docs_empty_range_fails_preflight_loudly(gate, capsys):
    gate.rec.rev_lists[None] = []
    assert run_gate(gate, "--docs") == 1
    out = capsys.readouterr().out
    assert "--full" in out
    assert "no outgoing commits" in out
    assert run_stage(gate, "preflight")["status"] == "fail"
    assert not gate.rec.with_argv("worktree add --detach")


def test_full_flag_forces_full_mode_even_on_docs_only_range(gate):
    _docs_range(gate)
    assert run_gate(gate, "--full") == 0
    report = latest_report(gate)
    assert report["mode"] == "full"
    assert report["test_scope"] == "full"
    assert report["pytest_targets"] == ["tests"]
    assert report["coverage"] == {"enabled": True}
    native = _native_pytest_call(gate)
    assert "--cov=tools" in native.argv
    assert "--ignore=tests/benchmark" in native.argv
    assert "tests" in native.argv
    assert "--no-cov" not in native.argv
    assert all(target not in native.argv for target in gate.module.DOCS_TEST_TARGETS)


def test_manual_default_mode_is_full(gate):
    assert run_gate(gate) == 0
    report = latest_report(gate)
    assert report["mode"] == "full"
    assert report["test_scope"] == "full"
    assert report["coverage"] == {"enabled": True}


@pytest.mark.parametrize(
    "flags", [("--fast", "--docs"), ("--fast", "--full"), ("--docs", "--full")]
)
def test_mode_flags_are_mutually_exclusive(gate, capsys, flags):
    with pytest.raises(SystemExit) as excinfo:
        gate.module.main(list(flags))
    assert excinfo.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_list_docs_prints_docs_inventory_and_targets(gate, capsys):
    assert gate.module.main(["--list", "--docs"]) == 0
    out = capsys.readouterr().out
    assert "docs" in out
    assert "static:black" in out
    assert "sentinel" in out
    assert "--no-cov" in out
    assert "--cov=tools" not in out
    assert "--ignore=tests/benchmark" not in out
    for target in gate.module.DOCS_TEST_TARGETS:
        assert target in out


def test_complete_never_passes_on_empty_legs(gate):
    module = gate.module
    fast = module.GateRun(options=module.GateOptions(mode="fast", head=HEAD_SHA))
    assert fast.complete() is True
    for mode in ("docs", "full"):
        run = module.GateRun(options=module.GateOptions(mode=mode, head=HEAD_SHA))
        assert run.complete() is False


def test_complete_requires_every_expected_leg_to_pass(gate):
    module = gate.module
    passed = module.LegResult(platform="a", ran=True, passed=True)
    failed = module.LegResult(platform="b", ran=True, passed=False)
    run = module.GateRun(options=module.GateOptions(mode="docs", head=HEAD_SHA))
    expected = 2 if os.name == "nt" else 1
    assert not run.complete()
    if expected == 2:
        run.legs = [passed]
        assert not run.complete()
        run.legs = [passed, passed]
        assert run.complete() is True
        run.legs = [passed, failed]
        assert not run.complete()
    else:
        run.legs = [passed]
        assert run.complete() is True
        run.legs = [failed]
        assert not run.complete()


@pytest.mark.skipif(os.name != "nt", reason="--no-linux only exists on Windows")
def test_docs_mode_no_linux_is_never_complete(gate):
    _docs_range(gate)
    assert run_gate(gate, "--docs", "--no-linux") == 0
    report = latest_report(gate)
    assert report["mode"] == "docs"
    assert report["test_scope"] == "docs-contract"
    assert report["complete"] is False
    assert report["linux_leg"] == "skipped"


def test_pytest_argv_default_and_docs_targets(gate):
    junit = gate.tmp / "junit.xml"
    basetemp = gate.tmp / "basetemp"
    default = gate.module.pytest_argv(junit, basetemp, coverage=True)
    assert default[3:5] == ["tests", "--ignore=tests/benchmark"]
    assert "--cov=tools" in default
    assert "--no-cov" not in default
    docs = gate.module.pytest_argv(
        junit, basetemp, coverage=False, targets=gate.module.DOCS_TEST_TARGETS
    )
    assert "tests" not in docs
    assert "--ignore=tests/benchmark" not in docs
    assert "--no-cov" in docs
    assert "--cov=tools" not in docs
    for target in gate.module.DOCS_TEST_TARGETS:
        assert target in docs


def test_linux_leg_script_docs_targets_are_shell_quoted_and_no_cov(gate):
    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git")
    assert " -m pytest tests --ignore=tests/benchmark " in script
    assert "--no-cov" not in script
    targets = (
        "tests/contract/test_error_contract.py",
        "tests/unit/test_fragment_note.py::TestJournalGetIdFlow::"
        "test_e0208_recovery_text_matches_the_playbook",
    )
    docs_script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/some repo/.git", targets=targets)
    line = next(line for line in docs_script.splitlines() if " -m pytest " in line)
    assert "--no-cov" in line
    assert "--cov=tools" not in line
    assert "--ignore=tests/benchmark" not in line
    for target in targets:
        assert target in line
    spaced = gate.module.linux_leg_script(
        HEAD_SHA, "/mnt/c/repo/.git", targets=("tests/with space.py",)
    )
    spaced_line = next(line for line in spaced.splitlines() if " -m pytest " in line)
    assert "'tests/with space.py'" in spaced_line


def test_run_native_leg_forwards_docs_targets_without_coverage(gate, monkeypatch):
    monkeypatch.setattr(gate.module, "real_data_root", lambda: gate.tmp / "no-data")
    export = gate.tmp / "export"
    export.mkdir()
    leg = gate.module.run_native_leg(
        export,
        gate.tmp / "native-leg",
        coverage=False,
        log_path=gate.tmp / "native.log",
        targets=("tests/contract/test_error_contract.py",),
    )
    assert leg.passed, leg.detail
    call = _native_pytest_call(gate)
    assert "tests/contract/test_error_contract.py" in call.argv
    assert "--no-cov" in call.argv
    assert "--cov=tools" not in call.argv
    assert "--ignore=tests/benchmark" not in call.argv


def test_run_linux_leg_forwards_docs_targets_to_wsl(gate):
    expected = _expected_hash(gate)
    leg = gate.module.run_linux_leg(
        HEAD_SHA,
        gate.tmp / "linux",
        expected,
        gate.tmp / "linux.log",
        targets=("tests/contract/test_error_contract.py",),
    )
    assert leg.ran and leg.passed, leg.detail
    scripts = [
        call
        for call in gate.rec.calls
        if call.argv[:1] == ("wsl.exe",) and "mktemp" in call.argv[-1]
    ]
    assert len(scripts) == 1
    script = scripts[0].argv[-1]
    assert "tests/contract/test_error_contract.py" in script
    assert "--no-cov" in script


# ── Docs tier: real temporary Git repository tests ───────────────────────────


def _git_cli(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "user.name=Gate Test",
            "-c",
            "user.email=gate-test@example.com",
            *args,
        ],
        cwd=str(repo),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr}"
    return proc


def _write_repo_file(repo: Path, relative: str, text: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit_repo(repo: Path, message: str) -> str:
    _git_cli(repo, "add", "-A")
    _git_cli(repo, "commit", "-q", "-m", message)
    return _git_cli(repo, "rev-parse", "HEAD").stdout.strip()


def _init_real_repo(tmp_path: Path, monkeypatch, gate) -> Path:
    repo = tmp_path / "real-repo"
    repo.mkdir()
    _git_cli(repo, "init", "-q", "-b", "main")
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(gate.module, "REPO_ROOT", repo)
    monkeypatch.setattr(gate.module, "run_process", gate.real_run)
    return repo


def test_real_git_pure_docs_edit_is_eligible_for_docs_tier(gate, tmp_path, monkeypatch):
    repo = _init_real_repo(tmp_path, monkeypatch, gate)
    _write_repo_file(repo, "README.md", "# Life Index\n")
    _write_repo_file(repo, "SKILL.md", "# Skill v1\n")
    _write_repo_file(repo, "docs/GUIDE.md", "# Guide v1\n")
    _write_repo_file(repo, "references/PLAYBOOK.md", "# Playbook v1\n")
    _write_repo_file(repo, "tools/_skill_artifacts/SKILL.md", "# Skill v1\n")
    _write_repo_file(repo, "tools/_skill_artifacts/references/PLAYBOOK.md", "# Playbook v1\n")
    _write_repo_file(repo, "tools/example.py", "x = 1\n")
    base_sha = _commit_repo(repo, "initial")
    _write_repo_file(repo, "SKILL.md", "# Skill v2\n")
    _write_repo_file(repo, "tools/_skill_artifacts/SKILL.md", "# Skill v2\n")
    _write_repo_file(repo, "references/PLAYBOOK.md", "# Playbook v2\n")
    _write_repo_file(repo, "tools/_skill_artifacts/references/PLAYBOOK.md", "# Playbook v2\n")
    docs_sha = _commit_repo(repo, "docs update")
    eligible, reason = gate.module.classify_docs_only([docs_sha])
    assert eligible, reason
    assert reason == "all 1 outgoing commit(s) modify only allowlisted docs"
    push = gate.module.PushRecord("refs/heads/main", docs_sha, "refs/heads/main", base_sha)
    eligible, reason = gate.module.classify_docs_only([docs_sha], push_records=[push])
    assert eligible, reason


def test_real_git_merge_with_code_from_side_branch_is_ineligible(gate, tmp_path, monkeypatch):
    repo = _init_real_repo(tmp_path, monkeypatch, gate)
    _write_repo_file(repo, "README.md", "# Life Index\n")
    _write_repo_file(repo, "tools/example.py", "x = 1\n")
    _commit_repo(repo, "initial")
    _git_cli(repo, "checkout", "-q", "-b", "side")
    _write_repo_file(repo, "tools/feature.py", "y = 2\n")
    _commit_repo(repo, "side code")
    _git_cli(repo, "checkout", "-q", "main")
    _git_cli(repo, "merge", "-q", "--no-ff", "side", "-m", "merge side")
    merge_sha = _git_cli(repo, "rev-parse", "HEAD").stdout.strip()
    plain = _git_cli(
        repo, "diff-tree", "--root", "--no-commit-id", "-r", "--raw", "-z", merge_sha
    ).stdout
    assert plain == ""  # non -m diff-tree is empty on a merge commit
    eligible, reason = gate.module.classify_docs_only([merge_sha])
    assert not eligible
    assert "ineligible path tools/feature.py" in reason


def test_real_git_rename_into_docs_is_ineligible(gate, tmp_path, monkeypatch):
    repo = _init_real_repo(tmp_path, monkeypatch, gate)
    _write_repo_file(repo, "README.md", "# Life Index\n")
    _write_repo_file(repo, "foo.py", "print(1)\n")
    _write_repo_file(repo, "docs/API.md", "# API\n")
    _commit_repo(repo, "initial")
    _git_cli(repo, "mv", "foo.py", "docs/foo.md")
    rename_sha = _commit_repo(repo, "rename")
    eligible, reason = gate.module.classify_docs_only([rename_sha])
    assert not eligible
    assert "non-content-only" in reason or "ineligible path" in reason


def test_real_git_empty_commit_is_ineligible(gate, tmp_path, monkeypatch):
    repo = _init_real_repo(tmp_path, monkeypatch, gate)
    _write_repo_file(repo, "README.md", "# Life Index\n")
    _commit_repo(repo, "initial")
    _git_cli(repo, "commit", "-q", "--allow-empty", "-m", "empty")
    empty_sha = _git_cli(repo, "rev-parse", "HEAD").stdout.strip()
    eligible, reason = gate.module.classify_docs_only([empty_sha])
    assert not eligible
    assert reason == f"empty diff for {empty_sha[:12]}"


def test_real_git_code_commit_and_revert_in_same_range_is_ineligible(gate, tmp_path, monkeypatch):
    repo = _init_real_repo(tmp_path, monkeypatch, gate)
    _write_repo_file(repo, "README.md", "# Life Index\n")
    _write_repo_file(repo, "tools/example.py", "x = 1\n")
    base_sha = _commit_repo(repo, "initial")
    _write_repo_file(repo, "tools/example.py", "x = 2\n")
    code_sha = _commit_repo(repo, "change code")
    _write_repo_file(repo, "tools/example.py", "x = 1\n")
    revert_sha = _commit_repo(repo, "revert code")
    assert _git_cli(repo, "diff", "--name-only", base_sha, revert_sha).stdout.strip() == ""
    eligible, reason = gate.module.classify_docs_only([code_sha, revert_sha])
    assert not eligible
    assert "ineligible path tools/example.py" in reason


# ── Parallel xdist workers & fail-closed hook verdict reuse ──────────────────


def test_gate_pytest_workers_bounds_full_and_skips_docs_tier(gate, monkeypatch):
    monkeypatch.delenv("GATE_PYTEST_WORKERS", raising=False)
    monkeypatch.setattr(gate.module.os, "cpu_count", lambda: 16)
    assert gate.module.gate_pytest_workers(targets=None) == 4
    assert gate.module.gate_pytest_workers(targets=gate.module.DOCS_TEST_TARGETS) is None

    monkeypatch.setenv("GATE_PYTEST_WORKERS", "6")
    assert gate.module.gate_pytest_workers(targets=None) == 6
    monkeypatch.setenv("GATE_PYTEST_WORKERS", "1")
    assert gate.module.gate_pytest_workers(targets=None) is None
    monkeypatch.setenv("GATE_PYTEST_WORKERS", "0")
    assert gate.module.gate_pytest_workers(targets=None) is None


def test_pytest_argv_and_linux_script_include_xdist_when_workers_set(gate):
    junit = gate.tmp / "junit.xml"
    basetemp = gate.tmp / "basetemp"
    argv = gate.module.pytest_argv(junit, basetemp, coverage=True, workers=6)
    assert "-n" in argv and argv[argv.index("-n") + 1] == "6"
    assert "--dist" in argv and argv[argv.index("--dist") + 1] == "loadscope"

    script = gate.module.linux_leg_script(HEAD_SHA, "/mnt/c/repo/.git", workers=6)
    assert " -m pytest tests --ignore=tests/benchmark -n 6 --dist loadscope " in script

    docs_argv = gate.module.pytest_argv(
        junit, basetemp, coverage=False, targets=gate.module.DOCS_TEST_TARGETS, workers=None
    )
    assert "-n" not in docs_argv


def _write_verdict_file(
    report_dir: Path,
    sha: str,
    outgoing: list[str],
    *,
    mode: str = "full",
    outcome: str = "pass",
    exit_code: int = 0,
    complete: bool = True,
    interrupted: bool = False,
    recorded_epoch: float = 1000.0,
    linux_leg: str = "run",
    tripwire: str = "unchanged (files=10:abc)",
    legs_count: int | None = None,
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    expected_legs = (2 if os.name == "nt" else 1) if legs_count is None else legs_count
    legs = [
        {
            "platform": "windows" if os.name == "nt" else "native",
            "passed": True,
            "tripwire": tripwire,
        },
    ]
    if expected_legs >= 2:
        legs.append({"platform": "linux", "passed": True, "tripwire": tripwire})
    payload = {
        "gate": "life-index-gate",
        "mode": mode,
        "outcome": outcome,
        "exit_code": exit_code,
        "complete": complete,
        "interrupted": interrupted,
        "recorded_at": "2026-12-20T15:00:00+00:00",
        "recorded_epoch": recorded_epoch,
        "candidate_sha": sha,
        "outgoing_commits": outgoing,
        "linux_leg": linux_leg,
        "legs": legs,
    }
    path = report_dir / f"{sha}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_find_reusable_verdict_accepts_exact_fresh_pass_and_fails_closed(gate, tmp_path):
    outgoing = [HEAD_SHA]
    _write_verdict_file(tmp_path, HEAD_SHA, outgoing, recorded_epoch=1000.0)

    # Exact fresh match passes for full, docs, and fast.
    reused, desc = gate.module.find_reusable_verdict(
        HEAD_SHA,
        outgoing,
        "full",
        no_linux=False,
        now_epoch=1120.0,
        ttl_seconds=1800,
        report_dir=tmp_path,
    )
    assert reused == tmp_path / f"{HEAD_SHA}.json"
    assert "mode=full" in desc

    # Expired fails closed.
    reused, reason = gate.module.find_reusable_verdict(
        HEAD_SHA,
        outgoing,
        "full",
        no_linux=False,
        now_epoch=3000.0,
        ttl_seconds=1800,
        report_dir=tmp_path,
    )
    assert reused is None and "expired" in reason

    # Outgoing commit mismatch fails closed.
    reused, reason = gate.module.find_reusable_verdict(
        HEAD_SHA,
        [C_OLD, HEAD_SHA],
        "full",
        no_linux=False,
        now_epoch=1100.0,
        ttl_seconds=1800,
        report_dir=tmp_path,
    )
    assert reused is None and "outgoing" in reason

    # Weaker mode (docs cannot satisfy full) fails closed.
    _write_verdict_file(tmp_path, HEAD_SHA, outgoing, mode="docs", recorded_epoch=1000.0)
    reused, reason = gate.module.find_reusable_verdict(
        HEAD_SHA,
        outgoing,
        "full",
        no_linux=False,
        now_epoch=1100.0,
        ttl_seconds=1800,
        report_dir=tmp_path,
    )
    assert reused is None and "weaker" in reason

    # Changed tripwire fails closed.
    _write_verdict_file(
        tmp_path, HEAD_SHA, outgoing, tripwire="CHANGED (a -> b)", recorded_epoch=1000.0
    )
    reused, reason = gate.module.find_reusable_verdict(
        HEAD_SHA,
        outgoing,
        "full",
        no_linux=False,
        now_epoch=1100.0,
        ttl_seconds=1800,
        report_dir=tmp_path,
    )
    assert reused is None and "tripwire" in reason

    # Incomplete or failed fails closed.
    _write_verdict_file(tmp_path, HEAD_SHA, outgoing, complete=False, recorded_epoch=1000.0)
    reused, _ = gate.module.find_reusable_verdict(
        HEAD_SHA,
        outgoing,
        "full",
        no_linux=False,
        now_epoch=1100.0,
        ttl_seconds=1800,
        report_dir=tmp_path,
    )
    assert reused is None


def test_hook_reuses_fresh_full_verdict_unless_no_cache_or_full_forced(gate, monkeypatch, capsys):
    # First run full gate manually to populate REPORT_DIR/<sha>.json.
    assert run_gate(gate) == 0
    prior_pytest_calls = len(
        [call for call in gate.rec.calls if "-m" in call.argv and "pytest" in call.argv]
    )
    assert prior_pytest_calls == 1

    # Now push the exact same commit through --from-hook: verdict is reused (zero new pytest calls).
    monkeypatch.setattr(
        sys, "stdin", io.StringIO(f"refs/heads/main {HEAD_SHA} refs/heads/main {REMOTE_SHA}\n")
    )
    assert gate.module.main(["--from-hook", "origin", "https://example/repo.git"]) == 0
    out = capsys.readouterr().out
    assert "reusing fresh PASS verdict" in out
    after_reuse_calls = len(
        [call for call in gate.rec.calls if "-m" in call.argv and "pytest" in call.argv]
    )
    assert after_reuse_calls == prior_pytest_calls

    # --no-cache forces a fresh gate execution.
    monkeypatch.setattr(
        sys, "stdin", io.StringIO(f"refs/heads/main {HEAD_SHA} refs/heads/main {REMOTE_SHA}\n")
    )
    assert (
        gate.module.main(["--from-hook", "--no-cache", "origin", "https://example/repo.git"]) == 0
    )
    after_nocache_calls = len(
        [call for call in gate.rec.calls if "-m" in call.argv and "pytest" in call.argv]
    )
    assert after_nocache_calls == prior_pytest_calls + 1
