"""Compile Lean proofs, traverse theorem bodies and export directed GraphML."""

import argparse
import json
import subprocess
from pathlib import Path

import networkx as nx

HERE = Path(__file__).resolve().parent


def sample(records, root, depth):
    graph = nx.DiGraph()
    for row in records:
        name = row["name"]
        graph.add_node(
            name,
            label=name,
            module=row["module"],
            namespace=name.rpartition(".")[0] or "_root_",
        )
    for row in records:
        source = row["name"]
        if source in graph:
            graph.add_edges_from(
                (source, ref) for ref in row["references"] if ref in graph
            )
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
    parser.add_argument("--project", type=Path, default=HERE)
    parser.add_argument("--module", default="Examples")
    parser.add_argument("--root", default="Sample.main")
    parser.add_argument("--depth", type=int, nargs="+", default=[2, 4])
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    if min(args.depth) < 0:
        parser.error("depth must be nonnegative")
    subprocess.run(["lake", "build", args.module], cwd=args.project, check=True)
    records = json.loads(
        subprocess.check_output(
            [
                "lake",
                "env",
                "lean",
                "--run",
                str(HERE / "Extractor.lean"),
                args.module,
                args.root,
                str(max(args.depth)),
            ],
            cwd=args.project,
        )
    )
    args.out.mkdir(parents=True, exist_ok=True)
    for depth in args.depth:
        graph = sample(records, args.root, depth)
        path = args.out / f"proof-depth-{depth}.graphml"
        nx.write_graphml(graph, path)
        print(path, graph)


if __name__ == "__main__":
    main()
