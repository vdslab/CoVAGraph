---
name: network-metrics
description: Which structural metric answers which question — the full set of centralities (closeness, harmonic, eigenvector, HITS, clustering, in/out degree), brokers (structural holes), bottlenecks (bridges, articulation points), components of directed graphs and assortativity — which attribute each saves, and how to name the top nodes of a metric. Load this when the question needs a metric beyond degree, PageRank or communities, or asks who ranks highest on one.
triggers: [closeness, eigenvector, clustering coefficient, in-degree, out-degree, indegree, outdegree, bridge, articulation, cut vertex, bottleneck, strongly connected, weakly connected, 近接中心性, 固有ベクトル, クラスタ係数, 入次数, 出次数, ブリッジ, 切断点, 関節点, ボトルネック, 強連結, 弱連結, 有向, 橋渡し, broker, bridging, 仲介, つなぎ役, グループをつな, コミュニティをつな, グループ間, 孤立, isolated, 分断, fragment, betweenness, 媒介, highest, ranking, ranked, ランキング, 上位, 順位, hub score, authority, 権威, structural hole, 構造的空隙, 構造的すき間, harmonic, 調和中心性, assortativ, 同類性, 似た者同士]
related_tools: [analysis_closeness_centrality, analysis_eigenvector_centrality, analysis_clustering_coefficient, analysis_in_degree_centrality, analysis_out_degree_centrality, analysis_degree_centrality, analysis_betweenness_centrality, analysis_pagerank, analysis_bridges, analysis_articulation_points, analysis_connected_components, analysis_weakly_connected_components, analysis_strongly_connected_components, analysis_harmonic_centrality, analysis_hits, analysis_structural_holes, analysis_assortativity, node_filter, node_get_neighbors, visualization_highlight]
---

## Match the question to the metric

Run a metric directly only when the request maps unambiguously to one definition. If the user broadly asks for "centrality" or "important / key nodes" without specifying what kind of importance matters, propose 2–3 concrete candidate metrics in plain language via `ask_user` (following `analysis-planning`) instead of silently choosing one.

| The user asks | Tool | Result |
|---|---|---|
| Who reaches everyone quickly? | `analysis_closeness_centrality`, or `analysis_harmonic_centrality` on a disconnected network | saves `closeness_centrality` / `harmonic_centrality` |
| Who is connected to other important nodes? | `analysis_eigenvector_centrality` | saves `eigenvector_centrality` |
| Who points to good sources, and which sources are pointed to (directed)? | `analysis_hits` | saves `hits_hub` and `hits_authority` |
| Who brokers between otherwise separate contacts? | `analysis_structural_holes` | saves `constraint` (low = broker) and `effective_size` |
| How clique-like is each node's neighbourhood? | `analysis_clustering_coefficient` | saves `clustering` |
| Who receives / sends the most links (directed)? | `analysis_in_degree_centrality` / `analysis_out_degree_centrality` | saves `in_degree_centrality` / `out_degree_centrality` |
| Which single link or node would split the network? | `analysis_bridges` / `analysis_articulation_points` | saves `is_bridge` on edges / `is_articulation_point` on nodes (`true` / `false`) |
| How does the network fall apart? | `analysis_connected_components`; directed: `analysis_weakly_connected_components` (any chain of links) / `analysis_strongly_connected_components` (mutual reachability) | saves a component id per node, `"0"` for the largest |
| Do similar nodes link to each other? | `analysis_assortativity` (degree, and optionally one attribute) | one coefficient, saves nothing |

For hubs, brokers and prestige use `analysis_degree_centrality`,
`analysis_betweenness_centrality` and `analysis_pagerank` (see `analysis-planning`).

## Counts and visual encodings

When the user asks how many distinct neighbours a node has, rank by degree within
the requested group. Read the top node's count from node_get_neighbors on an undirected simple graph.
A normalized score is a fraction, and summed edge weights measure something else.
To scale all nodes use visualization_set_node_size with the saved attribute.
Highlight only for a requested focus on particular nodes.

## Use the saved attribute

The tool's reply lists only the top entries; the full result is the saved
attribute named in its reply. Read more top nodes with `node_filter` and
`rank_by` (add `conditions` to rank within a group),
or map the attribute to colour, size or edge width (`visual-encoding`): a
component id or a `true` / `false` flag is a category, so colour it with
`CATEGORICAL`. To show only the nodes the reply names, use
`visualization_highlight` rather than extracting them.

## Direction and weights

- Undirected-only tools (`analysis_bridges`, `analysis_articulation_points`,
  `analysis_connected_components`, `analysis_clustering_coefficient`) refuse a
  directed network; use the weakly/strongly connected variants there.
- Closeness, harmonic and betweenness read a weight as a **cost** (larger = farther).
  Leave `weight` unset unless the user said edges are distances; an imported
  strength weight would invert the result.
- Eigenvector centrality, PageRank and structural holes read a weight as **strength**.
- HITS is unweighted, and on an undirected network its hub and authority are
  equal; prefer eigenvector centrality there.

## Report

Name the metric in plain words, what a high value means on this data, and the
top nodes with their values. Say that a metric describes the graph it was
computed on, not a subgraph extracted later.
