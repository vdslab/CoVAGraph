#!/bin/sh
# Write the saved initial layout of every sample that ships one, and the Gephi
# file that opens as the same first view (ADR 0070).
# Needs the Docker services running: the layout is computed by networkx-api.
set -eu
cd "$(dirname "$0")/.."
SAMPLES=backend/app/data/samples
GEPHI=evaluation/gephi
mkdir -p "$GEPHI"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
for stem in syllabus-info-sci syllabus-bachelor-science syllabus-master-division; do
  gunzip -c "$SAMPLES/$stem.graphml.gz" \
    | docker compose exec -T networkx-api python scripts/precompute_layout.py \
    > "$TMP/$stem.json"
  python3 - "$TMP/$stem.json" "$SAMPLES/$stem.layout.json" "$TMP/$stem.drawing.json" <<'PY'
import json, sys
both = json.load(open(sys.argv[1], encoding="utf-8"))
for path, part in ((sys.argv[2], "snapshot"), (sys.argv[3], "drawing")):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(both[part], f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
PY
  echo "$SAMPLES/$stem.layout.json"
  python3 scripts/build_gephi_file.py "$SAMPLES/$stem.graphml.gz" \
    "$TMP/$stem.drawing.json" "$GEPHI/$stem.gexf"
done
