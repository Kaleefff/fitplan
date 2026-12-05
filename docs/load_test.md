# Load test (T-04)

Load and latency test for NFR-SCALE (500 concurrent sessions, at most 20 % response time
degradation) and NFR-PERF (plan generation ≤ 3 s, photo analysis ≤ 10 s on 4G / Wi-Fi).
Measured on 2026-11-29 and 2026-11-30 against `main` at `d4887a0` plus the T-04 changes,
directly at `backend:8000` without the TLS proxy (Z-01 was not merged).

## Results

Production config: 8 uvicorn workers, pool 5 + 5 per worker (below). Every row is
server-side apart from the photo rows, which include the upload.

| Requirement | Threshold | Measured | Result |
| --- | --- | --- | --- |
| NFR-SCALE | p95 at 500 users ≤ 1.2 × p95 at 25 users, 0 % errors | 60 ms / 47 ms = **1.28**; 0 % errors | **FAIL** |
| NFR-PERF plan generation (training) | p95 ≤ 3 s at 500 users | 87 ms | PASS |
| NFR-PERF plan generation (diet) | p95 ≤ 3 s at 500 users | 1,900 ms (p99 4,300 ms) | PASS |
| NFR-PERF photo, 4G (2 Mbit/s, 100 ms) | p95 ≤ 10 s, end to end | 7.28 s (median 4.81 s) | PASS, upscaled photos (underestimate, see "Photo analysis") |
| NFR-PERF photo, Wi-Fi / unshaped | p95 ≤ 10 s, end to end | 2.65 s (median 2.14 s) | PASS, same photos |
| NFR-PERF UI 300 ms, server side (info) | 300 ms; the UI itself is M-21 / T-06 | largest read p95 at 500 users: 100 ms (`GET /nutrition/suggestions`) | info: within |

- **NFR-SCALE fails with every config tried.** With 4 workers the ratio is 1.34, with 8
  workers 1.28. With 8 workers most reads have a p95 of 12–23 ms at 25 users and 25–49 ms
  at 500 users, so the ratio is large while the absolute times stay small. The backend is
  short of CPU, not of database connections (below).
- **Diet generation passes only with 8 workers.** With 4 workers its p95 is 3.6 s.
- **Photo analysis passes on upscaled photos only.** No camera originals were measured. A
  real 12 MP photo is larger and would probably need 10–14 s on the 4G profile (finding F4).
- **An exhausted pool answered 500, not 503** (finding F1, fixed since: it now answers 503).

## Setup

| | |
| --- | --- |
| Machine | Intel i5-11400H (6 cores, 12 threads), 15.8 GB RAM, Windows 10 Education 10.0.19045 |
| Docker | Docker Desktop, Engine 29.9.3, Compose v5.7.1; WSL2 VM with 12 vCPU and 7.6 GiB, kernel 6.18.58.1-microsoft-standard-WSL2 |
| Images | backend `python:3.12-slim` (uvicorn), `postgres:17`, `mongo:8.2.12`, `locustio/locust:2.47.0` |
| Target | `http://backend:8000` on the compose network, no proxy. Locust runs in a container on the same VM, so its CPU (about 20 % of one core at 500 users) is recorded with the others |
| Compose | `docker-compose.yml` plus `scripts/loadtest/docker-compose.loadtest.yml`, which sets `AUTH_RATE_LIMIT=1000000` on the backend for test runs only and adds the `locust` and `photo-probe` services |

### Connection budget

Each uvicorn worker process has its own SQLAlchemy pool. The backend reads:

| Variable | Default | Meaning |
| --- | --- | --- |
| `WEB_CONCURRENCY` | 1 | uvicorn worker processes (uvicorn reads it as `--workers`) |
| `DB_POOL_SIZE` | 10 | connections kept open per worker |
| `DB_MAX_OVERFLOW` | 10 | extra connections per worker under load |
| `DB_POOL_TIMEOUT` | 10 s | wait for a free connection before the request fails |

Rule:

```
WEB_CONCURRENCY x (DB_POOL_SIZE + DB_MAX_OVERFLOW) <= max_connections - 10
```

`max_connections` is 100 on the `postgres:17` image (`SHOW max_connections` in the
compose container). About 10 connections stay outside the API budget for the
scheduler (compose pins it to `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=0`), Alembic, the seed
loaders and psql. That leaves 90 for the API. `superuser_reserved_connections` (3)
does not reduce this in compose, because `POSTGRES_USER` is a superuser.

The defaults (1 x (10 + 10) = 20) leave development as it was.

### Production values

Chosen from the sizing and full runs below: 8 x (5 + 5) = 80 <= 90.

```
WEB_CONCURRENCY=8
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=5
DB_POOL_TIMEOUT=10
```

- 8 workers give the lowest latency of the configs tried, and diet generation meets
  NFR-PERF only with them.
- The cost is memory: about 1.1 GiB for the backend, against 0.6 GiB with 4 workers.
- At 500 users the 8 workers used at most 30 of their 80 connections.
- `docker-compose.prod.yml` (Z-01) was not on `main` when T-04 ran, and its backend service
  sets none of these variables. Once Z-01 is merged, they go into that service (finding F5).

## Data

Load users, after the reference seed (replaces only `load-%@example.com`, about 50 s):

```
cd backend && uv run python -m app.db.load_seed --users 500 --weeks 7
```

**The data must be seeded on the day of the run.** `scripts/loadtest/run.sh` reseeds right
before every run, the baseline and the full run alike. It refuses to start when a load
account's active plan ends in fewer than 7 days.
- **7 weeks:** a 56-day plan starts 48 days before the seed date, so it ends 8 days after it.
  `GET /sessions/next` then always has a session within the next week.
- **8 weeks:** the plan ends the day after the seed date. Once that day's session is logged,
  the API rightly answers 404 `No session left in the active plan`.

- Accounts `load-001@example.com` to `load-500@example.com` share the password `load12345`
  and a single bcrypt hash.
- Account N takes demo persona N mod 6 (loss, gain, strength, irregular, newbie, fresh), with
  random streams of its own.
- Every account has a profile and an active training and diet plan covering today.
- `--weeks` sets the history of the four personas that have one; newbie (9 days) and fresh
  (2 days) keep their short history.

Rows written per seed. The 8-worker pair used 7 weeks. The sizing runs, the 4-worker pair
and the pool exhaustion run were seeded with 8 weeks on 2026-11-29, a Sunday, when the plan
end did not show (see "Runs left out").

| Table | `--weeks 7` (2026-11-30) | `--weeks 8` (2026-11-29) |
| --- | ---: | ---: |
| app_user | 500 | 500 |
| user_profile | 500 | 500 |
| training_plan | 500 | 500 |
| training_session | 1,667 | 1,667 |
| session_exercise | 7,502 | 7,502 |
| diet_plan | 500 | 500 |
| body_metrics | 7,014 | 8,350 |
| workout_log | 6,350 | 7,352 |
| workout_log_exercise | 28,828 | 33,397 |
| workout_set | 102,934 | 119,591 |
| nutrition_log | 49,069 | 55,688 |

Each run starts from freshly seeded data.

## Method

### Sessions

- **One session per account.** Each Locust user takes the next `load-NNN` account and logs in
  once in `on_start`, directly at `backend:8000`.
- **Login and profile read are not measured.** They go through a plain `requests` session,
  so they never enter the statistics.
- **Think time:** 5 to 15 s, uniform, between tasks. 500 users then send about 50
  requests/s, like app sessions and not a flood (questions.md `[T-04] think-time`).
- **Tokens:** the access token is refreshed after 12 minutes and after a 401. A refresh token
  is used once and replaced before the next request, so reuse detection never fires.
  `POST /auth/refresh` is measured; it appears only in the 15-minute runs.
- **Writes:**
  - Every create carries a fresh `client_uuid`.
  - Workouts log the session from `/sessions/next` with every set done at RPE 7, which is no
    FR-A4 signal, so plans stay as they are.
  - Generated plans stay drafts; each generation replaces the previous draft.
- **Failures:** every non-2xx answer counts as one, and so does no answer at all (status
  0). No 409 occurred: `POST /body-metrics` on a day that already has a measurement replaces
  it with 201.

### Task mix

URLs with ids are grouped under a template.

| Request | Weight | Share |
| --- | ---: | ---: |
| GET /sessions/next | 10 | 16.7 % |
| GET /nutrition/daily-summary | 10 | 16.7 % |
| GET /training-plans/active | 6 | 10.0 % |
| GET /diet-plans/active | 6 | 10.0 % |
| POST /nutrition-logs | 5 | 8.3 % |
| GET /analytics/summary (week, month, 3months) | 4 | 6.7 % |
| GET /analytics/charts/{metric} (all six metrics) | 4 | 6.7 % |
| GET /foods?q= | 4 | 6.7 % |
| GET /nutrition/suggestions | 3 | 5.0 % |
| GET /exercises | 3 | 5.0 % |
| POST /workouts | 2 | 3.3 % |
| POST /body-metrics | 1 | 1.7 % |
| POST /training-plans/generate | 1 | 1.7 % |
| POST /diet-plans/generate | 1 | 1.7 % |

Photo upload is not in the mix, because it calls the billed Gemini API; the photo probe
measures it separately.

### Runs

- **Ramp:** spawn rate 10 users/s, so 500 users take 50 s. With `--reset-stats` only the
  steady phase after the ramp is counted.
- **Lengths:**
  - sizing: 500 users, 5 min;
  - baseline: 25 users, 10 min;
  - full run: 500 users, 15 min.
- **Same data and config.** Each pair of baseline and full run uses the same config and
  freshly reseeded data.
- **Percentiles** come from Locust, which stores response times rounded to 2 significant
  digits (for example 3,600 ms covers 3,550–3,649 ms).
- **Peaks:** a sampler records `docker stats` and the `pg_stat_activity` client count about
  every 2 s. The peaks below cover the steady phase only. CPU is in % of one core.

### NFR-SCALE criterion

- The aggregate p95 at 500 users may be at most 1.2 × the aggregate p95 at 25 users, with
  0 % errors.
- The p95 ratio is also reported per endpoint.
- Plan generation passes when the p95 of each generate endpoint under the 500-user load is
  ≤ 3 s.

## Sizing

500 users, 5 min steady, one run per config, seeded with 8 weeks on 2026-11-29.

| Workers × (pool + overflow) | Budget | Requests | req/s | Errors | p50 | p95 | p99 | Diet generation p95 | Peak CPU backend / postgres / locust | Peak memory backend / postgres | Peak connections |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| 1 × (20 + 20) | 40 | 9,332 | 31.0 | 0.55 % | 5,600 ms | 14,000 ms | 17,000 ms | 33,000 ms | 132 / 29 / 36 % | 178 / 306 MiB | 39 |
| 2 × (20 + 20) | 80 | 14,679 | 49.0 | 0.05 % | 34 ms | 1,400 ms | 3,000 ms | 13,000 ms | 239 / 36 / 18 % | 349 / 373 MiB | 63 |
| 4 × (10 + 10) | 80 | 15,030 | 50.0 | 0 % | 17 ms | 92 ms | 530 ms | 4,100 ms | 311 / 34 / 23 % | 602 / 290 MiB | 30 |
| **8 × (5 + 5)** | 80 | 15,107 | 50.3 | 0 % | 15 ms | **69 ms** | 320 ms | 3,000 ms | 256 / 24 / 18 % | 1,142 / 291 MiB | 28 |

- **1 and 2 workers are CPU-bound in Python.**
  - With 1 worker the backend answers only 31 of the ~50 requests/s, and requests queue for
    seconds.
  - Their failures are status 0 (no answer), not HTTP errors.
- **The database is never the limit.** PostgreSQL stays at 24–36 % CPU, and at most 63 of
  the 80 connections are open.
- **4 and 8 workers absorb the load without errors.** With 8 workers the p95 is lowest.

## Baseline and 500 users

| Config | Data | Run | Users | Steady | Requests | req/s | Errors | p50 | p95 | p99 | Peak CPU backend / postgres / locust | Peak memory backend | Peak connections |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| 4 × (10 + 10) | seeded with 8 weeks | baseline | 25 | 10 min | 1,490 | 2.5 | 0 % | 14 ms | 64 ms | 580 ms | 76 / 26 / 2 % | 591 MiB | 17 |
| 4 × (10 + 10) | seeded with 8 weeks | full | 500 | 15 min | 45,713 | 50.8 | 0 % | 16 ms | 86 ms | 410 ms | 387 / 35 / 22 % | 604 MiB | 29 |
| **8 × (5 + 5)** | seeded with 7 weeks | baseline | 25 | 10 min | 1,498 | 2.5 | 0 % | 12 ms | **47 ms** | 260 ms | 68 / 8 / 2 % | 1,123 MiB | 17 |
| **8 × (5 + 5)** | seeded with 7 weeks | full | 500 | 15 min | 45,617 | 50.7 | 0 % | 12 ms | **60 ms** | 230 ms | 303 / 25 / 15 % | 1,158 MiB | 30 |

- **NFR-SCALE ratio (aggregate p95):**
  - 4 × (10 + 10): 86 / 64 = 1.34;
  - 8 × (5 + 5): 60 / 47 = 1.28.
- **More workers speed up the baseline too,** so a faster config does not lower the ratio.

### Runs left out

Both runs stay in `scripts/loadtest/results/` with their CSVs.

- **First 8-worker full run** (2026-11-29, `w8-full-500` and its baseline `w8-baseline-25`):
  0.30 % errors, which fails the 0 % rule.
  - 138 requests got no answer in the same second (22:18:22 UTC), with `RemoteDisconnected`;
    one more was reset at 22:16:21 UTC.
  - At the same time the host-side sampler stalled for 12 s, and Locust throughput fell from
    51 to about 5 requests/s.
  - The backend logged no 5xx, no worker restarted, and nothing was killed for memory.
  - A pause of the Docker Desktop VM is the likely cause (finding F6).
- **First 8-worker rerun** (2026-11-30, `w8-full-500-rerun`, seeded with 8 weeks): thrown out.
  - The load accounts' plans ended on 2026-12-01.
  - Once a user logged that Monday's session, `GET /sessions/next` correctly answered 404
    `No session left in the active plan`, 2,700 times (5.9 % of requests). Fewer workouts were
    logged as a result.
  - On 2026-11-29, a Sunday, the next session was always on the following day, so the earlier
    runs did not hit this.
  - The load seed now defaults to 7 weeks (see "Data").

### p95 per endpoint, 8 × (5 + 5)

| Request | Baseline (25) | 500 users | Ratio |
| --- | ---: | ---: | ---: |
| GET /sessions/next | 17 | 44 | 2.59 |
| GET /nutrition/daily-summary | 14 | 36 | 2.57 |
| POST /diet-plans/generate | 740 | 1,900 | 2.57 |
| GET /training-plans/active | 12 | 30 | 2.50 |
| GET /analytics/charts/{metric} | 20 | 46 | 2.30 |
| GET /analytics/summary | 23 | 49 | 2.13 |
| GET /nutrition/suggestions | 48 | 100 | 2.08 |
| GET /diet-plans/active | 13 | 26 | 2.00 |
| GET /exercises | 13 | 25 | 1.92 |
| POST /workouts | 89 | 170 | 1.91 |
| POST /nutrition-logs | 28 | 52 | 1.86 |
| GET /foods?q= | 15 | 27 | 1.80 |
| POST /training-plans/generate | 51 | 87 | 1.71 |
| POST /body-metrics | 46 | 53 | 1.15 |
| POST /auth/refresh | – | 34 | – |
| **Aggregated** | 47 | 60 | **1.28** |

`POST /auth/refresh` has no baseline, because the 10-minute baseline ends before the first
refresh at 12 minutes.

With 4 × (10 + 10), 13 of the 14 endpoints in both runs were above 1.2 as well; only
`POST /training-plans/generate` stayed under (1.09). Diet generation had a p95 of 1,300 ms at
25 users and 3,600 ms at 500 users (p99 7,900 ms).

## Pool exhaustion

One extra run with a deliberately tiny pool: 1 worker, pool 2 + 0, timeout 2 s, 500 users,
2 minutes (`results/2026-11-29-pool-exhaust/`).

- **The API answers 500 `internal_error`.** The backend log has 1,562 answers of 500 and
  none of 503. Every one is `sqlalchemy.exc.TimeoutError: QueuePool limit of size 2 overflow 0
  reached`, which reaches the generic `_unhandled_error_handler`.
- **No `Retry-After` header is sent.** api-rules.md expects `503 service_unavailable` with
  `Retry-After` for an exhausted pool.
- **The log floods.** Each timeout writes a full traceback: 28 MB in about 3 minutes.
  `backend-excerpt.txt` keeps the counts and one traceback.
- **Locust counted 12.96 % failed requests.** On top of that, 660 logins in `on_start` got the
  same 500 and show as task exceptions.

## Photo analysis

The photo probe (`scripts/loadtest/photo_probe.py`) runs in its own container:

- **Network:** `tc netem` shapes the container's egress (the upload); the downlink is
  unshaped, since the answer is small JSON. Profiles (questions.md `[T-04] 4g-profile`):
  - 4G: 2 Mbit/s, 100 ms delay, about 100 ms RTT;
  - Slow 4G (Lighthouse): 750 kbit/s, 150 ms delay;
  - Wi-Fi / unshaped: no shaping.
- **Requests:** 20 photos, one at a time, as one load user. Each `POST /meals/recognitions`
  is timed from the start of the request to the full answer, then discarded with `DELETE`
  (all 80 deletes answered 204).
- **Gemini:** the calls go to the real Gemini API through ai-service (`gemini-3.1-flash-lite`,
  medium resolution, minimal thinking).
- **Encoding:** photos are re-encoded the way the app sends them. `scan.tsx` uses
  expo-image-picker quality 0.7 without resizing, so the probe writes JPEG quality 70 at the
  source resolution.
- **Throttling check:** the profiles were checked without Gemini, with a 1 MB non-image
  upload that the backend refuses (422) after reading it. It took 4.38 s on 4G (4.00 s
  expected from the rate) and 11.37 s on Slow 4G (10.67 s expected).

| Photos | Profile | Size median / max | Median | p95 | Max | Upload share | size × 8 / rate, median | ≤ 10 s |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| (b) eval photos upscaled to 4032 px (underestimate) | **4G** | 0.50 / 1.04 MB | 4.81 s | **7.28 s** | 7.65 s | 0.56 | 1.99 s | PASS |
| (b) eval photos upscaled to 4032 px (underestimate) | Wi-Fi / unshaped | 0.50 / 1.04 MB | 2.14 s | 2.65 s | 2.71 s | – | – | PASS |
| (b) eval photos upscaled to 4032 px (underestimate) | Slow 4G (info) | 0.50 / 1.04 MB | 7.86 s | 13.62 s | 14.59 s | 0.73 | 5.30 s | info: over 10 s |
| (a) eval photos, 1280 px (lower bound) | 4G | 0.10 / 0.22 MB | 3.27 s | 4.35 s | 4.62 s | – | 0.41 s | PASS |

- **Upload share** = (shaped median − unshaped median) / shaped median.
  - 4G: (4.81 − 2.14) / 4.81 = 0.56.
  - Per photo, 4G added 2.80 s (median) over unshaped. Of that, 2.01 s is the transfer at
    2 Mbit/s; the rest is round trips and TCP slow start.
- **(b) is an underestimate.** No camera originals were available, so row (b) upscales the
  20 D-05 eval photos (1280 px) to 4032 px on the longest side. Upscaled detail compresses
  better than real detail: 0.5 MB, where a 12 MP phone photo at quality 0.7 is usually about
  2–3 MB. The team accepted this fallback on 2026-11-30.
- **(a) is close to a resized upload.** The eval photos at 1280 px are about what the app
  would send after a resize to `MAX_SIDE_PX` (1024).

## Findings

| # | Owner | Finding | Evidence | Proposal |
| --- | --- | --- | --- | --- |
| F1 | API (Maksym) | An exhausted pool returns `500 internal_error` without `Retry-After`, not `503 service_unavailable` (api-rules.md), and logs a traceback per request. The contract has no `service_unavailable` code; openapi's `ServiceUnavailable` describes only `ai_unavailable`. | Pool exhaustion | A handler for `sqlalchemy.exc.TimeoutError` in `backend/app/core/errors.py` that answers 503 with `Retry-After` and logs one line; a contract PR (API + APP) for the code. Fixed: that handler now answers 503 `service_unavailable` with `Retry-After: 1` and logs one warning line without a traceback; the contract has the code. Not re-measured. |
| F2 | API (Maksym) | Diet generation is CPU-heavy (p50 260–420 ms per call even at 25 users, against 37–42 ms for training generation) and runs in the anyio thread pool inside the worker's event-loop process. Its p95 at 500 users is 3.6 s with 4 workers and 1,900 ms with 8; p99 4,300 ms. | Baseline and 500 users | A process pool or a limit of concurrent generations per worker in `backend/app/services/diet_plans.py`, so one generation does not slow every other request on that worker. |
| F3 | API (Maksym); criterion: team | NFR-SCALE fails with every config: aggregate ratio 1.34 (4 workers) and 1.28 (8 workers), 13 of 14 endpoints above 1.2. The backend is CPU-bound (peaks of 303 % with 8 workers and 387 % with 4 workers, in % of one core), while in the full runs PostgreSQL stays at or below 35 % CPU and uses at most 30 of 80 connections. | Sizing, Baseline and 500 users | Less CPU per request (F2 first). questions.md `[T-04] scale-criterion` asks whether the criterion stays as written. |
| F4 | APP (Oleksandr) | Risk: `scan.tsx` uploads the full camera resolution at quality 0.7. Measured photos pass on 4G (p95 7.28 s), but they are an underestimate. A real 2–3 MB photo needs about 8–12 s to upload at 2 Mbit/s, plus about 2 s on the server, so probably 10–14 s. | Photo analysis | Resize to `MAX_SIDE_PX` (1024) on the longer side before upload. ai-service shrinks it to that size anyway, so accuracy is unaffected; row (a) shows a p95 of 4.35 s at that size. |
| F5 | DATA (Kyryl) | The backend service in Z-01's `docker-compose.prod.yml` sets no `WEB_CONCURRENCY` or pool variables, so production would run 1 worker (p95 14 s at 500 users). | Sizing | After Z-01 is merged: add the production values above to that service. |
| F6 | DATA (Kyryl), info | One full run was left out of the results: the first 8-worker full run on 2026-11-29 lost 139 requests (0.30 %) in a pause of the Docker Desktop VM. The backend logged no error, and the host-side sampler stalled at the same moment. | Runs left out | Run the load test on a dedicated machine, or with Locust on a second one, when the results must be repeatable. |

## Limits

- **No proxy.** Every run went directly to the backend, because Z-01 was not merged. The proxy
  adds TLS and a hop, a few milliseconds per request.
- **One machine.** Locust, the backend, PostgreSQL and MongoDB share one 12-vCPU VM.
  - Locust used about 20 % of one core at 500 users.
  - A pause of that VM caused the incident in the first 8-worker full run.
- **No camera originals.** Row (b) is an underestimate (see "Photo analysis"), and each
  photo profile ran once.
- **Small baselines.** They have about 1,500 requests each. Percentiles are rounded to 2
  significant digits.
- **Two kinds of data.** The 4-worker pair, the sizing runs and the pool exhaustion run were
  seeded with 8 weeks on 2026-11-29; the 8-worker pair with 7 weeks on 2026-11-30. 7 weeks
  hold one week less history for four of the six personas (see "Data").

## How to rerun

From the repository root, in Git Bash or another POSIX shell:

1. **Start the stack and load the data.**

   ```bash
   docker compose up -d
   cd backend && uv run alembic upgrade head && uv run python -m app.db.seed && cd ..
   ```

2. **Run one Locust run.** `run.sh` reseeds the load users, recreates the backend with the
   given workers and pool, samples `docker stats` and `pg_stat_activity`, runs Locust headless
   with `--reset-stats` and prints the summary. Results go to
   `scripts/loadtest/results/<date>-<LABEL>/`.

   ```bash
   export WEB_CONCURRENCY=8 DB_POOL_SIZE=5 DB_MAX_OVERFLOW=5 DB_POOL_TIMEOUT=10
   LABEL=w8-baseline-25 USERS=25 SPAWN=10 STEADY=600 bash scripts/loadtest/run.sh
   LABEL=w8-full-500 USERS=500 SPAWN=10 STEADY=900 bash scripts/loadtest/run.sh
   ```

3. **Compare a baseline with a full run.**

   ```bash
   python scripts/loadtest/report.py compare scripts/loadtest/results/<baseline> scripts/loadtest/results/<full>
   ```

4. **Pool exhaustion:**

   ```bash
   WEB_CONCURRENCY=1 DB_POOL_SIZE=2 DB_MAX_OVERFLOW=0 DB_POOL_TIMEOUT=2 \
     LABEL=pool-exhaust USERS=500 SPAWN=10 STEADY=120 bash scripts/loadtest/run.sh
   ```

5. **Photo probe.** This step is billed: it needs `GEMINI_API_KEY` in `.env` and ai-service
   running. Put camera originals of at least 2,000 px in `ai-service/eval/photos_fullres/`
   (gitignored); when the folder is empty, the probe falls back to upscaled eval photos.

   ```bash
   export MSYS_NO_PATHCONV=1
   C="docker compose -f docker-compose.yml -f scripts/loadtest/docker-compose.loadtest.yml"
   $C run --rm photo-probe selftest --profile 4g            # not billed: checks the throttling
   $C run --rm photo-probe run --profile 4g --set fullres   # also unshaped, slow4g; --set eval
   $C run --rm photo-probe summary
   ```

The CSVs, `meta.json`, `summary.json` and short logs of every run are committed under
`scripts/loadtest/results/`. The HTML reports (about 1 MB each) and full backend logs are
not; see `scripts/loadtest/.gitignore`.
