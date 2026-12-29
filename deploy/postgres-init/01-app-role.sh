#!/bin/sh
# The application connects as a NON-superuser role: PostgreSQL superusers bypass row-level security, and the
# platform relies on RLS as a second, database-level wall between tenants.
set -eu
# pgvector is not a "trusted" extension, so the superuser creates it here; the app role only uses it.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE ${APP_DB_USER} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD '${APP_DB_PASSWORD}';
GRANT CONNECT, TEMPORARY ON DATABASE ${POSTGRES_DB} TO ${APP_DB_USER};
GRANT USAGE, CREATE ON SCHEMA public TO ${APP_DB_USER};
SQL
