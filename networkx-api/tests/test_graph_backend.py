"""GRAPH_BACKEND selection and CPU/GPU cache separation (ADR 0059).

CI has no GPU: the GPU path runs against stand-in nx_cugraph / cupy modules,
which checks the dispatch configuration, not nx-cugraph itself.
"""

import sys
import types

import networkx as nx
import pytest

from app.core import graph_backend
from app.logic import community as community_logic
from app.logic.attribute_semantics import summarize_parameters
from app.logic.attributes import get_cached_attribute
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
    # Implemented by nx-cugraph, but layouts stay on networkx.
    assert "forceatlas2_layout" not in nx.config.backend_priority
    # Graph construction and other algorithms are untouched.
    assert nx.config.backend_priority.algos == []
    assert nx.config.backend_priority.classes == []
    assert graph_backend.backend_params(nx.pagerank) == {"backend": "cugraph"}
    assert graph_backend.backend_params(nx.clustering) == {"backend": "cugraph"}
    # Allowlisted but not implemented by this nx-cugraph: runs on networkx.
    assert graph_backend.backend_params(nx.betweenness_centrality) == {}
    assert graph_backend.backend_params(nx.closeness_centrality) == {}


@pytest.mark.parametrize(
    "func", [nx.edge_betweenness_centrality, nx.community.louvain_communities]
)
def test_algorithms_that_differ_on_the_gpu_stay_on_cpu(monkeypatch, func):
    # nx-cugraph implements both, but its results are not equivalent (ADR 0059).
    _fake_gpu(monkeypatch)
    graph_backend.configure("auto")
    assert func.name not in nx.config.backend_priority
    assert graph_backend.backend_params(func) == {}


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
