#!/usr/bin/env bash
# Upgrade: back up first, then rebuild/load the new images and restart. Database migrations (Alembic) are
# applied automatically when the backend starts; if one fails, PostgreSQL rolls it back and the old schema stays.
# For air-gapped sites, load images first: docker load -i ea-platform-<ver>.tar
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/backup.sh
EXTRA=(); grep -q 'ollama' .env && EXTRA=(--profile local-llm)
if [ "${1:-}" != "--offline" ]; then docker compose --env-file .env "${EXTRA[@]}" build; fi
docker compose --env-file .env "${EXTRA[@]}" up -d
docker compose --env-file .env ps
