# GDPR deletion audit (T-08)

Audit of FR-U5 ("Delete the account with all related data (GDPR)"). It checks that the
account deletion built in B-05 (`POST /users/me/delete`) leaves nothing of the user in
PostgreSQL, MongoDB, the photo volume or the logs, and it lists every copy that outlives
the deletion, with its owner and retention.

Run on 2026-11-30 against `main` at `9512710` plus the T-08 changes, on the
production-like stack (Z-01, `scripts/prod.sh`).

**Verdict: PASS** (details in [Verdict](#verdict)). The deletion removes every row of the
user in all 29 user-owned tables, the MongoDB buffer and the photo folder, and the logs
never contain the email. The copies that remain are outside the live stores. Each one is
bounded or owned by a named role, and listed in [Residual copies](#residual-copies). Five
findings stay open (F2, F4–F7), none of which blocks FR-U5.

## Setup

| | |
| --- | --- |
| Machine | Windows 10 Education 10.0.19045, Docker Desktop (WSL2), Engine 29.9.3, Compose 5.7.1 |
| Stack | `docker-compose.yml` + `docker-compose.prod.yml`, project `fitplan-prod`, through `scripts/prod.sh`; TLS proxy on `https://localhost` |
| Images | backend and ai-service `python:3.12-slim`, `postgres:17`, `mongo:8.2.12`, `nginx:1.30.8-alpine`, `axllent/mailpit:latest` (v1.32.0) |
| Backups | `BACKUP_INTERVAL_HOURS=24`, `BACKUP_KEEP=7` (the defaults) |
| Gemini | `gemini-3.1-flash-lite`, paid tier (D25) |

## Inventory

Every place the app writes data of a user, and how the deletion reaches it.
`backend/app/services/account.py` `AccountService.delete` deletes the `app_user` row
first, then purges the MongoDB buffer, then the photo folder. A failure of either later
step is logged, and the photo cleanup job (DB-07) removes what is left.

| Store | Place | Data of the user | Removed by |
| --- | --- | --- | --- |
| PostgreSQL | `app_user` | email, name, surname, password hash, timezone | `DELETE FROM app_user` |
| PostgreSQL | 15 tables with `user_id`: `body_metrics`, `device_push_token`, `diet_plan`, `exercise` (custom exercises, FR-P10), `injury`, `notification`, `oauth_identity`, `password_reset_token`, `progress_report`, `refresh_token`, `reminder`, `training_plan`, `user_allergen`, `user_excluded_food`, `user_profile` | profile, plans, health data, tokens, settings | `ON DELETE CASCADE` from `app_user` |
| PostgreSQL | 13 child tables: `exercise_muscle_group`, `injury_type_excluded_exercise`, `meal`, `meal_food_item`, `training_session`, `session_exercise`, `workout_log`, `workout_log_exercise`, `workout_set`, `nutrition_log`, `nutrition_log_food_item`, `personal_record`, `plan_adjustment` | plan contents, workouts, meals | cascades from the tables above. The 4 FKs to `exercise` are deferred (D26), so the single `DELETE` succeeds when a custom exercise is used in a plan or a log |
| PostgreSQL | 7 reference tables: `allergen`, `food_category`, `food_item`, `food_item_allergen`, `food_item_category`, `injury_type`, `muscle_group`; and library exercises (`exercise.user_id IS NULL`) | none | not deleted (reference data) |
| MongoDB | `fitplan.meal_recognitions` (TTL 6 h) | pending recognitions: `userId`, photo URL, recognised items | `purge_user(user_id)`; otherwise TTL |
| Photos | `PHOTO_DIR/meals/<user id>/` | meal photos, EXIF stripped at upload | `delete_user_photos` (`backend/app/db/photo_cleanup.py`); the cleanup job removes leftovers |
| Logs | container stdout | the user id ("Account N deleted"); client IP in the access logs. Never the email (CLAUDE.md; F1) | not deleted; see [Residual copies](#residual-copies) |
| Backups | `BACKUP_DIR` | a full `pg_dump` and a photo archive | not deleted; see [Residual copies](#residual-copies) |
| Mailpit | in-container store | the password reset mail | not deleted; see [Residual copies](#residual-copies) |
| Gemini | Google | the meal photo and the label list, at analysis time | not deletable by the app; see [Residual copies](#residual-copies) |
| Backend memory | auth rate limiter | client IP per route | process restart (F4) |
| Phone | AsyncStorage, SecureStore, image caches | drafts, scan under review, refresh token, photos | the app on deletion; caches not cleared (F6) |

The test `test_every_table_is_reachable_from_app_user_or_listed_as_reference` keeps this
list complete. A new table fails it until the table is either reachable from `app_user`,
so the cascade and the audit cover it, or added to `REFERENCE_TABLES` in
`backend/app/db/deletion_audit.py`.

**Photos and Gemini.** The backend re-encodes the photo without metadata
(`backend/app/services/photos.py`) and only then passes it to `ai-service`. `ai-service`
keeps it in memory and sends it to Gemini together with the list of recognition labels,
at analysis time only. No user data, allergies or ids are sent (`api-rules.md`, D25).
Neither service stores the photo anywhere except `PHOTO_DIR/meals/<user id>/`.

## Method

### Audit tool

`backend/app/db/deletion_audit.py` checks one user id and email and is strictly
read-only: SQL `SELECT`s inside a `READ ONLY` transaction that is rolled back, MongoDB
`countDocuments`, a directory listing and file reads. It never deletes anything.

- **PostgreSQL, FK walk.** It walks the foreign keys of `Base.metadata` from `app_user`,
  so every table reachable from the user is counted, including ones added later. A child
  table counts a row if any of its paths leads to the user; the paths are joined with
  `OR` (for example `session_exercise` through the training plan or through a custom
  exercise). Library exercises have no user and are excluded.
- **PostgreSQL, email.** `app_user` by `lower(email)`, and every text, JSON and array
  column of all 36 tables searched for the email.
- **MongoDB.** `countDocuments({"userId": <id>})` in every collection except `system.*`.
- **Photos.** Whether `PHOTO_DIR/meals/<id>/` exists, and the number of files in it.
- **Logs** (`--log FILE`, repeatable). A line with the email is a failure; a line naming
  the user id is reported as `info`, because a pseudonymous id is allowed.

It prints every query it ran and exits 0 when nothing is left, 1 when something is left,
and 2 on a usage error. The email is never printed (`email given as <email>`).

In the production-like stack:

```sh
scripts/prod.sh compose exec -T backend python -m app.db.deletion_audit \
  --user-id <id> --email <email> [--log /path/in/container]
```

The command uses `python -m`, not `uv run`. The prod image runs as the non-root user
`fitplan` with no writable uv cache, so `uv run` fails with "failed to create directory
`/home/fitplan/.cache/uv`: Permission denied". The image's virtualenv is on `PATH`, so
`python` runs the same code. In development: `cd backend && uv run python -m
app.db.deletion_audit …`.

### Automated tests (CI)

| File | Tests | What |
| --- | --- | --- |
| `backend/tests/db/test_deletion_audit.py` | 24 | the audit tool on SQLite and fakes: walk counts with a cross-user reference, printed SQL, email search across JSON and array columns, MongoDB, photos, the user-id pattern, logs, exit codes |
| `backend/tests/db/test_session_parameters.py` | 2 | F1: a failed statement's message has no bound parameters; the API engine hides them |
| `backend/tests/db/test_account_deletion.py` | 3 | the B-05 test; the coverage guard above; a full-data test |

In the full-data test, two demo personas get rows in **every** user-owned table (the
test fails if any table has none). The rows come through the API, apart from the three
tables no code writes yet (`device_push_token`, `oauth_identity`,
`injury_type_excluded_exercise`), which get one row each by SQL. The test also leaves
one recognition pending in MongoDB and confirms another.

After one persona is deleted through the API:
- the audit is clean;
- every count of the other persona is unchanged, including their buffer document and photos;
- library exercises remain;
- no log record of the flow, SQL statements included, contains either email.

All 29 tests pass.

### Live run

On the production-like stack, through the API (`https://localhost/api/v1`):

1. Register a throwaway user (`t08-audit-<date>@example.com`, id 1). Give it a profile,
   a generated and accepted training plan and diet plan, one workout, one body metric,
   one nutrition log, a password reset request, and one meal photo recognition (one
   billed Gemini call) confirmed into a nutrition log with its photo.
2. `scripts/prod.sh backup`.
3. Audit, then `POST /users/me/delete` (204), then log in again (401
   `invalid_credentials`), then audit again.
4. `compose logs --no-color --timestamps` of every service, saved outside the
   repository, copied into the backend container, audited with `--log`, then removed
   from the container.
5. Mailpit's API queried from inside the compose network; the UI port is not published.
6. The backup from step 2 restored into a throwaway `postgres:17` container with no
   network and no volume (as `scripts/restore_test.sh` does); counts read; container
   removed.

A progress report was not created live: `POST /reports` answered 422
`insufficient_data`, because FR-R5 needs 7 days of data. The full-data test covers
`progress_report`.

## Results

### Database, buffer and photos

First and last lines of each run:

```
T-08 deletion audit of user 1 (email given as <email>), read-only
...
before:  result: 20 place(s) still hold data of the user      (exit 1)
after:   result: nothing left of the user                     (exit 0)
```

| Store | Place | Before | After |
| --- | --- | ---: | ---: |
| PostgreSQL | app_user (by id) | 1 | 0 |
| PostgreSQL | body_metrics (FK walk) | 1 | 0 |
| PostgreSQL | device_push_token (FK walk) | 0 | 0 |
| PostgreSQL | diet_plan (FK walk) | 1 | 0 |
| PostgreSQL | exercise (FK walk) | 0 | 0 |
| PostgreSQL | injury (FK walk) | 0 | 0 |
| PostgreSQL | notification (FK walk) | 0 | 0 |
| PostgreSQL | oauth_identity (FK walk) | 0 | 0 |
| PostgreSQL | password_reset_token (FK walk) | 1 | 0 |
| PostgreSQL | progress_report (FK walk) | 0 | 0 |
| PostgreSQL | refresh_token (FK walk) | 3 | 0 |
| PostgreSQL | reminder (FK walk) | 0 | 0 |
| PostgreSQL | training_plan (FK walk) | 1 | 0 |
| PostgreSQL | user_allergen (FK walk) | 0 | 0 |
| PostgreSQL | user_excluded_food (FK walk) | 0 | 0 |
| PostgreSQL | user_profile (FK walk) | 1 | 0 |
| PostgreSQL | exercise_muscle_group (FK walk) | 0 | 0 |
| PostgreSQL | injury_type_excluded_exercise (FK walk) | 0 | 0 |
| PostgreSQL | meal (FK walk) | 21 | 0 |
| PostgreSQL | training_session (FK walk) | 3 | 0 |
| PostgreSQL | meal_food_item (FK walk) | 84 | 0 |
| PostgreSQL | nutrition_log (FK walk) | 2 | 0 |
| PostgreSQL | session_exercise (FK walk) | 21 | 0 |
| PostgreSQL | workout_log (FK walk) | 1 | 0 |
| PostgreSQL | nutrition_log_food_item (FK walk) | 2 | 0 |
| PostgreSQL | personal_record (FK walk) | 0 | 0 |
| PostgreSQL | plan_adjustment (FK walk) | 0 | 0 |
| PostgreSQL | workout_log_exercise (FK walk) | 7 | 0 |
| PostgreSQL | workout_set (FK walk) | 14 | 0 |
| PostgreSQL | app_user (by lower(email)) | 1 | 0 |
| PostgreSQL | app_user (email in email, password_hash, name, surname, timezone) | 1 | 0 |
| PostgreSQL | the email in the text, JSON and array columns of the 21 other tables | 0 | 0 |
| MongoDB | meal_recognitions | 0 | 0 |
| photos | user folder | 1 | 0 |
| photos | files | 1 | 0 |

The tables at 0 before the deletion are the ones this live user did not use (injuries,
custom exercises, reminders and so on). The full-data test fills every one of them.

MongoDB is 0 even before the deletion. Confirming a recognition removes its buffer
document, and this user's only recognition was confirmed. A pending document is
therefore covered by the full-data test (`purge_user`, 1 before, 0 after), not by the
live run.

### Logs

The logs of all 9 services, 23,670 lines:

- **The email: 0 lines.** The audit reports 0, and a separate count of the email and of
  its local part also gives 0.
- **The user id: 3 lines**, reported as `info`:
  - backend `app.services.account`: "Account 1 deleted";
  - backend `app.db.photo_cleanup`: "Deleted 1 photos of user 1";
  - one false positive: a MongoDB index definition, key `{"userId":1,"status":1}`.
- **Client IP addresses:**
  - `proxy` (nginx, default `combined` format): address, time, request line and user agent of every request;
  - `backend` (uvicorn access log): address, through `--proxy-headers` from the proxy, and the request line.
  - No other service logs a client address. `mongo` and `ai-service` see only container addresses; `postgres`, `mailpit`, `backup` and `scheduler` log none.
  - On Docker Desktop both logs show the Docker gateway address, because Desktop NATs the host. A Linux host shows the real client address.
- The access log lines carry no request id. They link to "Account 1 deleted" only by time.

### Mailpit

The query `to:"<email>"` found 1 message, the only one in Mailpit: "Reset your FitPlan
Pro password". It contains the full email, the first name and a reset link. The link
is dead once the account is deleted, because the token row is deleted with it. After
the stack was recreated (below), Mailpit held 0 messages.

### Backup

The backup taken before the deletion still holds the user:

- `pg_restore --list` has 37 `TABLE DATA` entries, `app_user` among them.
- Restored into a scratch database, it counts:
  - `app_user` by id 1 and by email 1;
  - `user_profile` 1, `training_plan` 1, `diet_plan` 1, `workout_log` 1, `body_metrics` 1;
  - `nutrition_log` 2 (1 with a photo URL), `password_reset_token` 1, `refresh_token` 3.
- The photo archive has 1 file under `meals/1/`.

This is the erasure window described under Backups below.

## Residual copies

| Copy | What of the user | Owner | Retention |
| --- | --- | --- | --- |
| Backups (`BACKUP_DIR`) | everything at backup time: all rows and photos | DATA | **up to 7 days.** `pg_backup.sh` keeps the newest `BACKUP_KEEP=7` pairs, one every 24 h, so the last backup that holds the user is deleted 7 backups after the deletion. Restoring a backup taken before a deletion brings the user back; nothing replays the deletion (`setup.md` "Restoring production from a backup") |
| Mailpit | the password reset mail: full email, first name, a dead link | DATA (compose) | until the container is recreated, or until 500 newer messages push it out (Mailpit defaults: no volume, no `MP_` settings; 0 messages after the recreate). Mailpit is the demo stack's SMTP sink. With real mail, the copy sits in the user's mailbox and the provider's logs instead (`setup.md` "Production-like stack (Z-01)") |
| Docker logs | client IP, time, request line and user agent (proxy, backend); the user id in "Account N deleted" | DATA (rotation), API (content) | **bounded by size (about 50 MB per service), not by days**: json-file, `max-size 10m`, `max-file 5` (F3). How long a line stays depends on traffic. A limit in days would need a log shipper, which is out of scope (`setup.md` "Production-like stack (Z-01)") |
| Gemini (Google) | the meal photo and the label list of each analysis | DATA (`ai-service`); Google as processor | Google's [Gemini API Additional Terms of Service](https://ai.google.dev/gemini-api/terms) (now served at `aistudio.google.com/docs/terms`, "Effective March 23, 2026", read 2026-11-30), for Paid Services: Google "doesn't use your prompts (including … files such as images …) or responses to improve our products" and "logs prompts and responses for a limited period of time, solely for detecting and preventing violations of the Prohibited Use Policy … and any required legal or regulatory disclosures". The page gives no number of days, so **the retention period is not verified**. The app cannot delete it |
| Phone (APP) | refresh token, drafts, a scan under review; photos in image caches | APP | On deletion the app clears the refresh token (SecureStore) and its `fitplan.*` AsyncStorage keys (`mobile/src/auth/session.tsx` `deleteAccount`, `mobile/src/auth/local-data.ts`). The photo copies made by `expo-image-picker` in the app's cache directory and `expo-image`'s disk cache are not cleared; the OS may evict them (F6, not checked on a device) |
| Backend memory | client IP per auth route | API | until the backend process restarts (F4) |
| Access token | a valid token of the deleted user | API | up to 15 min, the token's lifetime (F5) |

## Findings

| # | Finding | Owner | Status | Proposed fix |
| --- | --- | --- | --- | --- |
| F1 | SQLAlchemy puts bound parameters into the text of a statement error (`[parameters: {'email': …}]`). An unhandled error is logged with that text, so a failed query by email would log the full email (CLAUDE.md: no full emails in logs) | DATA | **fixed** in this PR | `hide_parameters=True` on every engine (`backend/app/db/session.py`); tested in `test_session_parameters.py`, and by the log check in the full-data test (a mutation run with the flag off fails it) |
| F2 | `backend/app/core/errors.py:155` logs unhandled errors with `logger.exception`, so the text of a PostgreSQL error is logged too. F1 removes the parameters, but a driver error's `DETAIL` can still carry row values (for example "Key (email)=(…) already exists" or "Failing row contains (…)"). Found in the code, not reproduced live | API (Maksym) | open | For `sqlalchemy.exc.DBAPIError`, log the exception type, the SQLSTATE and the request id instead of the message and traceback; or redact `DETAIL` |
| F3 | Neither compose file set a log driver. A stock Linux host uses json-file without rotation, so the access logs with client IPs grow without limit | DATA | **fixed** in this PR | An `x-logging` anchor (json-file, `max-size 10m`, `max-file 5`) on every service of `docker-compose.prod.yml`; `docker inspect` shows it on the recreated stack. This bounds the logs by size, not time. Optional, API: run uvicorn with `--no-access-log` (`backend/Dockerfile`), since nginx already logs every request, which removes one of the two IP copies |
| F4 | `backend/app/core/rate_limit.py:24`: `self._hits.setdefault(key, deque())` adds a `(client IP, route)` key per address and never removes it, so every client IP stays in the backend's memory until it restarts (and the dict grows) | API (Maksym) | open | Delete the key when its deque is empty after old hits are dropped, or sweep idle keys periodically |
| F5 | `backend/app/api/deps.py:126-129`: `get_current_user` only decodes the JWT, so the deleted user's access token stays valid for up to 15 min. PostgreSQL writes then fail on the foreign key. A meal photo upload, however, would still call Gemini and store a photo and a buffer document under the deleted id; the TTL removes the document after 6 h, and the photo cleanup job removes the photo once it is an orphan older than 6 h 30 min. Found in the code, not run live; the app discards its tokens on deletion | API (Maksym) | **fixed** in T-05 (003) | `POST /meals/recognitions` checks that the user exists before the Gemini call and answers 401 (`api-rules.md` "Recognition"); tested in `test_recognition_api.py`. Other routes keep the token until it expires; their writes fail on the foreign key |
| F6 | The app does not clear the photo copies of `expo-image-picker` (app cache directory) or `expo-image`'s disk cache on deletion | APP (Oleksandr) | open | In `clearUserData` (or through `onClearUserData`), delete the picker's cached files and call `Image.clearDiskCache()`; check on an Android device |
| F7 | `scripts/gen_cert.sh` fails silently (exit 1) when the repository path is not ASCII (here `zespołowy`). Git Bash's native Windows `openssl` cannot open the path, and line 74 sends its stderr to `/dev/null`. Not a GDPR issue; found while setting up the stack | DATA | open (outside this PR's files) | Keep openssl's stderr; write the key and certificate to a `mktemp -d` directory and move them into place |

## Verdict

**PASS for FR-U5.**

- **PostgreSQL, MongoDB, photos.** One `POST /users/me/delete` removes every row of the
  user from all 29 user-owned tables, their MongoDB buffer documents and their photo
  folder. Reference data and other users are untouched. This is shown live (exit 1 →
  exit 0) and, for every table, by the full-data test in CI.
- **Logs.** They contain the user id only, never the email. F1 is fixed.
- **Residual copies.** They are bounded or owned:
  - backups: 7 days;
  - logs: about 50 MB per service (F3 fixed);
  - Mailpit: the demo SMTP sink, gone on recreate;
  - Gemini: Google's limited abuse-monitoring log, period not verified;
  - phone caches: F6.
- **Open findings.** F2 and F4 (API), F6 (APP) and F7 (DATA) reduce what remains
  after a deletion, but none of them keeps the user's account or data in the app. F5 is
  fixed for the meal photo upload, the only route that stored data under a deleted id.

## How to rerun

1. `scripts/prod.sh up`, then create a throwaway user through the API (never a real one).
2. Run the audit before and after `POST /users/me/delete`:
   `scripts/prod.sh compose exec -T backend python -m app.db.deletion_audit --user-id <id> --email <email>`.
3. For the logs, run `scripts/prod.sh compose logs --no-color --timestamps > <file outside the repo>`,
   copy the file into the backend container with `scripts/prod.sh compose cp`, pass it with
   `--log`, then remove it from the container.
4. Keep the outputs and the log file out of the repository: they hold the email and IP addresses.
