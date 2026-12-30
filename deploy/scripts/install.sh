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
  sed -i "s|^DATA_ENCRYPTION_KEY=.*|DATA_ENCRYPTION_KEY=$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')|" .env
  chmod 600 .env
  echo "Created .env — set BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD (and licence settings for dedicated), then re-run."
  echo "IMPORTANT: keep a copy of DATA_ENCRYPTION_KEY somewhere safe and separate from the backups."
  echo "           Without it, uploaded documents and MFA settings cannot be recovered from a backup."
  exit 0
fi
./scripts/ensure-keys.sh
# TLS: use the certificate in certs/ when present; with TLS_MODE=on and none, create a self-signed one so the
# platform starts on HTTPS (replace it with a certificate from your CA before go-live).
if grep -q '^TLS_MODE=on' .env && [ ! -s certs/tls.crt ]; then
  HOST="$(grep '^TLS_HOSTNAME=' .env | cut -d= -f2)"; HOST="${HOST:-$(hostname -f 2>/dev/null || hostname)}"
  openssl req -x509 -newkey rsa:3072 -sha256 -days 397 -nodes -keyout certs/tls.key -out certs/tls.crt \
    -subj "/CN=${HOST}" -addext "subjectAltName=DNS:${HOST},DNS:localhost" 2>/dev/null
  chmod 600 certs/tls.key
  echo "Created a self-signed certificate for ${HOST} in certs/. Replace certs/tls.crt and certs/tls.key with your own."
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
if [ -s certs/tls.crt ] && ! grep -q '^TLS_MODE=off' .env; then
  echo "Platform is starting on https://localhost:$(grep '^HTTPS_PORT=' .env | cut -d= -f2)"
else
  echo "Platform is starting on http://localhost:$(grep '^HTTP_PORT=' .env | cut -d= -f2) (plain HTTP: terminate TLS in front of it)"
fi
