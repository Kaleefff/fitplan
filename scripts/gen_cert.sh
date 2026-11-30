#!/usr/bin/env bash
# Z-01: self-signed TLS certificate for the production-like stack.
#
#   scripts/gen_cert.sh [host or IP] [--force]
#
# Writes tls/fullchain.pem and tls/privkey.pem next to the prod env file (the folder of
# FITPLAN_ENV_FILE, default ../fitplan-secrets/; a relative path is taken from the repo
# root). Valid 825 days; SAN: localhost, 127.0.0.1 and the optional host or LAN IP
# (default $SITE_HOST). A real certificate, e.g. Let's Encrypt for a domain, replaces both
# files at the same paths. Existing files are kept unless --force is given.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$repo_root"

host="${SITE_HOST:-}"
force=0
for arg in "$@"; do
  case "$arg" in
    --force) force=1 ;;
    -*)
      sed -n '3,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
      exit 2
      ;;
    *) host="$arg" ;;
  esac
done

san="DNS:localhost,IP:127.0.0.1"
if [ -n "$host" ] && [ "$host" != "localhost" ] && [ "$host" != "127.0.0.1" ]; then
  if [[ "$host" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    san="$san,IP:$host"
  elif [[ "$host" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]; then
    san="$san,DNS:$host"
  else
    echo "gen_cert: not a host name or IPv4 address: $host" >&2
    exit 2
  fi
fi

env_file="${FITPLAN_ENV_FILE:-../fitplan-secrets/prod.env}"
case "$env_file" in
  /* | [A-Za-z]:[/\\]*) ;;
  *) env_file="$repo_root/$env_file" ;;
esac
tls_dir="$(dirname "$env_file")/tls"
mkdir -p "$tls_dir"
tls_dir="$(cd "$tls_dir" && pwd -P)"
case "$tls_dir" in
  "$repo_root"/*)
    echo "gen_cert: refusing to write a key inside the repository: $tls_dir" >&2
    exit 1
    ;;
esac

if [ "$force" -eq 0 ] && { [ -e "$tls_dir/fullchain.pem" ] || [ -e "$tls_dir/privkey.pem" ]; }; then
  echo "gen_cert: $tls_dir already has a certificate or key; use --force to replace them" >&2
  exit 1
fi

# Git Bash ships a native Windows openssl: give it D:/... paths and keep MSYS from turning
# the "/CN=..." subject into a file path
native_path() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}
key="$(native_path "$tls_dir/privkey.pem")"
cert="$(native_path "$tls_dir/fullchain.pem")"

umask 077
MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 825 \
  -subj "/CN=${host:-localhost}" \
  -addext "subjectAltName=$san" \
  -addext "extendedKeyUsage=serverAuth" \
  -keyout "$key" -out "$cert" 2>/dev/null

echo "gen_cert: wrote $tls_dir/fullchain.pem and privkey.pem"
MSYS_NO_PATHCONV=1 openssl x509 -in "$cert" -noout -subject -enddate -ext subjectAltName \
  -fingerprint -sha256
