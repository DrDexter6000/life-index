#!/usr/bin/env python3
"""Backward-compatibility re-export shim for Index Tree node enumeration.

The canonical implementation now lives in
:mod:`tools.index_tree.navigation`; this module re-exports its public surface
so existing ``tools.generate_index.navigation`` imports keep working. Only
public names cross the package boundary here (R2).
"""

from tools.index_tree.navigation import (
    IndexNode,
    build_month_node_ref,
    check_index_tree_freshness,
    enumerate_index_nodes,
    index_node_ref_for_date,
    index_node_refs_for_range,
    resolve_month_dir_from_ref,
)

__all__ = [
    "IndexNode",
    "build_month_node_ref",
    "check_index_tree_freshness",
    "enumerate_index_nodes",
    "index_node_ref_for_date",
    "index_node_refs_for_range",
    "resolve_month_dir_from_ref",
]
