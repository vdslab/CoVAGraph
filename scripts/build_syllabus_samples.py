"""Bundle the syllabus similarity networks as samples (ADR 0070).

Reads the GraphML files written by the syllabus network generator
(`syllabus-network-gen`, `out/embedding/<program>/syllabus-<program>.graphml`)
and writes each whole network, gzip-compressed, into `backend/app/data/samples/`.
They are the networks of the thesis evaluation (§4.2). The generator's full
versions, which carry the syllabus text, are not bundled (ADR 0070).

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
SITE_URL = "https://syllabus.chs.nihon-u.ac.jp/"
OUTPUT_DIR = (
    Path(__file__).resolve().parents[1] / "backend" / "app" / "data" / "samples"
)

# Each network and the page of the site that lists its courses; the same pages as
# `source_url` in `backend/app/services/sample_networks.py`.
WHOLE_NETWORKS = {
    "info-sci": "bunri.html",
    "bachelor-science": "bunri.html",
    "master-division": "previous.html",
}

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

    for program, page in WHOLE_NETWORKS.items():
        root = load(program)
        _append_to_description(
            _graph(root),
            f"出典: 日本大学文理学部 シラバス検索（{SITE_URL}{page}）の"
            "2026年度シラバス。",
        )
        graph = _graph(root)
        nodes, edges = len(graph.findall(f"{Q}node")), len(graph.findall(f"{Q}edge"))
        print(
            f"{_write(root, f'syllabus-{program}').name}: {nodes} nodes, {edges} edges"
        )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
