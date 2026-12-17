"""Write a GEXF file that opens in Gephi as the sample's first view in the app.

Used for the Gephi condition of the thesis evaluation (ADR 0070): the
participant starts from the same positions, sizes and colours as in the app.

    python scripts/build_gephi_file.py SAMPLE.graphml.gz DRAWING.json OUT.gexf

`DRAWING.json` is the `drawing` part of `networkx-api/scripts/precompute_layout.py`'s
output, made in the same run as the sample's saved layout. Every node and edge
attribute of the GraphML is kept, with its description, so the Data Laboratory
shows the same data the agent sees.

How the app's drawing maps onto GEXF `viz` elements:

- position: the renderer's coordinates, with y negated (SVG grows downwards,
  Gephi upwards);
- size: the radius the canvas draws, `sqrt(size * 10 / pi)` (NetworkGraph.jsx);
- edge colour: its colour at the canvas's edge opacity (0.3, NetworkGraph.jsx)
  blended onto the canvas background, as Gephi draws edge colours opaque; its
  drawn width as the thickness.

The node label is the course name, as Gephi shows it in its labels and tables;
the app shows no labels in its first view either way.
"""

import gzip
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

GRAPHML = "{http://graphml.graphdrawing.org/xmlns}"
# GEXF 1.2draft: Gephi 0.11 reads `viz` elements only in this namespace.
GEXF_NS = "http://www.gexf.net/1.2draft"
VIZ_NS = "http://www.gexf.net/1.2draft/viz"
EDGE_OPACITY = 0.3  # NetworkGraph.jsx EDGE_OPACITY
# The canvas background (body, rgb(247, 247, 248)). Gephi's overview draws edge
# colours opaque, so the edge colour is blended onto this in advance.
BACKGROUND = (247, 247, 248)
LABEL_ATTRIBUTE = "科目名"
GEXF_TYPES = {
    "string": "string",
    "boolean": "boolean",
    "int": "integer",
    "long": "long",
    "float": "float",
    "double": "double",
}

ET.register_namespace("", GEXF_NS)
ET.register_namespace("viz", VIZ_NS)


def _g(tag: str) -> str:
    return f"{{{GEXF_NS}}}{tag}"


def _viz(tag: str) -> str:
    return f"{{{VIZ_NS}}}{tag}"


def _rgb(color: str) -> dict:
    value = color.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return {k: str(int(value[i : i + 2], 16)) for k, i in zip("rgb", (0, 2, 4))}


def _blend(color: str, alpha: float) -> dict:
    """The colour as drawn at `alpha` over the canvas background, opaque."""
    rgb = _rgb(color)
    return {
        k: str(round(alpha * int(rgb[k]) + (1 - alpha) * bg))
        for k, bg in zip("rgb", BACKGROUND)
    }


def _attributes(root: ET.Element, scope: str, graph: ET.Element) -> dict:
    """Declare the GraphML keys of one scope; return key id -> (gexf id, name)."""
    block = ET.SubElement(graph, _g("attributes"), {"class": scope, "mode": "static"})
    declared = {}
    for key in root.findall(f"{GRAPHML}key"):
        if key.get("for") != scope or key.get("attr.name") == "weight":
            continue
        name = key.get("attr.name")
        attribute = ET.SubElement(
            block,
            _g("attribute"),
            {
                "id": key.get("id"),
                "title": name,
                "type": GEXF_TYPES[key.get("attr.type", "string")],
            },
        )
        desc = key.findtext(f"{GRAPHML}desc")
        if desc:
            # GEXF has no per-attribute description; Gephi keeps the title.
            attribute.append(ET.Comment(f" {desc.strip()} "))
        declared[key.get("id")] = name
    return declared


def _attvalues(element: ET.Element, source: ET.Element, declared: dict) -> None:
    values = ET.SubElement(element, _g("attvalues"))
    for data in source.findall(f"{GRAPHML}data"):
        if data.get("key") in declared and data.text is not None:
            ET.SubElement(
                values, _g("attvalue"), {"for": data.get("key"), "value": data.text}
            )


def main(graphml_path: Path, drawing_path: Path, out_path: Path) -> None:
    root = ET.fromstring(gzip.decompress(graphml_path.read_bytes()))
    graph_in = root.find(f"{GRAPHML}graph")
    drawing = json.loads(drawing_path.read_text(encoding="utf-8"))
    drawn_nodes = {n["id"]: n for n in drawing["nodes"]}
    drawn_links = {frozenset((e["source"], e["target"])): e for e in drawing["links"]}
    keys = {k.get("id"): k.get("attr.name") for k in root.findall(f"{GRAPHML}key")}
    label_key = next(k for k, name in keys.items() if name == LABEL_ATTRIBUTE)
    weight_key = next(k for k, name in keys.items() if name == "weight")

    gexf = ET.Element(_g("gexf"), {"version": "1.2"})
    meta = ET.SubElement(gexf, _g("meta"))
    ET.SubElement(meta, _g("creator")).text = "CoVAGraph (ADR 0070)"
    ET.SubElement(meta, _g("description")).text = (
        graph_in.findtext(f"{GRAPHML}desc") or ""
    ).strip()
    graph = ET.SubElement(
        gexf, _g("graph"), {"defaultedgetype": "undirected", "mode": "static"}
    )
    node_attrs = _attributes(root, "node", graph)
    edge_attrs = _attributes(root, "edge", graph)

    nodes = ET.SubElement(graph, _g("nodes"))
    for node_in in graph_in.findall(f"{GRAPHML}node"):
        node_id = node_in.get("id")
        drawn = drawn_nodes[node_id]
        label = next(
            (
                d.text
                for d in node_in.findall(f"{GRAPHML}data")
                if d.get("key") == label_key
            ),
            node_id,
        )
        node = ET.SubElement(nodes, _g("node"), {"id": node_id, "label": label})
        _attvalues(node, node_in, node_attrs)
        ET.SubElement(
            node,
            _viz("color"),
            {**_rgb(drawn["color"]), "a": str(drawn["opacity"])},
        )
        ET.SubElement(
            node,
            _viz("position"),
            {"x": f"{drawn['x']:.4f}", "y": f"{-drawn['y']:.4f}", "z": "0.0"},
        )
        radius = math.sqrt(drawn["size"] * 10 / math.pi)
        ET.SubElement(node, _viz("size"), {"value": f"{radius:.4f}"})

    edges = ET.SubElement(graph, _g("edges"))
    for index, edge_in in enumerate(graph_in.findall(f"{GRAPHML}edge")):
        source, target = edge_in.get("source"), edge_in.get("target")
        drawn = drawn_links[frozenset((source, target))]
        weight = next(
            (
                d.text
                for d in edge_in.findall(f"{GRAPHML}data")
                if d.get("key") == weight_key
            ),
            "1.0",
        )
        edge = ET.SubElement(
            edges,
            _g("edge"),
            {"id": str(index), "source": source, "target": target, "weight": weight},
        )
        _attvalues(edge, edge_in, edge_attrs)
        ET.SubElement(
            edge,
            _viz("color"),
            _blend(drawn["color"], EDGE_OPACITY * drawn["opacity"]),
        )
        ET.SubElement(edge, _viz("thickness"), {"value": str(drawn["width"])})

    if len(drawn_nodes) != len(nodes) or len(drawn_links) != len(edges):
        sys.exit("The drawing does not match the GraphML; rebuild both together.")
    ET.indent(gexf, space=" ")
    ET.ElementTree(gexf).write(out_path, encoding="utf-8", xml_declaration=True)
    print(f"{out_path}: {len(nodes)} nodes, {len(edges)} edges")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
