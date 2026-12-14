"""Bundle the syllabus similarity networks as samples (ADR 0070).

Reads the GraphML files written by the syllabus network generator
(`syllabus-network-gen`, `out/embedding/<program>/syllabus-<program>.graphml`)
and writes gzip-compressed samples into `backend/app/data/samples/`:

- the three experiment sets of the thesis evaluation (§4.3): the course a set is
  built around, every course it shares an edge with, and the edges among them;
- each whole network, in its compact and its full (syllabus text) version.

The generator's `<desc>` elements are kept, so the importer still learns what
every attribute means. A source line naming the syllabus site is appended to
the graph description, as every bundled sample says where its data comes from.

    python scripts/build_syllabus_samples.py ../syllabus-network-gen/out/embedding

After rebuilding, run `scripts/precompute_sample_layouts.sh` so the saved
layouts match the new files.
"""

import gzip
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "http://graphml.graphdrawing.org/xmlns"
Q = f"{{{NS}}}"
SOURCE_URL = "https://syllabus.chs.nihon-u.ac.jp/op/bunri.html"
SOURCE_LINE = f"出典: 日本大学文理学部 シラバス検索（{SOURCE_URL}）の2026年度シラバス。"
OUTPUT_DIR = (
    Path(__file__).resolve().parents[1] / "backend" / "app" / "data" / "samples"
)

# (sample file stem, generator program, base course node id, what the set is)
EXPERIMENT_SETS = (
    ("syllabus-set-x", "info-sci", "98685", "セットX"),
    ("syllabus-set-y", "bachelor-major", "97134", "セットY"),
    ("syllabus-set-z", "master-division", "99126", "セットZ"),
)
WHOLE_NETWORKS = (
    "info-sci",
    "info-sci-full",
    "bachelor-major",
    "bachelor-major-full",
    "master-division",
    "master-division-full",
)

ET.register_namespace("", NS)
ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")


def _graph(root: ET.Element) -> ET.Element:
    graph = root.find(f"{Q}graph")
    if graph is None:
        raise ValueError("GraphML has no <graph>")
    return graph


def _append_to_description(graph: ET.Element, text: str) -> None:
    desc = graph.find(f"{Q}desc")
    if desc is None:
        raise ValueError("The generator's graph description is missing")
    desc.text = f"{desc.text.rstrip()}\n\n{text}"


def _node_name(graph: ET.Element, key_id: str, node_id: str) -> str:
    for node in graph.findall(f"{Q}node"):
        if node.get("id") == node_id:
            for data in node.findall(f"{Q}data"):
                if data.get("key") == key_id:
                    return data.text or node_id
    raise ValueError(f"Node {node_id} not found")


def _ego_subgraph(root: ET.Element, base: str, label: str) -> tuple[int, int]:
    """Keep the base course, its neighbours, and the edges among them."""
    graph = _graph(root)
    edges = graph.findall(f"{Q}edge")
    keep = {base}
    for edge in edges:
        ends = {edge.get("source"), edge.get("target")}
        if base in ends:
            keep |= ends
    for node in graph.findall(f"{Q}node"):
        if node.get("id") not in keep:
            graph.remove(node)
    kept_edges = 0
    for edge in edges:
        if edge.get("source") in keep and edge.get("target") in keep:
            kept_edges += 1
        else:
            graph.remove(edge)
    name_key = next(
        k.get("id") for k in root.findall(f"{Q}key") if k.get("attr.name") == "科目名"
    )
    base_name = _node_name(graph, name_key, base)
    _append_to_description(
        graph,
        f"評価実験の{label}：上記のネットワークから、"
        f"「{base_name}」（ノードID {base}）と、"
        "この科目とエッジで直接つながる科目だけを取り出した部分グラフ"
        f"（{len(keep)} ノード、{kept_edges} エッジ）。"
        "エッジは取り出した科目どうしのものをすべて残した。",
    )
    return len(keep), kept_edges


def _write(root: ET.Element, stem: str) -> Path:
    path = OUTPUT_DIR / f"{stem}.graphml.gz"
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    # mtime=0 keeps the archive byte-identical when the content is unchanged.
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(data)
    return path


def main(source_dir: Path) -> None:
    def load(program: str) -> ET.Element:
        return ET.parse(source_dir / program / f"syllabus-{program}.graphml").getroot()

    for stem, program, base, label in EXPERIMENT_SETS:
        root = load(program)
        nodes, edges = _ego_subgraph(root, base, label)
        _append_to_description(_graph(root), SOURCE_LINE)
        print(f"{_write(root, stem).name}: {nodes} nodes, {edges} edges")

    for program in WHOLE_NETWORKS:
        root = load(program)
        _append_to_description(_graph(root), SOURCE_LINE)
        graph = _graph(root)
        nodes, edges = len(graph.findall(f"{Q}node")), len(graph.findall(f"{Q}edge"))
        print(
            f"{_write(root, f'syllabus-{program}').name}: {nodes} nodes, {edges} edges"
        )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
