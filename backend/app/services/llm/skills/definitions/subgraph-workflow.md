---
name: subgraph-workflow
description: Create a subgraph, show it, colour it on its parent, and go back, as separate decisions. Load before extracting a subset or switching the shown network.
triggers: [subgraph, 部分グラフ, サブグラフ, filter, フィルタ, 絞り, 抽出, extract, 切り出, only, のみ, だけ, component, 連結成分, ego, 近傍, neighbor, k-core, コア, 戻, back, parent, 親]
related_tools: [subgraph_extract_filter, subgraph_extract_nodes, subgraph_extract_ego, subgraph_list, visualization_switch_network, visualization_highlight, node_filter, analysis_connected_components, analysis_core_number, layout_profile, visualization_generate, ask_user]
---

## Extract only to change the scope of analysis

"Focus on", "show", "zoom in on" or "look at" a set of nodes is a view
request: use `visualization_highlight` / `visualization_set_viewport`
(`view-navigation`). The whole network stays on screen and in scope. Extract
when the user wants later analysis or layout to run on the subset alone.

## Create

Creating never changes what is shown. Each tool returns `created_network_id`.

| The user wants | Tool |
|---|---|
| Nodes matching attribute values or ranges | `subgraph_extract_filter` with `conditions` |
| The top N by a metric, optionally within conditions | `subgraph_extract_filter` with `rank_by` and `top_n` |
| Nodes they named, or a short list an analysis returned | `subgraph_extract_nodes` |
| A node and its neighbourhood | `subgraph_extract_ego` with `radius` |

Structural cuts are filters on a saved attribute: the largest component is
`connected_component` (or `weakly_connected_component` on a directed network)
in category `"0"`; a k-core is `core_number` with a minimum of k.
Each condition has `attribute_name` plus `categories` (a list of exact values)
or `ranges` (a list of inclusive `min` / `max`); there is no operator field. Run the
analysis first when the attribute is not listed yet. A community is its saved
community attribute and value. Do not enumerate thousands of IDs to imitate a
filter. To check a selection before creating it, `node_filter` takes the same
`conditions` and `rank_by` and lists the nodes.

The subgraph keeps the parent's positions and styles, and copies its imported
attributes; derived metrics are not copied. If a filtering request is
ambiguous, ask one concrete question with `ask_user` and wait.

## Show

Call `visualization_switch_network` with the created ID whenever the user asked
to see the subset or to analyse it alone. It draws the subgraph where its nodes
were in the parent, and from then on every analysis, layout and style applies
to it. Do not switch when the user only asked to create or compare.

If the user only asked to create or extract a subgraph without saying whether
to switch to it, explain the options (switching the view to the created
subgraph vs highlighting it on the parent network) and call `ask_user` instead
of asking only in plain text.

After switching, recompute any metric you will report or encode: a metric
computed on the parent is not a property of the subgraph. Offer a fresh layout
(`layout_profile`, then `visualization_generate`) when the parent's positions
leave the subset crowded or scattered.

## Colour a subgraph on its parent

To show where a subgraph sits in the whole network, stay on the parent and call
`visualization_highlight` with `subgraph_id`. To restyle the subgraph itself,
switch to it and use the ordinary style tools.

## Go back

`[Current Network Context]` names the parent and the main (original) network.
Return with `visualization_switch_network` to either ID; `subgraph_list` finds
other subgraphs. Say which network results now describe.
