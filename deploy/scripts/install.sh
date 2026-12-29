#!/usr/bin/env bash
# First-time installation on Ubuntu (22.04/24.04) with Docker Engine + Compose plugin.
#   ./scripts/install.sh saas|dedicated
set -euo pipefail
cd "$(dirname "$0")/.."
PROFILE="${1:-dedicated}"
command -v docker >/dev/null || { echo "Docker is required: https://docs.docker.com/engine/install/ubuntu/"; exit 1; }
if [ ! -f .env ]; then
  cp ".env.${PROFILE}.example" .env
  gen() { python3 -c "import secrets;print(secrets.token_urlsafe($1))"; }
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(gen 48)|; s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(gen 24)|; s|^APP_DB_PASSWORD=.*|APP_DB_PASSWORD=$(gen 24)|" .env
  chmod 600 .env
  echo "Created .env — set BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD (and licence settings for dedicated), then re-run."
  exit 0
fi
EXTRA=()
if grep -q '^LLM_PROVIDER=openai_compatible' .env && grep -q 'ollama' .env; then EXTRA=(--profile local-llm); fi
docker compose --env-file .env "${EXTRA[@]}" build
docker compose --env-file .env "${EXTRA[@]}" up -d
if [ ${#EXTRA[@]} -gt 0 ]; then
  MODELS="$(grep '^LLM_MODEL=' .env | cut -d= -f2)"
  if grep -q '^EMBEDDING_PROVIDER=openai_compatible' .env; then MODELS="${MODELS} $(grep '^EMBEDDING_MODEL=' .env | cut -d= -f2)"; fi
  for MODEL in ${MODELS}; do
    echo "Loading local model ${MODEL} (skipped automatically if already present / offline bundle loaded)…"
    docker compose --env-file .env exec -T ollama ollama pull "${MODEL}" || echo "Could not pull ${MODEL}; load it from an offline bundle (README)."
  done
fi
echo "Platform is starting on http://localhost:$(grep '^HTTP_PORT=' .env | cut -d= -f2)"
