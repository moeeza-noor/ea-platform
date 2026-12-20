#!/usr/bin/env bash
# Restore a backup created by backup.sh:  ./scripts/restore.sh backups/<timestamp>
set -euo pipefail
cd "$(dirname "$0")/.."
DIR="${1:?usage: restore.sh backups/<timestamp>}"
(cd "${DIR}" && sha256sum -c SHA256SUMS)
source <(grep -E '^(POSTGRES_USER|POSTGRES_DB)=' .env)
read -r -p "This replaces the current database and documents. Type RESTORE to continue: " ok
[ "${ok}" = "RESTORE" ] || exit 1
docker compose --env-file .env stop backend worker web
docker compose --env-file .env exec -T postgres pg_restore -U "${POSTGRES_USER:-ea}" -d "${POSTGRES_DB:-ea}" --clean --if-exists < "${DIR}/database.dump"
docker compose --env-file .env run --rm --no-deps -T --entrypoint sh backend -c "rm -rf /data/storage/* && tar -C /data -xzf -" < "${DIR}/storage.tar.gz"
docker compose --env-file .env start backend worker web
echo "Restore complete."
