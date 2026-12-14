#!/bin/sh
# Write the saved initial layout of every sample that ships one (ADR 0070).
# Needs the Docker services running: the layout is computed by networkx-api.
set -eu
cd "$(dirname "$0")/.."
SAMPLES=backend/app/data/samples
for stem in syllabus-info-sci syllabus-bachelor-major syllabus-master-division; do
  gunzip -c "$SAMPLES/$stem.graphml.gz" \
    | docker compose exec -T networkx-api python scripts/precompute_layout.py \
    > "$SAMPLES/$stem.layout.json"
  echo "$SAMPLES/$stem.layout.json"
done
