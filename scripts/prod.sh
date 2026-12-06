#!/usr/bin/env bash
# Z-01: production-like stack (docs/instructions/setup.md "Production-like stack (Z-01)").
#
#   scripts/prod.sh up               check the env file, start the databases, create or
#                                    update the application roles, then build and start
#                                    the stack
#   scripts/prod.sh down [args]      stop it; args go to docker compose down (-v deletes
#                                    the prod volumes only, never the dev ones)
#   scripts/prod.sh ps
#   scripts/prod.sh logs [args]      e.g. logs -f proxy
#   scripts/prod.sh backup           one database and photo backup now (stack running)
#   scripts/prod.sh restore-test [dump]  restore a backup into a throwaway postgres and
#                                    compare it with the live data (default: the newest)
#   scripts/prod.sh compose <args>   any other docker compose command on this stack
#
# The env file lives outside the repository: FITPLAN_ENV_FILE, default
# ../fitplan-secrets/prod.env (a sibling folder of the repo; a relative path is taken from
# the repo root). The TLS certificate and key sit next to it in tls/.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$repo_root"

env_file="${FITPLAN_ENV_FILE:-../fitplan-secrets/prod.env}"
case "$env_file" in
  /* | [A-Za-z]:[/\\]*) ;;
  *) env_file="$repo_root/$env_file" ;;
esac

# Docker on Windows (Git Bash) needs D:/... paths; elsewhere the path is used as it is.
native_path() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}

# read by docker-compose.prod.yml
FITPLAN_ENV_FILE="$(native_path "$env_file")"
FITPLAN_SECRETS_DIR="$(native_path "$(dirname "$env_file")")"
export FITPLAN_ENV_FILE FITPLAN_SECRETS_DIR
# The host paths above are native already; container paths in arguments (exec backup bash
# /scripts/...) must reach docker unchanged, not be rewritten by Git Bash
export MSYS_NO_PATHCONV=1

compose() {
  docker compose -f docker-compose.yml -f docker-compose.prod.yml \
    --env-file "$FITPLAN_ENV_FILE" "$@"
}

usage() {
  sed -n '3,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

command="${1:-}"
[ $# -gt 0 ] && shift
case "$command" in
  up)
    bash "$repo_root/scripts/check_prod_env.sh" "$env_file"
    # M1: the roles exist before the backend and the scheduler log in with them; tables
    # that migrate creates afterwards get the grants through the default privileges
    compose up -d --wait postgres mongo
    bash "$repo_root/scripts/db_app_roles.sh" --prod
    compose up -d --build "$@"
    ;;
  down) compose down "$@" ;;
  ps) compose ps "$@" ;;
  logs) compose logs "$@" ;;
  backup) compose exec -T backup bash /scripts/pg_backup.sh once ;;
  restore-test) bash "$repo_root/scripts/restore_test.sh" "$@" ;;
  compose) compose "$@" ;;
  *)
    usage >&2
    exit 2
    ;;
esac
