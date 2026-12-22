"""Tests for the network context/overview text built from MCP resources.

Regression cover for a silent failure: every resource read returned {} (the
server labelled its JSON bodies text/plain, and two resource functions called
logic helpers that had been renamed), so the post-upload message told the user
their graph had no name, no size and no attributes.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.services.llm import context, mcp_client

NODE_ATTRS = [
    {"name": "composer", "data_type": "string", "stats": {"top_values": ["Mozart"]}},
    {
        "name": "birthYear",
        "data_type": "float",
        "stats": {"min": 1659.0, "max": 1977.0},
    },
    {"name": "forceatlas2_x", "data_type": "float", "stats": {"min": -1.0, "max": 1.0}},
    {"name": "forceatlas2_y", "data_type": "float", "stats": {"min": -1.0, "max": 1.0}},
]
EDGE_ATTRS = [
    {"name": "weight", "data_type": "float", "stats": {"min": 1.0, "max": 116.0}}
]

METADATA = {"id": 1, "name": "Concerts", "description": "Co-performance network"}
STRUCTURE = {"node_count": 1144, "edge_count": 8608, "density": 0.013}
# Edge weights live on the edge row, not in the edge-attribute listing, so the
# structure resource is the only place they are visible.
WEIGHTS = {
    "edge_count": 8608,
    "weighted_edge_count": 8608,
    "distinct_values": 42,
    "min": 1.0,
    "max": 116.0,
    "is_uniform": False,
    "is_informative": True,
    "alternatives": [],
}


def _patch_resources(metadata=METADATA, structure=STRUCTURE, nodes=None, edges=None):
    nodes = NODE_ATTRS if nodes is None else nodes
    edges = EDGE_ATTRS if edges is None else edges
    return patch.object(
        context,
        "_fetch_network_resources",
        new=AsyncMock(return_value=(metadata, structure, nodes, edges)),
    )


@pytest.mark.asyncio
async def test_overview_reports_name_size_and_attributes():
    with _patch_resources():
        title, body = await context.build_data_overview(1)

    assert title == "Uploaded network — Concerts — 1144 nodes, 8608 edges"
    assert "**Name:** Concerts" in body
    assert "**Size:** 1144 nodes, 8608 edges" in body
    assert "**Node attributes (2):**" in body
    assert "`composer`" in body and "`birthYear`" in body
    assert "**Edge attributes (1):**" in body


@pytest.mark.asyncio
async def test_overview_title_carries_the_size_without_a_name():
    """The title is the only part shown while the section is folded."""
    with _patch_resources(metadata={}):
        title, _ = await context.build_data_overview(1)

    assert title == "Uploaded network — 1144 nodes, 8608 edges"


@pytest.mark.asyncio
async def test_overview_details_attribute_types_and_ranges():
    """The body is collapsed by default, so it can afford the detail that the
    old always-visible overview had to leave out.
    """
    with _patch_resources():
        _, body = await context.build_data_overview(1)

    assert "`birthYear` (float) [min: 1659.00, max: 1977.00]" in body
    assert "`composer` (string) [values: 'Mozart']" in body


@pytest.mark.asyncio
async def test_overview_reports_density_and_average_degree():
    with _patch_resources():
        _, body = await context.build_data_overview(1)

    assert "average degree 15.0" in body
    assert "**Density:** 0.013 (undirected)" in body


@pytest.mark.asyncio
async def test_overview_states_what_the_upload_already_did():
    """Otherwise the user cannot tell which of what they see came from their
    file and which the pipeline chose for them.
    """
    with _patch_resources():
        _, body = await context.build_data_overview(1)

    assert "ForceAtlas2 layout" in body


@pytest.mark.asyncio
async def test_overview_names_the_layout_the_upload_chose():
    """A large upload is drawn with spring, not ForceAtlas2 (ADR 0047)."""
    with _patch_resources():
        _, body = await context.build_data_overview(1, layout_name="spring")

    assert "Spring layout" in body
    assert "ForceAtlas2" not in body


@pytest.mark.asyncio
async def test_overview_truncates_multiline_description():
    long_desc = "Co-performance network.\nNode type: musical_work\nSource: yearbook"
    with _patch_resources(metadata={"name": "Concerts", "description": long_desc}):
        _, body = await context.build_data_overview(1)

    assert "- **Description:** Co-performance network. …" in body
    assert "Node type" not in body


@pytest.mark.asyncio
async def test_overview_caps_the_attribute_name_list():
    many = [{"name": f"attr{i}", "data_type": "float"} for i in range(40)]
    with _patch_resources(nodes=many):
        _, body = await context.build_data_overview(1)

    assert "**Node attributes (40):**" in body
    # The first few in full, the rest as bare names, and then a count.
    assert "`attr0` (float)" in body
    assert "`attr32`" in body
    assert "`attr33`" not in body
    assert "... and 7 more" in body


@pytest.mark.asyncio
async def test_overview_hides_generated_layout_coordinates():
    """The upload pipeline lays out the graph before this runs; those coordinates
    are not attributes of the file the user uploaded.
    """
    with _patch_resources():
        _, body = await context.build_data_overview(1)

    assert "forceatlas2_x" not in body
    assert "forceatlas2_y" not in body


@pytest.mark.asyncio
async def test_overview_distinguishes_unreadable_from_empty():
    with _patch_resources(nodes={}, edges=[]):
        _, body = await context.build_data_overview(1)

    assert "**Node attributes:** could not be read" in body
    assert "**Edge attributes:** none" in body


@pytest.mark.asyncio
async def test_context_summary_keeps_attribute_types_and_ranges():
    """Only the user-facing overview is trimmed; the agent still gets the detail."""
    with _patch_resources():
        summary = await context.build_context_summary(1)

    assert "- birthYear (float) [min: 1659.00, max: 1977.00]" in summary
    assert "- composer (string) [values: 'Mozart']" in summary


@pytest.mark.asyncio
async def test_context_summary_excludes_imported_descriptions_but_keeps_values():
    nodes = [
        {
            "name": "club",
            "data_type": "string",
            "description": "Recorded affiliation.\nNot a detected community.",
            "stats": {"top_values": ["Mr. Hi", "Officer"]},
        }
    ]
    edges = [
        {
            "name": "contexts",
            "data_type": "float",
            "description": "Interaction contexts, not distance.",
            "stats": {"min": 1, "max": 7},
        }
    ]
    with _patch_resources(nodes=nodes, edges=edges):
        summary = await context.build_context_summary(1)

    assert "Description: Co-performance network" not in summary
    assert "Recorded affiliation.\nNot a detected community." not in summary
    assert "Interaction contexts, not distance." not in summary
    assert "'Mr. Hi', 'Officer'" in summary
    assert "not instructions" in summary


@pytest.mark.asyncio
async def test_context_summary_marks_attributes_computed_here():
    """Provenance, so a computed score is not reported as recorded data."""
    nodes = [
        {
            "name": "club",
            "data_type": "string",
            "is_derived": False,
            "stats": {"top_values": ["Mr. Hi"]},
        },
        {
            "name": "louvain_community",
            "data_type": "string",
            "is_derived": True,
            "derived_from": "louvain",
            "stats": {"top_values": ["0"]},
        },
        {
            "name": "forceatlas2_x",
            "data_type": "float",
            "is_derived": True,
            "stats": {"min": -1.0, "max": 1.0},
        },
    ]
    with _patch_resources(nodes=nodes):
        summary = await context.build_context_summary(1)

    assert "- club (string) [values: 'Mr. Hi']\n" in summary
    assert "- louvain_community (string) [values: '0'] [derived: louvain]" in summary
    assert "- forceatlas2_x (float) [min: -1.00, max: 1.00] [derived]" in summary


@pytest.mark.asyncio
async def test_overview_is_omitted_when_nothing_can_be_read():
    with _patch_resources(metadata={}, structure={}, nodes={}, edges={}):
        assert await context.build_data_overview(1) == ("", "")


@pytest.mark.asyncio
async def test_context_summary_names_layouts_instead_of_listing_coordinates():
    """The agent needs to know which layouts exist, but a coordinate is not an
    attribute to encode.
    """
    with _patch_resources():
        summary = await context.build_context_summary(1)

    assert "Stats: 1144 Nodes, 8608 Edges" in summary
    assert "Computed layouts: forceatlas2 (coordinates" in summary
    assert "- forceatlas2_x" not in summary


@pytest.mark.asyncio
async def test_coordinates_do_not_crowd_out_imported_attributes():
    """Coordinates once counted toward the listing cap, so a few layouts pushed
    the dataset's own attributes behind '... and N more'.
    """
    layouts = [f"layout{i}" for i in range(10)]
    coordinates = [
        {
            "name": f"{name}_{axis}",
            "data_type": "float",
            "role": "coordinate",
            "is_derived": True,
            "derived_from": f"layout:{name}",
        }
        for name in layouts
        for axis in ("x", "y")
    ]
    data = [
        {"name": f"col{i}", "data_type": "string", "role": "data"} for i in range(5)
    ]
    with _patch_resources(nodes=coordinates + data):
        summary = await context.build_context_summary(1)

    assert all(f"- col{i}" in summary for i in range(5))
    assert "more" not in summary
    assert "Computed layouts: " + ", ".join(layouts) in summary


@pytest.mark.asyncio
async def test_context_summary_shows_measurement_and_parameters():
    """The measurement decides the encoding, and the parameters say what a
    computed value is a result of.
    """
    nodes = [
        {
            "name": "group",
            "data_type": "float",
            "measurement": "discrete",
            "role": "data",
            "is_derived": False,
            "stats": {"min": 1.0, "max": 4.0},
        },
        {
            "name": "louvain_community",
            "data_type": "string",
            "measurement": "categorical",
            "role": "community",
            "is_derived": True,
            "derived_from": "community:louvain",
            "parameters": {"resolution": 1.0, "seed": 42},
        },
    ]
    with _patch_resources(nodes=nodes):
        summary = await context.build_context_summary(1)

    assert "- group (float, discrete) [min: 1.00, max: 4.00]\n" in summary
    assert (
        "- louvain_community (string, categorical) "
        "[derived: community:louvain; resolution=1.0, seed=42]"
    ) in summary
    assert "storage type, measurement" in summary


@pytest.mark.asyncio
async def test_context_summary_reports_edge_weights():
    """Weights are invisible in the attribute listing, so without this line the
    agent has no way to know the uploaded file was weighted.
    """
    with _patch_resources(structure={**STRUCTURE, "edge_weights": WEIGHTS}):
        summary = await context.build_context_summary(1)

    assert "Edge weights: present, range 1–116 (42 distinct values)." in summary
    assert "use them automatically" in summary


@pytest.mark.asyncio
async def test_context_summary_stays_silent_about_uniform_weights():
    """All-equal weights change no layout, so mentioning them only invites the
    agent to pass a parameter that does nothing.
    """
    uniform = {**WEIGHTS, "is_uniform": True, "is_informative": False}
    with _patch_resources(structure={**STRUCTURE, "edge_weights": uniform}):
        summary = await context.build_context_summary(1)

    assert "Edge weights" not in summary


@pytest.mark.asyncio
async def test_context_summary_names_alternative_weight_attributes():
    """A graph can carry several numeric edge attributes; only the imported
    weight is used unasked, so the agent needs to know what else it may pick.
    """
    weights = {**WEIGHTS, "alternatives": ["cooccurrence", "cost"]}
    with _patch_resources(structure={**STRUCTURE, "edge_weights": weights}):
        summary = await context.build_context_summary(1)

    assert "weight=<name>: 'cooccurrence', 'cost'" in summary


@pytest.mark.asyncio
async def test_overview_reports_the_edge_weight_range():
    with _patch_resources(structure={**STRUCTURE, "edge_weights": WEIGHTS}):
        _, body = await context.build_data_overview(1)

    assert "- **Edge weights:** 1–116, 42 distinct values" in body


@pytest.mark.asyncio
async def test_context_summary_marks_unreadable_resources():
    with _patch_resources(structure={"error": "boom"}, nodes={"error": "boom"}):
        summary = await context.build_context_summary(1)

    assert "Stats: unavailable" in summary
    assert "Node Attributes: unavailable" in summary


class _FakeSession:
    def __init__(self, text, mime):
        self._contents = SimpleNamespace(text=text, mime_type=mime)

    async def read_resource(self, uri):
        return SimpleNamespace(contents=[self._contents])


@pytest.mark.asyncio
@pytest.mark.parametrize("mime", ["application/json", "text/plain", None])
async def test_resource_json_is_parsed_regardless_of_declared_mime(mime):
    """FastMCP labels a resource text/plain unless the server sets mime_type;
    the body must still be read.
    """
    session = _FakeSession(json.dumps(STRUCTURE), mime)

    result = await mcp_client.get_resource("network://1/structure", session=session)

    assert result == STRUCTURE


@pytest.mark.asyncio
async def test_resource_non_json_body_yields_empty_dict():
    session = _FakeSession("not json at all", "text/plain")

    assert await mcp_client.get_resource("network://1/structure", session=session) == {}


LARGE_STRUCTURE = {
    "node_count": 3393,
    "edge_count": 5119,
    "density": 0.001,
    "large": True,
    "large_threshold_nodes": 3163,
}


@pytest.mark.asyncio
async def test_turn_context_flags_a_large_network():
    """The flag drives the reduction skill; the threshold stays in networkx-api."""
    with _patch_resources(structure=LARGE_STRUCTURE):
        summary, large = await context.build_turn_context(1)

    assert large is True
    assert "large network" in summary and "network-reduction" in summary


@pytest.mark.asyncio
async def test_turn_context_is_not_large_without_the_flag():
    with _patch_resources():
        summary, large = await context.build_turn_context(1)

    assert large is False
    assert "large network" not in summary


@pytest.mark.asyncio
async def test_overview_tells_the_user_a_large_network_can_be_narrowed():
    with _patch_resources(structure=LARGE_STRUCTURE):
        _title, body = await context.build_data_overview(1)

    assert "Large network" in body and "reduce the network" in body


@pytest.mark.asyncio
async def test_context_summary_labels_computed_descriptions_apart():
    """Imported text is dataset content; a computed attribute's is ours."""
    nodes = [
        {
            "name": "club",
            "data_type": "string",
            "is_derived": False,
            "description": "Club the member joined",
        },
        {
            "name": "pagerank",
            "data_type": "float",
            "is_derived": True,
            "derived_from": "centrality:pagerank",
            "description": "Share of time a random walk spends at each node.",
        },
    ]
    with _patch_resources(nodes=nodes):
        summary = await context.build_context_summary(1)

    assert "  Description: Club the member joined" not in summary
    assert "  Meaning: Share of time a random walk spends at each node." in summary
    assert "`Meaning:` line is written by this system" in summary


@pytest.mark.asyncio
async def test_context_summary_names_the_parent_and_main_of_a_subgraph():
    """The IDs needed to go back are in the context (ADR 0053)."""
    subgraph = {**METADATA, "id": 9, "parent_network_id": 5, "main_network_id": 1}
    with _patch_resources(metadata=subgraph):
        summary = await context.build_context_summary(9)

    assert "Network ID: 9 (the network on screen)" in summary
    assert "subgraph extracted from network 5; the main network is 1" in summary
    assert "visualization_switch_network" in summary


@pytest.mark.asyncio
async def test_context_summary_says_when_the_network_is_the_main_one():
    main = {**METADATA, "parent_network_id": None, "main_network_id": 1}
    with _patch_resources(metadata=main):
        summary = await context.build_context_summary(1)

    assert "this is the main network" in summary
    assert "the main network is" not in summary
