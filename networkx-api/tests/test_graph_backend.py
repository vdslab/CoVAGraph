"""GRAPH_BACKEND selection and CPU/GPU cache separation (ADR 0059).

CI has no GPU: the GPU path runs against stand-in nx_cugraph / cupy modules,
which checks the dispatch configuration, not nx-cugraph itself.
"""

import sys
import types
from dataclasses import replace

import networkx as nx
import numpy as np
import pytest

from app.core import graph_backend
from app.logic import community as community_logic
from app.logic import structure_metrics
from app.logic.attribute_semantics import summarize_parameters
from app.logic.attributes import get_cached_attribute
from app.logic.layout import initial_layout_name
from app.logic.layouts import force_directed, get_spec
from app.logic.layouts.force_directed import (
    FA2_GPU_FROM,
    fa2_budget_floor_nodes,
    fa2_iterations,
    fa2_settles,
)
from app.logic.layouts.profile import profile_graph, recommend_layouts
from common import models


@pytest.fixture(autouse=True)
def restore_backend(monkeypatch):
    monkeypatch.delenv("GRAPH_BACKEND", raising=False)
    yield
    for name in graph_backend.GPU_ALGORITHMS:
        if name in nx.config.backend_priority:
            del nx.config.backend_priority[name]
    graph_backend._active = None


def _no_gpu(monkeypatch):
    # A module set to None in sys.modules raises ImportError on import.
    monkeypatch.setitem(sys.modules, "nx_cugraph", None)


def _fake_gpu(monkeypatch, devices=1):
    cupy = types.ModuleType("cupy")
    cupy.cuda = types.SimpleNamespace(
        runtime=types.SimpleNamespace(getDeviceCount=lambda: devices)
    )
    monkeypatch.setitem(sys.modules, "cupy", cupy)
    monkeypatch.setitem(sys.modules, "nx_cugraph", types.ModuleType("nx_cugraph"))
    functions = {
        "pagerank": {},
        "clustering": {},
        "louvain_communities": {},
        "edge_betweenness_centrality": {},
        "forceatlas2_layout": {},
    }
    monkeypatch.setitem(
        nx.utils.backends.backend_info, "cugraph", {"functions": functions}
    )


def test_auto_without_nx_cugraph_stays_on_cpu(monkeypatch):
    _no_gpu(monkeypatch)
    assert graph_backend.configure("auto") is None
    assert graph_backend.backend_params(nx.pagerank) == {}
    assert "pagerank" not in nx.config.backend_priority


def test_auto_without_a_device_stays_on_cpu(monkeypatch):
    _fake_gpu(monkeypatch, devices=0)
    assert graph_backend.configure("auto") is None
    assert graph_backend.active_backend() is None


def test_gpu_mode_fails_loudly_without_a_gpu(monkeypatch):
    _no_gpu(monkeypatch)
    with pytest.raises(graph_backend.GraphBackendError, match="nx-cugraph"):
        graph_backend.configure("gpu")


def test_unknown_mode_is_rejected():
    with pytest.raises(graph_backend.GraphBackendError):
        graph_backend.configure("cuda")


def test_cpu_mode_ignores_an_available_gpu(monkeypatch):
    _fake_gpu(monkeypatch)
    assert graph_backend.configure("cpu") is None
    assert "pagerank" not in nx.config.backend_priority


def test_env_var_selects_the_mode(monkeypatch):
    _fake_gpu(monkeypatch)
    monkeypatch.setenv("GRAPH_BACKEND", "cpu")
    assert graph_backend.configure() is None


def test_auto_with_a_gpu_routes_only_allowlisted_algorithms(monkeypatch):
    _fake_gpu(monkeypatch)
    assert graph_backend.configure("auto") == "cugraph"
    assert nx.config.backend_priority["pagerank"] == ["cugraph"]
    assert nx.config.backend_priority["clustering"] == ["cugraph"]
    # Right only for some calls, so never routed for all of them.
    assert "forceatlas2_layout" not in nx.config.backend_priority
    # Graph construction and other algorithms are untouched.
    assert nx.config.backend_priority.algos == []
    assert nx.config.backend_priority.classes == []
    assert graph_backend.backend_params(nx.pagerank) == {"backend": "cugraph"}
    assert graph_backend.backend_params(nx.clustering) == {"backend": "cugraph"}
    # Allowlisted but not implemented by this nx-cugraph: runs on networkx.
    assert graph_backend.backend_params(nx.betweenness_centrality) == {}
    assert graph_backend.backend_params(nx.closeness_centrality) == {}


def test_louvain_stays_on_cpu(monkeypatch):
    # nx-cugraph implements it, but its results are not equivalent (ADR 0059).
    _fake_gpu(monkeypatch)
    graph_backend.configure("auto")
    louvain = nx.community.louvain_communities
    assert louvain.name not in nx.config.backend_priority
    assert graph_backend.backend_params(louvain) == {}
    assert graph_backend.gpu_call(louvain) == {}


def test_gpu_call_needs_an_active_gpu(monkeypatch):
    assert graph_backend.gpu_call(nx.forceatlas2_layout) == {}
    _fake_gpu(monkeypatch)
    graph_backend.configure("auto")
    assert graph_backend.gpu_call(nx.forceatlas2_layout) == {"backend": "cugraph"}


@pytest.mark.parametrize(
    "options, backend",
    [({}, "cugraph"), ({"k": 3}, None), ({"weight": "length"}, None)],
)
def test_only_exact_unweighted_edge_betweenness_uses_the_gpu(
    db, monkeypatch, options, backend
):
    # Sampled values come out multiplied by k/n on the GPU (ADR 0059).
    _two_triangles(db)
    _fake_gpu(monkeypatch)
    graph_backend.configure("auto")
    real, seen = nx.edge_betweenness_centrality, []

    def spy(graph, **params):
        seen.append(params.pop("backend", None))
        return real(graph, **params)

    spy.name = real.name
    graph = nx.path_graph(["n0", "n1", "n2"])
    nx.set_edge_attributes(graph, 1.0, "length")
    monkeypatch.setattr(
        structure_metrics, "path_graph", lambda *_: (graph, options.get("weight"))
    )
    monkeypatch.setattr(nx, "edge_betweenness_centrality", spy)
    structure_metrics.edge_betweenness(1, db, **options)
    assert seen == [backend]


class TestForceAtlas2:
    """Where ForceAtlas2 runs, and what happens when the GPU fails."""

    @pytest.fixture
    def gpu(self, monkeypatch):
        """Route to a stand-in for nx-cugraph; returns the calls it received."""
        _fake_gpu(monkeypatch)
        graph_backend.configure("auto")
        real, calls = nx.forceatlas2_layout, []

        def layout(graph, **params):
            if params.pop("backend", None) is None:
                return real(graph, **params)
            calls.append(params)
            if self.error:
                raise self.error
            xy = np.random.default_rng(0).random((len(graph), 2), dtype=np.float32)
            return dict(zip(reversed(list(graph)), xy))

        self.error = None
        layout.name = real.name
        monkeypatch.setattr(nx, "forceatlas2_layout", layout)
        return calls

    def test_small_graphs_stay_on_the_cpu(self, gpu):
        small, large = FA2_GPU_FROM - 1, FA2_GPU_FROM
        spec = get_spec("forceatlas2")
        spec.compute(nx.path_graph(small), {"max_iter": 1, "seed": 1})
        assert gpu == [] and spec.backend(nx.path_graph(small)) == {}
        graph = nx.path_graph(large)
        pos = spec.compute(graph, {"max_iter": 1, "seed": 1})
        assert len(gpu) == 1 and spec.backend(graph) == {"backend": "cugraph"}
        assert list(pos) == list(graph)
        assert next(iter(pos.values())).dtype == float

    def test_without_a_gpu_nothing_changes(self):
        assert get_spec("forceatlas2").backend(nx.path_graph(5000)) == {}
        assert fa2_iterations(2378) == (88, True)

    def test_the_gpu_runs_large_graphs_until_they_settle(self, gpu):
        assert fa2_settles(10_000)
        # Settled, but spring still reads better, so the app's own choice stays.
        assert initial_layout_name(10_000) == "spring"
        graph = nx.path_graph(2378)
        profile = replace(profile_graph(graph), is_forest=False)
        first = recommend_layouts(profile)[0]
        assert first["layout"] == "spring" and "overlapping" in first["reason"]
        assert fa2_iterations(10_000) == (200, True)
        # Where the CPU settles too, both run the same number of iterations.
        assert fa2_iterations(1000) == (500, True)
        # "Large" is about readability, so the GPU does not move it.
        assert fa2_budget_floor_nodes() == 3163

    def test_a_gpu_failure_falls_back_within_the_cpu_budget(self, gpu, monkeypatch):
        self.error = MemoryError("out of device memory")
        seen = {}

        def cpu(graph, **params):
            seen.update(params)
            return {}

        monkeypatch.setattr(force_directed, "blocked_layout", cpu)
        force_directed.forceatlas2(nx.path_graph(2378), {"max_iter": 2000, "seed": 1})
        assert len(gpu) == 1 and seen["max_iter"] == 88

    def test_size_aware_runs_both_passes_on_the_gpu(self, gpu):
        graph = nx.path_graph(300)
        graph.graph[force_directed.RENDERED_RADII] = True
        force_directed.forceatlas2(graph, {"node_size": {n: 5.0 for n in graph}})
        assert [call["node_size"] is None for call in gpu] == [True, False]
        assert set(gpu[1]["pos"]) == set(graph)


def test_backend_is_not_shown_as_a_parameter():
    assert summarize_parameters({"resolution": 1.0, "backend": "cugraph"}) == {
        "resolution": 1.0
    }


def _two_triangles(db):
    db.add(models.Network(id=1, name="net"))
    nodes = [models.Node(network_id=1, node_id=f"n{i}") for i in range(6)]
    db.add_all(nodes)
    db.commit()
    for i, (a, b) in enumerate([(0, 1), (1, 2), (0, 2), (3, 4), (4, 5), (3, 5)]):
        db.add(
            models.Edge(
                network_id=1,
                source_node_id=nodes[a].id,
                target_node_id=nodes[b].id,
                edge_id=f"e{i}",
            )
        )
    db.commit()


def test_cpu_and_gpu_results_do_not_share_a_cache_entry(db, monkeypatch):
    _two_triangles(db)
    calculate = community_logic.calculate_community
    calculate(1, "louvain", db, seed=1)
    cpu = get_cached_attribute(1, "louvain_community", models.NodeAttribute, db)
    assert "backend" not in cpu.computation_params

    # Same request after switching to the GPU: a cache miss, stored as GPU.
    monkeypatch.setattr(
        community_logic, "backend_params", lambda func: {"backend": "cugraph"}
    )
    calculate(1, "louvain", db, seed=1)
    gpu = get_cached_attribute(1, "louvain_community", models.NodeAttribute, db)
    assert gpu.computation_params["backend"] == "cugraph"
