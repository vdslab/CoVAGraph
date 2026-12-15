"""Guard the numerical contract of the memory-bounded ForceAtlas2 path."""

from unittest.mock import patch

import networkx as nx
import numpy as np
import pytest

from app.logic.layouts import _forceatlas2
from app.logic.layouts.force_directed import forceatlas2


@pytest.mark.parametrize("linlog", [False, True])
@pytest.mark.parametrize("warm", [False, True])
def test_forceatlas2_preserves_networkx_coordinates(monkeypatch, linlog, warm):
    # Use a short last strip, self-loops, an isolated node, nonuniform weights
    # and asymmetric attraction to exercise the row offsets and mass handling.
    graph = nx.gnm_random_graph(513, 2400, seed=12, directed=True)
    graph.add_edge(511, 511)
    graph.add_node(513)
    for i, (_, _, attrs) in enumerate(graph.edges(data=True)):
        attrs["strength"] = (i % 9) / 3
    monkeypatch.setattr(_forceatlas2, "_BLOCK_PAIRS", 37 * len(graph))
    params = dict(max_iter=6, seed=42, weight="strength", linlog=linlog)
    if warm:
        params.update(
            pos={
                k: v.astype(float) for k, v in nx.random_layout(graph, seed=7).items()
            },
            node_mass={123: 4.5},
            distributed_action=True,
            strong_gravity=True,
            scaling_ratio=10.0,
            jitter_tolerance=0.6,
        )
    with np.errstate(invalid="ignore"):
        expected = nx.forceatlas2_layout(graph, **params)
    with patch.object(nx, "forceatlas2_layout", side_effect=AssertionError):
        actual = forceatlas2(graph, params)
    assert list(actual) == list(expected)
    np.testing.assert_array_equal(list(actual.values()), list(expected.values()))


@pytest.mark.parametrize(
    "params", [{"node_size": {1: 0.01}}, {"pos": {3: np.array([0.0, 1.0])}}]
)
def test_special_cases_stay_on_networkx(params):
    graph = nx.path_graph(600)
    with patch.object(nx, "forceatlas2_layout") as native:
        forceatlas2(graph, params)
    native.assert_called_once_with(graph, **params)
