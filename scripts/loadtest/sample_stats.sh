#!/usr/bin/env bash
# Samples container CPU and memory and the PostgreSQL connections until killed (T-04).
#   scripts/loadtest/sample_stats.sh <results dir>
# docker_stats.csv: epoch,container,cpu %,memory used
# connections.csv:  epoch,total,active,idle (client backends, this psql excluded)
set -uo pipefail
export MSYS_NO_PATHCONV=1

OUT=${1:?results dir}
echo "epoch,container,cpu,mem" > "$OUT/docker_stats.csv"
echo "epoch,total,active,idle" > "$OUT/connections.csv"
SQL="SELECT count(*), count(*) FILTER (WHERE state = 'active'), count(*) FILTER (WHERE state LIKE 'idle%')
     FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid()"

while true; do
  now=$(date +%s)
  # every running container: docker stats fails as a whole when a named one is missing
  docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' 2>/dev/null \
    | grep '^fitplan-' | sed -e "s/^/$now,/" -e 's/ \/ [^,]*$//' >> "$OUT/docker_stats.csv"
  docker exec fitplan-postgres sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -AtF, -c \"$SQL\"" \
    2>/dev/null | sed "s/^/$now,/" >> "$OUT/connections.csv"
  sleep 1
done
