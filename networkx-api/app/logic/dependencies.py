"""Directed dependencies. An edge u -> v always follows the imported direction."""

import networkx as nx

from common import models

from . import derived
from .attribute_semantics import CATEGORICAL, DISCRETE
from .subgraph import create_subgraph_from_nodes
from .utils.graph_builder import build_graph_from_db
from .utils.node_ids import node_ids_by_db_id


def dag_summary(network_id, db, limit):
    graph = build_graph_from_db(network_id, db)
    if not nx.is_directed_acyclic_graph(graph):
        return {"is_dag": False, "is_directed": graph.is_directed()}
    layers = {
        node: i
        for i, group in enumerate(nx.topological_generations(graph))
        for node in group
    }
    path = nx.dag_longest_path(graph, weight=None)
    result = {
        "is_dag": True,
        "is_directed": True,
        "layer_count": max(layers.values(), default=-1) + 1,
        "longest_path_edges": max(0, len(path) - 1),
        "path_prefix": path[:limit],
        "omitted": max(0, len(path) - limit),
    }
    if layers:
        result["saved_attribute"] = derived.save_node_values(
            network_id,
            "dag_layer",
            layers,
            db,
            derived_from="dag:topological_generations",
            measurement=DISCRETE,
        )
    return result


def reachability(network_id, db, node_id, direction, limit):
    graph = build_graph_from_db(network_id, db)
    if not graph.is_directed():
        raise ValueError("Directed reachability requires a directed network.")
    if node_id not in graph:
        raise ValueError("Unknown node ID. Use node_search to resolve the label.")
    walk = {"incoming": nx.ancestors, "outgoing": nx.descendants}[direction]
    reached = walk(graph, node_id)
    name = derived.save_node_values(
        network_id,
        f"reachable_{direction}",
        {n: derived.flag(n in reached) for n in graph},
        db,
        derived_from=f"reachability:{direction}",
        params={"node_id": node_id},
        measurement=CATEGORICAL,
    )
    return {
        "direction": direction,
        "node_id": node_id,
        "saved_attribute": name,
        "count": len(reached),
        "node_ids": sorted(reached)[:limit],
        "omitted": max(0, len(reached) - limit),
    }


def reduce_dag(network_id, db):
    graph = build_graph_from_db(network_id, db)
    if not nx.is_directed_acyclic_graph(graph):
        raise ValueError("Transitive reduction requires a directed acyclic graph.")
    reduced = nx.transitive_reduction(graph)
    removed = graph.size() - reduced.size()
    if not removed:
        return {"removed": 0, "content": "Already reduced. No network created."}

    # NetworkX returns bare edges. Copy original rows to retain weights and attributes.
    ids = node_ids_by_db_id(db, network_id)
    rows = db.query(
        models.Edge.id, models.Edge.source_node_id, models.Edge.target_node_id
    ).filter(models.Edge.network_id == network_id)
    kept = {pk for pk, u, v in rows if reduced.has_edge(ids[u], ids[v])}
    child = create_subgraph_from_nodes(
        network_id,
        list(graph),
        db,
        suffix="Transitive reduction",
        description=f"Reachability-preserving reduction of network {network_id}",
        preserve_layout=True,
        initialize_layout=False,
        reuse_existing=False,
        edge_pks=kept,
    )
    return {
        "created_network_id": child["new_network_id"],
        "source_network_id": network_id,
        "nodes": len(graph),
        "edges": len(kept),
        "removed": removed,
        "content": "Use visualization_switch_network to show the reduced DAG.",
    }
