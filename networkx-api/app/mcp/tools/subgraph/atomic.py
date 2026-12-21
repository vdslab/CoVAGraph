"""Extraction tools with no implicit visual side effects."""

from typing import Annotated, Optional

from pydantic import Field

from app.core.database import get_db_context
from app.core.decorators import handle_tool_errors
from app.core.mcp import mcp
from app.logic.extraction import extract_nodes
from app.logic.filter import get_nodes_by_filter, top_ranked_node_ids
from app.logic.subgraph import ego_node_ids
from app.schemas.filter import AttributeCondition


@mcp.tool()
@handle_tool_errors
def subgraph_extract_nodes(
    network_id: Annotated[int, Field(description="Source network ID.")],
    node_ids: Annotated[
        list[str],
        Field(
            min_length=1,
            description="Node IDs to retain, including all edges between them. Unknown IDs are rejected.",
        ),
    ],
    description: Annotated[
        str, Field(description="Purpose of this extracted network.")
    ] = "Subgraph",
) -> dict:
    """Extract an induced subgraph; return created_network_id without switching.

    Copies source attributes (derived metrics excluded) and the parent's
    positions and styles. Each call creates a fresh snapshot; it does not reuse
    an older result. Does not switch the view or render: to show the subgraph,
    call visualization_switch_network with created_network_id. Call a layout_*
    tool on it only to rearrange it.
    """
    with get_db_context() as db:
        return extract_nodes(network_id, node_ids, db, description)


@mcp.tool()
@handle_tool_errors
def subgraph_extract_filter(
    network_id: Annotated[int, Field(description="Source network ID.")],
    conditions: Annotated[
        list[AttributeCondition],
        Field(
            description='AND between attribute conditions; OR between categories and numeric ranges within each condition. For example [{"attribute_name": "degree_centrality", "ranges": [{"min": 0.5}]}] or [{"attribute_name": "louvain_community", "categories": ["0"]}]. There is no operator field. May be empty when top_n is given, to rank every node.',
        ),
    ] = [],
    rank_by: Annotated[
        Optional[str],
        Field(
            description="Numeric node attribute to rank by, highest first (e.g. 'degree_centrality', 'pagerank'). Requires top_n.",
        ),
    ] = None,
    top_n: Annotated[
        Optional[int],
        Field(
            ge=1,
            description="Keep only the top_n nodes by rank_by among those matching conditions. Ties are broken by node ID. Requires rank_by.",
        ),
    ] = None,
    description: Annotated[
        str, Field(description="Purpose of this extracted network.")
    ] = "Filtered subgraph",
) -> dict:
    """Extract matching nodes server-side without layout or view changes.

    Returns created_network_id. Empty matches are rejected. Prefer this over
    listing thousands of IDs in chat. Saved analysis attributes make most
    extractions a filter: a k-core is a range with min=k on 'core_number', the
    largest component is categories ["0"] on 'connected_component', and the
    most central nodes are rank_by plus top_n. Source data is copied, derived
    metrics are excluded; recompute metrics on the extracted network when needed.
    The parent's positions and styles are kept. Does not switch the view: show
    it with visualization_switch_network(created_network_id).
    """
    if not conditions and top_n is None:
        raise ValueError(
            "Give at least one condition, or rank_by with top_n to keep the "
            "highest-ranked nodes."
        )
    if (rank_by is None) != (top_n is None):
        raise ValueError(
            f"rank_by and top_n go together; got rank_by={rank_by!r}, top_n={top_n!r}."
        )
    with get_db_context() as db:
        matches = [row["id"] for row in get_nodes_by_filter(network_id, conditions, db)]
        if top_n is not None:
            matches = top_ranked_node_ids(network_id, matches, rank_by, top_n, db)
        return extract_nodes(network_id, matches, db, description)


@mcp.tool()
@handle_tool_errors
def subgraph_extract_ego(
    network_id: Annotated[int, Field(description="Source network ID.")],
    center_node_id: Annotated[
        str,
        Field(
            description="Exact ID of the center node; resolve a name with node_search."
        ),
    ],
    radius: Annotated[
        int,
        Field(
            ge=1,
            le=5,
            description="Hop radius: 1 = direct neighbours, 2 = neighbours of neighbours. Hops ignore edge direction.",
        ),
    ] = 1,
    description: Annotated[
        Optional[str], Field(description="Purpose of this extracted network.")
    ] = None,
) -> dict:
    """Extract the ego network of one node; return created_network_id without switching.

    Keeps the center, every node within `radius` hops (ignoring direction, so
    nodes pointing at the center count too) and the edges between them, with
    their direction. Copies attributes (derived metrics excluded) and the
    parent's positions and styles. Does not switch the view: show it with
    visualization_switch_network(created_network_id).
    """
    with get_db_context() as db:
        center, node_ids = ego_node_ids(network_id, center_node_id, radius, db)
        return extract_nodes(
            network_id,
            node_ids,
            db,
            description or f"Ego network of '{center}' (radius {radius}).",
        )


@mcp.tool()
@handle_tool_errors
def network_select(
    network_id: Annotated[
        int,
        Field(
            description="Existing network to use for subsequent analysis in this chat."
        ),
    ],
) -> dict:
    """Select the analysis context without computing a layout or drawing.

    The canvas retains its previous rendering until visualization_generate.
    Use created_network_id from extraction, or an ID returned by subgraph_list.
    """
    with get_db_context() as db:
        from common import models

        network = db.get(models.Network, network_id)
        if network is None:
            raise ValueError(f"Network {network_id} not found")
        return {
            "network_id": network_id,
            "content": "Analysis context selected; not rendered.",
        }
