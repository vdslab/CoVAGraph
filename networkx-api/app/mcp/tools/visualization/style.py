import logging
from typing import Annotated, Any, Dict, List, Literal, Optional

from pydantic import Field

from app.core.database import get_db_context
from app.core.decorators import handle_tool_errors
from app.core.mcp import mcp
from app.logic import visualization_builder
from app.logic.attribute_semantics import encoding_note
from app.logic.attributes import get_measurement
from app.mcp.tools.params import NetworkId
from app.schemas.visualization import (
    EdgeColorConfig,
    EdgeWidthConfig,
    NodeColorConfig,
    NodeLabelConfig,
    NodeSizeConfig,
)

logger = logging.getLogger(__name__)

# Shared by every numeric mapping (node colour/size, edge colour/width), ADR 0029.
Transform = Annotated[
    Literal["linear", "log", "rank"],
    Field(
        description="How numeric values spread over the range. 'linear' (default): in proportion to the value. 'log': compresses large values, so a few very high values (typical of centrality) no longer make every other element look the same; zero and negative values keep their order. 'rank': spreads elements evenly by their order, ignoring how far apart the values are. Ignored for CATEGORICAL and RANKING."
    ),
]
ValueMin = Annotated[
    Optional[float],
    Field(
        description="Value placed at the low end of the range; lower values are drawn like it. Omit to use the attribute's minimum."
    ),
]
ValueMax = Annotated[
    Optional[float],
    Field(
        description="Value placed at the high end of the range; higher values are drawn like it. Omit to use the attribute's maximum. Lower it so a few outliers stop compressing everything else."
    ),
]


def _add_encoding_note(
    db,
    vis_data: dict,
    network_id: int,
    attribute: Optional[str],
    scope: str,
    channel: str,
) -> None:
    """Warn in the result when the drawn scale does not fit the attribute.

    Read from the legend, so a LINEAR request the builder already fell back to
    CATEGORICAL is judged by what was drawn. A warning, not a refusal: the
    user may want an unusual mapping on purpose.
    """
    if not attribute:
        return
    legend = (vis_data.get("legend") or {}).get(f"{scope}_{channel}") or {}
    scale = legend.get("type") if channel == "color" else None
    note = encoding_note(
        attribute,
        get_measurement(network_id, attribute, scope, db),
        channel,
        scale,
    )
    if note:
        vis_data["encoding_note"] = note


@mcp.tool()
@handle_tool_errors
def visualization_set_node_color(
    network_id: NetworkId,
    attribute: Annotated[
        str,
        Field(
            description="Node attribute name to use for coloring (e.g., 'louvain_community', 'degree_centrality', or an imported attribute). For a computed attribute, use the exact saved name from the analysis tool's result."
        ),
    ],
    scale_type: Annotated[
        str,
        Field(
            description="Color scale type, chosen from the attribute's measurement in [Current Network Context]: 'CATEGORICAL' for categorical values (groups, communities), 'LINEAR' for quantitative values (magnitudes), or 'RANKING' (top-N rules on a quantitative value). A discrete attribute (few whole numbers) is CATEGORICAL when its numbers are codes and LINEAR when they are counts; decide from its name and description."
        ),
    ],
    mapping: Annotated[
        Optional[Dict[str, str]],
        Field(
            description='For CATEGORICAL: dict mapping values that actually occur in the named attribute to hex colors, e.g. {"A": "#FF0000"}. Copy category names exactly from the network data or a previous legend. Omitted categories are filled from the selected named palette.'
        ),
    ] = None,
    palette: Annotated[
        Optional[
            Literal[
                "accent",
                "category10",
                "dark2",
                "observable10",
                "paired",
                "pastel1",
                "pastel2",
                "set1",
                "set2",
                "set3",
                "tableau10",
                "extended20",
            ]
        ],
        Field(
            description="For CATEGORICAL: named D3 categorical palette for values omitted from mapping. Omit to choose tableau10 for up to 10 values, paired for 11-12, or extended20 for larger sets."
        ),
    ] = None,
    gradient: Annotated[
        Optional[List[str]],
        Field(
            description='For LINEAR: list of hex strings ordered from low value to high, e.g. ["#C6DBEF", "#6BAED6", "#08306B"].'
        ),
    ] = None,
    ranking_rules: Annotated[
        Optional[List[Dict[str, Any]]],
        Field(
            description='For RANKING: list of rules applied in order, each {"top": N, "color": "#RRGGBB"} — e.g. [{"top": 10, "color": "#e15759"}, {"top": 50, "color": "#f28e2b"}] colors the 10 highest-valued nodes red and the next 40 orange. Everything unmatched gets default_color. Use this for \'highlight the top N\' requests, where position in the ordering matters more than the value itself.'
        ),
    ] = None,
    default_color: Annotated[
        str,
        Field(
            description="Fallback color for nodes with missing attribute values, or unmatched by any RANKING rule."
        ),
    ] = "#d3d3d3",
    fixed: Annotated[
        bool,
        Field(
            description="If True, only colors nodes whose value is in the mapping; others get default_color."
        ),
    ] = False,
    transform: Transform = "linear",
    value_min: ValueMin = None,
    value_max: ValueMax = None,
) -> dict:
    """
    Updates ONLY the node colors in the visualization based on a node attribute.

    To highlight individual node IDs and dim the rest, use
    `visualization_highlight(node_ids=[...])` instead of inventing an attribute
    or category for a node ID. This tool maps attribute values to colors.

    To return colors to their default uniform appearance, call
    `visualization_reset_style(targets=['node_color'])`. This tool cannot clear a
    mapping: `attribute` and `scale_type` are required, and an empty mapping does
    not reset anything.

    All other visual settings (layout, node sizes, edge styles) are preserved.
    Call `analysis_louvain_communities` or `analysis_degree_centrality` first if needed.

    Examples:
    - Color by community: attribute='louvain_community', scale_type='CATEGORICAL'
    - Color by centrality: attribute='betweenness_centrality', scale_type='LINEAR', gradient=['#C6DBEF', '#08306B']
    - Highlight the top 10: attribute='pagerank', scale_type='RANKING', ranking_rules=[{'top': 10, 'color': '#e15759'}]
    - Skewed metric where most nodes look alike: scale_type='LINEAR', transform='log' (or 'rank')

    Report the returned `legend` mapping to the user using its exact hex codes.
    A palette does not give a category the same fixed color across different
    networks: automatic assignment depends on the categories and their frequencies.
    Read the actual value-to-color correspondence from `legend`; supply `mapping`
    when specific categories must keep specific colors.
    Returns:
        dict: A summary of the updated drawing (rendered, node_count, link_count, legend, layout_quality),
            plus `encoding_note` when the scale does not fit the attribute's measurement.
    """
    with get_db_context() as db:
        config = NodeColorConfig(
            attribute=attribute,
            scale_type=scale_type.upper(),
            color_map=mapping,
            palette=palette,
            ranking_rules=ranking_rules,
            default_color=default_color or "#d3d3d3",
            fixed_mapping=fixed,
            gradient=gradient,
            transform=transform,
            value_min=value_min,
            value_max=value_max,
        )
        vis_data = visualization_builder.build_visualization(
            db,
            network_id,
            node_color_config=config,
            with_quality=True,
        )
        _add_encoding_note(db, vis_data, network_id, attribute, "node", "color")
        vis_data["network_id"] = network_id
        return visualization_builder.drawing_receipt(vis_data)


@mcp.tool()
@handle_tool_errors
def visualization_set_node_size(
    network_id: NetworkId,
    attribute: Annotated[
        str,
        Field(
            description="Node attribute name to use for sizing (e.g., 'degree_centrality', 'pagerank'). Size implies 'more', so use a quantitative attribute (or a discrete one holding counts), never a categorical one. Calculate first if needed."
        ),
    ],
    min_size: Annotated[
        Optional[float],
        Field(
            description="Minimum node size (area-proportional; rendered radius = sqrt(size * 10 / π)). Leave as None for adaptive auto-sizing (recommended)."
        ),
    ] = None,
    max_size: Annotated[
        Optional[float],
        Field(
            description="Maximum node size (area-proportional; rendered radius = sqrt(size * 10 / π)). Leave as None for adaptive auto-sizing (recommended)."
        ),
    ] = None,
    default_size: Annotated[
        Optional[float],
        Field(
            description="Default node size (area-proportional; rendered radius = sqrt(size * 10 / π)) for nodes with missing attribute values."
        ),
    ] = None,
    scaling_factor: Annotated[
        float,
        Field(
            description="Global size multiplier. Use > 1.0 to enlarge all nodes, < 1.0 to shrink."
        ),
    ] = 1.0,
    transform: Transform = "linear",
    value_min: ValueMin = None,
    value_max: ValueMax = None,
) -> dict:
    """
    Updates ONLY the node sizes in the visualization based on a node attribute.

    All other visual settings (layout, colors, edge styles) are preserved.
    Leaving min/max/default as None uses smart adaptive sizing based on network density.
    This tool has no `scale_type` parameter: numeric sizing is continuous. Use
    `transform` to choose linear, log, or rank spacing; `scale_type` belongs to
    color tools and must not be copied into a size call.

    Note: `size` is not a literal pixel radius — it scales with node area, so doubling
    `size` does not double the visible radius. The frontend renders the visible radius
    as sqrt(size * 10 / π). To make nodes appear twice as wide in diameter/radius,
    roughly quadruple the size or max_size value (~4x area).

    Returns:
        dict: A summary of the updated drawing (rendered, node_count, link_count, legend, layout_quality),
            plus `encoding_note` when the attribute has no numeric order (categorical, identifier, text).
    """
    with get_db_context() as db:
        config = NodeSizeConfig(
            attribute=attribute,
            min=min_size,
            max=max_size,
            default=default_size,
            scaling_factor=scaling_factor,
            transform=transform,
            value_min=value_min,
            value_max=value_max,
        )
        vis_data = visualization_builder.build_visualization(
            db,
            network_id,
            node_size_config=config,
            with_quality=True,
        )
        _add_encoding_note(db, vis_data, network_id, attribute, "node", "size")
        vis_data["network_id"] = network_id
        return visualization_builder.drawing_receipt(vis_data)


@mcp.tool()
@handle_tool_errors
def visualization_set_node_labels(
    network_id: NetworkId,
    attribute: Annotated[
        Optional[str],
        Field(
            description="Node attribute whose value becomes the label text (any stored node attribute). None keeps each node's own label (its name, else its ID)."
        ),
    ] = None,
    visibility: Annotated[
        Optional[Literal["auto", "all", "hover", "top_n", "nodes", "highlighted"]],
        Field(
            description="Which nodes show a permanent label. 'auto': every node of a small network, otherwise only the best-connected ones. 'all': every node. 'hover': none (labels appear on hover). 'top_n': the top_n nodes by rank_by. 'nodes': exactly node_ids. 'highlighted': the nodes of the current visualization_highlight. None with show_all=False leaves visibility to the user's Labels button."
        ),
    ] = None,
    top_n: Annotated[
        Optional[int],
        Field(
            ge=1,
            le=500,
            description="For visibility='top_n' (or to override 'auto' on a large network): how many nodes to label.",
        ),
    ] = None,
    rank_by: Annotated[
        Optional[str],
        Field(
            description="Numeric node attribute that decides which nodes are 'top' (e.g. 'pagerank'). None ranks by degree in the drawn graph."
        ),
    ] = None,
    node_ids: Annotated[
        Optional[List[str]],
        Field(
            description="For visibility='nodes': exact node IDs to label (resolve names with node_search)."
        ),
    ] = None,
    font_size: Annotated[
        Optional[float],
        Field(
            gt=0,
            le=48,
            description="Label size in screen pixels; it stays the same while the user zooms. None uses the canvas default.",
        ),
    ] = None,
    max_length: Annotated[
        Optional[int],
        Field(
            ge=1,
            le=200,
            description="Labels longer than this many characters are shortened with an ellipsis; the full text stays in the hover tooltip.",
        ),
    ] = None,
    show_all: Annotated[
        bool, Field(description="Legacy shortcut for visibility='all'.")
    ] = False,
) -> dict:
    """
    Sets the label channel: what text each node shows, which nodes show it, and how it looks.

    The whole label channel is replaced by this call: parameters you omit return
    to their defaults rather than keeping earlier values. Overlapping labels are
    thinned on the canvas, higher-ranked nodes first, so a dense view may show
    fewer labels than requested; label fewer nodes or zoom in rather than
    shrinking the font below legibility.
    To return labels to the default, use `visualization_reset_style(targets=['node_label'])`.

    Returns:
        dict: A summary of the updated drawing; `label_style.labeled_count` is
        how many nodes carry a permanent label before overlap thinning.
    """
    with get_db_context() as db:
        from common import models

        if visibility == "nodes":
            if not node_ids:
                raise ValueError("visibility='nodes' needs node_ids")
            known = {
                row[0]
                for row in db.query(models.Node.node_id)
                .filter(models.Node.network_id == network_id)
                .all()
            }
            missing = [n for n in node_ids if n not in known]
            if missing:
                raise ValueError(
                    f"Unknown node ID(s): {', '.join(missing[:10])}. "
                    "Use node_search to resolve labels to exact IDs."
                )
        config = NodeLabelConfig(
            attribute=attribute,
            show_all=show_all,
            visibility=visibility,
            top_n=top_n,
            rank_by=rank_by,
            node_ids=node_ids,
            font_size=font_size,
            max_length=max_length,
        )
        vis_data = visualization_builder.build_visualization(
            db,
            network_id,
            node_label_config=config,
            with_quality=True,
        )
        vis_data["network_id"] = network_id
        return visualization_builder.drawing_receipt(vis_data)


@mcp.tool()
@handle_tool_errors
def visualization_set_edge_color(
    network_id: NetworkId,
    attribute: Annotated[
        Optional[str],
        Field(
            description="Edge attribute name to use for coloring (e.g., 'weight', 'type'). Omit to draw every edge in default_color."
        ),
    ] = None,
    scale_type: Annotated[
        str,
        Field(
            description="Color scale type, chosen from the attribute's measurement: 'CATEGORICAL' for categorical values (edge types, groups) or 'LINEAR' for quantitative values (magnitudes such as weight)."
        ),
    ] = "LINEAR",
    mapping: Annotated[
        Optional[Dict[str, str]],
        Field(
            description="For CATEGORICAL: dict mapping attribute values to hex colors."
        ),
    ] = None,
    gradient: Annotated[
        Optional[List[str]],
        Field(description="For LINEAR: list of [start_color, end_color] hex strings."),
    ] = None,
    default_color: Annotated[
        Optional[str],
        Field(
            description="Color of every edge when attribute is omitted, and of edges missing the attribute's value. Defaults to grey."
        ),
    ] = None,
    opacity: Annotated[
        Optional[float],
        Field(
            ge=0.05,
            le=1,
            description="Opacity of every edge, from 0.05 (almost invisible) to 1 (solid). Omit for the canvas default of 0.3. Use for 'make the edges fainter / stronger'; edges dimmed by a highlight stay fainter still.",
        ),
    ] = None,
    transform: Transform = "linear",
    value_min: ValueMin = None,
    value_max: ValueMax = None,
) -> dict:
    """
    Sets the edge color channel: color by an edge attribute, or one color for all edges, and edge opacity.

    The whole edge color channel is replaced by this call: restate `attribute`
    to keep a color mapping while changing only `opacity`. All other visual
    settings (layout, node colors/sizes, edge widths) are preserved.
    Use `network_list_edge_attributes` first to see what edge attributes are available.
    To return edges to the default, use `visualization_reset_style(targets=['edge_color'])`.

    Returns:
        dict: A summary of the updated drawing (rendered, node_count, link_count, legend, layout_quality),
            plus `encoding_note` when the scale does not fit the attribute's measurement.
    """
    with get_db_context() as db:
        config = EdgeColorConfig(
            attribute=attribute,
            scale_type=scale_type.upper(),
            color_map=mapping,
            gradient=gradient,
            default_color=default_color,
            opacity=opacity,
            transform=transform,
            value_min=value_min,
            value_max=value_max,
        )
        vis_data = visualization_builder.build_visualization(
            db,
            network_id,
            edge_color_config=config,
            with_quality=True,
        )
        _add_encoding_note(db, vis_data, network_id, attribute, "edge", "color")
        vis_data["network_id"] = network_id
        return visualization_builder.drawing_receipt(vis_data)


@mcp.tool()
@handle_tool_errors
def visualization_set_edge_width(
    network_id: NetworkId,
    attribute: Annotated[
        Optional[str],
        Field(
            description="Edge attribute name to use for width (e.g., 'weight'). Width implies 'more', so use a quantitative attribute. Omit to draw every edge at default_width."
        ),
    ] = None,
    min_width: Annotated[
        Optional[float],
        Field(description="Minimum edge width in pixels. Defaults to adaptive."),
    ] = None,
    max_width: Annotated[
        Optional[float],
        Field(description="Maximum edge width in pixels. Defaults to adaptive."),
    ] = None,
    default_width: Annotated[
        Optional[float],
        Field(
            gt=0,
            description="Width in pixels of every edge when attribute is omitted, and of edges missing the attribute's value. Defaults to adaptive.",
        ),
    ] = None,
    transform: Transform = "linear",
    value_min: ValueMin = None,
    value_max: ValueMax = None,
) -> dict:
    """
    Sets the edge width channel: width by an edge attribute, or one width for all edges.

    All other visual settings (layout, node styles, edge colors) are preserved.
    Commonly used with the 'weight' attribute to show edge strength, or without
    an attribute for 'thinner / thicker edges'.
    To return widths to the default, use `visualization_reset_style(targets=['edge_width'])`.

    Returns:
        dict: A summary of the updated drawing (rendered, node_count, link_count, legend, layout_quality),
            plus `encoding_note` when the attribute has no numeric order (categorical, identifier, text).
    """
    with get_db_context() as db:
        config = EdgeWidthConfig(
            attribute=attribute,
            min=min_width,
            max=max_width,
            default=default_width,
            transform=transform,
            value_min=value_min,
            value_max=value_max,
        )
        vis_data = visualization_builder.build_visualization(
            db,
            network_id,
            edge_width_config=config,
            with_quality=True,
        )
        _add_encoding_note(db, vis_data, network_id, attribute, "edge", "width")
        vis_data["network_id"] = network_id
        return visualization_builder.drawing_receipt(vis_data)
