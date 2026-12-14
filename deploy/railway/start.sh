#!/bin/sh
set -eu
: "${EDGE_PROXY_SECRET:?secret is not set}"
: "${PUBLICATION_POLICY_JSON:?secret is not set}"

umask 077
mkdir -p "$(dirname "$KNOWLEDGE_POLICY_PATH")"
printf '%s' "$PUBLICATION_POLICY_JSON" > "$KNOWLEDGE_POLICY_PATH"
unset PUBLICATION_POLICY_JSON
python -m json.tool "$KNOWLEDGE_POLICY_PATH" > /dev/null

# The app connects once at startup, so fail here and let Railway restart it.
python check_neo4j.py

cd backend
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 --no-proxy-headers
