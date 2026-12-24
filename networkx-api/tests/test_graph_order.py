"""The graph is rebuilt in import order, whatever order the database returns."""

import pytest
from sqlalchemy import text

from app.logic.utils.graph_builder import build_graph_from_db
from common import models


@pytest.fixture
def reversed_rows(db):
    """Make SQLite return rows backwards wherever a query sets no order."""
    db.execute(text("PRAGMA reverse_unordered_selects = ON"))
    yield
    db.execute(text("PRAGMA reverse_unordered_selects = OFF"))


@pytest.mark.parametrize("weight", [None, "weight"])
def test_graph_keeps_import_order(db, reversed_rows, weight):
    db.add(models.Network(id=1, name="Order"))
    nodes = [models.Node(network_id=1, node_id=name) for name in "dbca"]
    for node in nodes:
        db.add(node)
        db.flush()
    pairs = [(2, 3), (0, 1), (1, 2), (0, 3)]
    for source, target in pairs:
        db.add(
            models.Edge(
                network_id=1,
                edge_id=f"{source}-{target}",
                source_node_id=nodes[source].id,
                target_node_id=nodes[target].id,
                weight=1.0,
            )
        )
        db.flush()

    graph = build_graph_from_db(1, db, weight_attribute=weight)

    assert list(graph.nodes) == ["d", "b", "c", "a"]
    # Adjacency lists follow the order the edges were added in.
    assert list(graph["d"]) == ["b", "a"]
    assert list(graph["c"]) == ["a", "b"]
