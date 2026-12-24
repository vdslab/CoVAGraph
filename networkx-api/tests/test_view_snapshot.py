"""Capturing and restoring a network's display state (ADR 0028)."""

import pytest
from test_layout_parameters import setup_graph

from app.logic import layout as layout_logic
from app.logic import view_snapshot
from common import models


def test_restore_brings_back_styles_and_overwritten_coordinates(db):
    setup_graph(db)
    layout_logic.calculate_layout(1, "spring", db, {"seed": 1})
    network = db.get(models.Network, 1)
    network.last_node_color_config = {"attribute": "group"}
    db.commit()
    before = view_snapshot.capture(1, db)
    assert before["layout_name"] == "spring" and len(before["positions"]) == 6
    assert before["layout_cache"]["computation_params"]["layout_name"] == "spring"

    layout_logic.calculate_layout(1, "spring", db, {"seed": 99}, force=True)
    network.last_node_color_config = None
    network.last_highlight_config = {"nodes": ["0"]}
    db.commit()
    assert view_snapshot.capture(1, db)["positions"] != before["positions"]

    result = view_snapshot.restore(1, before, db)

    after = view_snapshot.capture(1, db)
    assert result["nodes"] == 6
    assert after["positions"] == before["positions"]
    assert after["styles"] == before["styles"]
    assert after["layout_cache"] == before["layout_cache"]


def test_restore_skips_nodes_the_network_no_longer_has(db):
    setup_graph(db)
    snapshot = {
        "layout_name": "circular",
        "styles": {},
        "positions": {"n0": [1, 2], "ghost": [3, 4]},
    }
    assert view_snapshot.restore(1, snapshot, db)["nodes"] == 1
    assert db.get(models.Network, 1).last_layout_name == "circular"


def test_snapshot_routes(db, client):
    setup_graph(db)
    layout_logic.calculate_layout(1, "circular", db)
    snapshot = client.get("/api/v1/networks/1/view-snapshot").json()
    assert snapshot["layout_name"] == "circular"
    response = client.post("/api/v1/networks/1/view-snapshot", json=snapshot)
    assert response.status_code == 200 and response.json()["nodes"] == 6
    assert client.get("/api/v1/networks/999/view-snapshot").status_code == 404


def _color_by_group(db, groups):
    """Store a computed grouping, as a community tool does, and draw it."""
    from app.logic.attributes import (
        bulk_save_node_attributes,
        update_attribute_cache_metadata,
    )
    from app.logic.utils.node_ids import db_ids_by_node_id
    from app.logic.visualization_builder import build_visualization

    ids = db_ids_by_node_id(db, 1)
    bulk_save_node_attributes(
        1,
        "louvain_community",
        "string",
        {ids[f"n{i}"]: group for i, group in enumerate(groups)},
        db,
    )
    update_attribute_cache_metadata(
        1,
        "louvain_community",
        models.NodeAttribute,
        db,
        graph_state_hash="h",
        computation_params={"groups": len(set(groups))},
        derived_from="community:louvain",
    )
    network = db.get(models.Network, 1)
    if network.last_node_color_config is None:
        network.last_node_color_config = {
            "attribute": "louvain_community",
            "scale_type": "CATEGORICAL",
        }
        db.commit()
    return build_visualization(db, 1)


def _colors(drawing):
    return {node["id"]: node["color"] for node in drawing["nodes"]}


@pytest.mark.parametrize("later", ["001122", "012345", "000000"])
def test_restore_brings_back_a_recomputed_grouping(db, later):
    from app.logic.visualization_builder import build_visualization

    setup_graph(db)
    layout_logic.calculate_layout(1, "circular", db)
    first = _colors(_color_by_group(db, "001223"))
    before = view_snapshot.capture(1, db)
    # Fewer groups than the saved colour map names must still draw.
    second = _color_by_group(db, later)
    assert len(set(_colors(second).values())) == len(set(later))

    view_snapshot.restore(1, before, db)

    assert _colors(build_visualization(db, 1)) == first
    after = view_snapshot.capture(1, db)
    assert after == before
    saved = after["attributes"]["node"]["louvain_community"]
    assert saved["cache"]["computation_params"] == {"groups": 4}
    assert saved["measurement"] == "categorical"


def test_snapshot_leaves_out_imported_attributes_and_accepts_old_snapshots(db):
    setup_graph(db, attrs={"group": {f"n{i}": "a" for i in range(6)}})
    network = db.get(models.Network, 1)
    network.last_node_color_config = {"attribute": "group"}
    db.commit()
    snapshot = view_snapshot.capture(1, db)
    assert snapshot["attributes"] == {}
    del snapshot["attributes"]
    view_snapshot.restore(1, snapshot, db)


def test_restore_brings_back_a_recomputed_edge_metric(db):
    from app.logic.attributes import (
        bulk_save_edge_attributes,
        update_attribute_cache_metadata,
    )

    setup_graph(db)
    edges = db.query(models.Edge).order_by(models.Edge.id).all()
    ids = [edge.id for edge in edges]

    def save(factor):
        bulk_save_edge_attributes(
            1, "edge_betweenness", "float", {i: factor * i for i in ids}, db
        )
        update_attribute_cache_metadata(
            1,
            "edge_betweenness",
            models.EdgeAttribute,
            db,
            graph_state_hash="h",
            computation_params={"factor": factor},
            derived_from="centrality:edge_betweenness",
        )

    save(1.0)
    network = db.get(models.Network, 1)
    network.last_edge_width_config = {"attribute": "edge_betweenness"}
    db.commit()
    before = view_snapshot.capture(1, db)
    assert len(before["attributes"]["edge"]["edge_betweenness"]["values"]) == len(ids)
    save(2.0)
    view_snapshot.restore(1, before, db)
    assert view_snapshot.capture(1, db) == before
