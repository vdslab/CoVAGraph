#!/bin/sh
# Remake the Gephi files from the layouts the samples already ship (ADR 0070),
# without running the layout again. Needs the Docker services running.
set -eu
cd "$(dirname "$0")/.."
SAMPLES=backend/app/data/samples
GEPHI=evaluation/gephi
mkdir -p "$GEPHI"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
for stem in syllabus-info-sci syllabus-bachelor-science syllabus-master-division; do
  docker compose cp "$SAMPLES/$stem.layout.json" "networkx-api:/tmp/$stem.layout.json" >/dev/null
  gunzip -c "$SAMPLES/$stem.graphml.gz" \
    | docker compose exec -T networkx-api python scripts/precompute_layout.py "/tmp/$stem.layout.json" \
    > "$TMP/$stem.json"
  python3 -c 'import json,sys; json.dump(json.load(open(sys.argv[1]))["drawing"], open(sys.argv[2], "w"))' \
    "$TMP/$stem.json" "$TMP/$stem.drawing.json"
  python3 scripts/build_gephi_file.py "$SAMPLES/$stem.graphml.gz" \
    "$TMP/$stem.drawing.json" "$GEPHI/$stem.gexf"
done
