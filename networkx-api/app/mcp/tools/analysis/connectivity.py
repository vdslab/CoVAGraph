"""Connectivity queries; they save ids and flags as attributes but never extract or switch."""

from typing import Annotated, Literal

from pydantic import Field

from app.core.database import get_db_context
from app.core.decorators import handle_tool_errors
from app.core.mcp import READ_ONLY, mcp
from app.logic import connectivity, dependencies

NetworkId = Annotated[int, Field(description="ID of the network to analyze.")]
ComponentLimit = Annotated[
    int,
    Field(
        ge=1,
        le=100,
        description="How many components to list, largest first. `count` and `size_distribution` (component size -> how many components have it) always cover all of them.",
    ),
]
NodeLimit = Annotated[
    int,
    Field(
        ge=1,
        le=500,
        description="How many node IDs to list per component; `omitted_nodes` says how many more it has. Raise only when the members themselves are needed.",
    ),
]
ListLimit = Annotated[
    int,
    Field(
        ge=1,
        le=500,
        description="How many to list. `count` is always the total and `omitted` the number not listed.",
    ),
]


@mcp.tool()
@handle_tool_errors
def analysis_connected_components(
    network_id: NetworkId, limit: ComponentLimit = 10, node_limit: NodeLimit = 50
) -> dict:
    """List the connected components of an undirected graph, largest first.

    Each listed component has its `size` and member `node_ids`. Isolates are
    one-node components; an empty graph has no components. Saves each node's
    component id as node attribute 'connected_component': "0" is the largest
    component, "1" the next. Colour by it with CATEGORICAL, or extract the
    largest component with `subgraph_extract_filter` (categories ["0"]).
    No subgraph or visualization change is made.
    Use weakly/strongly connected components for a directed network.
    """
    with get_db_context() as db:
        return connectivity.components(
            network_id, db, "connected_components", limit, node_limit, save=True
        )


@mcp.tool()
@handle_tool_errors
def analysis_weakly_connected_components(
    network_id: NetworkId, limit: ComponentLimit = 10, node_limit: NodeLimit = 50
) -> dict:
    """List directed graph components connected when edge direction is ignored.

    Use for groups joined by any chain of edges. This does NOT imply mutual
    directed reachability. Returns largest groups first without extracting or
    changing the active network. Requires a directed graph. Saves each node's
    group id as node attribute 'weakly_connected_component' ("0" is the
    largest group, "1" the next).
    """
    with get_db_context() as db:
        return connectivity.components(
            network_id, db, "weakly_connected_components", limit, node_limit, save=True
        )


@mcp.tool()
@handle_tool_errors
def analysis_strongly_connected_components(
    network_id: NetworkId, limit: ComponentLimit = 10, node_limit: NodeLimit = 50
) -> dict:
    """List groups in which every node can reach every other along directed edges.

    Requires a directed graph. Isolates are one-node groups. Lists the
    largest groups first. Saves each node's group id as node attribute
    'strongly_connected_component' ("0" is the largest group, "1" the next).
    Does not extract subgraphs or change the view.
    """
    with get_db_context() as db:
        return connectivity.components(
            network_id,
            db,
            "strongly_connected_components",
            limit,
            node_limit,
            save=True,
        )


@mcp.tool()
@handle_tool_errors
def analysis_bridges(network_id: NetworkId, limit: ListLimit = 50) -> dict:
    """Find undirected edges whose removal increases the number of components.

    Each bridge is returned as a pair of node IDs. Works on disconnected graphs;
    self-loops are never bridges. Saves edge attribute 'is_bridge' ('true' or
    'false' on every edge), so bridges can be coloured or widened with the edge
    styling tools. No edge is removed or styled by this call.
    """
    with get_db_context() as db:
        return connectivity.bridges(network_id, db, limit, save=True)


@mcp.tool()
@handle_tool_errors
def analysis_articulation_points(network_id: NetworkId, limit: ListLimit = 50) -> dict:
    """Find undirected nodes whose removal increases the number of components.

    Useful for structural bottlenecks. Lists the points whose removal splits off
    the most pieces first (`pieces_added`). Saves node attribute
    'is_articulation_point' ('true' or 'false' on every node) for colouring.
    Does not remove nodes, extract a subgraph, or change the visualization.
    Supports disconnected graphs.
    This measures a different property from betweenness centrality.
    """
    with get_db_context() as db:
        return connectivity.articulation_points(network_id, db, limit, save=True)


@mcp.tool(annotations=READ_ONLY)
@handle_tool_errors
def analysis_transitivity(network_id: NetworkId) -> dict:
    """Return global unweighted triangle closure for an undirected graph.

    Three times the triangle count divided by the number of connected triples.
    This differs from the average local clustering coefficient. Returns zero if
    no connected triples exist. Self-loops are ignored. Read-only; saves nothing.
    """
    with get_db_context() as db:
        return connectivity.transitivity(network_id, db)


@mcp.tool()
@handle_tool_errors
def analysis_dag(network_id: NetworkId, limit: ListLimit = 50) -> dict:
    """Check for a directed acyclic graph. On a nonempty DAG save dag_layer
    (zero-based topological generations, increasing along edges) for layout_multipartite.
    Return the layer count and one longest unweighted path by hop count. Only
    the first limit node IDs are listed. A cycle or undirected graph saves nothing.
    """
    with get_db_context() as db:
        return dependencies.dag_summary(network_id, db, limit)


@mcp.tool()
@handle_tool_errors
def analysis_reachability(
    network_id: NetworkId,
    node_id: Annotated[
        str, Field(description="Exact starting node ID, excluded from results.")
    ],
    direction: Annotated[
        Literal["incoming", "outgoing"],
        Field(
            description="incoming finds all nodes that can reach this node. outgoing follows arrows from it. Both include indirect connections."
        ),
    ],
    limit: ListLimit = 50,
) -> dict:
    """Find directed ancestors or descendants, even in cycles. Save a true/false
    category on all nodes for filtering, replacing the previous result for this
    direction. List up to limit matches in node ID order.
    """
    with get_db_context() as db:
        return dependencies.reachability(network_id, db, node_id, direction, limit)
