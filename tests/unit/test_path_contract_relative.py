"""D7: the ``safe_relative_path`` fast path must match ``Path.relative_to``.

The old string-prefix fast path normalized separators but not other lexical
noise, so un-normalized string input (doubled separators, for example) returned
a different relative string than the previous implementation.

P0-2 hardening: when ``Path.relative_to`` lexical-fails, the fallback no longer
leaks an absolute path for a file that really sits under ``base`` — a
case-insensitive (``os.path.normcase``) comparison and a ``resolve()``-based
comparison run first, so Windows drive-letter/component-case drift and
symlinked locations still yield the relative form. A path genuinely outside
``base`` keeps the normalized absolute fallback.
"""

import sys
from pathlib import Path

import pytest

from tools.lib.path_contract import safe_relative_path


def _reference(path: Path | str, base: Path | str) -> str:
    """The implementation before the fast path and the safe fallbacks existed."""
    path_obj = Path(path)
    base_obj = Path(base)
    try:
        return str(path_obj.relative_to(base_obj)).replace("\\", "/")
    except ValueError:
        return str(path_obj).replace("\\", "/")


# Cases whose answer is platform-independent: either ``relative_to`` succeeds
# lexically, or the path is genuinely outside ``base`` and every fallback
# declines, keeping the absolute answer.
CASES = [
    ("Journals/2026/03/a.md", "Journals"),
    ("Journals/2026/03/a.md", "Journals/2026/03"),
    ("Journals\\2026\\03\\a.md", "Journals"),
    ("Journals//2026/03/a.md", "Journals"),
    ("Journals/2026//03///a.md", "Journals/2026"),
    ("Journals/2026/03/../03/a.md", "Journals"),
    ("Journals/./2026/03/a.md", "Journals"),
    ("Journals/2026/03/", "Journals/2026"),
    ("Journals/2026/03/a.md", "Journals/2026/03/"),
    ("Journals/2026/03/a.md", "Journals/2026/03"),
    ("Journals2/03/a.md", "Journals"),
    ("Journals/2026/03/a.md", "Journals/2026/03/a.md"),
    ("Journals", "Journals"),
    ("/tmp/life-index/Journals/2026/03/a.md", "/tmp/life-index"),
    ("/tmp/life-index/Journals/2026/03/a.md", "/tmp/life-index/Journals/"),
]


@pytest.mark.parametrize(("path", "base"), CASES)
def test_string_input_matches_previous_implementation(path: str, base: str) -> None:
    assert safe_relative_path(path, base) == _reference(path, base)


@pytest.mark.parametrize(("path", "base"), CASES)
def test_path_input_matches_previous_implementation(path: str, base: str) -> None:
    assert safe_relative_path(Path(path), Path(base)) == _reference(Path(path), Path(base))


# ---------------------------------------------------------------------------
# P0-2: case-insensitive fallback (Windows drive letters and components)
# ---------------------------------------------------------------------------

requires_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="Windows paths are case-insensitive"
)


@requires_windows
def test_windows_drive_letter_case_returns_relative() -> None:
    assert (
        safe_relative_path(Path("d:\\data\\Journals\\2026\\03\\a.md"), Path("D:\\data"))
        == "Journals/2026/03/a.md"
    )
    # Both Path objects and raw strings must re-anchor.
    assert safe_relative_path("d:\\data\\Journals\\2026\\03\\a.md", "D:\\data") == (
        "Journals/2026/03/a.md"
    )
    # The original spelling of the tail is preserved; only the mismatched
    # prefix is re-anchored.
    assert safe_relative_path(Path("D:\\Data\\Journals\\a.md"), Path("d:\\data")) == (
        "Journals/a.md"
    )


@requires_windows
def test_windows_component_case_returns_relative() -> None:
    assert (
        safe_relative_path(Path("Journals\\2026\\03\\a.md"), Path("journals")) == "2026/03/a.md"
    )
    assert safe_relative_path("journals/2026/03/a.md", "Journals") == "2026/03/a.md"


@requires_windows
def test_windows_case_insensitive_equal_paths_return_dot() -> None:
    assert safe_relative_path(Path("d:\\data"), Path("D:\\data")) == "."


@requires_windows
def test_windows_sibling_prefix_boundary_stays_absolute() -> None:
    """A shared case-normalized prefix without a separator boundary is not containment."""
    assert safe_relative_path(Path("d:\\database\\a.md"), Path("D:\\data")) == "d:/database/a.md"


@requires_windows
def test_windows_outside_base_keeps_absolute_fallback() -> None:
    assert safe_relative_path(Path("d:\\other\\a.md"), Path("D:\\data")) == "d:/other/a.md"


requires_posix = pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX case-sensitivity semantics only hold off-Windows"
)


@requires_posix
def test_posix_case_mismatch_stays_absolute() -> None:
    """POSIX paths are case-sensitive: a case mismatch is genuinely outside."""
    assert (
        safe_relative_path(Path("journals/2026/03/a.md"), Path("Journals"))
        == "journals/2026/03/a.md"
    )
    assert safe_relative_path("journals/2026/03/a.md", "Journals") == "journals/2026/03/a.md"


def test_symlinked_location_resolves_relative_to_base(tmp_path: Path) -> None:
    """The ``resolve()`` fallback re-anchors a path that only lands inside
    ``base`` once the filesystem is consulted."""
    real = tmp_path / "real" / "Journals" / "2026"
    real.mkdir(parents=True)
    (real / "a.md").write_text("entry", encoding="utf-8")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "real", target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable on this platform/account")
    assert (
        safe_relative_path(link / "Journals" / "2026" / "a.md", tmp_path / "real")
        == "Journals/2026/a.md"
    )
