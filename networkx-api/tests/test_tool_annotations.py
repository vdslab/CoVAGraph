"""`readOnlyHint` marks the tools that change nothing a user could see.

A client may run a read-only tool without asking, so a tool that stores an
attribute, a style or a layout must never carry it.
"""

import asyncio

import app.mcp.tools  # noqa: F401  (registers the tools)
from app.core.mcp import mcp


def _read_only() -> set[str]:
    tools = asyncio.run(mcp.list_tools())
    return {t.name for t in tools if t.annotations and t.annotations.read_only_hint}


def test_lookups_are_read_only():
    assert {
        "network_get_info",
        "network_list_node_attributes",
        "node_get_details",
        "subgraph_list",
        "visualization_get_state",
        "layout_suggest_parameters",
        "analysis_shortest_path",
    } <= _read_only()


def test_tools_that_store_are_not_read_only():
    # Each of these writes: a derived attribute, coordinates, a style,
    # a subgraph, the active network.
    writers = {
        "analysis_pagerank",
        "analysis_bridges",
        "analysis_triangles",
        "analysis_single_source_distances",
        "analysis_structural_holes",
        "layout_spring",
        "visualization_generate",
        "visualization_set_node_color",
        "visualization_highlight",
        "subgraph_extract_nodes",
        "visualization_switch_network",
        "network_update_metadata",
        "node_update_label",
    }
    assert not writers & _read_only()
