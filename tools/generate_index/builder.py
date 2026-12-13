#!/usr/bin/env python3
"""Backward-compatibility re-export shim for the Index Tree model builder.

The canonical implementation now lives in :mod:`tools.index_tree.builder`;
this module re-exports its public surface so existing
``tools.generate_index.builder`` imports keep working. Only public names cross
the package boundary here (R2): the historical ``_entry_ref`` name is restored
by assignment, not by a private import.
"""

from tools.index_tree.builder import (
    NAVIGABLE_SIGNALS,
    build_entry_ref,
    build_index_tree_model,
    safe_relative_path,
)

# Historical underscore alias for ``build_entry_ref``: callers that imported
# ``tools.generate_index.builder._entry_ref`` keep working without a private
# cross-package import.
_entry_ref = build_entry_ref

__all__ = [
    "NAVIGABLE_SIGNALS",
    "build_entry_ref",
    "build_index_tree_model",
    "safe_relative_path",
]
