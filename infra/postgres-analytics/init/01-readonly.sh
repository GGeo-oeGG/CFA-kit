#!/bin/sh
# Creates the read-only role the dashboard uses.
#
# The official postgres image runs everything in /docker-entrypoint-initdb.d only
# when the data directory is empty, so this is a fresh-volume step. On an existing
# volume run `make analytics-ro`, which executes the same file inside the container.
#
# The worker keeps the owning role; the dashboard never needs INSERT or UPDATE.
set -e

psql -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    -v ro_user="${ANALYTICS_RO_USER:-analytics_ro}" \
    -v ro_password="${ANALYTICS_RO_PASSWORD:-analytics_ro}" \
    -v owner="$POSTGRES_USER" \
    -v db="$POSTGRES_DB" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'ro_user', :'ro_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'ro_user') \gexec

GRANT CONNECT ON DATABASE :"db" TO :"ro_user";
GRANT USAGE ON SCHEMA public TO :"ro_user";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO :"ro_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public
    GRANT SELECT ON TABLES TO :"ro_user";
SQL
