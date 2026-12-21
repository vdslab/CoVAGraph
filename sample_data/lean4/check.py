"""Check the exported graphs independently against the example proofs."""

from pathlib import Path

import networkx as nx

root = "Sample.main"
for depth in (2, 4):
    graph = nx.read_graphml(Path(__file__).with_name(f"proof-depth-{depth}.graphml"))
    assert nx.is_directed_acyclic_graph(graph)
    assert set(graph[root]) == {"Sample.Double.reverseSum", "Sample.Addition.commute"}
    assert "Sample.Double.twice" not in graph  # definition, not a theorem
    assert all(
        graph.nodes[u]["layer"] < graph.nodes[v]["layer"] for u, v in graph.edges
    )
    assert nx.single_source_shortest_path_length(graph, root) == nx.get_node_attributes(
        graph, "hops"
    )
    assert max(nx.get_node_attributes(graph, "hops").values()) <= depth
    print(
        depth,
        graph,
        nx.dag_longest_path_length(graph),
        nx.transitive_reduction(graph).size(),
    )
