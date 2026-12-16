"""Structure and partition measurements.

With `save=True` a per-node or per-edge result is also saved as a derived
attribute (ADR 0052) and its name returned as `saved_attribute`.
"""

import math

import networkx as nx

from app.core.graph_backend import gpu_call

from . import derived
from .attributes import load_node_attribute_values
from .paths import path_graph, require_node
from .result_shaping import shaped_per_node
from .utils.graph_builder import build_graph_from_db


def core_numbers(network_id, db, limit=None, save=False):
    graph = build_graph_from_db(network_id, db)
    # nx.core_number refuses self-loops; a node's link to itself does not tie
    # it to a group, so it is ignored.
    self_loops = nx.number_of_selfloops(graph)
    if self_loops:
        graph.remove_edges_from(list(nx.selfloop_edges(graph)))
    values = nx.core_number(graph)
    if limit is None:
        result = {"core_numbers": values}
    else:
        result = shaped_per_node(values, limit, key="core_numbers")
    result["is_directed"] = graph.is_directed()
    if self_loops:
        result["self_loops_ignored"] = self_loops
    if save:
        result["saved_attribute"] = derived.save_node_values(
            network_id,
            "core_number",
            values,
            db,
            derived_from="structure:core_number",
        )
    return result


def triangle_counts(network_id, db, nodes=None, limit=None, save=False):
    graph = build_graph_from_db(network_id, db)
    if graph.is_directed():
        raise ValueError("Triangle counts require an undirected graph")
    if nodes is not None:
        for node in nodes:
            require_node(graph, node)
    values = nx.triangles(graph, nodes=nodes)
    if nodes is not None:
        # An explicit subset is the question itself; return it whole.
        return {"triangles_by_node": values}
    if limit is None:
        result = {"triangles_by_node": values}
    else:
        result = shaped_per_node(values, limit, key="triangles_by_node")
    result["total_triangles"] = sum(values.values()) // 3
    if save:
        # Only a whole-network count is saved; a subset would leave the other
        # nodes looking like zero.
        result["saved_attribute"] = derived.save_node_values(
            network_id, "triangles", values, db, derived_from="structure:triangles"
        )
    return result


def edge_betweenness(
    network_id,
    db,
    k=None,
    normalized=True,
    weight=None,
    seed=42,
    limit=None,
    save=False,
):
    graph, weight = path_graph(network_id, db, weight)
    if weight and any(data[weight] <= 0 for _, _, data in graph.edges(data=True)):
        raise ValueError("Weighted betweenness requires strictly positive distances")
    if k is not None and (not isinstance(k, int) or not 1 <= k <= len(graph)):
        raise ValueError("k must be an integer between 1 and the node count")
    # nx-cugraph is right only for the exact, unweighted measure (ADR 0059).
    exact = k is None and weight is None
    backend = gpu_call(nx.edge_betweenness_centrality) if exact else {}
    values = nx.edge_betweenness_centrality(
        graph, k=k, normalized=normalized, weight=weight, seed=seed, **backend
    )
    # Highest traffic first, so a limited result keeps the edges that matter.
    ranked = sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))
    shown = ranked if limit is None else ranked[:limit]
    parameters = {"k": k, "normalized": normalized, "weight": weight, "seed": seed}
    result = {
        "edges": [
            {"source": source, "target": target, "value": value}
            for (source, target), value in shown
        ],
        "edge_count": len(values),
        "returned_count": len(shown),
        "omitted": len(values) - len(shown),
        "parameters": parameters,
        "is_directed": graph.is_directed(),
    }
    if save:
        result["saved_attribute"] = derived.save_edge_values(
            network_id,
            "edge_betweenness",
            values,
            db,
            directed=graph.is_directed(),
            derived_from="structure:edge_betweenness",
            params={**parameters, **backend},
            weight=weight,
        )
    return result


def partition_modularity(network_id, db, attribute, weight=None, resolution=1.0):
    if not math.isfinite(resolution) or resolution <= 0:
        raise ValueError("resolution must be finite and positive")
    weight = None if weight == "none" else weight
    graph = build_graph_from_db(network_id, db, weight_attribute=weight)
    labels = load_node_attribute_values(network_id, attribute, db)
    missing = set(graph) - set(labels)
    if missing:
        raise ValueError(
            f"Every node needs a partition value; missing: {sorted(missing)}"
        )
    groups = {}
    for node in graph:
        groups.setdefault(labels[node], set()).add(node)
    if weight:
        values = [data[weight] for _, _, data in graph.edges(data=True)]
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise ValueError("Modularity weights must be finite nonnegative strengths")
    if graph.size(weight=weight) == 0:
        raise ValueError("Modularity is undefined when total edge strength is zero")
    score = nx.community.modularity(
        graph, groups.values(), weight=weight, resolution=resolution
    )
    return {
        "modularity": score,
        "community_count": len(groups),
        "attribute": attribute,
        "weight": weight,
        "resolution": resolution,
        "is_directed": graph.is_directed(),
    }


def assortativity(network_id, db, attribute=None):
    """Degree assortativity, and optionally that of one node attribute.

    One number for the whole network, so nothing is saved. A text attribute
    uses `attribute_assortativity_coefficient`, a numeric one
    `numeric_assortativity_coefficient`.
    """
    graph = build_graph_from_db(network_id, db)
    if graph.number_of_edges() == 0:
        raise ValueError(
            "Assortativity needs at least one edge; this network has none."
        )
    result = {
        "degree_assortativity": _finite_or_none(
            nx.degree_assortativity_coefficient(graph)
        ),
        "is_directed": graph.is_directed(),
    }
    if attribute:
        values = load_node_attribute_values(network_id, attribute, db)
        if not values:
            raise ValueError(
                f"Node attribute '{attribute}' does not exist or has no values in "
                f"network {network_id}. Use an attribute from the network's listing."
            )
        missing = [node for node in graph if values.get(node) is None]
        if missing:
            raise ValueError(
                f"Node attribute '{attribute}' has no value for {len(missing)} of "
                f"{len(graph)} nodes (for example {sorted(missing)[:5]}); "
                "assortativity needs a value on every node."
            )
        nx.set_node_attributes(graph, values, "value")
        numeric = all(isinstance(v, (int, float)) for v in values.values())
        coefficient = (
            nx.numeric_assortativity_coefficient(graph, "value")
            if numeric
            else nx.attribute_assortativity_coefficient(graph, "value")
        )
        result["attribute"] = attribute
        result["attribute_kind"] = "numeric" if numeric else "categorical"
        result["attribute_assortativity"] = _finite_or_none(coefficient)
    if None in (
        result["degree_assortativity"],
        result.get("attribute_assortativity", 0),
    ):
        result["note"] = (
            "A null coefficient is undefined: every edge joins nodes with the "
            "same value (for example a regular graph for degree)."
        )
    return result


def _finite_or_none(value):
    return value if value is not None and math.isfinite(value) else None
