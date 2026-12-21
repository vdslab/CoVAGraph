---
name: dependencies
description: Find all direct and indirect prerequisites of a node, trace directed dependencies, map DAG layers, or simplify redundant links while preserving reachability.
triggers: [dependency graph, dependencies, prerequisites, depends on, descendants, ancestors, topological, transitive reduction, longest path, directed acyclic, 使う補題, 使われる補題, 定理から, 依存順, 依存関係, 依存先, 依存元, 参照元, 参照先, 前提となる, 証明の構造, 推移簡約, トポロジカル, 最長経路, 有向非巡回, DAG]
related_tools: [analysis_dag, analysis_reachability, subgraph_transitive_reduction, node_search, node_get_neighbors, layout_multipartite, visualization_generate, visualization_highlight, visualization_switch_network]
---

- Establish arrow meaning from the request or data. If A uses B and arrows go A to B, outgoing from A gives prerequisites and incoming to B gives dependents. When arrows point from a dependent to what it needs, the first layer holds the items nothing else depends on and later layers hold their prerequisites. If unsure, describe the arrows or ask which direction matters.
- For a specific node, resolve its ID then call analysis_reachability. Explain what the count covers. Do not present a truncated list as complete. For a direct neighbor request use node_get_neighbors instead.
- To see dependency order, call analysis_dag. On a nonempty DAG use the returned saved_attribute as subset_attribute in layout_multipartite, then visualization_generate. Explain that each edge goes to a later layer. The longest path counts edges and can skip layers.
- On cycles, offer to inspect strongly connected groups. Do not silently delete edges.
- Only create a transitive reduction when requested. It removes real direct references; counts on the child change. Switch only if a child was created and the user wants it shown. Run analysis_dag again on that child before laying it out.
