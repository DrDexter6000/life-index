"""Program identity helpers shared by the CLI and skill delivery.

Answers three questions about the running Life Index program without network
access: which package version is installed, which git commit the program
checkout is at (if any), and where the ``life-index`` console command lives
relative to the current interpreter. ``tools.__main__`` exposes them through
``life-index --version``; ``tools.sync_skill`` records them in the delivered
``LAUNCHER.json``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .bootstrap_manifest import get_manifest_version

GIT_COMMIT_TIMEOUT_SECONDS = 5
GIT_COMMIT_LENGTH = 40
GIT_COMMIT_HEXDIGITS = frozenset("0123456789abcdef")


def get_package_version() -> str:
    """Return the bootstrap-manifest version when present, else the installed version."""
    manifest_version = get_manifest_version()
    if manifest_version:
        return manifest_version

    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as package_version

    try:
        return package_version("life-index")
    except PackageNotFoundError:
        return "dev"


def find_program_checkout() -> Path | None:
    """Return the checkout root that contains the running tools package, or None.

    A wheel install keeps the package inside site-packages: that root has no
    ``.git`` and no bootstrap manifest beside it, so it is not a checkout.
    """
    package_root = Path(__file__).resolve().parents[2]
    if (package_root / ".git").exists() and (package_root / "bootstrap-manifest.json").is_file():
        return package_root
    return None


def get_program_commit() -> str | None:
    """Full 40-char git commit of the program checkout; None when unavailable.

    Local ``git rev-parse HEAD`` only: bounded timeout, no network, never raises.
    """
    checkout = find_program_checkout()
    if checkout is None:
        return None
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=checkout,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=GIT_COMMIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    if result.returncode != 0:
        return None
    commit = result.stdout.strip()
    if len(commit) == GIT_COMMIT_LENGTH and set(commit) <= GIT_COMMIT_HEXDIGITS:
        return commit
    return None


def resolve_console_launcher() -> Path | None:
    """Absolute path of the ``life-index`` console command beside the interpreter.

    The interpreter directory is taken without resolving symlinks: a venv
    ``python`` is a symlink to the system interpreter on POSIX, and following
    it would miss the venv's own console script or even pick up an unrelated
    ``life-index`` installed next to the system interpreter.
    """
    executable_name = "life-index.exe" if os.name == "nt" else "life-index"
    candidate = Path(sys.executable).absolute().parent / executable_name
    if candidate.is_file():
        return candidate
    return None
