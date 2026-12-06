#!/usr/bin/env bash
# M1: creates or updates the application role in PostgreSQL and the application user in
# MongoDB in the running stack (docs/instructions/setup.md "Database roles").
#
#   scripts/db_app_roles.sh           the dev stack (docker compose, the repository .env)
#   scripts/db_app_roles.sh --prod    the production-like stack (through scripts/prod.sh)
#
# A new volume gets both from the init scripts; an existing volume needs this once.
# scripts/prod.sh up runs it on every start. Safe to run again: it runs the same mounted
# init scripts (database/postgres-init/01_app_role.sh, database/mongo-init/02_app_user.js),
# which set the passwords from the env again and change nothing else. The postgres and
# mongo containers must have been started with the APP variables (docker compose up -d).
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$repo_root"
# container paths below must reach docker unchanged, not be rewritten by Git Bash
export MSYS_NO_PATHCONV=1

case "${1:-}" in
  '') compose() { docker compose "$@"; } ;;
  --prod) compose() { bash "$repo_root/scripts/prod.sh" compose "$@"; } ;;
  *)
    echo "usage: scripts/db_app_roles.sh [--prod]" >&2
    exit 2
    ;;
esac

compose exec -T postgres bash /docker-entrypoint-initdb.d/01_app_role.sh
# single quotes: the variables are the container's own, expanded inside it
compose exec -T mongo sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" \
  -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin \
  /docker-entrypoint-initdb.d/02_app_user.js'
