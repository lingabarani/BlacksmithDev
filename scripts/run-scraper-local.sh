#!/usr/bin/env bash
# Usage: ./scripts/run-scraper-local.sh <portal> <week_id>
# Builds and runs a portal scraper locally. Output goes to ./output/ instead of S3.
# Example: ./scripts/run-scraper-local.sh asos 2024-W28
set -euo pipefail

PORTAL="${1:?Usage: $0 <portal> <week_id>}"
WEEK_ID="${2:?Usage: $0 <portal> <week_id>}"
OUTPUT_DIR="$(pwd)/output/${PORTAL}/${WEEK_ID}"

mkdir -p "$OUTPUT_DIR"

echo "Building scraper image for portal: $PORTAL"
docker build \
  --file "src/scrapers/${PORTAL}/Dockerfile" \
  --tag "blacksmith-scraper-${PORTAL}:local" \
  src/scrapers/

echo "Running scraper (output → $OUTPUT_DIR)"
docker run --rm \
  -e PORTAL_ID="$PORTAL" \
  -e WEEK_ID="$WEEK_ID" \
  -e S3_BUCKET="local-mock" \
  -e S3_PREFIX="raw-images/${WEEK_ID}/${PORTAL}/" \
  -e CATEGORIES="Mujer,Hombre" \
  -v "$OUTPUT_DIR:/app/output" \
  "blacksmith-scraper-${PORTAL}:local"
