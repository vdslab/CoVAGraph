"""A network's display state as one value, to record and to put back (ADR 0028).

The display is the saved style of every channel, the layout the next drawing
reads, that layout's coordinates, and the computed attributes the styles read.
Coordinates and computed values matter because recomputing overwrites them: a
view drawn before can only come back from a copy (ADR 0095). The viewport is
not part of it (ADR 0023).
"""

from typing import Any, Dict, Set

from sqlalchemy.orm import Session

from common import models

from .attribute_semantics import ROLE_COORDINATE
from .attributes import (
    bulk_save_edge_attributes,
    bulk_save_node_attributes,
    fetch_attribute_values,
    get_cached_attribute,
    update_attribute_cache_metadata,
)
from .attributes.tables import EDGE_TABLES, NODE_TABLES
from .layout import load_layout_positions
from .utils.node_ids import db_ids_by_node_id, node_ids_by_db_id
from .visualization_builder.state import STYLE_COLUMNS, get_network


def _stamp(attr: models.Base) -> Dict[str, Any]:
    return {
        "graph_state_hash": attr.graph_state_hash,
        "computation_params": attr.computation_params,
        "derived_from": attr.derived_from,
    }


def _cache_stamp(db: Session, network_id: int, name: str) -> Dict[str, Any] | None:
    attr = get_cached_attribute(network_id, name, models.NodeAttribute, db)
    return None if attr is None else _stamp(attr)


def _strings_in(value: Any) -> Set[str]:
    """Every string inside a style config; attribute names are among them."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        return set().union(*(_strings_in(item) for item in value))
    return set()


def _edge_ids_by_db_id(db: Session, network_id: int) -> Dict[int, str]:
    rows = db.query(models.Edge.id, models.Edge.edge_id).filter(
        models.Edge.network_id == network_id
    )
    return {db_id: edge_id for db_id, edge_id in rows}


def _capture_attributes(
    network_id: int, styles: Dict[str, Any], db: Session
) -> Dict[str, Any]:
    """Values of the computed attributes the styles read: {"node": ..., "edge": ...}.

    Imported attributes are left out: nothing recomputes them.
    """
    names = _strings_in(styles)
    captured: Dict[str, Any] = {}
    if not names:
        return captured
    for kind, tables, ids_of in (
        ("node", NODE_TABLES, node_ids_by_db_id),
        ("edge", EDGE_TABLES, _edge_ids_by_db_id),
    ):
        attrs = (
            db.query(tables.attribute)
            .filter(
                tables.attribute.network_id == network_id,
                tables.attribute.attribute_name.in_(names),
                tables.attribute.is_derived.is_(True),
                tables.attribute.role != ROLE_COORDINATE,
            )
            .order_by(tables.attribute.attribute_name)
            .all()
        )
        if not attrs:
            continue
        ids = ids_of(db, network_id)
        values = fetch_attribute_values(
            db,
            tables.value,
            tables.float_value,
            tables.text_value,
            [attr.id for attr in attrs],
        )
        captured[kind] = {
            attr.attribute_name: {
                "data_type": attr.data_type,
                "measurement": attr.measurement,
                "cache": _stamp(attr),
                "values": {
                    ids[db_id]: by_attr[attr.id]
                    for db_id, by_attr in sorted(values.items())
                    if attr.id in by_attr and db_id in ids
                },
            }
            for attr in attrs
        }
    return captured


def _restore_attributes(
    network_id: int, attributes: Dict[str, Any], db: Session
) -> None:
    """Write captured attribute values back with their cache stamps."""
    for kind, model, save, ids_of in (
        ("node", models.NodeAttribute, bulk_save_node_attributes, node_ids_by_db_id),
        ("edge", models.EdgeAttribute, bulk_save_edge_attributes, _edge_ids_by_db_id),
    ):
        captured = attributes.get(kind) or {}
        if not captured:
            continue
        db_ids = {name: db_id for db_id, name in ids_of(db, network_id).items()}
        for name, attr in captured.items():
            values = {
                db_ids[entity]: value
                for entity, value in attr["values"].items()
                if entity in db_ids
            }
            data_type = "float" if attr.get("data_type") == "float" else "string"
            save(network_id, name, data_type, values, db, commit=False)
            stamp = attr.get("cache") or {}
            update_attribute_cache_metadata(
                network_id,
                name,
                model,
                db,
                graph_state_hash=stamp.get("graph_state_hash") or "",
                computation_params=stamp.get("computation_params"),
                derived_from=stamp.get("derived_from"),
                measurement=attr.get("measurement"),
                commit=False,
            )


def capture(network_id: int, db: Session) -> Dict[str, Any]:
    """The network's display state, plain JSON."""
    network = get_network(db, network_id)
    layout = network.last_layout_name
    positions = (
        {
            node_id: [round(x, 4), round(y, 4)]
            for node_id, (x, y) in load_layout_positions(network_id, layout, db).items()
        }
        if layout
        else {}
    )
    styles = {
        channel: getattr(network, column) for channel, column in STYLE_COLUMNS.items()
    }
    return {
        "network_id": network_id,
        "layout_name": layout,
        "styles": styles,
        "positions": positions,
        "layout_cache": _cache_stamp(db, network_id, f"{layout}_x") if layout else None,
        "attributes": _capture_attributes(network_id, styles, db),
    }


def restore(network_id: int, snapshot: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """Put a captured display state back; the caller draws it.

    Styles are written as captured (a channel unset then is cleared now). The
    coordinates go back under the layout's own attributes with their cache
    stamp, so a later call of that layout with the same parameters is still a
    cache hit; the computed attributes the styles read go back the same way.
    Nodes the network no longer has are skipped. A snapshot recorded before
    attributes were part of it is drawn with their current values.
    """
    network = get_network(db, network_id)
    styles = snapshot.get("styles") or {}
    for channel, column in STYLE_COLUMNS.items():
        setattr(network, column, styles.get(channel))

    _restore_attributes(network_id, snapshot.get("attributes") or {}, db)

    layout = snapshot.get("layout_name")
    restored_nodes = 0
    positions = snapshot.get("positions") or {}
    if layout and positions:
        ids = db_ids_by_node_id(db, network_id)
        xs, ys = {}, {}
        for node_id, point in positions.items():
            db_id = ids.get(node_id)
            if db_id is None or not isinstance(point, (list, tuple)) or len(point) != 2:
                continue
            xs[db_id], ys[db_id] = float(point[0]), float(point[1])
        restored_nodes = len(xs)
        stamp = snapshot.get("layout_cache") or {}
        for axis, values in (("x", xs), ("y", ys)):
            name = f"{layout}_{axis}"
            bulk_save_node_attributes(
                network_id, name, "float", values, db, commit=False
            )
            update_attribute_cache_metadata(
                network_id,
                name,
                models.NodeAttribute,
                db,
                graph_state_hash=stamp.get("graph_state_hash") or "",
                computation_params=stamp.get("computation_params"),
                is_derived=True,
                derived_from=stamp.get("derived_from") or f"layout:{layout}",
                commit=False,
            )
    network.last_layout_name = layout
    db.commit()
    return {"network_id": network_id, "layout_name": layout, "nodes": restored_nodes}
