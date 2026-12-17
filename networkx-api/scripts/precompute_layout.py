"""Print the saved initial layout of a bundled sample (ADR 0070).

Reads one GraphML document from stdin, imports it, runs the app's own initial
layout (`calculate_initial_layout`), and prints two things as one JSON object:

- `snapshot`: the display state as `view_snapshot.capture` gives it, minus the
  cache stamp, which loading the sample restores;
- `drawing`: what the canvas draws from it (coordinates in the renderer's
  range, sizes, colours), from which the Gephi file of the same view is made.

Both come from the one layout run: the layout is not guaranteed to come out the
same twice. Given the path of a saved snapshot instead, the layout is not run:
the snapshot is put back and drawn, so the Gephi file can be remade for the
layout the app already ships. Everything happens in one transaction that is
rolled back, so the database is left as it was.

Run through `scripts/precompute_sample_layouts.sh`, which feeds every sample
that ships a layout and writes the result next to it.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# The app logs to stdout; send its logs to stderr so stdout carries only the JSON.
OUTPUT = sys.stdout
sys.stdout = sys.stderr

from app.core.database import SessionLocal  # noqa: E402
from app.logic import importer, layout, view_snapshot  # noqa: E402
from app.logic.visualization_builder.builder import build_visualization  # noqa: E402
from common import models  # noqa: E402


def main() -> None:
    graphml = sys.stdin.read()
    db = SessionLocal()
    try:
        db.begin()
        network = models.Network(name="Saved layout (rolled back)")
        db.add(network)
        db.flush()
        network_id = importer.parse_and_save_graphml(network.id, graphml, db)
        if len(sys.argv) > 1:
            saved = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
            # `restore` commits its writes; here they must stay rollback-able.
            db.commit = db.flush
            view_snapshot.restore(network_id, saved, db)
        else:
            layout.calculate_initial_layout(network_id, db, commit=False)
        snapshot = view_snapshot.capture(network_id, db)
        drawn = build_visualization(db, network_id, layout_name=snapshot["layout_name"])
    finally:
        db.rollback()
        db.close()
    # The stamp hashes database edge ids, which another database will not share.
    snapshot.pop("layout_cache", None)
    snapshot.pop("network_id", None)
    drawing = {
        "nodes": [
            {k: n[k] for k in ("id", "x", "y", "size", "color", "opacity")}
            for n in drawn["nodes"]
        ],
        "links": [
            {k: e[k] for k in ("source", "target", "width", "color", "opacity")}
            for e in drawn["links"]
        ],
    }
    json.dump(
        {"snapshot": snapshot, "drawing": drawing},
        OUTPUT,
        ensure_ascii=False,
        sort_keys=True,
    )
    OUTPUT.write("\n")


if __name__ == "__main__":
    main()
