# Local setup

This guide gets the project's databases running on your machine. Follow the steps in order.

## Requirements

- Git
- Docker Desktop, running (wait for "Engine running")
- VS Code; accept the prompt to install the recommended extensions
- Windows: use the Git Bash terminal in VS Code (Terminal → dropdown next to + → Git Bash)
- uv (Python package manager): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` in PowerShell, then restart the terminal

## 1. Clone the repo

```bash
git clone https://github.com/Kaleefff/fitplan.git
cd fitplan
```

## 2. Create your `.env`

```bash
cp .env.example .env
```

Open `.env` and set your own passwords: the owner ones and the application role ones (`POSTGRES_APP_PASSWORD`, `MONGO_APP_PASSWORD`; see "Database roles" below). Docker Compose reads only `.env`, never `.env.example`.
`.env` is in `.gitignore` and must never be committed. Check with `git check-ignore .env`; it should print `.env`.
Set `JWT_SECRET` as well (the command is in the comment above it); without it, or with one shorter than 32 bytes, the backend does not start and its log names the variable.

## 3. Start the services and create the schema

```bash
docker compose up -d --build
docker compose ps
```

After about 15 seconds `fitplan-postgres`, `fitplan-mongo` and `fitplan-backend` should show `healthy`, and `fitplan-mailpit` should be up. `fitplan-scheduler` (background jobs such as the expired-photo cleanup, every 15 minutes) should be up with no health status; run only one instance of it.

The PostgreSQL schema is created by the Alembic migrations, and the reference data (muscle groups, injury types, allergens, food categories, exercises with their muscle groups and injury exclusions, foods with their categories and allergens) by the seed loader:

```bash
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.db.seed
cd ..
```

The loader can be run any time; a second run reports every row as `unchanged`.
To change the exercise seed (DATA): edit `database/seed/exercise.csv` or `injury_type_excluded_exercise.csv`, load it, then regenerate the coverage report with `uv run python -m app.db.exercise_coverage` (from `backend/`) and commit `database/seed/exercise_coverage.md`; a test fails when the report is out of date or a goal's main group has no eligible exercise.

To change the food seed (DATA): edit `database/seed/food_item.csv`. Every row cites its values per 100 g in `source`: `FDC:<id>` for USDA FoodData Central, `SLV:<number>` for the Swedish Food Agency (Livsmedelsverket, CC BY 4.0, credit it as the source). `is_active` is not in the file, so deactivating a food in the database survives a reload. Then regenerate the report with `uv run python -m app.db.food_check` (from `backend/`) and commit `database/seed/food_coverage.md`; it exits 1 and a test fails when a food breaks the kcal rule of `algorithms.md` 0 or the portion rule, or a meal slot has no food for a diet type. A test also runs the diet generator over the seed for every goal, diet type and meals per day.

One-time switch (DB-03): a database that still has rows from the removed `database/dev/temporary_training_seed.sql` keeps its exercise ids, but `Plank` stays behind as a "Temporary seed" row. Reset it, which deletes local data: `docker compose down -v && docker compose up -d`, then apply the migrations and load the seed again.

One-time switch (MongoDB 8.2 pin): if `fitplan-mongo` keeps restarting and `docker compose logs mongo` shows `Invalid featureCompatibilityVersion … version: "8.3"`, the volume was created by `mongo:8` (8.3), which 8.2 cannot open. The volume only holds the 6-hour recognition buffer, so remove it: `docker compose rm -sf mongo && docker volume rm fitplan_mongo_data && docker compose up -d`.

## 4. Check that it works

Replace the user and password with the values from your `.env`.

```bash
docker exec fitplan-postgres psql -U fitplan -d fitplan -c "\dt"
docker exec fitplan-mongo mongosh -u fitplan -p YOUR_PASSWORD --authenticationDatabase admin --quiet --eval "db.getSiblingDB('fitplan').meal_recognitions.getIndexes()"
```

Expected: 36 tables plus `alembic_version`, and 3 indexes on `meal_recognitions` (`_id_`, `expiresAt_1`, `userId_1_status_1`).

The backend and the mail catcher:

```bash
curl http://localhost:8000/api/v1/health
```

Expected: `postgres` and `mongo` are `ok`. The Mailpit inbox (mails sent by the backend, e.g. password reset) is at http://localhost:8025.

## 5. Connect from tools

| Tool                      | Settings                                                                         |
| ------------------------- | -------------------------------------------------------------------------------- |
| DBeaver (PostgreSQL)      | Host `localhost`, port `5432`, database `fitplan`, user and password from `.env` |
| MongoDB Compass / mongosh | `mongodb://USER:PASSWORD@localhost:27017/?authSource=admin`                      |

PostgreSQL, MongoDB and Mailpit listen on the loopback only (`127.0.0.1` and `::1`, M18), so connect from the machine that runs Docker. The backend port listens on every interface, because the phone on the LAN calls the API there.

## Database roles

Two logins per database (M1). The backend and the scheduler never log in as the owner:

| Login | PostgreSQL | MongoDB | Used by |
| --- | --- | --- | --- |
| Owner (`POSTGRES_USER`, `MONGO_USER`) | superuser, owns the schema | root | Alembic, the seed loaders (`seed`, `demo_seed`, `load_seed`), `deletion_audit`, `query_review`, pytest, psql and DBeaver; in prod the `migrate` and `backup` services |
| Application (`POSTGRES_APP_USER`, `MONGO_APP_USER`, default `fitplan_app`) | `SELECT`, `INSERT`, `UPDATE`, `DELETE` on the tables, `USAGE` on the sequences; cannot create, alter, drop or truncate | `readWrite` on `fitplan` only (stored in `admin`) | the `backend` and `scheduler` containers |

Use another name and password for the application role than for the owner. A new volume gets the application role from `database/postgres-init/01_app_role.sh` and `database/mongo-init/02_app_user.js`; tables the migrations create later get its grants through `ALTER DEFAULT PRIVILEGES`. Nothing the backend or the scheduler runs needs more than that: a tool that changes the schema or reloads data runs from the host with the owner, never by widening the application role.

One-time switch (M1), for volumes created before the roles. Add the four `*_APP_*` lines of `.env.example` to `.env` with your own passwords (until then `docker compose` stops with a message naming the variable), then:

```bash
docker compose up -d                  # recreates postgres and mongo with the new variables
scripts/db_app_roles.sh               # creates the role and the user; safe to run again
docker compose up -d --force-recreate backend scheduler
```

`scripts/db_app_roles.sh` runs the same init scripts in the running containers. Each run sets the passwords from `.env` again and changes nothing else, so it is also how a changed application password is applied. Check it with `docker exec fitplan-postgres psql -U fitplan -d fitplan -c "\du"`: `fitplan_app` has no attributes, the owner is `Superuser`. The production-like stack needs nothing by hand: `scripts/prod.sh up` runs the script itself.

The four `*_APP_*` variables are required on purpose: a fallback to the owner would keep the backend a superuser without anyone noticing. The MongoDB init scripts name the database `fitplan` directly, as `MONGO_DB` does by default; a deployment with another `MONGO_DB` changes both scripts too. `01_app_role.sh` sets the password with `ALTER ROLE … PASSWORD`; PostgreSQL logs no statement that succeeds, and the statement only fails on a broken role name, in which case the default `log_min_error_statement` would log it with the password. That risk is accepted; the alternative would be to send a SCRAM hash computed by the script.

## Daily use

| Command                                          | What it does                                                           |
| ------------------------------------------------ | ---------------------------------------------------------------------- |
| `docker compose up -d`                           | Start all services in the background                                   |
| `docker compose up -d --build backend scheduler` | Rebuild the backend and the scheduler after pulling backend changes    |
| `docker compose stop`                            | Stop them; data is kept                                                |
| `docker compose down`                            | Remove the containers; data is kept in volumes                         |
| `docker compose down -v`                         | Remove the containers **and all data**                                 |
| `docker compose logs backend`                    | Show a service's log (`postgres`, `mongo`, `mailpit`, `scheduler` too) |

To run the backend with `uv run uvicorn` instead, stop the container first (`docker compose stop backend`) or change `BACKEND_PORT`, since both use port 8000.

## After the schema changes

The schema is managed by Alembic (`backend/alembic/`) and the reference data by `database/seed/`. After pulling, apply new migrations and seed changes:

```bash
cd backend
uv run alembic upgrade head
uv run python -m app.db.seed
```

To change the schema (DATA): edit the models in `backend/app/db/models/`, then run `uv run alembic revision --autogenerate -m "short description"`, review the generated file, and run `uv run alembic upgrade head`. `uv run alembic check` reports whether the models and the database still differ.

One-time switch (DB-01): a database created by the old `database/init/01_schema.sql` has no Alembic history. Reset it, which deletes local data:

```bash
docker compose down -v
docker compose up -d
cd backend && uv run alembic upgrade head
```

## Production-like stack (Z-01)

The same services behind a TLS reverse proxy, with secrets outside the repository and a daily backup. It is meant for the demo server and the release build (Z-02), not for development: the dev stack above stays as it is, and both can run side by side.

`docker-compose.prod.yml` is an override of `docker-compose.yml`, used only through `scripts/prod.sh` (Git Bash on Windows). It is the production profile: Compose profiles cannot remove published ports, an override can. It runs as its own Compose project, `fitplan-prod`, so its containers, volumes and network are separate from dev, and `scripts/prod.sh down -v` never deletes dev data.

What changes compared with dev:

- Only the proxy (nginx) publishes a port: HTTPS on `HTTPS_PORT` (default 443). Nothing listens on plain HTTP. PostgreSQL, MongoDB, the backend, ai-service and Mailpit are reachable only inside the compose network.
- The proxy allows TLS 1.2 and 1.3 only, sends HSTS once on every response, limits bodies to 10 MB (the backend still enforces 1 MiB and 9 MiB on the photo upload), and is the hard rate limit of the auth routes (`api-rules.md`): register, login, forgot password, password reset and `POST /users/me/{email,password,delete}`, 30 per minute per client IP with a burst of 10, then 429 `rate_limited` with `Retry-After: 60`. The app's own limit (10 per 60 s) normally answers first.
- The backend trusts `X-Forwarded-For` only from the proxy's fixed address (`FORWARDED_ALLOW_IPS`), so the rate limits see the client's IP. On Docker Desktop (Windows, macOS) every client on the host or the LAN reaches the proxy from Docker's gateway, so all of them share one IP in both limits; on a Linux host the real client IPs come through.
- A one-shot `migrate` service applies the migrations and loads the reference data before the backend and the scheduler start, so a clean instance comes up complete.
- Mailpit is an internal SMTP sink only; password reset mail is not delivered anywhere. That is accepted for the thesis demo. Mailpit keeps each reset mail (full email, first name, the reset link) until its container is recreated or 500 newer messages push it out; deleting the account does not remove it, and the link dies with the account. A real relay is set by changing `SMTP_HOST`/`SMTP_PORT` of the backend in `docker-compose.prod.yml` (a value in `prod.env` does not apply: the compose `environment` that points at `mailpit` wins over `env_file`); a relay that needs a login or STARTTLS also needs SMTP settings the backend does not have yet.
- Logs: every service logs to json-file, 10 MB × 5 files, so the access logs that hold client IP addresses are bounded by size (about 50 MB per service), not by days. That is enough for the demo; a limit in days would need a log shipper and is out of scope.
- A `backup` service writes a database dump and a photo archive every day.

### Prerequisites

- Docker and Git Bash (Windows), as for the dev stack; `openssl` comes with Git for Windows.
- Port 443 free on the host, or set `HTTPS_PORT` in the env file. For a phone on the LAN, the host firewall must allow inbound TCP on that port.

### The secrets folder

Everything secret lives in one folder outside the repository, by default `../fitplan-secrets` next to the repo folder:

```text
fitplan-secrets/
├── prod.env           every variable of .env.example with its own strong values, plus the Z-01 ones
└── tls/
    ├── fullchain.pem  certificate (and chain)
    └── privkey.pem    private key
```

Another place works too: `export FITPLAN_ENV_FILE=/path/to/prod.env`; `tls/` is always next to that file. Create `prod.env` from `.env.example` and set at least `POSTGRES_PASSWORD`, `MONGO_PASSWORD`, `POSTGRES_APP_PASSWORD`, `MONGO_APP_PASSWORD` and `JWT_SECRET` (for each: `python -c "import secrets; print(secrets.token_urlsafe(48))"`) and `GEMINI_API_KEY`. The Z-01 variables (`SITE_HOST`, `HTTPS_PORT`, `BACKUP_DIR`, `BACKUP_INTERVAL_HOURS`, `BACKUP_KEEP`) are described at the end of `.env.example`. The host and port lines of `.env.example` (`POSTGRES_HOST=localhost` and so on) may stay: compose sets the container addresses itself.

`scripts/prod.sh up` runs `scripts/check_prod_env.sh` first. It stops with a message when the file is missing or inside the repository, `tls/` is incomplete, a database name, user or password is empty, a password is the placeholder `X`, an application role has the owner's name or password ("Database roles" above), or `JWT_SECRET` is shorter than 32 bytes; an empty `GEMINI_API_KEY` is only a warning (photo analysis then answers 503). It never prints a value. Keep a copy of the secrets folder somewhere safe: the backups do not contain it.

### Certificate

```bash
scripts/gen_cert.sh 192.168.1.50      # the LAN IP (or host name) the phone uses; default $SITE_HOST
```

It writes a self-signed certificate (825 days, valid for `localhost`, `127.0.0.1` and the given host) to `tls/`, and refuses to overwrite an existing one unless `--force` is given. A server with a real domain puts its own certificate (for example Let's Encrypt) at the same two paths instead. An Android release build does not trust a self-signed certificate (`questions.md` [Z-02] self-signed-cert).

### Commands

| Command                                   | What it does                                                                         |
| ----------------------------------------- | ------------------------------------------------------------------------------------ |
| `scripts/prod.sh up`                      | Check the env file, start the databases, apply the application roles, build and start the stack |
| `scripts/prod.sh ps`                      | Status; all services `healthy`, `migrate` `Exited (0)`, the scheduler without health |
| `scripts/prod.sh logs [-f] [service]`     | Logs, e.g. `logs -f proxy`                                                           |
| `scripts/prod.sh down`                    | Remove the containers; data is kept in the `fitplan-prod_*` volumes                  |
| `scripts/prod.sh down -v`                 | Remove the containers **and all production data** (backups in `BACKUP_DIR` stay)    |
| `scripts/prod.sh backup`                  | One backup now                                                                       |
| `scripts/prod.sh restore-test [dump]`     | Restore a backup into a throwaway database and compare it with the live data         |
| `scripts/prod.sh compose <args>`          | Any other `docker compose` command on this stack                                     |

Check it: `curl -sk https://localhost/api/v1/health` answers with `postgres` and `mongo` `ok`, and `curl http://localhost:8000/api/v1/health` cannot connect (while the dev stack is stopped). The demo users load with `scripts/prod.sh compose run --rm migrate python -m app.db.demo_seed`. The API documentation stays at `/api/v1/docs` and `/api/v1/openapi.json` for the thesis demo; blocking them is one nginx `location` in `deploy/nginx/default.conf`.

The phone reaches the stack at `https://<LAN IP>/api/v1`: set `EXPO_PUBLIC_API_URL=https://192.168.1.50/api/v1` in `mobile/.env` (the IP must be in the certificate, see above).

### Backups

The `backup` service (`scripts/backup/pg_backup.sh`) writes one pair every `BACKUP_INTERVAL_HOURS` (default 24) into `BACKUP_DIR` (default `./backups`, which git ignores):

- `fitplan_<UTC yyyymmddTHHMMSSZ>.dump`: `pg_dump -Fc --no-owner` of the database, checked with `pg_restore --list` before it gets its name;
- `photos_<same stamp>.tar.gz`: the meal photos (the `photo_data` volume), which are kept until account deletion and are not in the database.

The newest `BACKUP_KEEP` pairs (default 7) are kept; older ones are deleted only after a new pair has succeeded, and a failed run deletes nothing. A backup is due an interval after the newest one, so restarting the stack does not add backups. Each run logs one line (`scripts/prod.sh logs backup`), and the service is unhealthy when the last run failed or the newest backup is older than the interval plus an hour. In real use put `BACKUP_DIR` on another disk (an absolute path in `prod.env`, e.g. `BACKUP_DIR=E:/fitplan-backups`), since a backup on the same disk is lost with it. On a Linux host the files belong to root with mode 600; they hold personal data.

Not backed up: MongoDB, which only holds the 6-hour buffer of unconfirmed photo recognitions (`docs/database/mongo_buffer.md`); a restore loses at most the recognitions in progress, and users take the photo again. The secrets folder is not backed up either (see above).

### Restore test

```bash
scripts/prod.sh backup
scripts/prod.sh restore-test        # or: restore-test fitplan_<stamp>.dump, or a path to a dump
```

It restores the dump into a throwaway `postgres:17` container (no network, no volume, removed afterwards) with `pg_restore --exit-on-error --no-privileges` (the throwaway server has no application role to grant to), then compares it with the live database: the same `alembic_version`, the same tables, and the exact row count of every table; it also unpacks the photo archive and compares the file count with the live photos. It prints a table of the checks and ends with `restore test: PASS` (exit 0) or `FAIL` (exit 1). It compares with live data, so run it right after a backup while nobody changes data. It never writes to the live stack.

### Restoring production from a backup

There is no script for this on purpose: it replaces the live data. From the repository root, with the stamp of the backup to restore and `BACKUP_DIR` at its default:

```bash
scripts/prod.sh compose stop backend scheduler backup
# the database: drops and recreates every object of the dump
scripts/prod.sh compose exec -T postgres sh -c \
  'pg_restore --clean --if-exists --no-owner --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < backups/fitplan_<stamp>.dump
# the photos: unpacked over the photo volume
scripts/prod.sh compose run --rm --no-deps -T --entrypoint sh backend \
  -c 'tar -xzf - -C /data/photos' < backups/photos_<stamp>.tar.gz
scripts/prod.sh up
```

`scripts/prod.sh up` runs the migrations again, which brings an older backup up to the current schema, and applies the application roles again. Photos uploaded after the backup stay in the volume; the cleanup job removes the ones no row references. Then `scripts/prod.sh restore-test fitplan_<stamp>.dump` should pass.

A restore brings back every account deleted after the backup's stamp, since nothing records deletions to replay them: delete those accounts again. A deleted user stays in the backups for up to 7 days (`BACKUP_KEEP=7`, one backup every 24 h).

## Git workflow

- Never commit to `main`; it is protected.
- `git switch main && git pull`, then a branch named by task: `db/DB-02-reference-seeds`, `api/B-03-auth`, `app/M-04-login`, `docs/...`.
- Small commits with clear messages; push the branch and open a Pull Request. Someone else reviews and merges it (`CLAUDE.md`).
