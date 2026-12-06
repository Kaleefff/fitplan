#!/usr/bin/env bash
# Z-01: checks the production env file before `scripts/prod.sh up`.
#
#   scripts/check_prod_env.sh [env file]     default: $FITPLAN_ENV_FILE
#
# Fails (exit 1) when the file is missing or inside the repository, the TLS certificate or
# key is missing next to it (tls/, scripts/gen_cert.sh), a database name, user or password
# is unset, a password is the .env.example placeholder X, an application role (M1) has the
# owner's name or password, or JWT_SECRET is shorter than 32 bytes. An empty GEMINI_API_KEY is only a warning. It prints variable names, never a
# value. The file is parsed, never sourced.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
file="${1:-${FITPLAN_ENV_FILE:-}}"
if [ -z "$file" ]; then
  echo "usage: scripts/check_prod_env.sh <env file>" >&2
  exit 2
fi

dir="$(cd "$(dirname "$file")" 2>/dev/null && pwd -P)" || dir=""
if [ -z "$dir" ] || [ ! -f "$dir/$(basename "$file")" ]; then
  echo "check_prod_env: FAIL: env file not found: $file" >&2
  echo "check_prod_env: create it outside the repository (setup.md \"Production-like stack (Z-01)\")" >&2
  exit 1
fi
path="$dir/$(basename "$file")"
case "$path" in
  "$repo_root"/*)
    echo "check_prod_env: FAIL: the env file is inside the repository: $path" >&2
    echo "check_prod_env: keep it outside, e.g. ../fitplan-secrets/prod.env" >&2
    exit 1
    ;;
esac

failures=0
fail() {
  echo "check_prod_env: FAIL: $*" >&2
  failures=$((failures + 1))
}
warn() { echo "check_prod_env: WARN: $*" >&2; }

for name in fullchain.pem privkey.pem; do
  [ -s "$dir/tls/$name" ] || fail "$dir/tls/$name is missing (scripts/gen_cert.sh)"
done

# Value of KEY in the file, as docker compose reads it: the last assignment wins, an
# optional "export " prefix, one pair of quotes, or an unquoted value up to " #".
value_of() {
  local key="$1" line name value found=""
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    case "$line" in '' | '#'*) continue ;; esac
    line="${line#export }"
    name="${line%%=*}"
    [ "$name" = "$line" ] && continue
    name="${name%"${name##*[![:space:]]}"}"
    [ "$name" = "$key" ] || continue
    value="${line#*=}"
    value="${value#"${value%%[![:space:]]*}"}"
    case "$value" in
      \"*\" | \'*\') value="${value:1:${#value}-2}" ;;
      *)
        value="${value%% #*}"
        value="${value%"${value##*[![:space:]]}"}"
        ;;
    esac
    found="$value"
  done <"$path"
  printf '%s' "$found"
}

for name in POSTGRES_DB POSTGRES_USER MONGO_USER POSTGRES_APP_USER MONGO_APP_USER; do
  [ -n "$(value_of "$name")" ] || fail "$name is empty"
done

for name in POSTGRES_PASSWORD MONGO_PASSWORD POSTGRES_APP_PASSWORD MONGO_APP_PASSWORD; do
  value="$(value_of "$name")"
  if [ -z "$value" ] || [ "$value" = "X" ]; then
    fail "$name is empty or the .env.example placeholder X"
  fi
done

# M1: the application roles are separate logins, never the owner's (setup.md "Database roles")
for store in POSTGRES MONGO; do
  app_user="$(value_of "${store}_APP_USER")"
  if [ -n "$app_user" ] && [ "$app_user" = "$(value_of "${store}_USER")" ]; then
    fail "${store}_APP_USER is the same as ${store}_USER"
  fi
  app_password="$(value_of "${store}_APP_PASSWORD")"
  for owner in POSTGRES_PASSWORD MONGO_PASSWORD; do
    if [ -n "$app_password" ] && [ "$app_password" = "$(value_of "$owner")" ]; then
      fail "${store}_APP_PASSWORD is the same as $owner"
    fi
  done
done
unset app_user app_password

jwt_bytes="$(value_of JWT_SECRET | LC_ALL=C wc -c)"
if [ "$((jwt_bytes))" -lt 32 ]; then
  fail "JWT_SECRET is shorter than 32 bytes" \
    "(python -c \"import secrets; print(secrets.token_urlsafe(48))\")"
fi

if [ -z "$(value_of GEMINI_API_KEY)" ]; then
  warn "GEMINI_API_KEY is empty: ai-service stays unhealthy and photo analysis answers 503"
fi
unset value

if [ "$failures" -gt 0 ]; then
  echo "check_prod_env: $failures problem(s) in $path" >&2
  exit 1
fi
echo "check_prod_env: OK ($path)"
