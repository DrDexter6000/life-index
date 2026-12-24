#!/usr/bin/env python3
"""Shared journal path normalization helpers."""

import os
from pathlib import Path
from typing import Any, Dict


def _normalize_slashes(path: Path | str) -> str:
    return str(path).replace("\\", "/")


def _normcase_relative(path_obj: Path, base_obj: Path) -> str | None:
    """Case-insensitive lexical relative computation, or ``None`` when unprovable.

    Windows paths are case-insensitive on the filesystem but
    ``Path.relative_to`` compares case-sensitively, so a cache row written
    under ``d:\\...`` and a root spelled ``D:\\...`` (or any component-case
    drift) lexical-fails and used to leak an absolute path. The case-normalized
    strings prove containment; the relative tail is sliced from the original
    spellings, which is only sound when the case mapping preserved both
    strings' lengths (it almost always does; length-changing casefolds stay
    ``None`` and fall through to the resolve attempt below).
    """
    path_str = str(path_obj)
    base_str = str(base_obj)
    norm_path = os.path.normcase(path_str)
    norm_base = os.path.normcase(base_str)
    if len(norm_path) != len(path_str) or len(norm_base) != len(base_str):
        return None
    if norm_path == norm_base:
        return "."
    base_prefix = norm_base if norm_base.endswith(("/", "\\")) else norm_base + os.sep
    if not norm_path.startswith(base_prefix):
        return None
    rest = path_str[len(base_str) :].lstrip("/\\")
    return rest if rest else None


def _resolved_relative(path_obj: Path, base_obj: Path) -> str | None:
    """The relative path after ``resolve()``, or ``None`` when not applicable.

    Handles paths that only land inside ``base`` once the filesystem is
    consulted: symlinked directories, Windows short/aliased spellings, and
    similar. A path genuinely outside ``base`` still fails here, so the
    absolute fallback stays the final answer.
    """
    try:
        return _normalize_slashes(path_obj.resolve().relative_to(base_obj.resolve()))
    except (OSError, ValueError):
        return None


def safe_relative_path(path: Path | str, base: Path | str) -> str:
    """Return a normalized relative path when possible, else normalized absolute path.

    The fast path is a string-prefix comparison. It may only be used when its
    result is guaranteed identical to the lexical ``Path.relative_to`` rule:
    both arguments must already be ``Path`` objects, whose string form is
    normalized (separators collapsed, ``.`` removed). A raw string such as
    ``"foo//bar"`` keeps doubled separators, and the prefix fast path would
    then return a different relative string. Anything else falls back.

    The strings are compared as ``Path`` renders them, without rewriting
    separators: on POSIX a backslash is an ordinary filename character, not a
    separator, so ``Path("a\\b")`` is one component and is not under ``a``.

    When ``Path.relative_to`` raises ``ValueError``, two safe fallbacks run
    before the absolute answer: an ``os.path.normcase`` comparison (Windows
    drive-letter and component-case drift such as ``d:\\data\\...`` under
    ``D:\\data``), then a ``resolve()``-based computation (symlinked or
    otherwise un-normalized real locations). Only a path genuinely outside
    ``base`` ends up as the normalized absolute path.
    """
    if isinstance(path, Path) and isinstance(base, Path):
        prefix = str(base).rstrip(os.sep) + os.sep
        path_str = str(path)
        if path_str.startswith(prefix):
            return _normalize_slashes(path_str[len(prefix) :])
    path_obj = Path(path)
    base_obj = Path(base)
    try:
        return _normalize_slashes(path_obj.relative_to(base_obj))
    except ValueError:
        pass
    for fallback in (_normcase_relative, _resolved_relative):
        relative = fallback(path_obj, base_obj)
        if relative is not None:
            return relative
    return _normalize_slashes(path_obj)


def _looks_absolute(text: str) -> bool:
    """Whether one slash-normalized string is a host absolute path."""
    if text.startswith("/"):
        return True
    return len(text) >= 2 and text[1] == ":" and text[0].isalpha()


def normalize_candidate_rel_path(value: Path | str, *, base_dir: Path | None = None) -> str:
    """The contract-facing data-relative POSIX ``rel_path`` of one candidate value.

    The candidates JSON contract only ever exposes data-relative POSIX paths
    (such as ``Journals/YYYY/MM/...``):

    - A relative path passes through slash-normalized (rejecting ``..``
      traversal segments).
    - A host absolute path is accepted **only** when ``base_dir`` is provided
      and ``safe_relative_path(Path(value), base_dir)`` proves common-root
      containment (including ``normcase`` and ``resolve()`` normalization for
      Windows drive-letter case drift and relative ``LIFE_INDEX_DATA_DIR``).
    - Any absolute path that cannot be proved under ``base_dir`` (e.g. a stale
      cache row from a relocated old archive root) fails closed to ``""`` —
      callers drop it rather than guess by slicing ``/Journals/`` or leak a
      host absolute path.
    """
    raw = str(value).strip()
    text = _normalize_slashes(raw)
    while "//" in text:
        text = text.replace("//", "/")
    while text.startswith("./"):
        text = text[2:]
    if not text or text == ".":
        return ""
    if _looks_absolute(text):
        if base_dir is None:
            return ""
        rel = safe_relative_path(Path(raw), base_dir)
        while "//" in rel:
            rel = rel.replace("//", "/")
        while rel.startswith("./"):
            rel = rel[2:]
        if not rel or rel == "." or _looks_absolute(rel) or ".." in rel.split("/"):
            return ""
        return rel
    if ".." in text.split("/"):
        return ""
    return text


def build_journal_path_fields(
    file_path: Path | str, *, journals_dir: Path, user_data_dir: Path
) -> Dict[str, str]:
    """Build consistent absolute/user-relative/route-relative path fields."""
    path_obj = Path(file_path)

    absolute_path = _normalize_slashes(path_obj)

    rel_path = safe_relative_path(path_obj, user_data_dir)

    # Same prefix rule as ``safe_relative_path``: this runs for every result.
    prefix = str(journals_dir).rstrip(os.sep) + os.sep
    path_str = str(path_obj)
    try:
        if path_str.startswith(prefix):
            journal_route_path = _normalize_slashes(path_str[len(prefix) :])
        else:
            journal_route_path = _normalize_slashes(path_obj.relative_to(journals_dir))
    except ValueError:
        if rel_path.startswith("Journals/"):
            journal_route_path = rel_path[len("Journals/") :]
        else:
            journal_route_path = rel_path

    return {
        "path": absolute_path,
        "rel_path": rel_path,
        "journal_route_path": journal_route_path,
    }


def merge_journal_path_fields(
    payload: Dict[str, Any],
    file_path: Path | str,
    *,
    journals_dir: Path,
    user_data_dir: Path,
) -> Dict[str, Any]:
    """Return payload merged with normalized path fields."""
    result = dict(payload)
    result.update(
        build_journal_path_fields(file_path, journals_dir=journals_dir, user_data_dir=user_data_dir)
    )
    return result
