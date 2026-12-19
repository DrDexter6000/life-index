"""Neutral, read-only git freshness and worktree probes shared by callers.

The probes never mutate repository state: they only run read-only git
subcommands (``rev-parse``, ``ls-remote``, ``rev-list``, ``status``) — never
``fetch`` / ``pull`` / ``reset``. Setting ``LIFE_INDEX_NO_NET=1`` skips every
remote/upstream probe; callers that include worktree state still get the
local dirty-worktree report offline.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

GIT_TIMEOUT_SECONDS = 5

GitRunner = Callable[[Path, list[str]], subprocess.CompletedProcess[str]]

_NO_NET_ERROR = "disabled by LIFE_INDEX_NO_NET"


def run_git_local(
    checkout: Path,
    args: list[str],
    *,
    timeout: int = GIT_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    """Run one read-only git subcommand inside ``checkout``."""
    return subprocess.run(
        ["git", *args],
        cwd=checkout,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def detect_git_worktree_status(
    checkout: Path,
    *,
    run_git: GitRunner | None = None,
) -> dict[str, Any]:
    """Report dirty-worktree state via ``git status --porcelain`` (read-only)."""
    runner = run_git or run_git_local
    try:
        result = runner(checkout, ["--no-optional-locks", "status", "--porcelain"])
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "git status failed").strip()
            return {
                "git_worktree_dirty": None,
                "git_worktree_dirty_count": None,
                "git_worktree_dirty_error": detail,
            }
        dirty_lines = [line for line in result.stdout.splitlines() if line.strip()]
        return {
            "git_worktree_dirty": bool(dirty_lines),
            "git_worktree_dirty_count": len(dirty_lines),
            "git_worktree_dirty_error": None,
        }
    except Exception as exc:
        return {
            "git_worktree_dirty": None,
            "git_worktree_dirty_count": None,
            "git_worktree_dirty_error": str(exc),
        }


def _not_applicable_status(include_worktree: bool) -> dict[str, Any]:
    status: dict[str, Any] = {
        "git_freshness": "not_applicable",
        "git_upstream": None,
        "git_behind_count": None,
        "git_ahead_count": None,
        "git_error": None,
    }
    if include_worktree:
        status.update(
            {
                "git_worktree_dirty": False,
                "git_worktree_dirty_count": 0,
                "git_worktree_dirty_error": None,
            }
        )
    return status


def detect_git_freshness(
    checkout: Path | None,
    *,
    run_git: GitRunner | None = None,
    include_worktree: bool = False,
) -> dict[str, Any]:
    """Compare a local checkout against its upstream without updating refs.

    When ``include_worktree=True`` the result also carries the dirty-worktree
    fields from :func:`detect_git_worktree_status`, computed before the
    offline gate so a dirty checkout is still reported under
    ``LIFE_INDEX_NO_NET=1``.
    """
    runner = run_git or run_git_local
    if checkout is None or (include_worktree and not (checkout / ".git").exists()):
        return _not_applicable_status(include_worktree)

    worktree_status: dict[str, Any] = {}
    if include_worktree:
        worktree_status = detect_git_worktree_status(checkout, run_git=runner)

    if os.environ.get("LIFE_INDEX_NO_NET") == "1":
        return {
            "git_freshness": "unknown",
            "git_upstream": None,
            "git_behind_count": None,
            "git_ahead_count": None,
            "git_error": _NO_NET_ERROR,
            **worktree_status,
        }

    try:
        upstream_result = runner(
            checkout,
            ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        )
        upstream = upstream_result.stdout.strip() if upstream_result.returncode == 0 else ""
        if not upstream:
            ref_result = runner(checkout, ["rev-parse", "--verify", "origin/main"])
            upstream = "origin/main" if ref_result.returncode == 0 else ""
        if not upstream:
            return {
                "git_freshness": "unknown",
                "git_upstream": None,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": "No upstream branch or origin/main ref found",
                **worktree_status,
            }

        if "/" not in upstream:
            return {
                "git_freshness": "unknown",
                "git_upstream": upstream,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": (
                    "Upstream is not a remote-tracking branch; run "
                    "life-index upgrade --plan --json."
                ),
                **worktree_status,
            }

        remote, branch = upstream.split("/", 1)
        local_upstream_result = runner(checkout, ["rev-parse", upstream])
        if local_upstream_result.returncode != 0:
            detail = (
                local_upstream_result.stderr
                or local_upstream_result.stdout
                or "local upstream ref was not found"
            ).strip()
            return {
                "git_freshness": "unknown",
                "git_upstream": upstream,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": f"{detail}; run life-index upgrade --plan --json.",
                **worktree_status,
            }

        remote_result = runner(checkout, ["ls-remote", "--heads", remote, branch])
        if remote_result.returncode != 0:
            detail = (remote_result.stderr or remote_result.stdout or "remote probe failed").strip()
            return {
                "git_freshness": "unknown",
                "git_upstream": upstream,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": f"{detail}; run life-index upgrade --plan --json.",
                **worktree_status,
            }

        expected_ref = f"refs/heads/{branch}"
        remote_head = next(
            (
                parts[0]
                for line in remote_result.stdout.splitlines()
                if len(parts := line.split()) >= 2 and parts[1] == expected_ref
            ),
            None,
        )
        local_upstream_head = local_upstream_result.stdout.strip()
        if not remote_head:
            return {
                "git_freshness": "unknown",
                "git_upstream": upstream,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": ("Remote branch was not found; run life-index upgrade --plan --json."),
                **worktree_status,
            }
        if remote_head != local_upstream_head:
            return {
                "git_freshness": "unknown",
                "git_upstream": upstream,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": (
                    "Remote tip differs from the local tracking ref; exact ancestry is "
                    "unknown without updating refs. Run life-index upgrade --plan --json."
                ),
                **worktree_status,
            }

        count_result = runner(
            checkout,
            ["rev-list", "--left-right", "--count", f"HEAD...{upstream}"],
        )
        if count_result.returncode != 0:
            detail = (count_result.stderr or count_result.stdout or "git rev-list failed").strip()
            return {
                "git_freshness": "unknown",
                "git_upstream": upstream,
                "git_behind_count": None,
                "git_ahead_count": None,
                "git_error": detail,
                **worktree_status,
            }

        ahead_text, behind_text = count_result.stdout.strip().split()[:2]
        ahead = int(ahead_text)
        behind = int(behind_text)
        return {
            "git_freshness": "behind" if behind > 0 else "current",
            "git_upstream": upstream,
            "git_behind_count": behind,
            "git_ahead_count": ahead,
            "git_error": None,
            **worktree_status,
        }
    except Exception as exc:
        return {
            "git_freshness": "unknown",
            "git_upstream": None,
            "git_behind_count": None,
            "git_ahead_count": None,
            "git_error": str(exc),
            **worktree_status,
        }
