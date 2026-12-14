#!/usr/bin/env bash
# Copy an allowlist of tracked runtime files to dist/space. Nothing else is uploaded.
set -eu
cd "$(dirname "$0")/../.."
out=dist/space
rm -rf "$out"
mkdir -p "$out/backend"
cp deploy/huggingface/README.md deploy/huggingface/Dockerfile \
   deploy/huggingface/fetch_model.py deploy/huggingface/start.sh "$out/"
git ls-files -z backend/app backend/config/ingestion_policy.json | while IFS= read -r -d '' file; do
  mkdir -p "$out/$(dirname "$file")"
  cp "$file" "$out/$file"
done
# Runtime packages only, with the CPU build of torch.
grep -vE '^(pytest|iniconfig|pluggy)==' backend/requirements-lock.txt \
  | sed 's/^torch==\(.*\)$/torch==\1+cpu/' > "$out/requirements.txt"
echo "dist/space: $(find "$out" -type f | wc -l | tr -d ' ') files"
