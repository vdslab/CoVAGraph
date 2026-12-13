from typing import Annotated, Optional

from pydantic import Field

from app.core.database import get_db_context
from app.core.decorators import handle_tool_errors
from app.core.mcp import READ_ONLY, mcp
from app.logic import reduction


@mcp.tool(annotations=READ_ONLY)
@handle_tool_errors
def subgraph_suggest_reduction(
    network_id: Annotated[int, Field(description="The ID of the network to shrink.")],
    target_nodes: Annotated[
        Optional[int],
        Field(
            ge=2,
            description="Roughly how many nodes the reduced network should keep. Omit to use the default, a size that lays out comfortably. It only chooses the k-core level and the degree cut-off; the other candidates have a fixed size.",
        ),
    ] = None,
) -> dict:
    """Measure ways to shrink a large network, without creating anything.

    Read-only. For each candidate it reports the node and edge counts that would
    remain, what is dropped and what is kept, and the tool and arguments that
    would apply it. The largest connected part, a k-core (with the sizes of the
    other k levels, `other_k`) and the most connected nodes are
    `subgraph_extract_filter` calls on an attribute that the analysis under
    `first` saves (`connected_component`, `core_number`, `degree_centrality`):
    call `first` unless that attribute was already saved on this network, then
    the extraction. For categorical attributes with only a few values it gives
    the size of each group (`subgraph_extract_filter`; replace `<value>` with
    the chosen values), and, for a dense network, edge
    backbones that keep every node but only its k strongest edges
    (`subgraph_edge_backbone`, with the edges and connected parts each k
    leaves; the remedy for a hairball). A candidate is omitted when it does not
    apply, e.g. the network is already connected, or would keep every node.

    Each node-dropping candidate carries `impact`, what it would lose: the
    shares of nodes and edges kept, `new_pieces` (connected pieces the cut
    creates, `isolated_created` of them single nodes), and, against the groups
    named in `groups_by` (the latest community attribute, else a Louvain
    partition computed only for this check), the groups almost entirely
    dropped and the range of shares the groups keep. `impact.issues` names the
    losses: `fragments` (links are cut, so paths, distances and components
    change), `drops_groups` (whole groups disappear, so the reduced network no
    longer shows every group), `skews_groups` (groups keep very different
    shares, so comparisons between groups are biased). An empty list means
    nothing of that kind is lost. Backbone candidates report `fragments` only.
    Whether a loss matters depends on the user's question; say which apply.

    `large` says whether the network is above the size at which the default
    layout has to cut its iterations short (`large_threshold_nodes`).

    Present the candidates to the user and let them choose; reducing changes
    what every later analysis is computed on. Applying one is a call to the
    named tool (after `first`, when present); it creates the network without
    showing it.

    Returns:
        dict: {"nodes", "edges", "large", "large_threshold_nodes",
        "target_nodes", "candidates": [...], "attributes_omitted", "groups_by",
        "content"}
    """
    with get_db_context() as db:
        result = reduction.suggest_reductions(network_id, db, target_nodes)
        sizes = ", ".join(
            f"{c['method']} -> {c['nodes']} nodes"
            + (
                f" ({', '.join(c['impact']['issues'])})"
                if c.get("impact", {}).get("issues")
                else ""
            )
            for c in result["candidates"]
            if "nodes" in c
        )
        result["content"] = (
            f"Network {network_id} has {result['nodes']} nodes and "
            f"{result['edges']} edges"
            f"{' (large)' if result['large'] else ''}. "
            f"{len(result['candidates'])} reduction candidates"
            f"{': ' + sizes if sizes else ''}. Nothing was created."
        )
        return result
