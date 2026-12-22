#!/usr/bin/env bash
set -Eeuo pipefail

: "${DATABRIDGE_DB_USER:=databridge_ro}"
: "${DATABRIDGE_DB_PASSWORD:?DATABRIDGE_DB_PASSWORD must be set for role initialization}"
: "${POSTGRES_DB:?POSTGRES_DB must be set by the postgres image}"
: "${POSTGRES_USER:?POSTGRES_USER must be set by the postgres image}"

statement_timeout_ms="${DATABRIDGE_STATEMENT_TIMEOUT_MS:-5000}"
pool_size="${DATABRIDGE_POOL_SIZE:-5}"
if [[ ! "$pool_size" =~ ^[0-9]+$ ]] || ((pool_size < 1 || pool_size > 20)); then
    echo "DATABRIDGE_POOL_SIZE must be an integer from 1 through 20" >&2
    exit 1
fi
connection_limit=$((pool_size + 2))

# Values are passed as psql variables; format() quotes them as identifiers/literals.
psql \
    --set=ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    --set "admin_user=$POSTGRES_USER" \
    --set "db_name=$POSTGRES_DB" \
    --set "ro_user=$DATABRIDGE_DB_USER" \
    --set "timeout_ms=$statement_timeout_ms" \
    --set "connection_limit=$connection_limit" <<'SQL'
\getenv ro_password DATABRIDGE_DB_PASSWORD

SELECT format(
    'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT %s',
    :'ro_user',
    :'ro_password',
    :'connection_limit'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'ro_user')
\gexec

SELECT format(
    'ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT %s',
    :'ro_user',
    :'ro_password',
    :'connection_limit'
)
\gexec

SELECT format('ALTER ROLE %I SET default_transaction_read_only = on', :'ro_user')
\gexec
SELECT format('ALTER ROLE %I SET statement_timeout = %L', :'ro_user', :'timeout_ms')
\gexec

SELECT format('REVOKE ALL PRIVILEGES ON DATABASE %I FROM PUBLIC', :'db_name')
\gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', :'db_name', :'ro_user')
\gexec

SELECT format('REVOKE CREATE ON SCHEMA %I FROM PUBLIC', nspname)
FROM pg_namespace
\gexec
SELECT format('REVOKE CREATE ON SCHEMA %I FROM %I', nspname, :'ro_user')
FROM pg_namespace
\gexec
GRANT USAGE ON SCHEMA public TO :"ro_user";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO :"ro_user";

-- Session mutation can survive a read-only transaction; keep the runtime role from invoking it.
REVOKE EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) FROM PUBLIC;

SELECT format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT SELECT ON TABLES TO %I',
    :'admin_user',
    :'ro_user'
)
\gexec
SQL
