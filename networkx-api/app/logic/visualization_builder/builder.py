"""Turn a network and its style configs into the rows the canvas draws."""

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.logic.common_utils import calculate_smart_edge_width, calculate_smart_node_size
from app.logic.layout_quality import evaluate as evaluate_layout
from app.logic.layout_quality import normalize_like_renderer
from app.logic.style_service import StyleService
from app.logic.utils.node_ids import db_ids_by_node_id, node_ids_by_db_id
from app.logic.view_filter import ViewFilter
from app.logic.view_filter import required_attributes as filter_attributes
from app.logic.view_state import Highlight, label_flags
from common import models

from .data import fetch_edge_data, fetch_node_data
from .legend import build_legend
from .state import DEFAULT_LAYOUT, STYLE_COLUMNS, get_network

_NO_STATS = (False, 0, 0)


class VisualizationBuilder:
    """Builds one drawing.

    Call the four steps in order, as `build_visualization` does:
    `validate_and_prepare`, `fetch_data`, `calculate_statistics`, `build`.
    """

    def __init__(
        self,
        network_id: int,
        db: Session,
        layout_name: Optional[str] = None,
        node_size_config: Optional[Dict] = None,
        node_color_config: Optional[Dict] = None,
        edge_width_config: Optional[Dict] = None,
        edge_color_config: Optional[Dict] = None,
        focus_network_id: Optional[int] = None,
        context_config: Optional[Dict] = None,
        focus_config: Optional[Dict] = None,
        custom_node_colors: Optional[List[Dict]] = None,
        node_label_config: Optional[Dict] = None,
        highlight_config: Optional[Dict] = None,
        filter_config: Optional[Dict] = None,
    ):
        self.network_id = network_id
        self.db = db
        self.layout_name = layout_name
        self.node_size_config = node_size_config
        self.node_color_config = node_color_config
        self.edge_width_config = edge_width_config
        self.edge_color_config = edge_color_config
        self.focus_network_id = focus_network_id
        self.context_config = context_config
        self.focus_config = focus_config
        self.custom_node_colors = custom_node_colors
        self.node_label_config = node_label_config
        self.highlight_config = highlight_config
        self.highlight = Highlight(None, directed=False)
        self.filter_config = filter_config
        self.view_filter = ViewFilter(None)

        self.network: Optional[models.Network] = None
        self.global_node_attr_map: Dict = {}
        self.global_node_values: Dict = {}
        self.edge_attr_map: Dict = {}
        self.edge_values: Dict = {}
        self.focus_node_map: Dict[str, int] = {}
        self.focus_node_attr_map: Dict = {}
        self.focus_node_values: Dict = {}
        self.node_ids: Dict[int, str] = {}
        self.node_color_is_saved = False

        self.node_size_stats = _NO_STATS
        self.node_color_stats = _NO_STATS
        self.edge_width_stats = _NO_STATS
        self.edge_color_stats = _NO_STATS
        self.focus_node_size_stats = (None, 0, 0)
        self.focus_node_color_stats = (None, 0, 0)

        self.ranking_color_map: Dict = {}
        self.categorical_color_map: Dict = {}
        self.custom_color_map: Dict[str, str] = {}

        self.layout_x_attr = ""
        self.layout_y_attr = ""
        self.raw_positions: Dict[str, tuple] = {}

    # --- Step 1: resolve the network and the configs it saved ---

    def validate_and_prepare(self):
        self.network = get_network(self.db, self.network_id)

        # Styles persist: a config the caller omitted is the one saved last.
        self.node_color_is_saved = self.node_color_config is None
        for channel, column in STYLE_COLUMNS.items():
            attr = f"{channel}_config"
            if getattr(self, attr) is None and getattr(self.network, column):
                setattr(self, attr, getattr(self.network, column))
        self.highlight = Highlight(
            self.highlight_config, directed=bool(self.network.is_directed)
        )
        self.view_filter = ViewFilter(self.filter_config)

        if self.layout_name is None:
            self.layout_name = self.network.last_layout_name or DEFAULT_LAYOUT
        self.layout_x_attr = f"{self.layout_name}_x"
        self.layout_y_attr = f"{self.layout_name}_y"

        for item in self.custom_node_colors or []:
            if "node_id" in item and "color" in item:
                self.custom_color_map[str(item["node_id"])] = item["color"]

    # --- Step 2: read the attribute values the configs name ---

    def fetch_data(self):
        global_node_attrs = StyleService.collect_required_attributes(
            [self.node_size_config, self.node_color_config, self.node_label_config]
        )
        rank_by = (self.node_label_config or {}).get("rank_by")
        if rank_by:
            global_node_attrs.add(rank_by)
        global_node_attrs.add(self.layout_x_attr)
        global_node_attrs.add(self.layout_y_attr)

        required_edge_attrs = StyleService.collect_required_attributes(
            [self.edge_width_config, self.edge_color_config]
        )
        filter_node_attrs, filter_edge_attrs = filter_attributes(self.filter_config)
        global_node_attrs |= filter_node_attrs
        required_edge_attrs |= filter_edge_attrs

        focus_node_attrs = set()
        if self.focus_config:
            focus_node_attrs = StyleService.collect_required_attributes(
                [
                    self.focus_config.get("node_size_config"),
                    self.focus_config.get("node_color_config"),
                ]
            )

        self.global_node_attr_map, self.global_node_values = fetch_node_data(
            self.db, self.network_id, global_node_attrs
        )
        self.edge_attr_map, self.edge_values = fetch_edge_data(
            self.db, self.network_id, required_edge_attrs
        )
        self.node_ids = node_ids_by_db_id(self.db, self.network_id)

        if self.focus_network_id:
            self.focus_node_map = db_ids_by_node_id(self.db, self.focus_network_id)
            if focus_node_attrs:
                self.focus_node_attr_map, self.focus_node_values = fetch_node_data(
                    self.db, self.focus_network_id, focus_node_attrs
                )

        self._validate_attributes(
            global_node_attrs, required_edge_attrs, focus_node_attrs
        )

    def _validate_attributes(self, node_attrs, edge_attrs, focus_node_attrs):
        missing = [
            f"Node '{a}'" for a in node_attrs if a not in self.global_node_attr_map
        ]
        missing += [f"Edge '{a}'" for a in edge_attrs if a not in self.edge_attr_map]
        if self.focus_network_id:
            missing += [
                f"Focus Node '{a}'"
                for a in focus_node_attrs
                if a not in self.focus_node_attr_map
            ]
        if missing:
            raise ValueError(
                "Missing required attributes for visualization: "
                f"{', '.join(missing)}. Please calculate them first."
            )

    # --- Step 3: value ranges and colour maps ---

    def calculate_statistics(self):
        node_table = (self.global_node_attr_map, self.global_node_values)
        edge_table = (self.edge_attr_map, self.edge_values)
        self.node_size_stats = StyleService.calculate_stats(
            self.node_size_config, *node_table
        )
        self.node_color_stats = StyleService.calculate_stats(
            self.node_color_config, *node_table
        )
        self.edge_width_stats = StyleService.calculate_stats(
            self.edge_width_config, *edge_table
        )
        self.edge_color_stats = StyleService.calculate_stats(
            self.edge_color_config, *edge_table
        )

        if self.focus_config:
            focus_table = (self.focus_node_attr_map, self.focus_node_values)
            self.focus_node_size_stats = StyleService.calculate_stats(
                self.focus_config.get("node_size_config"), *focus_table
            )
            self.focus_node_color_stats = StyleService.calculate_stats(
                self.focus_config.get("node_color_config"), *focus_table
            )

        # A colour attribute with no numeric range is a category.
        nc = self.node_color_config
        if (
            nc
            and nc.get("attribute") in self.global_node_attr_map
            and not self.node_color_stats[0]
            and nc.get("scale_type", "LINEAR") == "LINEAR"
        ):
            self.node_color_config = {**nc, "scale_type": "CATEGORICAL"}

        self.ranking_color_map = StyleService.prepare_ranking_map(
            self.node_color_config, *node_table
        )
        if self.node_color_is_saved:
            self.node_color_config = StyleService.without_stale_color_map(
                self.node_color_config, *node_table
            )
        self.categorical_color_map = StyleService.prepare_categorical_map(
            self.node_color_config, *node_table
        )

    # --- Step 4: the rows, the legend, and the saved state ---

    def build(self) -> Dict[str, Any]:
        self._evaluate_filter()
        vis_nodes = self._build_vis_nodes()
        vis_edges = self._build_vis_edges(vis_nodes)
        label_style = self._apply_labels(vis_nodes, vis_edges)

        self._save_state()

        legend = build_legend(
            layout_name=self.layout_name,
            node_color_config=self.node_color_config,
            node_color_stats=self.node_color_stats,
            categorical_color_map=self.categorical_color_map,
            node_size_config=self.node_size_config,
            node_size_stats=self.node_size_stats,
            edge_color_config=self.edge_color_config,
            edge_color_stats=self.edge_color_stats,
            edge_width_config=self.edge_width_config,
            edge_width_stats=self.edge_width_stats,
        )
        if self.highlight.active:
            legend["highlight"] = self.highlight.summary(vis_nodes, vis_edges)
        if self.view_filter.active:
            legend["filter"] = self.view_filter.summary()

        vis_data = {"nodes": vis_nodes, "links": vis_edges, "legend": legend}
        if label_style:
            vis_data["label_style"] = label_style
        return vis_data

    def layout_quality(self, vis_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Readability metrics of what `build()` drew (see logic/layout_quality)."""
        if not self.raw_positions:
            return None
        report = evaluate_layout(
            self.raw_positions,
            [(e["source"], e["target"]) for e in vis_data["links"]],
            {n["id"]: n["size"] for n in vis_data["nodes"]},
        )
        return {"layout": self.layout_name, **report.as_dict()}

    def _node_value(self, db_id: Optional[int], attr: str) -> Any:
        return StyleService.get_val(
            db_id, attr, self.global_node_attr_map, self.global_node_values
        )

    def _context_hidden(self, is_focused: bool) -> bool:
        return (
            not is_focused
            and bool(self.context_config)
            and self.context_config.get("visible") is False
        )

    def _evaluate_filter(self):
        """Resolve which elements pass the filter channel (ADR 0054)."""
        if not self.view_filter.active:
            return
        rows = (
            self.db.query(
                models.Edge.id, models.Edge.source_node_id, models.Edge.target_node_id
            )
            .filter(models.Edge.network_id == self.network_id)
            .all()
        )
        self.view_filter.evaluate(
            self.node_ids.keys(),
            rows,
            (self.global_node_attr_map, self.global_node_values),
            (self.edge_attr_map, self.edge_values),
        )

    def _apply_filter(self, state: str, opacity: float) -> float:
        """Opacity after the filter channel; 'hide' is handled by the caller."""
        if state == "dim":
            return min(opacity, self.view_filter.dim_opacity)
        return opacity

    def _apply_highlight(self, highlighted: bool, color: str, opacity: float):
        """The colour and opacity after the highlight channel (ADR 0023)."""
        if highlighted:
            return self.highlight.color or color, opacity
        return color, min(opacity, self.highlight.dim_opacity)

    def _build_vis_nodes(self) -> List[Dict]:
        nodes = (
            self.db.query(models.Node)
            .filter(models.Node.network_id == self.network_id)
            .all()
        )
        visible_nodes = [
            n
            for n in nodes
            if not self._context_hidden(n.node_id in self.focus_node_map)
            and not (
                self.view_filter.active and self.view_filter.node_state(n.id) == "hide"
            )
        ]
        # Smart defaults follow what is drawn, not what is stored.
        smart_defaults = calculate_smart_node_size(len(visible_nodes))

        vis_nodes = []
        for n in visible_nodes:
            size = StyleService.resolve_node_size(
                n.id,
                self.node_size_config,
                self.node_size_stats,
                self.global_node_attr_map,
                self.global_node_values,
                smart_defaults,
            )
            color = StyleService.resolve_node_color(
                n.id,
                str(n.node_id),
                self.node_color_config,
                self.node_color_stats,
                self.global_node_attr_map,
                self.global_node_values,
                self.ranking_color_map,
                self.categorical_color_map,
                self.custom_color_map,
            )
            opacity = 1.0
            if self.focus_network_id:
                if n.node_id in self.focus_node_map:
                    size, color = self._focus_style(n, size, color, smart_defaults)
                elif self.context_config:
                    size, color, opacity = self._context_style(
                        size, color, smart_defaults
                    )

            if self.view_filter.active:
                opacity = self._apply_filter(self.view_filter.node_state(n.id), opacity)

            highlighted = False
            if self.highlight.active:
                highlighted = self.highlight.node(n.node_id)
                color, opacity = self._apply_highlight(highlighted, color, opacity)

            x = self._node_value(n.id, self.layout_x_attr)
            y = self._node_value(n.id, self.layout_y_attr)

            vis_nodes.append(
                {
                    "id": n.node_id,
                    "label": self._node_label(n),
                    "x": 0.5 if x is None else x,
                    "y": 0.5 if y is None else y,
                    "size": size,
                    "color": color,
                    "opacity": opacity,
                    **({"highlighted": True} if highlighted else {}),
                }
            )

        # Normalize coordinates to the fixed logical range the frontend fits and
        # sizes nodes against. layout_quality uses the same transform to measure
        # what is drawn, so this must stay the only copy of it.
        self.raw_positions = {n["id"]: (n["x"], n["y"]) for n in vis_nodes}
        normalized = normalize_like_renderer(self.raw_positions)
        for node in vis_nodes:
            node["x"], node["y"] = normalized[node["id"]]

        return vis_nodes

    def _focus_style(self, node, size, color, smart_defaults):
        """Size and colour of a node of the focus network, by the focus config."""
        focus_db_id = self.focus_node_map.get(node.node_id)
        if not (self.focus_config and focus_db_id):
            return size, color
        size_config = self.focus_config.get("node_size_config")
        if size_config:
            size = StyleService.resolve_node_size(
                focus_db_id,
                size_config,
                self.focus_node_size_stats,
                self.focus_node_attr_map,
                self.focus_node_values,
                smart_defaults,
            )
        color_config = self.focus_config.get("node_color_config")
        if color_config:
            if color_config.get("static_color"):
                color = color_config["static_color"]
            else:
                color = StyleService.resolve_node_color(
                    focus_db_id,
                    str(node.node_id),
                    color_config,
                    self.focus_node_color_stats,
                    self.focus_node_attr_map,
                    self.focus_node_values,
                    {},
                    {},
                    {},
                    default_color=color,
                )
        return size, color

    def _context_style(self, size, color, smart_defaults):
        """Size, colour and opacity of a node outside the focus network."""
        context = self.context_config
        opacity = context.get("opacity", 0.1)
        if context.get("color"):
            color = context["color"]
        if context.get("size"):
            size = context["size"]
        elif not self.node_size_stats[0]:
            size = smart_defaults["min"]
        return size, color, opacity

    def _node_label(self, node) -> str:
        label = node.label
        attr = (self.node_label_config or {}).get("attribute")
        if attr:
            val = self._node_value(node.id, attr)
            if val is not None:
                label = str(val)
        return label or node.node_id

    def _build_vis_edges(self, vis_nodes: List[Dict]) -> List[Dict]:
        edges = (
            self.db.query(models.Edge)
            .filter(models.Edge.network_id == self.network_id)
            .all()
        )
        smart_edge_defaults = calculate_smart_edge_width(len(edges))
        visible_node_ids = {n["id"] for n in vis_nodes}
        base_opacity = (self.edge_color_config or {}).get("opacity")

        vis_edges = []
        for e in edges:
            source = self.node_ids.get(e.source_node_id)
            target = self.node_ids.get(e.target_node_id)
            if not source or not target:
                continue
            if source not in visible_node_ids or target not in visible_node_ids:
                continue

            is_focused = bool(self.focus_network_id) and (
                source in self.focus_node_map and target in self.focus_node_map
            )
            if self._context_hidden(is_focused):
                continue

            width = StyleService.resolve_edge_width(
                e.id,
                self.edge_width_config,
                self.edge_width_stats,
                self.edge_attr_map,
                self.edge_values,
                smart_edge_defaults,
            )
            color = StyleService.resolve_edge_color(
                e.id,
                self.edge_color_config,
                self.edge_color_stats,
                self.edge_attr_map,
                self.edge_values,
            )
            opacity = 1.0
            if self.focus_network_id and not is_focused and self.context_config:
                opacity = self.context_config.get("opacity", 0.1)
                if self.context_config.get("color"):
                    color = self.context_config["color"]

            if self.view_filter.active:
                filter_state = self.view_filter.edge_state(e.id)
                if filter_state == "hide":
                    continue
                opacity = self._apply_filter(filter_state, opacity)

            highlighted = False
            if self.highlight.active:
                highlighted = self.highlight.edge(source, target)
                color, opacity = self._apply_highlight(highlighted, color, opacity)

            vis_edges.append(
                {
                    "source": source,
                    "target": target,
                    "width": width,
                    "color": color,
                    "opacity": opacity,
                    **(
                        {"base_opacity": base_opacity}
                        if base_opacity is not None
                        else {}
                    ),
                    **({"highlighted": True} if highlighted else {}),
                }
            )
        return vis_edges

    def _apply_labels(self, vis_nodes: List[Dict], vis_edges: List[Dict]) -> Dict:
        """Set per-node `show_label` and return the canvas's label style."""
        config = self.node_label_config or {}
        rank_values = None
        rank_by = config.get("rank_by")
        if rank_by:
            db_ids = {node_id: db_id for db_id, node_id in self.node_ids.items()}
            rank_values = {}
            for n in vis_nodes:
                val = self._node_value(db_ids.get(n["id"]), rank_by)
                try:
                    rank_values[n["id"]] = float(val) if val is not None else None
                except (TypeError, ValueError):
                    raise ValueError(
                        f"rank_by attribute '{rank_by}' must be numeric"
                    ) from None
        flags = label_flags(config, vis_nodes, vis_edges, rank_values)
        if flags is not None:
            for n in vis_nodes:
                n["show_label"] = flags.get(n["id"], False)
        style = {
            key: config[key]
            for key in ("font_size", "max_length")
            if config.get(key) is not None
        }
        if flags is not None:
            style["visibility"] = config.get("visibility") or "all"
            style["labeled_count"] = sum(1 for v in flags.values() if v)
        return style

    def _save_state(self):
        if self.layout_name:
            self.network.last_layout_name = self.layout_name
        for channel, column in STYLE_COLUMNS.items():
            config = getattr(self, f"{channel}_config")
            if config is not None:
                setattr(self.network, column, config)
        self.db.commit()


def _as_dict(config: Any) -> Any:
    """A Pydantic config as a dict; anything else unchanged."""
    return config.model_dump() if hasattr(config, "model_dump") else config


def build_visualization(
    db: Session,
    network_id: int,
    layout_name: Optional[str] = None,
    node_color_config: Optional[Any] = None,
    node_size_config: Optional[Any] = None,
    edge_width_config: Optional[Any] = None,
    edge_color_config: Optional[Any] = None,
    context_config: Optional[dict] = None,
    focus_config: Optional[dict] = None,
    node_label_config: Optional[Any] = None,
    custom_node_colors: Optional[list] = None,
    with_quality: bool = False,
    highlight_config: Optional[dict] = None,
    filter_config: Optional[dict] = None,
) -> Dict[str, Any]:
    """Draw the network with the given configs over the saved ones, and save them.

    `with_quality` adds `layout_quality` (see logic/layout_quality) for the
    agent and the canvas's layout information panel.
    """
    builder = VisualizationBuilder(
        network_id=network_id,
        db=db,
        layout_name=layout_name,
        node_color_config=_as_dict(node_color_config),
        node_size_config=_as_dict(node_size_config),
        edge_width_config=_as_dict(edge_width_config),
        edge_color_config=_as_dict(edge_color_config),
        context_config=context_config,
        focus_config=focus_config,
        node_label_config=_as_dict(node_label_config),
        custom_node_colors=custom_node_colors,
        highlight_config=highlight_config,
        filter_config=filter_config,
    )
    builder.validate_and_prepare()
    builder.fetch_data()
    builder.calculate_statistics()
    vis_data = builder.build()
    if with_quality:
        quality = builder.layout_quality(vis_data)
        if quality is not None:
            vis_data["layout_quality"] = quality
    return vis_data


def drawing_receipt(vis_data: Dict[str, Any]) -> Dict[str, Any]:
    """What a drawing tool returns over MCP: the drawing without its rows.

    Node and link rows are read by the canvas only, and a result that carries
    them outgrows the MCP transport on a large network (ADR 0045). The backend
    fetches them from `GET /networks/{id}/visualization` and lays every other
    key of this receipt over that payload, so anything that is not saved with
    the network (a one-shot `viewport`, a note) must be set on `vis_data`
    before this is called.
    """
    receipt: Dict[str, Any] = {
        "rendered": True,
        "node_count": len(vis_data.get("nodes") or []),
        "link_count": len(vis_data.get("links") or []),
    }
    receipt.update((k, v) for k, v in vis_data.items() if k not in ("nodes", "links"))
    return receipt


def display_node_sizes(db: Session, network_id: int) -> Dict[str, float]:
    """Each node's size (an area) as the saved style draws it, keyed by node_id.

    Needs no layout, unlike `build_visualization`, so layouts can use it before
    their first run: `size_aware` repulsion and quality scoring both have to
    know how large the nodes will be drawn. Focus/context overrides are ignored;
    they belong to a view, not to the network.
    """
    network = db.query(models.Network).filter(models.Network.id == network_id).first()
    config = network.last_node_size_config if network else None
    node_ids = node_ids_by_db_id(db, network_id)
    smart_defaults = calculate_smart_node_size(len(node_ids))
    attr_map, values = fetch_node_data(
        db, network_id, StyleService.collect_required_attributes([config])
    )
    stats = StyleService.calculate_stats(config, attr_map, values)
    return {
        node_id: StyleService.resolve_node_size(
            db_id, config, stats, attr_map, values, smart_defaults
        )
        for db_id, node_id in node_ids.items()
    }
