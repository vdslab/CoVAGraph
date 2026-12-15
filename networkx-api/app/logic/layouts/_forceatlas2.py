"""Memory-bounded 2D ForceAtlas2, adapted from NetworkX 3.7 (NETWORKX_LICENSE.txt).

Keep all pairs, NetworkX's seed precision, reduction order, speed controller and
stopping rule. Only a strip of rows is materialized at once. All strips see the
same positions until the end of the iteration.
"""

import networkx as nx
import numpy as np

# Aim for a few MiB of temporary arrays even on a large graph.
_BLOCK_PAIRS = 128 * 1024


def _strips(G, weight):
    """Store attraction only on edges, with row indices local to each strip."""
    n = len(G)
    rows = max(1, _BLOCK_PAIRS // n)
    adjacency = nx.to_scipy_sparse_array(G, weight=weight, dtype=float, format="csr")
    adjacency.setdiag(0)
    adjacency.eliminate_zeros()
    for start in range(0, n, rows):
        block = slice(start, start + rows)
        edges = adjacency[block].tocoo()
        yield block, edges.row, edges.col, edges.data


def _forces(xy, mass, strips, scaling_ratio, linlog, distributed_action):
    result = np.empty_like(xy, dtype=float)
    for block, i, j, values in strips:
        delta = xy[block, None] - xy
        # Keep the sqrt and subsequent square for NetworkX rounding parity.
        distance = np.sqrt(np.square(delta[..., 0]) + np.square(delta[..., 1]))
        weights = np.zeros(distance.shape)
        if linlog:
            d = distance[i, j]
            weights[i, j] = (-np.log(1 + d) / d) * values
        else:
            weights[i, j] = -values
        attraction = np.einsum("ijk,ij->ik", delta, weights)
        if distributed_action:
            attraction /= mass[block, None]

        # Reuse the dense strip after the attraction reduction.
        np.multiply(mass[block, None], mass, out=weights)
        np.square(distance, out=distance)
        np.fill_diagonal(weights[:, block.start :], 0)
        np.fill_diagonal(distance[:, block.start :], 1)
        weights /= distance
        weights *= scaling_ratio
        result[block] = attraction + np.einsum("ijk,ij->ik", delta, weights)
    return result


def _speed(n, swing, traction, speed, efficiency, tolerance):
    jitter = 0.05 * np.sqrt(n)
    jitter = tolerance * max(np.sqrt(jitter), min(10, jitter * traction / n**2))
    if swing / traction > 2:
        if efficiency > 0.05:
            efficiency *= 0.5
        jitter = max(jitter, tolerance)
    target = jitter * efficiency * traction / swing if swing else np.inf
    if swing > jitter * traction:
        if efficiency > 0.05:
            efficiency *= 0.7
    elif speed < 1000:
        efficiency *= 1.3
    return speed + min(target - speed, 0.5 * speed), efficiency


def blocked_layout(
    G,
    pos=None,
    *,
    max_iter=100,
    jitter_tolerance=1.0,
    scaling_ratio=2.0,
    gravity=1.0,
    distributed_action=False,
    strong_gravity=False,
    node_mass=None,
    weight=None,
    linlog=False,
    seed=None,
):
    """Run the 2D, point-node case with random or complete initial coordinates."""
    if pos is None:
        pos = nx.random_layout(G, seed=seed)
    xy = np.array([pos[node] for node in G])
    mass = np.array([(node_mass or {}).get(v, G.degree(v) + 1) for v in G], float)
    strips = list(_strips(G, weight))
    swing = traction = speed = efficiency = 1.0
    for _ in range(max_iter):
        update = _forces(xy, mass, strips, scaling_ratio, linlog, distributed_action)
        centered = xy - xy.mean(axis=0)
        if not strong_gravity:
            with np.errstate(divide="ignore", invalid="ignore"):
                centered = np.nan_to_num(
                    centered / np.linalg.norm(centered, axis=1)[:, None]
                )
        update += -gravity * mass[:, None] * centered
        swing += (mass * np.linalg.norm(xy - update, axis=1)).sum()
        traction += (0.5 * mass * np.linalg.norm(xy + update, axis=1)).sum()
        speed, efficiency = _speed(
            len(G), swing, traction, speed, efficiency, jitter_tolerance
        )
        factor = speed / (1 + np.sqrt(speed * (mass * np.linalg.norm(update, axis=1))))
        step = update * factor[:, None]
        xy += step
        if np.abs(step).sum() < 1e-10:
            break
    return dict(zip(G, xy))
