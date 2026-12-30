#!/usr/bin/env bash
# Upgrade: back up first, then rebuild/load the new images and restart. Database migrations (Alembic) are
# applied automatically when the backend starts; if one fails, PostgreSQL rolls it back and the old schema stays.
# For air-gapped sites, load images first: docker load -i ea-platform-<ver>.tar
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/backup.sh
./scripts/ensure-keys.sh  # e.g. generates DATA_ENCRYPTION_KEY when upgrading from a version without it
EXTRA=(); grep -q 'ollama' .env && EXTRA=(--profile local-llm)
if [ "${1:-}" != "--offline" ]; then docker compose --env-file .env "${EXTRA[@]}" build; fi
# pgvector must exist before the backend migrates; only the database superuser can create it.
docker compose --env-file .env up -d --wait postgres
docker compose --env-file .env exec -T postgres sh -c \
  'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS vector"'
docker compose --env-file .env "${EXTRA[@]}" up -d
docker compose --env-file .env ps
