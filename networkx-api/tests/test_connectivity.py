from unittest.mock import MagicMock, patch

import pytest

from app.mcp.tools.analysis.connectivity import (
    analysis_articulation_points,
    analysis_bridges,
    analysis_connected_components,
    analysis_strongly_connected_components,
    analysis_transitivity,
    analysis_weakly_connected_components,
)
from common import models


@pytest.fixture
def graph(db):
    network = models.Network(name="triangle with tail")
    db.add(network)
    db.flush()
    nodes = {}
    for name in "abcde":
        node = models.Node(network_id=network.id, node_id=name)
        db.add(node)
        db.flush()
        nodes[name] = node.id
    for source, target in [("a", "b"), ("b", "c"), ("c", "a"), ("c", "d")]:
        db.add(
            models.Edge(
                network_id=network.id,
                edge_id=source + target,
                source_node_id=nodes[source],
                target_node_id=nodes[target],
            )
        )
    db.commit()
    session = MagicMock(wraps=db)
    session.close.return_value = None
    with patch("app.core.database.SessionLocal", return_value=session):
        yield network


def _members(result):
    return [component["node_ids"] for component in result["components"]]


def test_undirected_bottlenecks_save_attributes_but_do_not_mutate(db, graph):
    components = analysis_connected_components(graph.id)
    assert _members(components) == [["a", "b", "c", "d"], ["e"]]
    bridges = analysis_bridges(graph.id)
    assert bridges["bridges"] == [["c", "d"]]
    points = analysis_articulation_points(graph.id)
    assert points["node_ids"] == ["c"]
    assert analysis_transitivity(graph.id)["transitivity"] == pytest.approx(0.6)
    # Results are saved as attributes (ADR 0052); the graph itself is untouched.
    assert components["saved_attribute"] == "connected_component"
    assert bridges["saved_attribute"] == "is_bridge"
    assert points["saved_attribute"] == "is_articulation_point"
    assert {a.attribute_name for a in db.query(models.NodeAttribute)} == {
        "connected_component",
        "is_articulation_point",
    }
    assert db.query(models.Network).count() == 1
    assert db.query(models.Edge).count() == 4


def test_strong_and_weak_components_are_different(db, graph):
    graph.is_directed = True
    db.commit()
    assert _members(analysis_strongly_connected_components(graph.id)) == [
        ["a", "b", "c"],
        ["d"],
        ["e"],
    ]
    assert _members(analysis_weakly_connected_components(graph.id)) == [
        ["a", "b", "c", "d"],
        ["e"],
    ]
    with pytest.raises(RuntimeError, match="Incompatible graph direction"):
        analysis_connected_components(graph.id)
    with pytest.raises(RuntimeError, match="requires an undirected"):
        analysis_bridges(graph.id)


def test_empty_graph(db, graph):
    db.query(models.Edge).delete()
    db.query(models.Node).delete()
    db.commit()
    assert analysis_connected_components(graph.id)["components"] == []
    assert analysis_articulation_points(graph.id)["node_ids"] == []
    assert analysis_transitivity(graph.id)["transitivity"] == 0


def test_results_are_bounded_but_totals_cover_everything(db, graph):
    """ADR 0024: a large graph must not produce a proportionally large result."""
    result = analysis_connected_components(graph.id, limit=1, node_limit=2)
    assert result["count"] == 2
    assert result["omitted"] == 1
    assert result["size_distribution"] == {"4": 1, "1": 1}
    assert result["components"] == [
        {"size": 4, "node_ids": ["a", "b"], "omitted_nodes": 2}
    ]
    points = analysis_articulation_points(graph.id, limit=1)
    assert points["count"] == 1 and points["pieces_added"] == {"c": 1}


def test_dependency_tools_on_cycles_and_redundant_edges(db, graph):
    from app.logic import dependencies
    from app.logic.utils.graph_builder import build_graph_from_db
    from app.mcp.tools.analysis.connectivity import analysis_dag, analysis_reachability
    from app.mcp.tools.subgraph.backbone import subgraph_transitive_reduction

    assert analysis_dag(graph.id) == {"is_dag": False, "is_directed": False}
    graph.is_directed = True
    db.commit()
    assert analysis_dag(graph.id) == {"is_dag": False, "is_directed": True}
    with pytest.raises(ValueError):
        dependencies.reduce_dag(graph.id, db)
    assert analysis_reachability(graph.id, "a", "incoming")["node_ids"] == ["b", "c"]
    reach = analysis_reachability(graph.id, "a", "outgoing", limit=1)
    assert reach["node_ids"] == ["b"] and reach["omitted"] == 2
    assert reach["saved_attribute"] == "reachable_outgoing"
    edge = db.query(models.Edge).filter_by(edge_id="ca").one()
    edge.source_node_id, edge.target_node_id = edge.target_node_id, edge.source_node_id
    db.query(models.Edge).filter_by(edge_id="ab").one().weight = 3.0
    db.commit()
    summary = analysis_dag(graph.id, limit=2)
    assert summary["saved_attribute"] == "dag_layer"
    assert summary["layer_count"] == 4
    assert summary["longest_path_edges"] == 3
    assert summary["path_prefix"] == ["a", "b"] and summary["omitted"] == 2
    child = subgraph_transitive_reduction(graph.id)
    assert child["removed"] == 1
    reduced = build_graph_from_db(child["created_network_id"], db, "weight")
    assert set(reduced) == set("abcde")
    assert set(reduced.edges) == {("a", "b"), ("b", "c"), ("c", "d")}
    assert reduced["a"]["b"]["weight"] == 3.0
    assert build_graph_from_db(graph.id, db).has_edge("a", "c")
    assert subgraph_transitive_reduction(child["created_network_id"])["removed"] == 0
