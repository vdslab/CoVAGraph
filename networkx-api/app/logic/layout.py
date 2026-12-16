"""Layout orchestration: build the graph, run one layout, cache and store it.

This module is deliberately layout-agnostic — it does not branch on a layout
name anywhere. Everything specific to an algorithm (its networkx call, its
parameters, their auto-tuning, what a weight means to it, any preparation it
needs) is declared with that layout in `logic/layouts/`.
"""

import hashlib
import json
import math

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from common import models

from .attributes import (
    bulk_save_node_attributes,
    get_cached_attribute,
    is_cache_valid,
    update_attribute_cache_metadata,
)
from .layouts import (
    REMOVE_OVERLAP,
    WeightRole,
    get_spec,
    layout_names,
    param_keys,
    resolve_weight,
)
from .layouts.force_directed import fa2_settles
from .layouts.profile import profile_graph
from .layouts.weights import normalize_strength
from .utils.cache import compute_graph_state_hash
from .utils.graph_builder import build_graph_from_db
from .utils.node_ids import db_ids_by_node_id
from .visualization_builder import display_node_sizes

logger = get_logger(__name__)

# The per-layout parameter allowlist, derived from the registry. Kept under its
# old name because it is the thing tests and docs refer to when explaining why a
# parameter did or did not reach networkx.
LAYOUT_PARAM_KEYS = param_keys()

# Parameters that can hold one entry per node. Replaced by a digest before being
# stored as cache metadata — see the cache_params construction below.
BULKY_PARAM_KEYS = {
    "pos",
    "nodes",
    "node_mass",
    "node_size",
    "dist",
    "fixed",
    "nlist",
    "subset_key",
}


def determine_layout_params(G, layout_name: str, weight=None) -> dict:
    """The profile-derived defaults for a layout, or {} if it has none.

    Thin wrapper over the registry; the tuning itself lives with each layout.
    """
    params, _notes = get_spec(layout_name).tuned(G, profile_graph(G, weight))
    return params


def _digest_param(value):
    """Short, stable fingerprint of a bulky parameter value.

    Rounds floats before hashing so a coordinate dict that survived a float ->
    JSON -> float round trip still compares equal, which would otherwise cause a
    spurious cache miss on every warm-started call.
    """

    def canonical(v):
        if isinstance(v, float):
            return round(v, 9)
        if isinstance(v, dict):
            return {
                str(k): canonical(val)
                for k, val in sorted(v.items(), key=lambda kv: str(kv[0]))
            }
        if isinstance(v, (list, tuple)):
            return [canonical(item) for item in v]
        return v

    try:
        payload = json.dumps(canonical(value), sort_keys=True, default=str)
    except (TypeError, ValueError):
        payload = repr(value)
    return f"digest:{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}"


def load_layout_positions(network_id: int, layout_name: str, db: Session) -> dict:
    """Read a previously computed layout's coordinates as `{node_id: (x, y)}`.

    Used to warm-start an iterative layout from an existing one. Coordinates
    live as the float node attributes `{layout_name}_x` / `{layout_name}_y`
    (see the save path at the bottom of calculate_layout).
    """
    rows = db.execute(
        text(
            """
            SELECT n.node_id,
                   MAX(CASE WHEN a.attribute_name = :x_attr
                            THEN f.float_value END) AS x,
                   MAX(CASE WHEN a.attribute_name = :y_attr
                            THEN f.float_value END) AS y
              FROM nodes n
              JOIN node_attribute_values v ON v.node_id = n.id
              JOIN node_attributes a ON a.id = v.attribute_id
              JOIN node_float_attribute_values f ON f.node_attribute_value_id = v.id
             WHERE n.network_id = :nid
               AND a.network_id = :nid
               AND a.attribute_name IN (:x_attr, :y_attr)
             GROUP BY n.node_id
            """
        ),
        {
            "nid": network_id,
            "x_attr": f"{layout_name}_x",
            "y_attr": f"{layout_name}_y",
        },
    ).all()

    return {
        row.node_id: (float(row.x), float(row.y))
        for row in rows
        if row.x is not None and row.y is not None
    }


def _resolve_warm_start(spec, network_id: int, overrides: dict, db: Session):
    """Turn our `init_from_layout` into networkx's `pos`, and return its name.

    Warm-starting by layout name (rather than by a literal coordinate dict) is
    what makes this usable from a tool call — no caller can hand over 5000 pairs
    of floats.
    """
    init_from = overrides.pop("init_from_layout", None)
    if not init_from:
        return None

    if overrides.get("pos") is not None:
        raise ValueError("Choose either pos or init_from_layout, not both")

    if not spec.supports_warm_start:
        raise ValueError(
            f"Layout '{spec.name}' cannot be warm-started; init_from_layout is "
            f"only supported for "
            f"{sorted(n for n, keys in LAYOUT_PARAM_KEYS.items() if 'pos' in keys)}."
        )

    start_pos = load_layout_positions(network_id, init_from, db)
    if not start_pos:
        raise ValueError(
            f"No stored '{init_from}' layout for network {network_id}. "
            f"Compute that layout first, or omit init_from_layout."
        )
    # networkx copies each seed (`pos[node].copy()` in forceatlas2_layout), so
    # the stored (x, y) tuples must become arrays.
    overrides["pos"] = {
        node: np.array(xy, dtype=float) for node, xy in start_pos.items()
    }
    return init_from


def format_layout_result(info, headline: str, follow_up: str = "") -> str:
    """Assemble a layout tool's return message, including any weight note."""
    note = (info or {}).get("weight_note") or ""
    tuning = (info or {}).get("tuning_notes") or []
    if tuning:
        note = f"{note} Auto-tuned: {' '.join(tuning)}".strip()
    settings = ""
    if info:
        encoded = json.dumps(info.get("parameters", {}), sort_keys=True)
        settings = (
            f"Saved {info.get('attributes', [])}. "
            f"Effective parameters: {encoded}. "
            f"Cached: {info.get('cached', False)}."
        )
    return " ".join(part for part in (headline, note, settings, follow_up) if part)


def build_layout_graph(spec, network_id: int, db: Session, requested_weight=None):
    """The graph a layout runs on, weighted as that layout reads weights.

    Returns `(weight_attribute, weight_note, G, normalized_by)`. Shared by
    `calculate_layout` and `layout_optimizer`, so a suggested parameter set is
    scored on exactly the graph it will later be applied to.
    """
    weight_attribute, weight_note = resolve_weight(
        spec, requested_weight, network_id, db
    )

    G = build_graph_from_db(network_id, db, weight_attribute=weight_attribute)
    normalized_by = None
    if weight_attribute and spec.weight_role is WeightRole.STRENGTH:
        normalized_by = normalize_strength(G, weight_attribute)
        if normalized_by is not None and normalized_by != 1:
            weight_note = (
                f"{weight_note} Weights were divided by their median "
                f"({normalized_by:.3g}), so only their ratios shape the layout."
            ).strip()
    return weight_attribute, weight_note, G, normalized_by


def calculate_layout(
    network_id: int,
    layout_name: str,
    db: Session,
    overrides: dict = None,
    force: bool = False,
    commit: bool = True,
) -> dict:
    """Compute one layout and store its coordinates as node attributes.

    Returns a summary of what was actually done — which weight was used, whether
    the cache answered — for the tool layer to report back to the model.
    With `commit=False` the result is only flushed, so a caller building
    something larger (a new subgraph) can commit it as one transaction.
    """
    spec = get_spec(layout_name)  # resolves aliases; raises on an unknown name
    layout_name = spec.name
    raw_overrides = overrides or {}

    # Weighting is resolved first because it decides how the graph is built.
    # Doing it here rather than in the tool layer means every entry point — the
    # upload pipeline, subgraph extraction, the REST endpoint, the MCP tools —
    # gets the same behaviour.
    weight_attribute, weight_note, G, normalized_by = build_layout_graph(
        spec, network_id, db, raw_overrides.get("weight")
    )

    # Need node_map for saving results (str_id -> db_id)
    node_map = db_ids_by_node_id(db, network_id)

    profile = profile_graph(G, weight_attribute)
    params, tuning_notes = spec.tuned(G, profile)

    # Merge caller-supplied overrides on top of the auto-computed params.
    # `None` values in `overrides` mean "use the auto-default" and are filtered
    # out; anything else wins. Tuple values (e.g. `center=(x, y)`) are converted
    # to lists so the resulting dict is JSON-serializable — this same dict is
    # reused below as (part of) `effective_params`/`computation_params`, and a
    # tuple would silently become a list on DB round-trip, causing a spurious
    # cache-miss on the very next call if we stored the tuple form.
    sanitized_overrides = {
        k: (list(v) if isinstance(v, tuple) else v)
        for k, v in raw_overrides.items()
        if v is not None or k == "seed"
    }

    # `weight` is no longer whatever the caller passed — it is what
    # resolve_weight decided, which is also the attribute name now present on the
    # graph. Both the nx call and the cache key have to see the resolved value,
    # or a weighted run would happily reuse an unweighted cached layout.
    if weight_attribute:
        sanitized_overrides["weight"] = weight_attribute
    else:
        sanitized_overrides.pop("weight", None)

    init_from = _resolve_warm_start(spec, network_id, sanitized_overrides, db)

    positions = sanitized_overrides.get("pos")
    if positions is not None:
        unknown = set(positions) - set(G)
        if unknown:
            raise ValueError(f"pos contains unknown node IDs: {sorted(unknown)}")

        if any(
            len(point) != 2 or not all(math.isfinite(v) for v in point)
            for point in positions.values()
        ):
            raise ValueError("pos must contain finite x/y coordinate pairs")
    fixed = sanitized_overrides.get("fixed")
    if fixed and (positions is None or any(node not in positions for node in fixed)):
        raise ValueError("Every fixed node needs an initial position")

    # Layouts that key off a node attribute translate it into what networkx
    # expects here (see each layout's `prepare` in logic/layouts/structural.py).
    if spec.prepare:
        spec.prepare(G, network_id, sanitized_overrides, db)

    # Preparation consumes app-level options. Everything remaining must reach
    # NetworkX or the layout's own `app_params`: accepting an ignored option
    # would falsely report success.
    rejected = set(sanitized_overrides) - spec.accepted
    if rejected:
        raise ValueError(
            f"Unsupported parameters for layout '{layout_name}': "
            f"{sorted(rejected)}. Supported computation parameters: "
            f"{sorted(spec.accepted)}."
        )
    params.update(sanitized_overrides)

    # --- Cache check ---
    dependencies = tuple(
        (scope, name)
        for scope, name in (
            ("Edge", weight_attribute),
            ("Node", raw_overrides.get("subset_attribute")),
            ("Node", raw_overrides.get("partition_attribute")),
        )
        if name
    )
    current_hash = compute_graph_state_hash(network_id, db, dependencies)
    # Several parameters can hold one entry per node (`pos`, `nodes`, `node_mass`,
    # `node_size`, `dist`, `fixed`). Storing them verbatim would bloat
    # computation_params and make every cache comparison walk the whole graph, so
    # they are reduced to a digest — which still changes when their contents
    # change, keeping cache invalidation correct.
    cache_params = {
        k: (_digest_param(v) if k in BULKY_PARAM_KEYS else v) for k, v in params.items()
    }
    if init_from:
        cache_params["init_from_layout"] = init_from
    effective_params = {"layout_name": layout_name, **cache_params}
    if normalized_by is not None:
        # Part of the cache key only: a layout stored before weights were
        # normalized must not be reused as if it had been.
        effective_params["weight_normalization"] = "median"
    if spec.backend:
        effective_params.update(spec.backend(G))
    drawn_sizes = None
    if params.get(REMOVE_OVERLAP):
        # How far nodes are pushed apart depends on how large they are drawn, so
        # a new size encoding must not reuse a layout separated for the old one.
        drawn_sizes = display_node_sizes(db, network_id)
        effective_params["overlap_sizes"] = _digest_param(drawn_sizes)

    # A note only describes a default that was actually used.
    tuning_notes = [
        note
        for note in tuning_notes
        if not any(f"`{key}`" in note for key in sanitized_overrides)
    ]
    result = {
        "layout_name": layout_name,
        "weight": weight_attribute,
        "weight_note": weight_note,
        "tuning_notes": tuning_notes,
        "parameters": cache_params,
        "attributes": [f"{layout_name}_x", f"{layout_name}_y"],
    }

    if not force:
        cached_x = get_cached_attribute(
            network_id, f"{layout_name}_x", models.NodeAttribute, db
        )
        if is_cache_valid(cached_x, current_hash, effective_params):
            logger.info(
                f"Layout cache HIT for network {network_id}, layout='{layout_name}' "
                f"(graph_state_hash={current_hash[:12]}...). Skipping recomputation."
            )
            # A cache hit is still the layout just chosen: the next drawing
            # must read these coordinates, not the previous layout's.
            _record_last_layout(network_id, layout_name, db)
            _finish(db, commit)
            return {**result, "cached": True}

    logger.info(
        f"Layout cache MISS for network {network_id}, "
        f"layout='{layout_name}'. Recomputing."
    )

    pos = spec.run(G, params, drawn_sizes or {})
    if any(
        len(point) != 2 or not all(math.isfinite(float(v)) for v in point)
        for point in pos.values()
    ):
        raise ValueError("Layout produced non-finite coordinates; no result was saved")

    # Coordinates are stored as two node attributes, {layout_name}_x and
    # {layout_name}_y; each save replaces the attribute's previous values.
    data_map_x = {}
    data_map_y = {}

    for node_id, (x, y) in pos.items():
        if node_id in node_map:
            db_node_id = node_map[node_id]
            data_map_x[db_node_id] = float(x)
            data_map_y[db_node_id] = float(y)

    # x, y, their cache stamp and the layout name are saved as one unit: a
    # failure part-way must not leave an x without its y, or coordinates
    # without the stamp that marks them current.
    derived_from = f"layout:{layout_name}"
    try:
        for axis, data_map in (("x", data_map_x), ("y", data_map_y)):
            name = f"{layout_name}_{axis}"
            bulk_save_node_attributes(
                network_id, name, "float", data_map, db, commit=False
            )
            # The stamp lets a later call detect a cache hit.
            update_attribute_cache_metadata(
                network_id,
                name,
                models.NodeAttribute,
                db,
                graph_state_hash=current_hash,
                computation_params=effective_params,
                is_derived=True,
                derived_from=derived_from,
                commit=False,
            )
        _record_last_layout(network_id, layout_name, db)
        _finish(db, commit)
    except Exception:
        if commit:
            db.rollback()
        raise

    return {**result, "cached": False}


def _finish(db: Session, commit: bool) -> None:
    """Commit, or only flush when the caller commits its whole operation."""
    if commit:
        db.commit()
    else:
        db.flush()


def _record_last_layout(network_id: int, layout_name: str, db: Session) -> None:
    """Record the layout the network was last laid out with; does not commit.

    The next drawing reads its coordinates from this name.
    """
    db.query(models.Network).filter(models.Network.id == network_id).update(
        {models.Network.last_layout_name: layout_name}, synchronize_session="fetch"
    )


def initial_layout_name(node_count: int) -> str:
    """The layout the app draws a network with before anyone has chosen one.

    ForceAtlas2, unless its default run is too short to settle at this size:
    then spring, which settles in similar time (ADR 0047). On a GPU it settles
    at every size (ADR 0073).
    """
    return "forceatlas2" if fa2_settles(node_count) else "spring"


def calculate_initial_layout(network_id: int, db: Session, commit: bool = True) -> dict:
    """Compute the first layout of a network: uploaded, or newly extracted.

    Returns `calculate_layout`'s summary; its `layout_name` says which one ran.
    """
    count = db.query(models.Node).filter(models.Node.network_id == network_id).count()
    return calculate_layout(network_id, initial_layout_name(count), db, commit=commit)


__all__ = [
    "LAYOUT_PARAM_KEYS",
    "calculate_initial_layout",
    "initial_layout_name",
    "build_layout_graph",
    "calculate_layout",
    "determine_layout_params",
    "format_layout_result",
    "layout_names",
    "load_layout_positions",
]
