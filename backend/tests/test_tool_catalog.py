"""Tests for progressive tool-definition exposure and local discovery."""

import pytest

from app.services.llm import local_tools
from app.services.llm.providers.types import ToolDefinition
from app.services.llm.tool_catalog import ToolCatalog


def tool(name: str, description: str = "") -> ToolDefinition:
    return ToolDefinition(name=name, description=description, parameters={})


def test_progressive_turn_starts_with_only_discovery_tools(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("analysis_pagerank"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {}
    catalog.initialize_turn(state)

    assert [item.name for item in catalog.active_tools(state)] == [
        "skill_load",
        "tool_search",
        "ask_user",
    ]


def test_all_mode_preserves_legacy_exposure(monkeypatch):
    monkeypatch.setenv("TOOL_EXPOSURE_MODE", "all")
    catalog = ToolCatalog([tool("analysis_pagerank"), tool("skill_load")])
    state = {}
    catalog.initialize_turn(state)
    assert [item.name for item in catalog.active_tools(state)] == [
        "analysis_pagerank",
        "skill_load",
    ]


def test_activation_is_additive_deduplicated_and_catalog_ordered(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("analysis_pagerank"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {}
    catalog.initialize_turn(state)
    activated, missing = catalog.activate(
        ["analysis_pagerank", "analysis_pagerank", "missing"], state
    )
    assert activated == ["analysis_pagerank"]
    assert missing == ["missing"]
    assert [item.name for item in catalog.active_tools(state)] == [
        "analysis_pagerank",
        "skill_load",
        "tool_search",
        "ask_user",
    ]


def test_separate_turn_states_do_not_share_activation(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog([tool("analysis_pagerank"), tool("skill_load")])
    first, second = {}, {}
    catalog.initialize_turn(first)
    catalog.initialize_turn(second)
    catalog.activate(["analysis_pagerank"], first)
    assert "analysis_pagerank" in first["enabled_tool_names"]
    assert "analysis_pagerank" not in second["enabled_tool_names"]


def test_search_ranks_name_before_description_and_hides_deprecated():
    catalog = ToolCatalog(
        [
            tool("analysis_pagerank", "Calculate importance"),
            tool("node_find", "Find a pagerank value"),
            tool("network_initialize", "Import and render a graph"),
        ]
    )
    assert [item.name for item in catalog.search("pagerank")] == [
        "analysis_pagerank",
        "node_find",
    ]
    assert catalog.search("initialize") == []
    assert [item.name for item in catalog.search("network_initialize")] == [
        "network_initialize"
    ]


def test_multi_word_query_naming_a_real_tool_still_finds_it():
    """A tool name plus extra words must not return nothing.

    "visualization_set_node_size scaling factor" matches the name partially and
    the description partially, but no single field wholly. Returning [] there
    sent the model into a retry loop against a tool that exists.
    """
    catalog = ToolCatalog(
        [
            tool("visualization_set_node_size", "Updates ONLY the node sizes."),
            tool("analysis_pagerank", "Calculate importance"),
        ]
    )
    assert [
        item.name
        for item in catalog.search("visualization_set_node_size scaling factor")
    ][0] == "visualization_set_node_size"


def test_single_term_search_stays_strict():
    catalog = ToolCatalog([tool("analysis_pagerank", "Calculate importance")])
    assert catalog.search("layout") == []


def test_search_uses_japanese_skill_metadata():
    catalog = ToolCatalog([tool("visualization_set_node_color")])
    assert [item.name for item in catalog.search("色分け")] == [
        "visualization_set_node_color"
    ]


def test_guessed_tool_name_retries_on_its_words():
    """'node_list_attributes' does not exist; its words name a tool that does."""
    catalog = ToolCatalog(
        [
            tool("network_list_node_attributes", "List node attributes"),
            tool("node_get_top_ranked", "Top nodes by attribute"),
            tool("layout_circular", "Circle"),
        ]
    )
    names = [item.name for item in catalog.search("node_list_attributes")]
    assert names[0] == "network_list_node_attributes"


@pytest.mark.asyncio
async def test_zero_result_search_tells_the_model_to_keep_looking(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("node_get_neighbors", "Neighbours of a node"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {}
    catalog.initialize_turn(state)
    result = await local_tools.tool_search("node_get_neigh", 5, 0, state)
    assert result["total"] == 1
    assert "note" not in result

    result = await local_tools.tool_search("nodegetneighbors", 5, 0, state)
    assert result["total"] == 0
    assert "node_get_neighbors" in result["similar_names"]
    assert "domain prefix" in result["note"]


@pytest.mark.asyncio
async def test_tool_search_paginates_and_activates_results(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("analysis_alpha", "metric"),
            tool("analysis_beta", "metric"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {}
    catalog.initialize_turn(state)
    result = await local_tools.tool_search("analysis_", 1, 1, state)
    assert result["total"] == 2
    assert result["has_more"] is False
    assert result["activated_tools"] == ["analysis_beta"]
    assert "parameters" not in result["results"][0]


@pytest.mark.asyncio
async def test_skill_load_activates_related_tools(monkeypatch):
    from app.services.llm.skills import registry

    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    skill = registry.get("visual-encoding")
    catalog = ToolCatalog(
        [tool(name) for name in skill.related_tools]
        + [tool("skill_load"), tool("tool_search"), tool("ask_user")]
    )
    state = {}
    catalog.initialize_turn(state)
    result = await local_tools.skill_load("visual-encoding", state)
    assert result["missing_tools"] == []
    assert set(result["activated_tools"]) == set(skill.related_tools)
    assert set(skill.related_tools) <= state["enabled_tool_names"]


@pytest.mark.asyncio
async def test_empty_search_is_rejected():
    result = await local_tools.tool_search("  ", 5, 0, {})
    assert result == {"error": "query must not be empty"}


def test_initialize_turn_restores_a_previous_exposure_set(monkeypatch):
    """An ask_user answer resumes the same task, so it keeps its tools."""
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("analysis_alpha"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {}
    catalog.initialize_turn(state, restore={"analysis_alpha"})
    assert state["enabled_tool_names"] == {
        "analysis_alpha",
        "skill_load",
        "tool_search",
        "ask_user",
    }
    assert state["restored_tool_names"] == {"analysis_alpha"}
    assert [t.name for t in catalog.active_tools(state)] == [
        "analysis_alpha",
        "skill_load",
        "tool_search",
        "ask_user",
    ]


def test_restoring_a_renamed_tool_degrades_to_loading_it_again(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog([tool("skill_load"), tool("tool_search"), tool("ask_user")])
    state = {}
    catalog.initialize_turn(state, restore={"analysis_under_its_old_name"})
    assert state["restored_tool_names"] == set()
    assert "analysis_under_its_old_name" not in state["enabled_tool_names"]


def test_turns_that_do_not_resume_start_from_the_discovery_set(monkeypatch):
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("analysis_alpha"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {"enabled_tool_names": {"analysis_alpha"}}
    catalog.initialize_turn(state)
    assert state["enabled_tool_names"] == {"skill_load", "tool_search", "ask_user"}


@pytest.mark.asyncio
async def test_activation_payloads_report_everything_callable(monkeypatch):
    """`activated_tools` lists only new names; `active_tools` lists all of them."""
    monkeypatch.delenv("TOOL_EXPOSURE_MODE", raising=False)
    catalog = ToolCatalog(
        [
            tool("analysis_alpha", "metric"),
            tool("skill_load"),
            tool("tool_search"),
            tool("ask_user"),
        ]
    )
    state = {}
    catalog.initialize_turn(state)
    first = await local_tools.tool_search("analysis_alpha", 5, 0, state)
    assert first["activated_tools"] == ["analysis_alpha"]

    second = await local_tools.tool_search("analysis_alpha", 5, 0, state)
    assert "already active" in second["note"]
    assert second["activated_tools"] == []
    assert "analysis_alpha" in second["active_tools"]
    assert "rest of this turn" in second["activation_note"]


def test_explicit_names_are_available_without_guessing_or_reviving_old_tools(
    monkeypatch,
):
    monkeypatch.setenv("TOOL_EXPOSURE_MODE", "progressive")
    catalog = ToolCatalog(
        [
            tool("analysis_dag"),
            tool("layout_multipartite"),
            tool("analysis_hits"),
            tool("network_select"),
            tool("visualization_generate"),
        ]
    )
    state = {
        "user_text": "analysis_dagで layout_multipartite、visualization_generate。"
        "network_select xanalysis_hits"
    }
    catalog.initialize_turn(state)
    assert catalog.active_names(state) == [
        "analysis_dag",
        "layout_multipartite",
        "visualization_generate",
    ]


@pytest.mark.parametrize(
    "request_text, expected",
    [
        (
            "club 別にノードを色分けし、所属が異なるメンバー同士の"
            "辺は全体の何本中何本か数えて。",
            {"visualization_set_node_color", "analysis_group_connectivity"},
        ),
        (
            "重みなしの次数中心性でノードの大きさを変えてください。",
            {"visualization_set_node_size", "analysis_degree_centrality"},
        ),
        (
            "Color nodes by club and count edges between groups",
            {"visualization_set_node_color", "analysis_group_connectivity"},
        ),
        (
            "Size nodes by degree centrality",
            {"visualization_set_node_size", "analysis_degree_centrality"},
        ),
        ("ノード数とネットワークの大きさを教えて", set()),
        ("辺を色分けして", set()),
        ("入次数中心性と出次数中心性", set()),
        (
            "二部グラフで描画して参加者の人数も教えて",
            {"layout_bipartite", "visualization_generate", "node_get_neighbors"},
        ),
    ],
)
def test_combined_visual_requests_start_with_relevant_tools(
    monkeypatch, request_text, expected
):
    monkeypatch.setenv("TOOL_EXPOSURE_MODE", "progressive")
    state = {"user_text": request_text}
    names = [
        "visualization_set_node_color",
        "analysis_group_connectivity",
        "layout_bipartite",
        "node_get_neighbors",
        "visualization_set_node_size",
        "analysis_degree_centrality",
        "visualization_generate",
        "visualization_highlight",
    ]
    catalog = ToolCatalog(tool(name) for name in names)
    catalog.initialize_turn(state)
    assert set(catalog.active_names(state)) == expected


def test_compound_count_does_not_require_literal_group_or_node_names():
    names = {
        "visualization_set_node_color",
        "visualization_set_node_size",
        "analysis_degree_centrality",
        "analysis_group_connectivity",
    }
    catalog = ToolCatalog([tool(name) for name in names])
    state = {
        "user_text": "分類で点を色分けし、重みなしの次数でノードのサイズを変えて。"
        "分類が異なる点間の辺は何本？"
    }
    catalog.initialize_turn(state)
    assert set(catalog.active_names(state)) == names
