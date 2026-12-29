#!/usr/bin/env bash
# Consistent backup of the database and uploaded documents into ./backups/<timestamp>/
set -euo pipefail
cd "$(dirname "$0")/.."
source <(grep -E '^(POSTGRES_USER|POSTGRES_DB)=' .env)
TS="$(date +%Y%m%d-%H%M%S)"; OUT="backups/${TS}"; mkdir -p "${OUT}"
docker compose --env-file .env exec -T postgres pg_dump -U "${POSTGRES_USER:-ea}" -d "${POSTGRES_DB:-ea}" -Fc > "${OUT}/database.dump"
docker compose --env-file .env run --rm --no-deps -T --entrypoint tar backend -C /data -czf - storage > "${OUT}/storage.tar.gz"
sha256sum "${OUT}"/* > "${OUT}/SHA256SUMS"
echo "Backup written to ${OUT}"
