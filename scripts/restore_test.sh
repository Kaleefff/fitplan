#!/usr/bin/env bash
# Z-01: restore test of a backup into a clean instance (tasks.md Z-01 "Done").
#
#   scripts/restore_test.sh [dump]     also: scripts/prod.sh restore-test [dump]
#
# <dump> is a file name in BACKUP_DIR (fitplan_<stamp>.dump) or a path on this machine; the
# photo archive with the same stamp (photos_<stamp>.tar.gz) must sit next to it. Default:
# the newest dump in BACKUP_DIR. The production-like stack must be running: the live
# database and photo volume are the source the backup is compared with, so run it right
# after `scripts/prod.sh backup` while nobody changes data.
#
# It starts a throwaway postgres:17 container (no network, no volume, no published port),
# restores with pg_restore --exit-on-error --no-owner --no-privileges (the throwaway server
# has no application role to grant to, M1) and compares it with the live
# database: the same alembic_version, the same tables in public and the exact count(*) of
# every table. It extracts the photo archive in that container and compares the file count
# with the live photo volume. It prints a pass/fail table, removes the container even on
# failure, and exits 0 only if everything matches. It never writes to the live stack.
set -euo pipefail
# container paths (/tmp/...) must reach docker as they are under Git Bash
export MSYS_NO_PATHCONV=1

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
DUMP_PATTERN='^fitplan_[0-9]{8}T[0-9]{6}Z\.dump$'

prod() { bash "$repo_root/scripts/prod.sh" compose "$@"; }
native_path() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}
die() {
  echo "restore_test: $*" >&2
  exit 1
}

prod exec -T backup true 2>/dev/null ||
  die "the production-like stack is not running (scripts/prod.sh up)"

arg="${1:-}"
if [ -n "$arg" ] && [ -f "$arg" ]; then
  from=host
  name="$(basename "$arg")"
  host_dir="$(cd "$(dirname "$arg")" && pwd -P)"
else
  from=backups
  if [ -n "$arg" ]; then
    name="$(basename "$arg")"
  else
    name="$(prod exec -T backup ls -1 /backups | tr -d '\r' | grep -E "$DUMP_PATTERN" | sort | tail -n 1 || true)"
    [ -n "$name" ] || die "no backup in BACKUP_DIR yet (scripts/prod.sh backup)"
  fi
fi
[[ "$name" =~ $DUMP_PATTERN ]] || die "not a backup dump name (fitplan_<stamp>.dump): $name"
stamp="${name#fitplan_}"
stamp="${stamp%.dump}"
photos="photos_$stamp.tar.gz"

exists() {
  if [ "$from" = host ]; then [ -f "$host_dir/$1" ]; else prod exec -T backup test -f "/backups/$1"; fi
}
exists "$name" || die "$name not found"
exists "$photos" || die "$photos (the photos of the same backup) not found"

container="fitplan-restore-test-$$"
work="$(mktemp -d)"
cleanup() {
  docker rm -f "$container" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

started=$(date +%s)
user="$(prod exec -T postgres printenv POSTGRES_USER | tr -d '\r')"

# No network, so trust authentication is safe; the same user name as the live server
docker run -d --name "$container" --network none \
  -e POSTGRES_USER="$user" -e POSTGRES_DB=restore_test -e POSTGRES_HOST_AUTH_METHOD=trust \
  postgres:17 >/dev/null

copy_in() {
  if [ "$from" = host ]; then
    docker cp "$(native_path "$host_dir/$1")" "$container:/tmp/$1" >/dev/null
  else
    prod exec -T backup cat "/backups/$1" | docker exec -i "$container" sh -c "cat > /tmp/$1"
  fi
}
copy_in "$name"
copy_in "$photos"

# the image's init runs a socket-only server first; TCP answers only once the real one is up
for _ in $(seq 60); do
  docker exec "$container" pg_isready -q -h 127.0.0.1 -U "$user" -d restore_test && break
  sleep 1
done
docker exec "$container" pg_isready -q -h 127.0.0.1 -U "$user" -d restore_test ||
  die "the throwaway postgres did not start"

restored=PASS
docker exec "$container" pg_restore --exit-on-error --no-owner --no-privileges \
  -U "$user" -d restore_test \
  "/tmp/$name" 2>"$work/restore.err" || restored=FAIL

# psql reading SQL on stdin: the live database, the restored copy
live_sql() {
  prod exec -T postgres sh -c 'psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' |
    tr -d '\r'
}
copy_sql() {
  docker exec -i "$container" psql -X -q -At -v ON_ERROR_STOP=1 -U "$user" -d restore_test | tr -d '\r'
}
# one line per table in public: name|exact row count
COUNTS="select table_name || '|' || (xpath('/row/c/text()', query_to_xml(
  format('select count(*) as c from public.%I', table_name), false, true, '')))[1]::text
  from information_schema.tables
  where table_schema = 'public' and table_type = 'BASE TABLE' order by table_name;"
ALEMBIC="select coalesce(string_agg(version_num, ',' order by version_num), '-') from alembic_version;"

failures=0
copy_tables=0
total=0
row() { printf '%-36s %-16s %-16s %s\n' "$@"; }
check() {
  if [ "$2" = "$3" ]; then
    row "$1" "$2" "$3" PASS
  else
    row "$1" "$2" "$3" FAIL
    failures=$((failures + 1))
  fi
}

echo "restore test of $name and $photos"
row CHECK BACKUP LIVE RESULT
if [ "$restored" = FAIL ]; then
  row "pg_restore --exit-on-error" failed - FAIL
  sed 's/^/  /' "$work/restore.err" | head -5
  failures=$((failures + 1))
else
  row "pg_restore --exit-on-error" ok - PASS
  check "alembic_version" "$(copy_sql <<<"$ALEMBIC")" "$(live_sql <<<"$ALEMBIC")"

  copy_sql <<<"$COUNTS" >"$work/copy.txt"
  live_sql <<<"$COUNTS" >"$work/live.txt"
  copy_tables=$(wc -l <"$work/copy.txt" | tr -d ' ')
  live_tables=$(wc -l <"$work/live.txt" | tr -d ' ')
  if cmp -s <(cut -d'|' -f1 "$work/copy.txt") <(cut -d'|' -f1 "$work/live.txt"); then
    row "tables in public (same names)" "$copy_tables" "$live_tables" PASS
  else
    row "tables in public (same names)" "$copy_tables" "$live_tables" FAIL
    failures=$((failures + 1))
  fi

  declare -A copy_rows=() live_rows=()
  while IFS='|' read -r table count; do copy_rows[$table]=$count; done <"$work/copy.txt"
  while IFS='|' read -r table count; do live_rows[$table]=$count; done <"$work/live.txt"
  while IFS= read -r table; do
    check "rows: $table" "${copy_rows[$table]:--}" "${live_rows[$table]:--}"
    total=$((total + ${copy_rows[$table]:-0}))
  done < <(cut -d'|' -f1 "$work/copy.txt" "$work/live.txt" | sort -u)
fi

copy_photos="$(docker exec "$container" sh -c \
  "mkdir -p /tmp/photos && tar -xzf /tmp/$photos -C /tmp/photos && find /tmp/photos -type f | wc -l" |
  tr -d ' \r')"
live_photos="$(prod exec -T backup sh -c 'find /photos -type f | wc -l' | tr -d ' \r')"
check "photo files" "$copy_photos" "$live_photos"

seconds=$(($(date +%s) - started))
if [ "$failures" -eq 0 ]; then
  echo "restore test: PASS ($name: ${copy_tables} tables, ${total} rows, ${copy_photos} photos; ${seconds} s)"
  exit 0
fi
echo "restore test: FAIL ($failures check(s) differ; ${seconds} s)"
exit 1
