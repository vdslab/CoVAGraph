"""Structure measurements; per-node and per-edge results are saved as attributes."""

from typing import Annotated, Optional

from pydantic import Field

from app.core.database import get_db_context
from app.core.decorators import handle_tool_errors
from app.core.mcp import READ_ONLY, mcp
from app.logic import structure_metrics

NetworkId = Annotated[int, Field(description="Network to measure.")]
Limit = Annotated[
    int,
    Field(
        ge=1,
        le=500,
        description="How many nodes to list, highest value first. The summary (min/max/mean/median, and the full histogram for small integer ranges) always covers every node, so raise this only when the individual values of more nodes are actually needed.",
    ),
]


@mcp.tool()
@handle_tool_errors
def analysis_core_number(network_id: NetworkId, limit: Limit = 20) -> dict:
    """Compute each node's core number and save it as node attribute 'core_number'.

    The core number is the largest k such that the node is in the k-core, the
    part of the network where every node has at least k neighbours inside it.
    Directed graphs use in-degree plus out-degree. Self-loops are ignored (counted in `self_loops_ignored`).
    Isolated nodes have core number zero. This measures cohesive structure, not
    shortest-path importance. Does not extract, switch or render.

    Returns the `limit` nodes with the highest core number in `core_numbers`,
    a `summary` of all nodes (its `distribution` maps core number -> node
    count), `omitted`, the number of nodes not listed, and `saved_attribute`.
    Map the attribute to colour or size, or extract a k-core with
    `subgraph_extract_filter` (a range with min=k on 'core_number').
    """
    with get_db_context() as db:
        return structure_metrics.core_numbers(network_id, db, limit, save=True)


@mcp.tool()
@handle_tool_errors
def analysis_triangles(
    network_id: NetworkId,
    nodes: Annotated[
        Optional[list[str]],
        Field(
            description="Exact node IDs to measure; omit/null for all nodes. A subset measures triangles in the full graph, not its induced subgraph, and is returned in full."
        ),
    ] = None,
    limit: Limit = 20,
) -> dict:
    """Count triangles incident to nodes in an undirected graph; ignore self-loops.

    Unweighted. When measuring all nodes, saves the counts as node attribute
    'triangles' (`saved_attribute`), returns the unique graph-wide triangle
    count, lists only the `limit` nodes in the most triangles, and summarizes
    the rest (`summary`, `omitted`). A `nodes` subset saves nothing, and its
    sum is not a graph-wide count.
    """
    with get_db_context() as db:
        return structure_metrics.triangle_counts(
            network_id, db, nodes, limit, save=True
        )


@mcp.tool()
@handle_tool_errors
def analysis_edge_betweenness(
    network_id: NetworkId,
    k: Annotated[
        Optional[int],
        Field(
            ge=1,
            description="Sample this many source nodes for approximation; omit/null for exact calculation. Must not exceed node count.",
        ),
    ] = None,
    normalized: Annotated[
        bool,
        Field(
            description="Normalize by the number of possible node pairs, accounting for direction."
        ),
    ] = True,
    weight: Annotated[
        Optional[str],
        Field(
            description="Edge distance/cost attribute. All costs must be positive and finite. Omit/null/'none' for unweighted; strength is not automatically treated as cost."
        ),
    ] = None,
    seed: Annotated[
        Optional[int],
        Field(
            description="Seed for sampling when k is set. Default 42; null uses fresh randomness."
        ),
    ] = 42,
    limit: Annotated[
        int,
        Field(
            ge=1,
            le=500,
            description="How many edges to list, highest betweenness first. `edge_count` and `omitted` report the rest.",
        ),
    ] = 20,
) -> dict:
    """Measure shortest-path traffic through each edge; save it as 'edge_betweenness'.

    Supports directed graphs. Exact computation can be expensive; use k for
    approximation and report that choice. Returns source/target/value records,
    highest first, and `saved_attribute`, an edge attribute every edge gets, so
    it can be mapped to edge width or colour. Does not remove edges, style,
    switch, or render.
    """
    with get_db_context() as db:
        return structure_metrics.edge_betweenness(
            network_id, db, k, normalized, weight, seed, limit, save=True
        )


@mcp.tool(annotations=READ_ONLY)
@handle_tool_errors
def analysis_modularity(
    network_id: NetworkId,
    attribute: Annotated[
        str,
        Field(
            description="Existing node attribute defining one community per node. Use the exact attribute returned by community detection. Every node needs a value."
        ),
    ],
    weight: Annotated[
        Optional[str],
        Field(
            description="Nonnegative finite edge strength attribute. Omit/null/'none' for unweighted."
        ),
    ] = None,
    resolution: Annotated[
        float,
        Field(
            gt=0,
            allow_inf_nan=False,
            description="Null-model resolution. Compare partitions using the same graph, weight and resolution.",
        ),
    ] = 1.0,
) -> dict:
    """Evaluate an existing partition's modularity without detecting new communities.

    Supports directed graphs. Zero total edge strength is undefined and rejected.
    A larger score does not prove a scientifically correct grouping; comparison
    requires consistent graph and settings. Read-only: saves and renders nothing.
    """
    with get_db_context() as db:
        return structure_metrics.partition_modularity(
            network_id, db, attribute, weight, resolution
        )


@mcp.tool(annotations=READ_ONLY)
@handle_tool_errors
def analysis_assortativity(
    network_id: NetworkId,
    attribute: Annotated[
        Optional[str],
        Field(
            description="Node attribute to test as well, with a value on every node. A text attribute (e.g. a community label) uses categorical assortativity; a numeric one uses numeric assortativity. Omit for degree assortativity only."
        ),
    ] = None,
) -> dict:
    """Measure whether linked nodes tend to be alike: degree, and optionally an attribute.

    Each coefficient ranges from -1 to 1: positive means similar nodes link
    (hubs to hubs, same group to same group), negative means dissimilar nodes
    link, near zero means no preference. One number for the whole network, so
    nothing is saved. Unweighted. A null coefficient is undefined, for example
    when every node has the same degree.
    """
    with get_db_context() as db:
        return structure_metrics.assortativity(network_id, db, attribute)
