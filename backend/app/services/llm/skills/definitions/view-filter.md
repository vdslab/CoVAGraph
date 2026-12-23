---
name: view-filter
description: Showing only nodes or edges whose attributes are in range (degree at least N, weight at least w, chosen categories) with visualization_set_filter, adjusting the threshold, then extracting the same condition as a network of its own and asking what to do with nodes left without edges.
triggers: [filter, フィルタ, 絞り込, 絞って, 閾値, しきい値, threshold, 以上のノード, 以下のノード, 以上のエッジ, 弱いエッジ, 弱い辺, weak edges, only nodes with, only edges with, 重みが, 重みで, by weight, 範囲で, in range, 孤立, isolated]
related_tools: [visualization_set_filter, visualization_reset_style, network_list_node_attributes, network_list_edge_attributes, subgraph_extract_filter, subgraph_edge_backbone, visualization_switch_network, offer_parameter_tuning, ask_user]
---

## See first, extract when asked

A filter is a **view**: `visualization_set_filter` dims (or hides) what is out
of range, and every analysis still runs on the whole network. Use it whenever
the user wants to look at a threshold ("only nodes with degree 5 or more",
"drop the weak edges"). Extract only when the user wants a network of its own
("make that a network", "analyse only those", "抽出", "取り出して").

Filter and highlight are separate channels and stack: filter to the strong
part, then highlight a route inside it.

## Set the condition

If the user asks to filter by value range or category without naming which
attribute to filter on, inspect the available node and edge attributes, explain
2–3 concrete candidate attributes (with their ranges or meanings), and call
`ask_user` instead of asking only in plain text.

1. Check the attribute exists: `network_list_node_attributes` or
   `network_list_edge_attributes`. The imported edge weight is `weight`; any
   numeric edge attribute can carry an edge condition. Compute a missing metric
   first (it is saved as an attribute).
2. One node condition and one edge condition at most. A numeric attribute takes
   `*_min` / `*_max`; a categorical node attribute takes `node_categories`.
3. Prefer `mode='dim'` so the user sees what was removed. Use `hide` when the
   user wants the rest gone from the picture or when dimmed edges still cover
   the canvas.
4. Report from `legend.filter`: how many nodes and edges pass out of the total,
   and `isolated_nodes` when an edge condition left nodes with no edge.

## Let the user move the threshold

When the right value is a judgement call (how weak is "weak"), offer
`offer_parameter_tuning` on the `visualization_set_filter` call with the bound
as a field (`edge_min`, `node_min`). Say in your text what the bound changes and
that the user can ask for a value in words. Describe the ends in the user's words
("fewer, stronger ties" / "more ties").

## Nodes left without edges

When `legend.filter.isolated_nodes` is above zero and the user has not said how
to treat them, ask once with `ask_user` (single select): keep them, dim them,
or hide them. Apply the answer with `isolated=`. Do not ask again on later
threshold changes in the same conversation unless the user brings it up.

## Extract the same condition

The filter's result lists `extract_with`: the extraction calls that keep the
same elements.

1. Run them in order. A node condition is `subgraph_extract_filter`; an edge
   condition is `subgraph_edge_backbone(method='threshold', attribute=...)`,
   applied to the network the first call created when there is one.
2. If `subgraph_edge_backbone` answers `needs_choice: "isolated"`, nothing has
   been created yet. Ask with `ask_user` (single select): keep the nodes without
   edges, or drop them. Give the count. Call again with `isolated='keep'` or
   `isolated='drop'`. If the user already chose for the view (keep, or
   dim/hide meaning drop), reuse that answer without asking.
3. Show the result with `visualization_switch_network(created_network_id)`.
   Re-lay it out only if the user wants its own structure; it opens with the
   parent's positions.
4. Say that later metrics describe the extracted network.

## Clear

`visualization_reset_style(targets=['filter'])`. A new filter replaces the old
one, so there is no need to clear before changing the condition.
