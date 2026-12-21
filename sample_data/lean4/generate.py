"""Export theorem-to-theorem references from Lean Graph as directed GraphML."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

import networkx as nx

REV = "12fe82c12a41a827265bac725351cade3511d28a"
URL = f"https://raw.githubusercontent.com/patrik-cihal/lean-graph/{REV}/static/fermatLastTheoremFour.json"
SHA256 = "30812795224f139adf7826ad03cb6f08a9870905e75c0f819826dcb9831a063c"


def sample(records, root, depth):
    graph = nx.DiGraph()
    for row in records:
        if row["constCategory"] == "Theorem":
            name = row["name"]
            graph.add_node(name, label=name, namespace=name.rpartition(".")[0] or "_root_")
    for row in records:
        source = row["name"]
        if source in graph:
            graph.add_edges_from((source, ref) for ref in row["references"] if ref in graph)
    if root not in graph or depth < 0:
        raise ValueError("Expected a theorem in the input and a nonnegative depth")
    hops = nx.single_source_shortest_path_length(graph, root, cutoff=depth)
    result = graph.subgraph(hops).copy()
    nx.set_node_attributes(result, hops, "hops")
    for layer, names in enumerate(nx.topological_generations(result)):
        for name in names:
            result.nodes[name]["layer"] = layer
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Local Lean Graph JSON instead of the pinned example")
    parser.add_argument("--root", default="fermatLastTheoremFour")
    parser.add_argument("--depth", nargs="+", type=int, default=[2, 4])
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    if args.source:
        data = args.source.read_bytes()
    else:
        with urlopen(URL, timeout=30) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("Unexpected Lean Graph sample checksum")
    records = json.loads(data)
    args.out.mkdir(parents=True, exist_ok=True)
    for depth in args.depth:
        graph = sample(records, args.root, depth)
        path = args.out / f"lean-depth-{depth}.graphml"
        nx.write_graphml(graph, path)
        print(path, graph)


if __name__ == "__main__":
    main()
