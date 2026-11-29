#!/usr/bin/env bash
# Z-01: PostgreSQL and photo backup, run in the `backup` service of docker-compose.prod.yml
# (postgres:17, the server's major version, so pg_dump matches). docs/instructions/setup.md
# "Production-like stack (Z-01)".
#
#   pg_backup.sh loop     the service command: a backup whenever one is due
#   pg_backup.sh once     one backup now (scripts/prod.sh backup); exit 1 on failure
#   pg_backup.sh health   the health check: the last run succeeded, the newest backup is recent
#
# Each run writes one pair into /backups (BACKUP_DIR on the host):
#   fitplan_<UTC yyyymmddTHHMMSSZ>.dump  pg_dump -Fc --no-owner, checked with pg_restore --list
#   photos_<same stamp>.tar.gz           the photo_data volume: photos of confirmed meals are
#                                        kept until account deletion (api-rules.md "Recognition")
# Both are written as .tmp and renamed only after both are checked. Only after a pair has
# succeeded are pairs older than the newest BACKUP_KEEP deleted. MongoDB is not backed up: it
# holds the 6 h recognition buffer only (docs/database/mongo_buffer.md).
#
# A backup is due BACKUP_INTERVAL_HOURS after the stamp of the newest dump, so restarting the
# container does not add backups or push older ones out. A failed run is retried after
# 15 minutes. The connection comes from PGHOST, PGPORT, PGUSER, PGPASSWORD and PGDATABASE.
# The log has file names, sizes and durations, never a credential.
set -euo pipefail

BACKUP_ROOT=/backups
PHOTO_ROOT=/photos
INTERVAL_HOURS="${BACKUP_INTERVAL_HOURS:-24}"
KEEP="${BACKUP_KEEP:-7}"
STATUS_FILE=/tmp/pg_backup.status
LOCK_FILE=/tmp/pg_backup.lock
RETRY_SECONDS=900
DUMP_PATTERN='^fitplan_[0-9]{8}T[0-9]{6}Z\.dump$'

log() { echo "pg_backup: $(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }

for setting in "BACKUP_INTERVAL_HOURS=$INTERVAL_HOURS" "BACKUP_KEEP=$KEEP"; do
  case "${setting#*=}" in
    '' | *[!0-9]* | 0)
      echo "pg_backup: ${setting%%=*} must be a whole number of at least 1" >&2
      exit 2
      ;;
  esac
done
interval_seconds=$((INTERVAL_HOURS * 3600))

# Names of the finished dumps, oldest first (the stamp sorts by time)
dumps() {
  find "$BACKUP_ROOT" -maxdepth 1 -type f -name 'fitplan_*.dump' -printf '%f\n' 2>/dev/null |
    grep -E "$DUMP_PATTERN" | sort || true
}

newest_dump() { dumps | tail -n 1; }

# fitplan_20261129T112233Z.dump -> seconds since the epoch
stamp_epoch() {
  local s="${1#fitplan_}"
  s="${s%.dump}"
  date -u -d "${s:0:4}-${s:4:2}-${s:6:2} ${s:9:2}:${s:11:2}:${s:13:2}" +%s
}

size_of() { numfmt --to=iec --suffix=B "$(stat -c %s "$1")"; }

# Deletes the pairs older than the newest $KEEP dumps; prints how many it deleted.
rotate() {
  local dump stamp count=0 deleted=0
  while IFS= read -r dump; do
    count=$((count + 1))
    [ "$count" -le "$KEEP" ] && continue
    stamp="${dump#fitplan_}"
    stamp="${stamp%.dump}"
    rm -f "$BACKUP_ROOT/$dump" "$BACKUP_ROOT/photos_$stamp.tar.gz"
    deleted=$((deleted + 1))
  done < <(dumps | sort -r)
  echo "$deleted"
}

run_backup() {
  local start stamp dump photos tmp_dump tmp_photos deleted
  start=$(date +%s)
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  dump="fitplan_$stamp.dump"
  photos="photos_$stamp.tar.gz"
  tmp_dump="$BACKUP_ROOT/$dump.tmp"
  tmp_photos="$BACKUP_ROOT/$photos.tmp"

  failed() {
    rm -f "$tmp_dump" "$tmp_photos"
    echo failed >"$STATUS_FILE"
    log "FAILED at $1 after $(($(date +%s) - start)) s; no backup deleted"
    return 1
  }

  umask 077
  mkdir -p "$BACKUP_ROOT"
  # leftovers of an interrupted run; the lock is held, so no other run owns them
  find "$BACKUP_ROOT" -maxdepth 1 -type f \
    \( -name 'fitplan_*.dump.tmp' -o -name 'photos_*.tar.gz.tmp' \) -delete

  pg_dump -Fc --no-owner -f "$tmp_dump" || failed "pg_dump" || return 1
  pg_restore --list "$tmp_dump" >/dev/null || failed "pg_restore --list" || return 1
  tar -czf "$tmp_photos" -C "$PHOTO_ROOT" . || failed "tar of the photos" || return 1
  gzip -t "$tmp_photos" || failed "gzip -t of the photos" || return 1

  mv "$tmp_dump" "$BACKUP_ROOT/$dump" || failed "renaming the dump" || return 1
  mv "$tmp_photos" "$BACKUP_ROOT/$photos" || {
    rm -f "$BACKUP_ROOT/$dump"
    failed "renaming the photos"
  } || return 1
  deleted=$(rotate)
  echo ok >"$STATUS_FILE"
  log "ok $dump ($(size_of "$BACKUP_ROOT/$dump")), $photos ($(size_of "$BACKUP_ROOT/$photos"))" \
    "in $(($(date +%s) - start)) s; kept the newest $KEEP, deleted $deleted old pair(s)"
}

# One run at a time: the scheduled loop and `prod.sh backup` share this container's lock.
locked_run() {
  (
    flock -w 3600 9 || {
      log "FAILED: another backup is still running"
      exit 1
    }
    run_backup
  ) 9>"$LOCK_FILE"
}

loop() {
  local next=0 newest
  trap 'log "stopped"; exit 0' TERM INT
  log "started: a backup every $INTERVAL_HOURS h, keeping the newest $KEEP pairs"
  newest=$(newest_dump)
  if [ -n "$newest" ] && [ $(($(date +%s) - $(stamp_epoch "$newest"))) -lt "$interval_seconds" ]; then
    next=$(($(stamp_epoch "$newest") + interval_seconds))
    echo ok >"$STATUS_FILE"
    log "newest backup $newest is recent; next one at $(date -u -d "@$next" +%Y-%m-%dT%H:%M:%SZ)"
  fi
  while true; do
    if [ "$(date +%s)" -ge "$next" ]; then
      if locked_run; then
        next=$(($(date +%s) + interval_seconds))
      else
        next=$(($(date +%s) + RETRY_SECONDS))
      fi
    fi
    # in the background, so `docker stop` (SIGTERM) ends the loop at once
    sleep 60 &
    wait $! || true
  done
}

health() {
  local newest
  grep -qx ok "$STATUS_FILE" 2>/dev/null || exit 1
  newest=$(newest_dump)
  [ -n "$newest" ] || exit 1
  [ $(($(date +%s) - $(stamp_epoch "$newest"))) -le $((interval_seconds + 3600)) ] || exit 1
}

case "${1:-}" in
  loop) loop ;;
  once) locked_run ;;
  health) health ;;
  *)
    echo "usage: pg_backup.sh loop | once | health" >&2
    exit 2
    ;;
esac
