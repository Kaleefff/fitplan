#!/usr/bin/env bash
# M1: the application role of the backend and the scheduler: LOGIN, DML only, no superuser
# (docs/instructions/setup.md "Database roles"). The owner (POSTGRES_USER) keeps the schema:
# Alembic, the seed loaders and the tests log in as the owner.
#
# Runs three ways, and is safe to run again:
#   - the postgres image runs it once, on an empty volume (/docker-entrypoint-initdb.d);
#   - scripts/db_app_roles.sh runs it in the running container (existing volumes);
#   - CI runs it over TCP (PGHOST, PGPORT and PGPASSWORD of the owner set).
# Each run sets the password from POSTGRES_APP_PASSWORD again. Tables and sequences created
# later by the owner (migrations) get the grants through ALTER DEFAULT PRIVILEGES.
#
# The image may source this file instead of executing it, so it changes no shell option.
# The password is read inside psql (\getenv), never passed on a command line, and never
# printed.

if [ -z "${POSTGRES_APP_USER:-}" ] || [ -z "${POSTGRES_APP_PASSWORD:-}" ]; then
  echo "01_app_role: POSTGRES_APP_USER and POSTGRES_APP_PASSWORD must be set (.env.example)" >&2
  exit 1
fi
if [ "$POSTGRES_APP_USER" = "${POSTGRES_USER:-}" ]; then
  echo "01_app_role: POSTGRES_APP_USER must differ from the owner POSTGRES_USER" >&2
  exit 1
fi

psql -X -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_user="$POSTGRES_APP_USER" -v owner="$POSTGRES_USER" -v db="$POSTGRES_DB" <<'SQL'
\getenv app_password POSTGRES_APP_PASSWORD
SELECT CASE WHEN EXISTS (SELECT FROM pg_roles WHERE rolname = :'app_user')
            THEN 'updated' ELSE 'created' END AS app_role_state \gset
SELECT format('CREATE ROLE %I', :'app_user')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'app_user') \gexec
SELECT format(
    'ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS '
    'PASSWORD %L', :'app_user', :'app_password') \gexec
\unset app_password
GRANT CONNECT ON DATABASE :"db" TO :"app_user";
GRANT USAGE ON SCHEMA public TO :"app_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_user";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"app_user";
\echo app role :app_user: :app_role_state
SQL
