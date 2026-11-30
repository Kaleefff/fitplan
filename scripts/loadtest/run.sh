#!/usr/bin/env bash
# One labelled T-04 Locust run (docs/load_test.md "How to rerun"). From the repository root:
#
#   LABEL=smoke USERS=10 SPAWN=10 STEADY=60 scripts/loadtest/run.sh
#   LABEL=w2 USERS=500 SPAWN=10 STEADY=300 WEB_CONCURRENCY=2 DB_POOL_SIZE=20 \
#     DB_MAX_OVERFLOW=20 scripts/loadtest/run.sh
#
# Steps: reseed the load users (SEED=0 skips it), recreate the backend with the requested
# workers and pool (plus the override's AUTH_RATE_LIMIT), sample docker stats and
# pg_stat_activity in the background, run Locust headless for ramp + STEADY seconds with
# --reset-stats, then summarise into scripts/loadtest/results/<date>-<LABEL>/.
set -euo pipefail

export MSYS_NO_PATHCONV=1  # Git Bash on Windows: keep /mnt/... container paths as they are

LABEL=${LABEL:?set LABEL, e.g. LABEL=smoke}
USERS=${USERS:-500}
SPAWN=${SPAWN:-10}
STEADY=${STEADY:-300}
SEED=${SEED:-1}
SEED_WEEKS=${SEED_WEEKS:-7}  # load_seed default: plans end 8 days after the seed date
export WEB_CONCURRENCY=${WEB_CONCURRENCY:-1}
export DB_POOL_SIZE=${DB_POOL_SIZE:-10}
export DB_MAX_OVERFLOW=${DB_MAX_OVERFLOW:-10}
export DB_POOL_TIMEOUT=${DB_POOL_TIMEOUT:-10}
export LOAD_TARGET=${LOAD_TARGET:-http://backend:8000}
export LOAD_USERS=${LOAD_USERS:-500}  # accounts seeded and shared out by the locustfile

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
NAME="$(date +%F)-$LABEL"
OUT="scripts/loadtest/results/$NAME"
COMPOSE=(docker compose -f docker-compose.yml -f scripts/loadtest/docker-compose.loadtest.yml)
mkdir -p "$OUT"

budget=$((WEB_CONCURRENCY * (DB_POOL_SIZE + DB_MAX_OVERFLOW)))
if ((budget > 90)); then
  echo "workers x (pool + overflow) = $budget > 90 (docs/load_test.md)" >&2
  exit 1
fi

# Every run reseeds right before it (the baseline and the full run of a pair alike), so the
# data is from the day of the run. An active plan that ends within a few days makes
# GET /sessions/next answer 404 once its last session is logged (2026-11-30, --weeks 8).
if [[ $SEED == 1 ]]; then
  echo "== reseeding $LOAD_USERS load users ($SEED_WEEKS weeks)"
  (cd backend && uv run python -m app.db.load_seed --users "$LOAD_USERS" --weeks "$SEED_WEEKS") \
    > "$OUT/seed.txt"
fi
days_left=$(docker exec fitplan-postgres sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Atc \"
  SELECT coalesce(min(p.end_date) - current_date, -1) FROM training_plan p
  JOIN app_user u ON u.id = p.user_id
  WHERE u.email LIKE 'load-%@example.com' AND p.status = 'active'\"")
if ((days_left < 7)); then
  echo "load accounts' active plans end in $days_left day(s) (< 7, or none): reseed on the day of the run" >&2
  exit 1
fi
echo "== active plans end in at least $days_left days"

echo "== backend: $WEB_CONCURRENCY worker(s), pool $DB_POOL_SIZE + $DB_MAX_OVERFLOW, timeout $DB_POOL_TIMEOUT s"
"${COMPOSE[@]}" up -d --force-recreate --no-deps backend >/dev/null
for _ in $(seq 60); do
  [[ $(docker inspect -f '{{.State.Health.Status}}' fitplan-backend) == healthy ]] && break
  sleep 2
done
[[ $(docker inspect -f '{{.State.Health.Status}}' fitplan-backend) == healthy ]] || {
  echo "backend not healthy" >&2
  exit 1
}

ramp=$(((USERS + SPAWN - 1) / SPAWN))
total=$((ramp + STEADY))
started=$(date +%s)
cat > "$OUT/meta.json" <<EOF
{
  "label": "$LABEL",
  "date": "$(date -Iseconds)",
  "git": "$(git rev-parse --short HEAD)$(git diff --quiet || echo '+dirty')",
  "target": "$LOAD_TARGET",
  "users": $USERS,
  "spawn_rate": $SPAWN,
  "ramp_s": $ramp,
  "steady_s": $STEADY,
  "started": $started,
  "steady_from": $((started + ramp + 5)),
  "web_concurrency": $WEB_CONCURRENCY,
  "db_pool_size": $DB_POOL_SIZE,
  "db_max_overflow": $DB_MAX_OVERFLOW,
  "db_pool_timeout": $DB_POOL_TIMEOUT
}
EOF

bash scripts/loadtest/sample_stats.sh "$OUT" &
sampler=$!
trap 'kill $sampler 2>/dev/null || true' EXIT

echo "== locust: $USERS users, spawn $SPAWN/s, ${ramp}s ramp + ${STEADY}s steady -> $OUT"
status=0
"${COMPOSE[@]}" run --rm --name fitplan-locust locust \
  --headless -u "$USERS" -r "$SPAWN" -t "${total}s" --reset-stats --only-summary \
  --csv "/mnt/loadtest/results/$NAME/locust" --html "/mnt/loadtest/results/$NAME/report.html" \
  > "$OUT/locust.log" 2>&1 || status=$?

kill $sampler 2>/dev/null || true
wait $sampler 2>/dev/null || true
echo "== locust exit $status (1 = some requests failed)"
python scripts/loadtest/report.py summary "$OUT"
