"""Importing a module registers its tools; listed here, they are exported."""

from .create import (
    subgraph_list,
    subgraph_create_from_nodes,
    subgraph_create_by_filter,
)
from .extract import (
    subgraph_ego_network,
    subgraph_community,
    subgraph_k_core,
    subgraph_largest_component,
    subgraph_high_degree_nodes,
)
from .atomic import (
    subgraph_extract_nodes,
    subgraph_extract_filter,
    subgraph_extract_ego,
    network_select,
)
from .suggest import (
    subgraph_suggest_reduction,
)
from .backbone import (
    subgraph_edge_backbone,
    subgraph_transitive_reduction,
)

__all__ = [
    "subgraph_list",
    "subgraph_create_from_nodes",
    "subgraph_create_by_filter",
    "subgraph_ego_network",
    "subgraph_community",
    "subgraph_k_core",
    "subgraph_largest_component",
    "subgraph_high_degree_nodes",
    "subgraph_extract_nodes",
    "subgraph_extract_filter",
    "subgraph_extract_ego",
    "network_select",
    "subgraph_suggest_reduction",
    "subgraph_edge_backbone",
    "subgraph_transitive_reduction",
]
