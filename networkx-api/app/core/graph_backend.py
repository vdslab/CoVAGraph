"""Choose where graph algorithms run: networkx (CPU) or nx-cugraph (CUDA GPU).

ADR 0059. Algorithm calls stay plain ``nx.pagerank(G)``; NetworkX's backend
dispatch sends the functions in ``GPU_ALGORITHMS`` to nx-cugraph when it is
active. Everything else, and any call nx-cugraph declines, runs on networkx.

``GRAPH_BACKEND`` selects the mode once, at startup:

- ``auto`` (default): GPU when nx-cugraph imports and CUDA sees a device,
  otherwise CPU. Never fails.
- ``cpu``: always networkx.
- ``gpu``: require the GPU; startup fails if it is unavailable.

The choice is logged, never written into a tool result: the model has no use
for it. Cached results computed on the GPU carry ``backend`` in their
``computation_params`` (``backend_params``) so they are never reused as CPU
results or the other way round.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Optional

import networkx as nx

from app.core.logging import get_logger

logger = get_logger(__name__)

GPU_BACKEND = "cugraph"

# Dispatch names (``nx.<func>.name``) sent to nx-cugraph. Only analyses that
# are expensive on large networks: for cheap ones (degree, graph conversion)
# the copy to the GPU costs more than it saves.
#
# Measured on a real GPU and kept on networkx (nx-cugraph 26.12, ADR 0059):
# - louvain_communities: ignores ``seed`` and can split a network into many more
#   communities at a lower modularity.
# - connected components, shortest paths, degree centrality: milliseconds on the
#   CPU, so one call costs more on the GPU. ego_graph fails there.
GPU_ALGORITHMS = frozenset(
    {
        "betweenness_centrality",
        "eigenvector_centrality",
        "pagerank",
        "katz_centrality",
        "hits",
        "leiden_communities",
        "clustering",
        "average_clustering",
        "triangles",
        "transitivity",
        "core_number",
    }
)

# Equivalent on the GPU only for some calls, so never routed globally: the
# caller decides and passes ``gpu_call(func)`` on.
# - edge_betweenness_centrality: with ``k`` sources its values come out
#   multiplied by k/n, because it rescales for an older NetworkX.
# - forceatlas2_layout: not worth it on small graphs, where the CPU is fast and
#   reproduces a seed; nx-cugraph does not.
GPU_CALLS = frozenset({"edge_betweenness_centrality", "forceatlas2_layout"})

_active: Optional[str] = None  # GPU_BACKEND once enabled; None means networkx


class GraphBackendError(RuntimeError):
    """GRAPH_BACKEND=gpu was requested but the GPU cannot be used."""


def _gpu_unavailable_reason() -> Optional[str]:
    """None when nx-cugraph and a CUDA device are usable, else why not."""
    try:
        import nx_cugraph  # noqa: F401
    except Exception as exc:  # ImportError, or a CUDA library that fails to load
        return f"nx-cugraph is not importable ({exc.__class__.__name__}: {exc})"
    try:
        import cupy

        count = cupy.cuda.runtime.getDeviceCount()
    except Exception as exc:  # no driver, no device, container without --gpus
        return f"CUDA is not usable ({exc.__class__.__name__}: {exc})"
    if count < 1:
        return "CUDA reports no device"
    return None


def _implemented() -> set[str]:
    """Names of the networkx functions nx-cugraph implements."""
    return set(nx.utils.backends.backend_info.get(GPU_BACKEND, {}).get("functions", {}))


def _enable_gpu() -> list[str]:
    """Route GPU_ALGORITHMS to nx-cugraph; return the names it implements."""
    routed = sorted(GPU_ALGORITHMS & _implemented())
    for name in routed:
        nx.config.backend_priority[name] = [GPU_BACKEND]
    return routed


def configure(mode: Optional[str] = None) -> Optional[str]:
    """Apply GRAPH_BACKEND once; return the active backend name or None (CPU)."""
    global _active
    mode = (mode or os.getenv("GRAPH_BACKEND") or "auto").strip().lower()
    if mode not in {"auto", "cpu", "gpu"}:
        raise GraphBackendError(f"GRAPH_BACKEND must be auto, cpu or gpu; got {mode!r}")
    if mode == "cpu":
        logger.info("Graph backend: networkx (CPU), GRAPH_BACKEND=cpu")
        _active = None
        return None
    reason = _gpu_unavailable_reason()
    if reason is not None:
        if mode == "gpu":
            raise GraphBackendError(f"GRAPH_BACKEND=gpu, but {reason}")
        logger.info(f"Graph backend: networkx (CPU); GPU not used: {reason}")
        _active = None
        return None
    routed = _enable_gpu()
    _active = GPU_BACKEND
    logger.info(
        f"Graph backend: nx-cugraph (CUDA GPU) for {', '.join(routed)}; "
        f"for some calls of {', '.join(sorted(GPU_CALLS & _implemented()))}; "
        "other algorithms run on networkx"
    )
    return _active


def active_backend() -> Optional[str]:
    """GPU_BACKEND when the GPU is enabled, else None."""
    return _active


def runs_on_gpu(func: Callable[..., Any]) -> bool:
    """Whether this networkx function is routed to nx-cugraph right now."""
    name = getattr(func, "name", None)
    return (
        _active is not None
        and name in GPU_ALGORITHMS
        and nx.config.backend_priority.get(name) == [_active]
    )


def gpu_call(func: Callable[..., Any]) -> Dict[str, str]:
    """Keyword arguments that run one call of a ``GPU_CALLS`` function on the GPU.

    ``{"backend": ...}`` when the GPU is enabled and implements it, else ``{}``.
    Also the cache-key entry for that call's result, as in ``backend_params``.
    """
    name = getattr(func, "name", None)
    if _active is None or name not in GPU_CALLS or name not in _implemented():
        return {}
    return {"backend": _active}


def backend_params(func: Callable[..., Any]) -> Dict[str, str]:
    """Cache-key entry for a result of ``func``: ``{"backend": ...}`` or ``{}``.

    Empty on CPU, so results cached before GPU support stay valid. nx-cugraph
    may still decline a call (an unsupported argument) and networkx then runs
    it; such a result is tagged as GPU too, which only costs a recomputation
    after the mode changes.
    """
    return {"backend": _active} if runs_on_gpu(func) else {}
