---
name: analysis-planning
description: How to propose analysis and visualization goals from the imported data meaning, descriptions, and existing attributes before considering computed metrics. Load this for "analyze this network" style requests, or before computing a metric or community structure.
triggers: [visualization, possibilities, 分布, distribution, 比較, compare, 違い, 偏り, つながり方, 可視化, 何ができる, analyze, analyse, 特徴, 傾向, 構造, structure, important, influential, 重要, 目立つ, 目立たせ, 強調, グループ分け, まとまり, 中心, community, コミュニティ, クラスタ, cluster, group, centrality, 中心性, metric, 指標, attribute, 属性, 影響力, influence, 人気, popular, まとめ役, リーダー, leader, key player, 重要人物, 何がわか, 何が分か, 全体像, overview, どこから, where to start, 主要]
related_tools: [network_list_node_attributes, visualization_set_node_color, visualization_set_node_size, visualization_set_node_labels, network_list_edge_attributes, analysis_louvain_communities, analysis_greedy_modularity_communities, analysis_label_propagation_communities, ask_user, analysis_degree_centrality, analysis_pagerank, analysis_betweenness_centrality, analysis_core_number, analysis_triangles, analysis_transitivity, analysis_edge_betweenness, analysis_modularity, analysis_attribute_distribution, analysis_group_connectivity, node_compare, node_get_details, node_filter, offer_parameter_tuning, analysis_connected_components]
---

## Data-Grounded Analysis Workflow

This choice workflow applies to an **open-ended** request. If the user already names a question, attribute, metric, or method, carry it out directly and report its interpretation. Do not insert a goal menu before a specific analysis.

For open-ended analysis requests ("analyze this network", "what can you tell me?"):

1. **Inspect Context First**:
   - Read `[Current Network Context]` for imported attributes, statistics, and descriptions.
   - Unmarked attributes came with the file; attributes marked `[derived]` were computed here. Never present computed metrics as imported facts.
   - Do not guess or invent metadata; state uncertainties plainly.
2. **Prioritize Existing Attributes**:
   - If the user asks about "groups" or "categories", check attributes whose measurement is `categorical` before running community detection. A `discrete` attribute may also be a group code; its name and description tell.
   - `identifier` attributes name nodes (labels, search); `text` attributes are prose to read and quote. Neither answers a question as an encoding.
   - Compute new structural metrics/communities only when no recorded attribute answers the question, or when structural topology is explicitly requested.
3. **Formulate Concrete Goals**:
   - Propose 2–3 specific questions the data can answer, describing what each option will reveal on screen.
   - Never classify goals with technical labels like "positional", "structural", or "位置ベース".
   - Propose a whole view (e.g. recorded group on color × structural metric on size; see `visual-encoding`).
4. **Formulate Choice via `ask_user`**:
   - Write one or two sentences on what the data supports and the `ask_user` call in the **same response**. Never send a bare form without text.
   - Put what each option would calculate and show in `option_details`, one entry per option in the same order. Do not repeat those details in the text.
   - Use `fields=[{"id": "analysis_goal", "label": "Analysis goal", "kind": "select", "options": [...], "option_details": [{"calculation": "...", "display": "..."}, ...]}]`.
   - Keep `allow_other=true` (free-text is added automatically). Do not add a separate text input field.
   - Match the user's conversation language.

## Ambiguous Goals Require a Choice

Requests for "important", "key", "central", or "stand-out" nodes ("find important nodes", "highlight key items", "重要なノードを目立たせて", "中心的なものはどれ") have multiple valid structural meanings. Do not silently compute one metric:

1. Inspect `[Current Network Context]` and prepare 2–3 concrete options in plain language (for example, most direct ties via degree centrality, bridging between groups via betweenness centrality, or ties to well-connected nodes via PageRank). For each, decide what is calculated and which visual channel shows it.
2. Introduce the choice in one or two sentences and call `ask_user` in the same response with a single `select` field (`allow_other=true`), giving the calculation and display of each option in `option_details`. Then wait.
3. For requests to "group" or "split into groups" ("グループ分けしたい", "まとまりを見たい") when the network has both recorded categorical attribute(s) and graph links, propose with `ask_user` whether to colour by a recorded categorical attribute or detect link-based communities, unless the user already specified one (for example, "communities based on links" or a named attribute).
4. Once the user chooses — or explicitly delegates ("おまかせ" / "you choose") — execute immediately and offer at most one concrete next step to keep the conversational analysis flowing.

## Unambiguous Plain Questions

Only when a plain-language request maps unambiguously to one definition (no competing interpretation exists), pick the matching metric, compute it, and answer on the canvas in the same turn:

| The user asks | Metric |
|---|---|
| Who has the most direct ties ("つながりが一番多い") | `analysis_degree_centrality` |
| Who is connected to other well-connected nodes ("影響力の高い相手とつながる") | `analysis_pagerank` |
| Who bridges or mediates between groups ("グループ間を橋渡しする") | `analysis_betweenness_centrality` |
| Communities detected from links explicitly requested ("つながりの近いまとまり") | `analysis_louvain_communities` |
| Who is isolated or cut off ("孤立している") | `analysis_connected_components` (see `network-metrics`) |

Then show the answer: size by the saved metric (`visualization_set_node_size`), label the top nodes (`visualization_set_node_labels(visibility='top_n', rank_by=<metric>)`), and say in one sentence what the metric measures on this data. Add colour only for a second part of the question.

When the user is new to network analysis, phrase options as questions about the data rather than algorithm names. When the user asks for a specific method, keep its exact name and parameters in the report so the result is reproducible. In either case, distinguish a fact computed from links from an attribute supplied with the GraphML file.

## Metric and Topology Rules

- **Attribute Name Verification**: Read exact, case-sensitive names from `[Current Network Context]`. Call `network_list_node_attributes` only if the list was truncated or dynamically modified.
- **Read Saved Metric Names**: Persisting tools write attributes under specific names (e.g. `louvain_community`, `pagerank`). Always read the exact name from the tool's return message for styling.
- **Topology Dependence**: Centrality and community scores belong only to the graph on which they were computed. Subgraph extraction excludes derived metrics; recompute them on subgraphs when needed.

## Algorithm Selection & Controls

- **Community Detection**:
  - `analysis_louvain_communities`: Default. Accepts `resolution`, `seed`, `threshold`, `max_level`, `weight`.
  - `analysis_greedy_modularity_communities`: Use `best_n` or `cutoff` to enforce cluster count.
  - `analysis_label_propagation_communities`: Semi-synchronous; no weights or seeds.
- **Centrality**:
  - `analysis_betweenness_centrality`: Measures bridging roles. Use `k` approximation for large networks.
  - `analysis_degree_centrality` / `analysis_pagerank`: Measures local hub activity / global prestige.
  - Closeness, harmonic, eigenvector, HITS, structural holes, clustering, in/out degree, bridges, articulation points, directed components and assortativity: load `network-metrics`.
- **Structural Metrics** (per-node and per-edge results are saved as attributes, like centralities):
  - `analysis_core_number`: Cohesive k-core depth; saves `core_number`.
  - `analysis_triangles`: Local triangles; saves `triangles`. `analysis_transitivity` is one global number.
  - `analysis_edge_betweenness`: Shortest-path traffic on edges (interprets weight as distance); saves the edge attribute `edge_betweenness`, which edge width or colour can use.
  - `analysis_modularity`: Partition quality evaluation; one number, saves nothing.

## Comparing Several Settings

A community or metric tool saves under one name, so each run overwrites the last.
To compare settings (several numbers of groups, several resolutions):

1. Handle one setting per response, with its calls together and in this order: compute, measure (`analysis_modularity`, `analysis_attribute_distribution`), colour. Calls in one response run in order, so the colour shows that computation.
2. Judge from the measured numbers. Call `visualization_describe` only for the setting you report.
3. End on the setting you report: if a later one replaced it, compute it and colour it again in one response before writing the answer. Never describe a setting the canvas does not show.

## Ask Precise Questions, Read Small Answers

Tool results are re-sent on every later request, so prefer the tool whose
answer is already the summary the user needs:

- "How is X spread / which group has the most X" → `analysis_attribute_distribution`
  (with `group_by` for per-group statistics), not a list of nodes.
- "How do the groups connect / are they separated" → `analysis_group_connectivity`.
- Describing or contrasting several nodes → one `node_compare`, not repeated
  `node_get_details`.
- Per-node results (`analysis_core_number`, `analysis_triangles`, distances)
  list only the top entries plus a whole-network `summary`; raise `limit` only
  when more individual values are needed. Every value is saved anyway, so to
  show all of them map the saved attribute to a visual channel instead.
