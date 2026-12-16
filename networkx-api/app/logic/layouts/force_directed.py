"""Force-directed layouts: spring, forceatlas2, arf.

Each function is the whole of that layout: its networkx call, the parameters it
accepts, how they are tuned to graph size, and what a weight means to it.
"""

import math

import networkx as nx
import numpy as np

from app.core.graph_backend import gpu_call
from app.core.logging import get_logger

from ..common_utils import calculate_smart_node_size
from ..layout_quality import evaluate, radius_from_size
from ..visualization_builder import display_node_sizes
from ._forceatlas2 import blocked_layout
from .base import Knob, WeightRole, register
from .components import (
    PART_GAP,
    connected_parts,
    layout_by_part,
    median_edge_length,
)

logger = get_logger(__name__)

# Graph attribute set by `prepare_forceatlas2`: `node_size` holds radii in drawn
# (renderer) units rather than in the layout's own coordinate units.
RENDERED_RADII = "node_size_in_rendered_units"


# N^2 x iterations allowed by default; at the measured 50-80 ns per N^2 per
# iteration, about half a minute. Quality gained little beyond it (ADR 0033).
_FA2_ITERATION_BUDGET = 500_000_000
# From this size ForceAtlas2 runs on the GPU when there is one (ADR 0059). Below
# it the CPU needs under half a second, and reproduces a seed, which the GPU does
# not; on a 77-node graph it also left fewer nodes overlapping (5% against 16%).
FA2_GPU_FROM = 200
# Floor, so a very large graph still settles instead of staying near its
# random start; past the size where it binds the budget no longer holds.
_FA2_MIN_ITER = 50
# Fewer default iterations than this and ForceAtlas2 stops before the graph
# settles: on a 2,378-node kNN graph its 88 iterations measured edge_locality
# 0.44 against spring's 0.09, on the 3,383-node one 50 iterations 0.85 against
# 0.09. At 1,144 nodes (382 iterations) the two drew alike (ADR 0047).
_FA2_SETTLED_ITER = 200
# A graph in several parts is laid out part by part and packed (ADR 0041).
# Each part is solved alone, so the largest part's size, not the graph's, sets
# the work: N^2 x iterations for it is capped like ForceAtlas2's (ADR 0033).
# At about 40 ns per N^2 per iteration on the energy method, some 20 seconds.
_SPRING_PART_ITERATION_BUDGET = 500_000_000
# Parts solved by the energy method stop here first, and keep this state when
# it measures better than the full run. On the largest part of the syllabus
# backbone (ADR 0040) 50 iterations scored 3.0, 100 scored 3.9, 500 4.2: a
# converged run stretches its long strands and crushes the dense middle. On
# a dense part (concert, mean degree 15) the full run was better.
SPRING_SHORT_ITERATIONS = 50
# networkx's method='auto' switches from 'force' to 'energy' at this size.
SPRING_ENERGY_FROM = 500
# On trees, long spring runs fold the branches onto each other: on five
# trees of 120-500 nodes, 1000 iterations left 65-93% of nodes overlapping and
# 50 iterations 7-77%, always better. networkx's own default is 50.
_SPRING_FOREST_ITERATIONS = 50


def _iterations_by_size(n):
    if n < 500:
        return 1000, 1e-6  # high iterations, strict threshold
    if n < 2000:
        return 500, 1e-5
    return 200, 1e-4


def _packed_note(profile):
    return (
        f"`pack_components` on, because the graph has {profile.components} "
        "separate parts: each is laid out on its own and placed around the "
        "largest, so the parts stay apart and each reads as a group."
    )


def tune_spring(G, profile):
    """Iterations by size, node spacing, and part-by-part packing for split graphs.

    `k` is the optimal distance between nodes; 2.0/sqrt(N) is a little wider than
    networkx's own 1/sqrt(N), which reduces overlap on the graphs this app sees.
    """
    n = profile.nodes
    packed = profile.fragmented
    # Packed, every part is solved alone and the largest one is the work.
    sized_by = round(profile.largest_component_share * n) if packed else n
    iterations, threshold = _iterations_by_size(sized_by)
    params = {
        "k": 2.0 / math.sqrt(n) if n > 0 else None,
        "iterations": iterations,
        "threshold": threshold,
        "seed": 42,
    }
    notes = []
    if profile.is_forest and n > 2:
        params["iterations"] = _SPRING_FOREST_ITERATIONS
        notes.append(
            f"`iterations` {iterations} -> {_SPRING_FOREST_ITERATIONS}, because the "
            "graph is a tree; longer runs fold its branches onto each other."
        )
    if packed:
        params["pack_components"] = True
        notes.append(_packed_note(profile))
        cap = max(
            SPRING_SHORT_ITERATIONS,
            _SPRING_PART_ITERATION_BUDGET // max(sized_by * sized_by, 1),
        )
        if params["iterations"] > cap:
            params["iterations"] = cap
            notes.append(
                f"`iterations` {cap}, fewer than usual: the largest part has "
                f"{sized_by} nodes and each iteration compares every pair of them."
            )
        if sized_by >= SPRING_ENERGY_FROM and params["iterations"] > (
            SPRING_SHORT_ITERATIONS
        ):
            notes.append(
                f"`iterations` is an upper bound for parts of {SPRING_ENERGY_FROM}+ "
                f"nodes: such a part keeps its state after {SPRING_SHORT_ITERATIONS} "
                "iterations when that measures more readable than the full run."
            )
    return params, notes


def fa2_iterations(n):
    """Default ForceAtlas2 iteration count for `n` nodes, and whether the budget cut it.

    Each iteration computes dense pairwise repulsion (O(N^2), no Barnes-Hut
    approximation), so the total cost is about N^2 x iterations. Below the size
    where `_FA2_ITERATION_BUDGET` binds, the size rule stands; above it the
    count shrinks so the first layout of a large upload takes tens of seconds,
    not tens of minutes (ADR 0033). On the GPU an iteration costs so little
    that the count never drops below what settles the graph; more than that only
    contracted dense regions on graphs of 2,400-8,000 nodes (ADR 0059).
    """
    return _iterations_from(n, _FA2_SETTLED_ITER if _fa2_backend(n) else _FA2_MIN_ITER)


def _iterations_from(n, floor):
    by_size = max(200, min(2000, n))
    by_budget = max(floor, _FA2_ITERATION_BUDGET // max(n * n, 1))
    return min(by_size, by_budget), by_budget < by_size


def _fa2_backend(n):
    """`{"backend": ...}` when ForceAtlas2 on `n` nodes runs on the GPU, else `{}`."""
    return gpu_call(nx.forceatlas2_layout) if n >= FA2_GPU_FROM else {}


def fa2_settles(n):
    """Whether the default ForceAtlas2 run on `n` nodes is long enough to settle.

    When it is not, the drawing stays close to its random start and spring
    draws the graph instead where the app chooses the layout (ADR 0047).
    """
    return fa2_iterations(n)[0] >= _FA2_SETTLED_ITER


def fa2_budget_floor_nodes():
    """Smallest node count at which even `_FA2_MIN_ITER` iterations exceed the budget.

    From here on a default ForceAtlas2 run costs more than the budget allows,
    which is what makes a network "large" (ADR 0034). Always the CPU budget: a
    GPU makes a large network faster to lay out, not easier to read.
    """
    return math.isqrt(_FA2_ITERATION_BUDGET // _FA2_MIN_ITER) + 1


def tune_forceatlas2(G, profile):
    """Iterations, repulsion, and part-by-part packing from the graph's profile."""
    # Packed, every part is solved alone and the largest one is the work.
    n = profile.nodes
    if profile.fragmented:
        n = round(profile.largest_component_share * n)
    # Average degree stands in for local clumping: the tighter the graph pulls
    # itself, the more repulsion it needs to stay readable. With weights the
    # pull is the weighted degree (weights arrive median-normalized).
    pull = profile.avg_strength if profile.weighted else profile.avg_degree
    max_iter, budgeted = fa2_iterations(n)
    params = {
        "max_iter": max_iter,
        "scaling_ratio": max(2.0, min(10.0, pull * 0.5)),
        "gravity": 1.0,
        "jitter_tolerance": 1.0,
        "seed": 42,
    }
    notes = []
    if budgeted and not fa2_settles(n):
        notes.append(
            f"`max_iter` {max_iter}, fewer than usual: each iteration compares "
            f"every pair of the {n} nodes, so a run long enough to settle takes "
            "minutes. This short run can leave the nodes close to random "
            "positions; `layout_spring` draws a graph this size in similar time."
        )
    elif budgeted:
        notes.append(
            f"`max_iter` {max_iter}, fewer than usual: each iteration compares "
            f"every pair of the {n} nodes, and at this size more iterations "
            "add time without improving the drawing much."
        )
    if profile.weighted and abs(profile.avg_strength - profile.avg_degree) > 0.5:
        notes.append(
            f"`scaling_ratio` {params['scaling_ratio']:.3g} from the weighted degree "
            f"({profile.avg_strength:.3g}) rather than the plain degree."
        )
    if profile.fragmented:
        params["pack_components"] = True
        notes.append(_packed_note(profile))
    return params, notes


def tune_arf(G, profile):
    """ARF is iterative like spring; nx's other defaults are reasonable as-is."""
    # Seeded like the tool's default, so a search baseline reproduces the layout.
    return {"max_iter": _iterations_by_size(profile.nodes)[0], "seed": 42}, []


@register(
    "spring",
    params={
        "k",
        "pos",
        "fixed",
        "iterations",
        "threshold",
        "weight",
        "scale",
        "center",
        "seed",
        "method",
        "gravity",
    },
    app_params={"pack_components", "part_gap"},
    weight_role=WeightRole.STRENGTH,
    tune=tune_spring,
    aliases=("fruchterman_reingold",),
    removes_overlap=True,
    knobs=(
        # Direction 0: try both ways. Spacing interacts with the renderer's
        # rescaling, and on a 300-node tree 1000 iterations left 88% of nodes
        # overlapping where 50 left 12%, so neither knob has one right way.
        Knob(
            "k",
            0.25,
            4.0,
            relative=True,
            fixes={"node_overlap": 0, "outliers_compress_core": +1},
        ),
        Knob(
            "gravity",
            0.5,
            20.0,
            requires={"method": "energy"},
            fixes={"outliers_compress_core": +1, "clumped": +1, "node_overlap": +1},
        ),
        Knob(
            "iterations",
            50,
            3000,
            integer=True,
            fixes={"node_overlap": 0, "uneven_edge_lengths": +1},
        ),
    ),
)
def spring(G, params):
    """Fruchterman-Reingold. Weights are attraction strength.

    With `pack_components`, each connected part is laid out on its own and the
    parts are packed around the largest (ADR 0041), unless starting positions
    were given: then they decide where everything goes.
    """
    params = dict(params)
    gap = params.pop("part_gap", PART_GAP)
    if params.pop("pack_components", False) and params.get("pos") is None:
        total = G.number_of_nodes()
        return layout_by_part(G, lambda part: _spring_part(part, params, total), gap)
    return nx.spring_layout(G, **params)


def _spring_part(H, params, total):
    """Spring on one part of a packed graph of `total` nodes.

    `k` is meant for the whole graph, whose layout spans the same unit square
    as each part's, so it is scaled up by sqrt(total / part size). A part solved
    by the energy method runs `SPRING_SHORT_ITERATIONS` first, continues to
    `iterations`, and keeps whichever state `layout_quality` scores better.
    """
    m = H.number_of_nodes()
    params = dict(params)
    if params.get("k") is not None:
        params["k"] = params["k"] * math.sqrt(total / m)
    method = params.get("method") or "auto"
    energy = method == "energy" or (method == "auto" and m >= SPRING_ENERGY_FROM)
    iterations = params.get("iterations", SPRING_SHORT_ITERATIONS)
    if not energy or iterations <= SPRING_SHORT_ITERATIONS:
        return nx.spring_layout(H, **params)

    # Unscaled, so the continued run starts exactly where the short one stopped.
    params.update(method="energy", scale=None, center=None)
    short = nx.spring_layout(H, **{**params, "iterations": SPRING_SHORT_ITERATIONS})
    full = nx.spring_layout(
        H,
        **{**params, "iterations": iterations - SPRING_SHORT_ITERATIONS, "pos": short},
    )
    size = calculate_smart_node_size(total)["default"]
    return min((short, full), key=lambda pos: evaluate(pos, H.edges(), size).score)


def prepare_forceatlas2(G, network_id, overrides, db):
    """Turn `size_aware=True` into `node_size`, from the sizes the nodes are drawn at.

    networkx wants one radius per node, which no caller can type out for a real
    graph, so the app fills it in from the saved node-size style.
    """
    if not overrides.pop("size_aware", None):
        return
    if overrides.get("node_size") is not None:
        raise ValueError("Choose size_aware or node_size, not both")
    sizes = display_node_sizes(db, network_id)
    overrides["node_size"] = {
        node: radius_from_size(sizes.get(node, 0.0)) for node in G.nodes
    }
    G.graph[RENDERED_RADII] = True


def _packed_forceatlas2(G, params, gap):
    """ForceAtlas2 on each part of `G`, packed around the largest (ADR 0073).

    Repulsion flings separate parts outwards, and the renderer then shrinks
    everything to fit: the largest part ends up a small, overlapping clump.

    Radii in drawn units (`size_aware`) need the extent of the whole drawing,
    so the parts are packed once without sizes, then solved again from there.
    """
    per_node = {k: v for k, v in params.items() if isinstance(v, dict)}
    largest = len(connected_parts(G)[0])

    def solve(part, **changes):
        # `max_iter` is meant for the largest part; a smaller one settles sooner.
        if len(part) < largest and params.get("max_iter"):
            changes["max_iter"] = min(params["max_iter"], fa2_iterations(len(part))[0])
        own = {
            k: {node: v[node] for node in part if node in v}
            for k, v in per_node.items()
        }
        return _solve_forceatlas2(part, {**params, **own, **changes})

    if not (G.graph.get(RENDERED_RADII) and params.get("node_size")):
        return layout_by_part(G, solve, gap)

    first = {}

    def without_sizes(part):
        pos = solve(part, node_size=None)
        first.update(pos)
        return pos

    packed = np.array(list(layout_by_part(G, without_sizes, gap).values()))
    extent = float(np.ptp(packed, axis=0).max()) / 2000.0  # edge lengths per unit

    def with_sizes(part):
        pos = {node: first[node] for node in part}
        edge = median_edge_length(np.array(list(pos.values())), part)
        radii = {
            node: per_node["node_size"].get(node, 0.0) * extent * edge for node in part
        }
        return solve(part, pos=pos, node_size=radii)

    return layout_by_part(G, with_sizes, gap)


def _size_aware_forceatlas2(G, params, run):
    """ForceAtlas2 with radii given in drawn units.

    The radii have to be in the layout's own units, which are unknown until it
    has run (the renderer rescales to a 2000-unit square afterwards). So run
    once without sizes, convert the radii by that layout's extent, and continue
    from it with size-aware repulsion. `run` is the layout function to use.
    """
    radii = params["node_size"]
    first = run(G, **{**params, "node_size": None})
    coords = np.array(list(first.values()), dtype=float).reshape(-1, 2)
    extent = float(np.ptp(coords, axis=0).max()) if len(coords) > 1 else 0.0
    factor = (extent or 1.0) / 2000.0
    scaled = {node: radius * factor for node, radius in radii.items()}
    return run(G, **{**params, "pos": first, "node_size": scaled})


def _gpu_forceatlas2(G, **params):
    """nx-cugraph's ForceAtlas2, as float64 coordinates in the graph's node order."""
    pos = nx.forceatlas2_layout(G, **params, **gpu_call(nx.forceatlas2_layout))
    if not np.isfinite(np.array(list(pos.values()), dtype=float)).all():
        raise ValueError("non-finite coordinates")
    return {node: np.asarray(pos[node], dtype=float) for node in G}


@register(
    "forceatlas2",
    params={
        "pos",
        "max_iter",
        "jitter_tolerance",
        "scaling_ratio",
        "gravity",
        "distributed_action",
        "strong_gravity",
        "node_mass",
        "node_size",
        "weight",
        "linlog",
        "seed",
    },
    app_params={"pack_components", "part_gap"},
    weight_role=WeightRole.STRENGTH,
    tune=tune_forceatlas2,
    prepare=prepare_forceatlas2,
    removes_overlap=True,
    backend=lambda G: _fa2_backend(len(G)),
    aliases=("forceatlas2_layout", "force-directed", "force_directed"),
    knobs=(
        Knob(
            "gravity",
            0.1,
            30.0,
            fixes={"node_overlap": +1, "clumped": +1, "outliers_compress_core": +1},
        ),
        Knob(
            "scaling_ratio",
            1.0,
            100.0,
            fixes={"node_overlap": 0, "outliers_compress_core": -1},
        ),
        Knob(
            "strong_gravity",
            toggle=True,
            fixes={"outliers_compress_core": +1, "clumped": +1},
        ),
        # Halving max_iter on a 500-node BA graph cut overlap from 17% to 7%:
        # longer runs keep contracting dense regions.
        Knob("max_iter", 100, 3000, integer=True, fixes={"node_overlap": 0}),
    ),
)
def forceatlas2(G, params):
    """ForceAtlas2 with exact repulsion. Weights are attraction strength.

    With `pack_components`, each connected part is laid out on its own and the
    parts are packed around the largest, unless starting positions were given.
    """
    params = dict(params)
    gap = params.pop("part_gap", PART_GAP)
    if params.pop("pack_components", False) and params.get("pos") is None:
        return _packed_forceatlas2(G, params, gap)
    return _solve_forceatlas2(G, params)


def _solve_forceatlas2(G, params):
    """ForceAtlas2 on the whole of `G` as one system.

    Runs on the GPU from `FA2_GPU_FROM` nodes when there is one. If that fails
    (out of memory, a lost device), the CPU does it within its own budget.
    """
    size_aware = G.graph.get(RENDERED_RADII) and params.get("node_size")
    if _fa2_backend(len(G)):
        try:
            if size_aware:
                return _size_aware_forceatlas2(G, params, _gpu_forceatlas2)
            return _gpu_forceatlas2(G, **params)
        except Exception as exc:
            logger.warning(f"ForceAtlas2 failed on the GPU; using the CPU: {exc!r}")
            affordable, _ = _iterations_from(len(G), _FA2_MIN_ITER)
            if params.get("max_iter", 0) > affordable:
                params = {**params, "max_iter": affordable}
    if size_aware:
        return _size_aware_forceatlas2(G, params, nx.forceatlas2_layout)
    # At 512 nodes the pair matrix spans at least two full strips.
    # NetworkX initializes partial seeds and handles radius-adjusted distances.
    pos = params.get("pos")
    if (
        len(G) >= 512
        and "node_size" not in params
        and (pos is None or len(pos) == len(G))
    ):
        return blocked_layout(G, **params)
    return nx.forceatlas2_layout(G, **params)


@register(
    "arf",
    params={"pos", "scaling", "a", "etol", "dt", "max_iter", "seed"},
    tune=tune_arf,
    removes_overlap=True,
    knobs=(
        Knob("scaling", 0.2, 20.0, fixes={"node_overlap": +1, "clumped": +1}),
        Knob("a", 1.1, 10.0, fixes={"outliers_compress_core": +1}),
    ),
)
def arf(G, params):
    """Attractive-repulsive force layout. nx.arf_layout has no weight concept."""
    return nx.arf_layout(G, **params)
