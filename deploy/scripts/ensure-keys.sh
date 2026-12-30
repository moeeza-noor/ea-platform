#!/usr/bin/env bash
# Adds settings introduced by newer versions to an existing .env (never changes a value that is already set).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "No .env"; exit 1; }
if ! grep -q '^DATA_ENCRYPTION_KEY=.\+' .env; then
  KEY="$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
  if grep -q '^DATA_ENCRYPTION_KEY=' .env; then sed -i "s|^DATA_ENCRYPTION_KEY=.*|DATA_ENCRYPTION_KEY=${KEY}|" .env
  else printf '\n# Encryption at rest (master key). Keep a copy outside the backups.\nDATA_ENCRYPTION_KEY=%s\n' "${KEY}" >> .env; fi
  echo "Generated DATA_ENCRYPTION_KEY in .env. Keep a copy of it somewhere safe and separate from the backups."
fi
grep -q '^TLS_MODE=' .env || printf 'TLS_MODE=auto\nHTTPS_PORT=8443\n' >> .env
