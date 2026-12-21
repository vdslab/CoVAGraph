"""Edge backbone extraction (ADR 0040)."""

from typing import Annotated, Literal, Optional

from pydantic import Field

from app.core.database import get_db_context
from app.core.decorators import handle_tool_errors
from app.core.mcp import mcp
from app.logic.backbone import extract_backbone
from app.logic.dependencies import reduce_dag


@mcp.tool()
@handle_tool_errors
def subgraph_edge_backbone(
    network_id: Annotated[int, Field(description="Source network ID.")],
    method: Annotated[
        Literal["top_k", "threshold"],
        Field(
            description="top_k keeps, for every node, its k strongest edges (an edge stays if either end chose it). threshold keeps edges whose `attribute` (default: the imported weight, which must vary) is within min_weight..max_weight."
        ),
    ] = "top_k",
    k: Annotated[
        Optional[int],
        Field(
            ge=1,
            le=20,
            description="top_k only: strongest edges kept per node. Lower separates groups more and leaves more small parts; higher keeps more of the ties between groups.",
        ),
    ] = 3,
    min_weight: Annotated[
        Optional[float],
        Field(
            description="threshold only: the smallest value of `attribute` kept. Raising it keeps fewer, stronger edges."
        ),
    ] = None,
    max_weight: Annotated[
        Optional[float],
        Field(
            description="threshold only: the largest value of `attribute` kept. Omit for no upper bound."
        ),
    ] = None,
    attribute: Annotated[
        Optional[str],
        Field(
            description="threshold only: numeric edge attribute the threshold reads, e.g. a co-occurrence count from network_list_edge_attributes. Omit for the imported weight ('weight'). Layouts still weight edges by the imported weight only."
        ),
    ] = None,
    isolated: Annotated[
        Optional[Literal["keep", "drop"]],
        Field(
            description="What to do with nodes the threshold leaves with no edge: 'keep' them as isolated nodes or 'drop' them. Leave unset on the first call: if any node would be left without edges, nothing is created and the count is returned, so the user can choose (ask_user)."
        ),
    ] = None,
    description: Annotated[
        Optional[str], Field(description="Purpose of this backbone network.")
    ] = None,
) -> dict:
    """Thin out a dense network: keep every node but only its strongest edges.

    The cure for a hairball, where every node links to many others and no
    layout setting separates the groups: with only each node's closest ties
    left, groups of mutually similar nodes come apart. Strength is the imported
    edge weight; a network without varying weights uses the number of shared
    neighbours instead (reported as `strength`).

    Creates a child network and returns created_network_id with the edges,
    connected parts and largest part it has. It keeps the parent's positions
    and styles but does not change what is shown: call
    visualization_switch_network to show it, then a layout tool and
    visualization_generate to lay out the thinned edges.
    Metrics computed on it describe the thinned network.
    `subgraph_suggest_reduction` measures several k before you choose. To try a
    threshold on screen before creating anything, use visualization_set_filter
    with an edge condition; its `extract_with` gives the matching call.

    A threshold that leaves nodes without any edge creates nothing until
    `isolated` is given: the result has `needs_choice: "isolated"` and the count.
    """
    with get_db_context() as db:
        return extract_backbone(
            network_id,
            db,
            method,
            k,
            min_weight,
            description,
            attribute=attribute,
            max_weight=max_weight,
            isolated=isolated,
        )


@mcp.tool()
@handle_tool_errors
def subgraph_transitive_reduction(
    network_id: Annotated[int, Field(description="Source DAG network ID.")],
) -> dict:
    """Create a separate DAG removing edges implied by longer paths.
    Preserves directed reachability and all nodes, not direct counts or shortest
    distances. Ignores weights when selecting edges. Returns no child if already
    reduced. Use visualization_switch_network to show a created child.
    """
    with get_db_context() as db:
        return reduce_dag(network_id, db)
