"""Print the saved initial layout of a bundled sample (ADR 0070).

Reads one GraphML document from stdin, imports it, runs the app's own initial
layout (`calculate_initial_layout`), and prints the display state as
`view_snapshot.capture` gives it, minus the cache stamp. Everything happens in
one transaction that is rolled back, so the database is left as it was.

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
        layout.calculate_initial_layout(network_id, db, commit=False)
        snapshot = view_snapshot.capture(network_id, db)
    finally:
        db.rollback()
        db.close()
    # The stamp hashes database edge ids, which another database will not share.
    snapshot.pop("layout_cache", None)
    snapshot.pop("network_id", None)
    json.dump(snapshot, OUTPUT, ensure_ascii=False, indent=1, sort_keys=True)
    OUTPUT.write("\n")


if __name__ == "__main__":
    main()
