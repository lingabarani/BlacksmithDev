#!/usr/bin/env bash
# Usage: ./scripts/invoke-processor-local.sh <s3_path>
# Invokes the image-processor Lambda container locally against a real S3 image.
# Requires AWS credentials in environment.
# Example: ./scripts/invoke-processor-local.sh s3://blacksmith-raw-images-dev/raw-images/2024-W28/asos/Mujer/abc123.jpg
set -euo pipefail

S3_PATH="${1:?Usage: $0 <s3_path>}"

echo "Building image-processor Lambda image"
docker build \
  --file "src/lambdas/image-processor/Dockerfile" \
  --tag "blacksmith-image-processor:local" \
  src/lambdas/image-processor/

echo "Invoking Lambda locally with s3_path=$S3_PATH"
docker run --rm \
  -p 9000:8080 \
  -e AWS_DEFAULT_REGION=us-east-1 \
  -e AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-}" \
  -e AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-}" \
  -e AWS_SESSION_TOKEN="${AWS_SESSION_TOKEN:-}" \
  -e BEDROCK_MODEL_ID="amazon.nova-pro-v1:0" \
  -e PROCESSED_BUCKET="blacksmith-processed-dev" \
  -d "blacksmith-image-processor:local"

sleep 1
curl -s -XPOST "http://localhost:9000/2015-03-31/functions/function/invocations" \
  -d "{\"s3_path\": \"${S3_PATH}\", \"metadata\": {}}" | jq .

docker stop "$(docker ps -q --filter ancestor=blacksmith-image-processor:local)" 2>/dev/null || true
