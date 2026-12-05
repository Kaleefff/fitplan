# Tasks

Schedule and owners follow `docs/Plan_implementacji.xlsx` (D20) with the split of D21. Specs: `requirements.md`, `algorithms.md`, `api-rules.md`, `backend/app/db/models/`, `docs/database/mongo_buffer.md`, `docs/api/openapi.yaml`.

| Role | Person | Area |
| --- | --- | --- |
| DATA | Kyryl | `database/`, `backend/app/db/` (models, repositories, queries), `backend/alembic/`, `ai-service/`, `scripts/`, `docker-compose.yml`, `.env.example`, `.github/` |
| API | Maksym | `backend/app/` except `db/`: endpoints, auth, domain logic, OpenAPI |
| APP | Oleksandr | `mobile/` |

Rules: one task = one branch (`db/`, `api/`, `app/`, `docs/` + id) = one PR, reviewed by someone else. Start a task only when its dependencies are merged. "Done" always includes the definition of done in `CLAUDE.md`. Unfinished tasks of a stage move to the start of the next one and are named in the end-of-week call. Status is given only for started work.

| Stage | Dates | DATA | API | APP |
| --- | --- | --- | --- | --- |
| 1 Foundation | 12–18 Oct | DB-00 | B-01, D-03 | M-01, D-09 |
| 2 Data, auth, profile | 19 Oct – 1 Nov | DB-01 … DB-06, DB-14, D-05 | B-02 … B-06, B-10, B-28 | M-02 … M-07 |
| 3 AI scanner and logs | 2–22 Nov | A-01, DB-07 … DB-09, DB-15 | B-08 … B-13, B-15, B-17, B-19 … B-21 | M-09 … M-11, M-13 … M-15, M-17, M-18 |
| 4 Analytics, feedback, reports | 23–29 Nov | DB-10 … DB-12, DB-16 | B-14, B-16, B-22, B-23, B-25, B-26, B-29 | M-08, M-12, M-16, M-19, M-23, M-24 |
| Stretch (D22) | after the owner's core work | DB-13 | B-07, B-27, B-26 push and recovery reminder, B-25 export | M-04 social, M-20, M-19 push and export, M-08 recovery reminder |
| 5 Tests and optimisation | 30 Nov – 6 Dec | T-01, T-03, T-04, T-08, Z-01 | T-02, T-05 | T-06, T-07, M-21, M-22, Z-02 |
| 6 After the course (D28–D30) | from 7 Dec | D-10, DB-19, DB-17, DB-18 | B-30, B-31 (written by Kyryl, D30) | M-25, M-26, M-27 |

---

## Stage 1 · Foundation (12–18 Oct)

**DB-00 · ERD to PostgreSQL, docker-compose** · DATA · Status: done (`01_schema.sql`, PostgreSQL + MongoDB in compose).

**B-01 · Backend skeleton** · API · Status: merged (PR #13) with app factory, settings, `/api/v1/health`, logging, error handler, pytest, and the pure domain functions for B-10, B-15 (records), B-16 and B-23 (compliance, prediction).
Open: request IDs, CORS, security headers, body size limits, backend Dockerfile and compose service; `/health` switches to the shared engine once DB-01 is merged.
Done: `docker compose up -d` serves `/api/v1/health`; tests and lint pass in CI (DB-05).

**D-03 · OpenAPI contract** · API, reviewed by APP · Reqs: all FR · Depends: requirements, `api-rules.md` · Status: skeleton merged (PR #12) and completed with every endpoint below; `x-todo` marks the fields that wait for DB-01 or an open question.
Do: `docs/api/openapi.yaml`: every endpoint below with schemas, error model, codes, pagination, bearer auth, upload limits. Each operation's fields are completed by the task that implements it; afterwards it changes only by a contract PR reviewed by API and APP (no gate G1).

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/register`, `/login`, `/refresh`, `/logout`, `/password/forgot`, `/password/reset`, `/google`, `/apple` |
| Account | `GET/PATCH /users/me`, `POST /users/me/email`, `/password`, `/delete`; `GET/PUT /users/me/profile`; `GET/POST/PATCH/DELETE /users/me/injuries`; `GET/PUT /users/me/allergies`, `/excluded-foods`; `GET /injury-types`, `/allergens` |
| Library | `GET /muscle-groups`, `/exercises`, `/exercises/{id}`, `/exercises/{id}/alternatives?session_exercise_id=`, `/foods`, `/foods/{id}`, `/food-categories` |
| Plans | `GET /nutrition/targets`; `POST /training-plans/generate`, `GET /training-plans/active`, `GET /training-plans/{id}`, `POST /training-plans/{id}/accept`, `PATCH /training-sessions/{id}`, `PATCH /session-exercises/{id}`, `PUT /session-exercises/{id}/swap`; `POST /diet-plans/generate`, `GET /diet-plans/active`, `GET /diet-plans/{id}`, `POST /diet-plans/{id}/accept` |
| Logs | `GET /sessions/next`; `POST/GET /workouts`, `PUT/DELETE /workouts/{id}`; `POST/GET /body-metrics`, `DELETE /body-metrics/{id}`; `POST/GET /nutrition-logs`, `PATCH/DELETE /nutrition-logs/{id}`; `GET /nutrition/daily-summary`, `/nutrition/suggestions` |
| Recognition | `POST /meals/recognitions` (multipart), `GET /meals/recognitions/{id}`, `POST .../items`, `PATCH/DELETE .../items/{index}`, `POST .../confirm`, `DELETE /meals/recognitions/{id}` |
| Analytics | `GET /analytics/summary?period=`, `/analytics/charts/{metric}?period=`, `/analytics/goal-prediction`; `POST/GET /reports`, `GET /reports/{id}`, `/reports/{id}/export?format=pdf|csv` |
| Schedule | `GET/PUT /reminders`, `GET /notifications`, `POST/DELETE /devices/push-token` |
| Sync | `POST /sync/push`, `GET /sync/pull?cursor=` |

Done: every FR reachable; the spec lints; APP approved the contract PRs.

**M-01 · App scaffolding** · APP · Status: merged (PR #11) with Expo + TypeScript, Expo Router tabs, settings screen, theme tokens, light/dark with saved preference.
Open: environment config, API client generated from the OpenAPI, mock server from the contract, central error handling.
Done: runs on an Android emulator against the mock server; lint and tests in CI.

**D-09 · Screen inventory** · APP
Do: navigation map and wireframes for screens without a mockup in chapter 7 (forgot/reset password, settings, libraries, workout session, recognition review, body metrics, reports, offline states); light and dark tokens; validation rules mirrored from the API.
Done: every FR with a UI part has a screen.

---

## Stage 2 · Data, auth and profile (19 Oct – 1 Nov)

### DATA

**DB-01 · Schema extension, models, Alembic baseline** · Reqs: all data-bearing FR, FR-U5, NFR-REL · Depends: DB-00
Do: extend `01_schema.sql` with what the specs need, then SQLAlchemy 2.0 models in `backend/app/db/models/` and an Alembic baseline (from then on schema changes are migrations). Names and types are yours to choose; keep D19 naming.

| # | Change |
| --- | --- |
| 1 | `app_user.timezone` (IANA, default `Europe/Warsaw`) |
| 2 | `user_profile`: age CHECK 16–100, height 120–250; add `experience_level`, `equipment` (new enum none/home/gym). `target_value` = target weight |
| 3 | `muscle_group.region` (upper/lower/core) |
| 4 | `exercise`: `equipment` enum instead of `required_equipment`; `is_compound`, `is_bodyweight`; exactly one primary group (partial unique index) |
| 5 | `injury.affected_muscle_group_id` FK instead of the VARCHAR; new `injury_type_excluded_exercise` |
| 6 | New `allergen`, `user_allergen`, `food_item_allergen`, `user_excluded_food` |
| 7 | `food_item`: unique name, `is_active`, `is_vegetarian`, `is_vegan`, `diet_role` (protein/carb/vegetable/fruit/dairy/fat/dish/other), `suitable_meal_types`, `default_portion_g`, `min_portion_g`, `max_portion_g`, `portion_step_g`, nullable unique `recognition_label` |
| 8 | `meal.day_index` 1–7; `diet_plan.diet_type`, `meals_per_day` |
| 9 | `training_plan`: `experience_level`, `equipment` (snapshot), `skipped_muscle_group_ids`; `training_session.session_name`, unique weekday per plan |
| 10 | `session_exercise.planned_weight` nullable without default; `original_exercise_id` |
| 11 | `workout_log.rpe_rating` nullable; `workout_set.completed`, `workout_set.rpe`; new `plan_adjustment`; `personal_record.e1rm` |
| 12 | `nutrition_log.planned_meal_id` (FK to `meal`, SET NULL) |
| 13 | `client_uuid` (unique per user, DB-09), `updated_at`, `deleted_at` on `workout_log`, `nutrition_log`, `body_metrics`; one live measurement per day |
| 14 | `progress_report`: nullable `weight_difference` and `avg_cals_daily`; compliance %, `key_lifts`, `irregular_data`, `is_auto`; unique period per user and type |
| 15 | `notification.data`, `sent_at`; new `reminder`, `device_push_token`, `refresh_token`, `password_reset_token`, `oauth_identity` |

Done: `alembic upgrade head` and `downgrade base` work on an empty database; a test deletes a user and finds no owned row in any table; `setup.md` still works.

**DB-02 · Reference seeds** · Depends: DB-01
Do: `database/seed/` with muscle groups (`algorithms.md` 3), injury types with average healing days (including `Fracture` and `Dislocation`, for severe injuries, `algorithms.md` 4.3), allergens (EU 14 plus lactose), food categories; idempotent loader, the name is the key.
Status: done; `Fracture` and `Dislocation` are seeded.
Done: running the loader twice gives identical data.

**DB-03 · Exercise seed** · Reqs: FR-P1–P3, P8 · Depends: DB-02
Do: exercises with every field, secondary groups and `injury_type_excluded_exercise` rows (conservative, not medical advice); equipment tiers of `algorithms.md` 4.2. Coverage script: goal main groups × equipment × level, report gaps (allowed, FR-P3 handles them, but each is deliberate).
Done: no empty field; coverage report committed; Kyryl spot-checked the exclusions.

**DB-04 · Food seed** · Reqs: FR-N2, N3, P6, P8 · Depends: DB-02
Do: per 100 g values from USDA FoodData Central (SR Legacy, FNDDS; dishes FNDDS lacks from the Swedish Food Agency, CC BY 4.0), categories, allergens, flags, role, portions (bounds multiples of the step), `recognition_label` left empty (filled by A-01, D25). Enough items per role and meal type for vegetarian and vegan plans (including high-protein vegan options at breakfast). Validation script with the kcal rule of `algorithms.md` 0.
Done: validation passes; a sample (dish allergens included) spot-checked against the source.

**DB-05 · CI and compose** · Depends: DB-01
Do: GitHub Actions: ruff, pytest with PostgreSQL and MongoDB services, seed load and validation, mobile lint/test job for APP; compose services for `backend` and a mail catcher (Mailpit); `.env.example` updated.
Done: CI fails on a deliberately broken seed row and on a failing test.

**DB-06 · Library and eligibility queries** · Reqs: FR-P2, P6, P8, A1 · Depends: DB-03, DB-04
Do: repositories for exercises and foods (filters, text search, pagination, order of `api-rules.md`) and eligibility queries of `algorithms.md` 4.2, 4.3 and 5.2.
Done: tests prove an injury-excluded exercise and a food with a user's allergen are never returned.

**DB-14 · Account, profile and plan repositories** · Reqs: FR-U1–U4, U6, U7, FR-P1–P9 · Depends: DB-01 · Written by API, reviewed by DATA (D24) · Status: done (PR #31 and later API PRs).
Do: repositories for `app_user`, `refresh_token`, `password_reset_token`, `user_profile`, `injury`, `user_allergen`, `user_excluded_food`, training and diet plan persistence, `reminder`, `notification`. The others (`oauth_identity`, `device_push_token`, `progress_report`) come with B-07, S-03 and B-25 under the same rule.

**D-05 · Gemini feasibility** · Reqs: FR-N1–N4, NFR-PERF · Due: before stage 3
Do: run ≥ 20 photos of common meals through the recognition code of `ai-service` in-process (`ai-service/scripts/evaluate.py`, labels in the prompt as D25); measure the correct food among an item's label and alternatives, all foods found, extra items, gram error against weighed portions where available, latency, and tokens and cost per 1000 scans. Go if the label and alternatives hold the correct food ≥ 80 %, with a p95 latency under 10 s in-process and timeouts ≤ 5 % at `GEMINI_TIMEOUT_S` (7 s); otherwise another Gemini model or a tuned prompt (interface unchanged). A model that needs a longer timeout is a quality reference only.
Done: verdict with numbers in `docs/ai_evaluation.md`; D25 confirmed.

### API

**B-02 · Security primitives** · Reqs: FR-U2, NFR-SEC · Depends: B-01, DB-01
Do: bcrypt, JWT access and refresh with rotation, family revocation and reuse detection, `get_current_user`, auth rate limiting, object-level authorization helper (`api-rules.md`).
Done: tests for expired, tampered, revoked and reused tokens.

**B-03 · Register, login, refresh, logout** · Reqs: FR-U1, U2 · Depends: B-02
Change request: lowercase the whole email on register, login and email change (B-05) (`api-rules.md` Auth and account), together with DB-15.
Done: duplicate email gives the contract error; wrong password and unknown email answer the same; passwords never logged or returned.

**B-04 · Password reset** · Reqs: FR-U3 · Depends: B-03, DB-05
Do: hashed single-use token, SMTP sender, rules of `api-rules.md`.
Done: an end-to-end test reads the mail from Mailpit and resets; reusing the token fails.

**B-05 · Account settings and deletion** · Reqs: FR-U4, U5 · Depends: B-03 (Mongo and photo part: DB-07)
Done: after deletion an audit query finds nothing for the user in PostgreSQL, MongoDB or `PHOTO_DIR`.

**B-06 · Profile, injuries, allergies, excluded foods** · Reqs: FR-U6, U7 · Depends: B-03, B-10, DB-02
Open: `expected_end_date` in `Injury` (`api-rules.md` Profile); contract PR with this task, reviewed by API and APP.
Done: boundary tests (29/30/300/301 kg and the other ranges); one error per invalid or missing field; `tdee` recomputed on change.

**B-10 · Energy and macro targets** · Reqs: FR-P4, P5 · Depends: B-01
Do: `algorithms.md` 1–2 in the constants module; `GET /nutrition/targets`.
Status: domain function merged with B-01. Open: the endpoint.
Done: the four vectors pass.

**B-28 · Contract conformance in CI** · Depends: D-03, DB-05
Do: a test comparing the generated OpenAPI with the frozen YAML for every implemented operation (a pending list must equal the missing operations), schemathesis against the running app.
Done: CI blocks an undeclared change to a response schema.

### APP

**M-02 · Design system** · Reqs: NFR-UX · Depends: M-01
Do: tokens, shared components (button, input, card, tabs, chart card, toast, empty/loading/error states), layouts for 4.7–6.7 in, in both themes (tokens from M-01).
Done: no horizontal overflow at 4.7 in.

**M-03 · Auth session** · Reqs: FR-U2 · Depends: M-01
Do: tokens in `expo-secure-store`, refresh interceptor, session restore, logout, auth guard.
Done: an expired access token is refreshed transparently; a failed refresh opens login.

**M-04 · Login and registration** · Reqs: FR-U1, U2 · Depends: M-03
Done: server validation errors appear next to the right field. Google and Apple buttons are stretch (S-01).

**M-05 · Forgot and reset password** · Reqs: FR-U3 · Depends: M-04, B-04
Done: the mailed deep link opens the app and completes a reset against the dev backend.

**M-06 · Profile wizard** · Reqs: FR-U6, U7 · Depends: M-04, B-06
Do: age, sex, weight, height, PAL, goal, level, equipment, injuries, allergies, with client validation matching the API. A severe injury shows "Consult a doctor before training".
Done: out-of-range values cannot be submitted; finishing lands on Home.

**M-07 · Home** · Depends: M-02
Do: Quick Actions (Training Plan, Diet Plan, AI Food Scanner, Analytics).
Done: every tile navigates to its feature (placeholder until built).

---

## Stage 3 · AI scanner and activity logs (2–22 Nov)

### DATA

**A-01 · ai-service** · Reqs: FR-N2, NFR-PERF · Depends: D-05
Do: `ai-service` container with `/predict` (type and size check, resize, Gemini call with the labels in the prompt, a response schema of the answer's shape and a timeout (D25), the output of `algorithms.md` 11, model name and version) and `/health`; a data migration sets `recognition_label` = lower(`name`) for every food (names are unique after lower-casing), and foods added later get it the same way; `GEMINI_API_KEY` and `GEMINI_MODEL` read from the environment and never logged; compose service with resource limits.
Done: a test photo returns the documented shape; the key belongs to a billing-enabled project; a Gemini timeout or error returns an error, never a partial result; median latency documented.

**DB-07 · Mongo buffer repository and photo cleanup** · Reqs: FR-N4, U5 · Depends: DB-01
Do: repository for `meal_recognitions` per `mongo_buffer.md` (create, get, update items, delete, purge a user), indexes ensured at startup, every read filters `expiresAt > now`; cleanup function for orphaned photos (`mongo_buffer.md` Photo cleanup; never deletes when MongoDB or PostgreSQL cannot be read).
Done: tests prove an expired, not yet deleted document is never returned.

**DB-08 · Label matching and confirm** · Reqs: FR-N2, N3, N4 · Depends: DB-04, DB-07
Do: map detections to foods (label match, model grams with default portion as fallback, merge of the same food), nutrition, `low_confidence`, `allergy_warning` (`algorithms.md` 11); confirm function writing `nutrition_log` and items in one transaction, then deleting the document.
Done: an unknown label gives `food_item_id: null`; a failure inside confirm leaves PostgreSQL unchanged and the document intact.

**DB-09 · Log repositories** · Reqs: FR-A2, A3, R1, R2 · Depends: DB-01
Do: workouts (exercises, sets, idempotency by `client_uuid`, soft delete, personal record detection with e1RM), body metrics (one live row per day, current weight sync), nutrition logs (items, rounded totals), daily totals (`api-rules.md` Logs).
Done: the same `client_uuid` twice stores one row; record and rounding tests pass.

**DB-15 · Case-insensitive unique email** · Reqs: FR-U1 · Depends: DB-01
Do: a migration that first checks `app_user` for emails equal after `lower()` and stops when any exist, then adds a unique index on `lower(email)` (`api-rules.md` Auth and account).
Done: on a database with `Ann@example.com` and `ann@example.com` the migration stops and changes nothing; on a clean one a second account differing only in case is rejected.

### API

**B-08 · Exercise library** · Reqs: FR-P8, A1 · Depends: DB-06
Done: alternatives never include an injury-excluded exercise; with `session_exercise_id` they match the swap check.

**B-09 · Food library** · Reqs: FR-P8 · Depends: DB-06
Done: search by name and category with pagination; values per 100 g; inactive foods hidden.

**B-11 · Training plan generator** · Reqs: FR-P1–P3, P7 · Depends: B-06, DB-06
Change request: tie-break `equipment DESC` (`algorithms.md` 4.6) and the severe-injury region rule (4.3).
Done: property test over goal × level × equipment × injuries: every required group covered, nothing excluded; p95 ≤ 3 s on seeded data.

**B-12 · Diet plan generator** · Reqs: FR-P6, P7 · Depends: B-10, DB-06
Done: every goal × diet type × meals per day without allergies passes `algorithms.md` 5.5; a food with a user's allergen is never selected; p95 ≤ 3 s.

**B-13 · Swap and plan edits** · Reqs: FR-A1 · Depends: B-08, B-11
Done: a swap keeps sets, reps, rest, weight; rejects other groups and injury-excluded exercises; archived plans give 409.

**B-15 · Workouts** · Reqs: FR-A2 · Depends: B-11, DB-09
Do: `POST/GET/PUT/DELETE /workouts`, `GET /sessions/next`, new records in the answer.
Done: RPE outside 1–10 rejected; a record stored only for a real improvement.

**B-17 · Body metrics** · Reqs: FR-R1 data, FR-U6 · Depends: DB-09
Done: history kept; the newest measurement updates the profile weight and TDEE.

**B-19 · Recognition upload and analysis** · Reqs: FR-N1–N3 · Depends: A-01, DB-08
Done: end to end ≤ 10 s in the test setup; an allergen is flagged.

**B-20 · Recognition review and confirm** · Reqs: FR-N4 · Depends: B-19
Done: edits recalculate nutrition; confirm creates the log; discard deletes the document and photo.

**B-21 · Nutrition logs and daily summary** · Reqs: FR-A3, R2 · Depends: B-12, DB-09
Done: totals equal the sum of the items; hunger validated.

### APP

**M-09 · Libraries** · Reqs: FR-P8 · Depends: M-02. Done: long lists scroll smoothly with pagination.

**M-10 · Training plan screens** · Reqs: FR-P1, P3, P7, A1 · Depends: M-06
Do: generation form, day tabs, accept, regenerate, insufficient-exercises message with suggestions, swap sheet, edits. A severe injury shows "Consult a doctor before training". After an injury is added, edited or ended and an active plan exists, ask "Your injuries changed. Generate a new plan?"; yes generates with the active plan's goal, days, level and equipment and opens the draft (`api-rules.md` Plans).
Done: the 422 suggestions are shown; a swap updates the plan at once.

**M-11 · Diet plan screens** · Reqs: FR-P4–P7 · Depends: M-06
Do: TDEE and target header, daily targets, meals with product cards and macros, accept, regenerate, diet type, allergies and excluded foods.
Done: displayed values equal the API response.

**M-13 · Workout session** · Reqs: FR-A2, A4, A5 · Depends: M-10
Do: log sets (reps, weight, completed, optional set RPE), rest timer, overall RPE at the end, show adjustments and new records.
Done: RPE ≥ 9 or a failed set is sent and the resulting change is shown.

**M-14 · Nutrition logging** · Reqs: FR-A3 · Depends: M-11
Do: manual add from the library or a planned meal, hunger before and after, daily totals against targets.
Done: totals update after each entry.

**M-15 · AI Food Scanner** · Reqs: FR-N1–N4 · Depends: M-02, D-03
Do: camera or gallery, upload with progress, review (items, grams, replace, add, remove, confidence, allergy warnings), confirm or discard, slow-request and error handling with retry.
Done: corrected grams change the totals before confirming; an allergy warning is visible before saving.

**M-17 · Body metrics** · Reqs: FR-R1 data · Depends: M-02. Done: entries appear in history and in the weight chart.

**M-18 · Analytics screen** · Reqs: FR-R1–R5 · Depends: M-02, D-03
Do: Week / Month / 3 Months, metric tiles, goal prediction with irregular-data warning, weight, workouts, calories and tonnage charts, workout and diet compliance charts per week, compliance %, "not enough data" state. Built against the mock until B-23.
Done: loading, no data, normal and warning states reachable.

---

## Stage 4 · Analytics, feedback loop, reports (23–29 Nov)

### DATA

**DB-10 · Analytics queries** · Reqs: FR-R1–R3, R5 · Depends: DB-09
Do: the queries for `algorithms.md` 7 and 8: metrics, series, the counts that `app/domain/compliance.py` needs (per ISO week for the `workout_compliance` and `diet_compliance` series), minimum-data rule (D21: the math stays in Max's domain module).
Done: hand-computed fixtures match; the 6/7-day boundary is tested.

**DB-11 · Goal prediction data** · Reqs: FR-R4 · Depends: DB-10
Do: query for the weigh-ins of the last 28 days, target weight and 28-day workout compliance, in the shape `app/domain/prediction.py` takes.
Done: fixtures for regular, irregular, flat and wrong-direction data give the statuses of `algorithms.md` 9 end to end.

**DB-12 · Index review** · Reqs: NFR-PERF, NFR-SCALE · Depends: DB-10
Do: `EXPLAIN ANALYZE` of generator, log and analytics queries on seeded data with a year of history for test users; add indexes in a migration.
Done: no sequential scan on large tables in those queries; results noted in the PR.

**DB-16 · Custom exercises: data layer** · Reqs: FR-P10, FR-U5 · Depends: DB-06
Do: `exercise.user_id` (FK to `app_user`, ON DELETE CASCADE, indexed; D26), name uniqueness split into library names and per-user case-insensitive custom names, model; an owner-scoped repository (list, search, detail, create, update, delete for the owner; exactly one primary group); eligibility queries and the generator catalogue scoped to the user; every write of an `exercise_id` (session exercises including swaps and `original_exercise_id`, workout exercises, personal records) checks that the exercise is visible to the owner (D26); the seed loader limited to library rows.
Done: tests prove that user A never sees user B's custom exercise in any query and cannot reference it in any write; deleting a user removes their custom exercises; running the seed loader twice leaves custom rows untouched; a custom exercise still referenced is not deleted.

### API

**B-16 · Adaptation and progression** · Reqs: FR-A4, A5 · Depends: B-15 · Status: domain function merged with B-01; change request: the reserve signal needs sets at `≥ planned_weight` and progression is `planned_weight + step`, not lowest set + step (vector K). Open: wiring into `POST /workouts`.
Done: vectors A–K of `algorithms.md` 6 pass; no `plan_adjustment` without a signal.

**B-23 · Analytics and goal prediction endpoints** · Reqs: FR-R1–R5 · Depends: DB-10, DB-11 · Status: compliance and prediction domain functions merged with B-01.
Do: endpoints combining DB-10/DB-11 queries with the domain functions. Open: chart metrics `workout_compliance` and `diet_compliance` (`algorithms.md` 8); contract PR with this task, reviewed by API and APP. Done: answers equal the DB-10/DB-11 fixtures.

**B-25 · Reports** · Reqs: FR-R1 · Depends: B-23
Do: generate, list, detail of `progress_report` (`api-rules.md`). Export is stretch S-04.
Done: report figures equal the analytics for the same period.

**B-14 · Schedule and reminders** · Reqs: FR-P9 · Depends: B-11, B-12
Do: `GET/PUT /reminders`, `PATCH /training-sessions/{id}`, `GET /notifications`.
Open: replace the `x-todo` of `GET /notifications` by the rules of `api-rules.md` Reports and notifications; contract PR with this task, reviewed by API and APP.
Done: the schedule round-trips; a weekday clash gives 409.

**B-26 · Scheduler process** · Reqs: FR-N4 (cleanup), FR-R7 · Depends: DB-07
Do: one process running idempotent jobs every 15 min; core job: expired-photo cleanup. Weekly report and push delivery are stretch S-03.
Done: no orphan photo remains after expiry.

**B-22 · Meal suggestions** · Reqs: FR-N5 · Depends: B-21, B-10
Done: suggestions never exceed remaining kcal × 1.05 and never contain an allergen.

**B-29 · Custom exercise endpoints** · Reqs: FR-P10, FR-A1 · Depends: DB-16, B-08
Do: `POST /exercises`, `PATCH /exercises/{id}`, `DELETE /exercises/{id}` through a contract PR (`docs/api/openapi.yaml`, reviewed by API and APP), including how the library marks and filters own exercises for M-24; validation; custom exercises in swaps (`algorithms.md` 4.9); any algorithm change; the scoped repository calls of DB-16 (`api-rules.md` Custom exercises).
Done: the 404 for other users' exercises is tested and the T-05 security checklist covers it.

### APP

**M-12 · Schedule and local reminders** · Reqs: FR-P9 · Depends: M-10, M-11, B-14
Done: a reminder fires at the set time on a real Android 10+ device; denied permission is handled.

**M-23 · Dark mode pass** · Reqs: NFR-UX · Depends: M-02. Theme switch and saved preference exist (M-01). Done: every screen renders in both themes.

**M-08 · Settings** · Reqs: FR-U4–U6 · Depends: M-06, B-05
Do: edit profile, change email and password, delete account (double confirmation), theme switch, reminders, logout. After an injury is added, edited or ended and an active plan exists, the prompt of M-10.
Done: after deletion local data is cleared and login is shown.

**M-16 · Meal suggestions** · Reqs: FR-N5 · Depends: M-14, B-22. Done: suggestions refresh after a new log; one tap adds one.

**M-19 · Reports** · Reqs: FR-R1 · Depends: M-18, B-25. Done: list and detail show the API figures.

**M-24 · Custom exercises** · Reqs: FR-P10 · Depends: M-09, B-29 contract PR
Do: create and edit form, a "My exercises" filter in the library, a custom-exercise badge, delete confirmation. Built against the mock until B-29 is merged.
Done: a created exercise appears in the library with the badge; deleting one still in use shows the 409 message.

---

## Stretch (D22)

Started by an owner only after their core tasks of the current stage are merged. Built in this order; cut in the order of D22.

| ID | Feature | DATA | API | APP |
| --- | --- | --- | --- | --- |
| S-01 | Google sign-in, then Apple (needs an Apple Developer account) | – | B-07: verify provider token, link by verified email, `oauth_identity` | M-04 buttons |
| S-02 | Offline sync (NFR-OFF) | DB-13: change queries by cursor with tombstones | B-27: `/sync/push`, `/sync/pull` (`api-rules.md` Sync) | M-20: `expo-sqlite` store, sync queue, offline banner, online-only messages |
| S-03 | Weekly report and push (FR-R7) | – | B-26: weekly job (`algorithms.md` 12), Expo push, push-token endpoints (contract PR with this task, reviewed by API and APP: replace the `x-todo` of `DELETE /devices/push-token` by `api-rules.md`) | M-19: register token, notification opens the report |
| S-04 | Export (FR-R6) | – | B-25: PDF and CSV | M-19: export and share |
| S-05 | Injury recovery reminder (FR-U6) | – | B-26: on an active injury's `expected_end_date` a notification asks the user to end the injury or keep it active | M-08: the notification opens the injury |

Done: S-01 a forged or expired provider token is rejected and an existing email account is linked, not duplicated. S-02 a workout and a nutrition entry made in airplane mode reach the server once after reconnecting; replaying a push changes nothing. S-03 a double run creates one report per user and week. S-04 the file opens in an external app with the on-screen figures. S-05 a double run creates one notification per injury; the injury stays active until the user ends it.

### S-02 · Offline sync tasks

**DB-13 · Sync change queries** · DATA · Reqs: NFR-OFF · Depends: DB-09, DB-12
Do: `app/db/repositories/sync.py`: change feed of `workout_log`, `nutrition_log` and `body_metrics` for one user after a cursor, ordered by (`updated_at`, kind, id), `limit` across kinds, tombstones (soft-deleted rows) included without data, a has-more flag, the last page's cursor from the database clock (`api-rules.md` Sync); lookup by `client_uuid` including tombstones, locked for update, for push conflicts; every write that changes a log's child rows (sets, items) also updates the parent row so `updated_at` moves; migration with an index (`user_id`, `updated_at`, `id`) on the three tables; the feed added to `app/db/query_review.py`.
Done: paging with equal timestamps returns every row once and in order; a delete comes back once as a tombstone; a row committed late (`updated_at` up to 60 s before the last cursor) is returned by the next pull; another user's rows never appear; the number of queries per page does not grow with the page size; no sequential scan with `enable_seqscan = off`.

**B-27 · Sync endpoints** · API (Kyryl, D31) · Reqs: NFR-OFF · Depends: DB-13, B-15, B-17, B-21 · Status: merged (PR #138) with `app/api/v1/sync.py`, `app/services/sync.py`, `tests/db/test_sync_api.py`; open points in `questions.md` [B-27] and [B-27, M-20].
Do: `POST /sync/push` and `GET /sync/pull` on DB-13 by `api-rules.md` Sync; push applies each item in its own transaction through the same services as the online endpoints (validation, totals, personal records) but never adapts the plan; contract PR with this task, reviewed by API and APP: item payloads, results and cursor errors, `updated_at` in `SyncPushResult`, the pull `limit` default of 100, and removal of the `x-todo` of `/sync/push` and the "D-07" comment on the sync schemas.
Done: S-02; replaying the same push gives `unchanged` for every item and changes no row; a stale `base_updated_at` gives `conflict` with `server_copy`; a malformed cursor gives 422; 201 items give 422.

**M-20 · Offline mode** · APP · Reqs: NFR-OFF · Depends: M-13, M-14, M-17, B-27 contract PR
Do: `expo-sqlite` store for the offline scope of `api-rules.md` Sync; every log write goes to the local store and a sync queue with the entity's client UUID; a sync run (push, then pull) on app start, on reconnect and after a local write while online; offline banner; online-only actions show a message instead of failing; a conflict keeps the server copy and tells the user; the queue is compacted before each push: a create and a delete of the same unpushed `client_uuid` are both dropped, and a create followed by edits becomes one create with the latest data; a delete or edit of a pushed row uses the `updated_at` from its last push result or pull.
Done: S-02; in airplane mode a workout, a nutrition entry and a weigh-in are logged, the app is killed and reopened online, and each reaches the server exactly once; a workout created and then edited offline, and a weigh-in created and then deleted offline, leave exactly one workout and no weigh-in after the push; the offline states of D-09 are implemented.

---

## Stage 5 · Tests and optimisation (30 Nov – 6 Dec)

**T-01 · CI completion** · DATA · Do: coverage report, dependency audit (pip-audit, npm audit), all jobs required on `main`.

**Z-01 · Backups and production-like stack** · DATA · Reqs: NFR-SEC, NFR-REL
Do: compose production profile with a TLS reverse proxy (HTTPS only, HSTS), secrets outside the repo, `pg_dump` backup job, restore test.
Done: a backup restores into a clean instance; the API answers only over HTTPS.

**T-04 · Load test** · DATA · Reqs: NFR-SCALE, NFR-PERF
Do: size the DB pool and workers, then Locust with 500 concurrent sessions against a baseline; plan generation ≤ 3 s; photo analysis ≤ 10 s on a throttled 4G profile.
Done: results table with pass or fail per NFR.

**T-03 · AI accuracy** · DATA · Do: rerun the D-05 evaluation on the final pipeline (label accuracy, label and alternatives, gram error, latency), with weighed meals so that the gram and kcal errors are measured; add to `docs/ai_evaluation.md`.

**T-08 · GDPR deletion audit** · DATA + API · Done: written audit with the queries showing nothing left in PostgreSQL (custom exercises included, FR-P10), MongoDB, photos or logs; it states that photos are sent to Gemini at analysis time only and are not stored by the app outside `PHOTO_DIR`, and records the paid Gemini tier (D25) and Google's limited abuse-monitoring logging of photos.

**T-02 · Integration and requirement tests** · API
Do: replace the mock with the real stack together with APP, fix contract drift, run scenarios S1–S3 (chapter 6.1), the FR-P2 property test and the FR-A4 negative test, complete pytest coverage.
Done: every FR in the matrix below has a passing test or a recorded defect.

**T-05 · Security review** · API · Do: the `api-rules.md` checklist: user A cannot read user B (custom exercises and own foods included, FR-P10, FR-P13), token tampering, brute force, reset enumeration, upload abuse, injection, HTTPS only. Done: no open high or critical finding.

**M-21 · Performance and compatibility** · APP · Reqs: NFR-PERF, NFR-COMP. Done: interactions ≤ 300 ms on the reference device; release build ~200 MB or less.

**M-22 · Mobile tests** · APP · Do: Jest, component tests, Maestro flows for registration + profile, plan generation, meal scan, workout logging, analytics.

**T-06 · Compatibility** · APP · Done: device matrix (Android 10+, 4.7–6.7 in, light and dark) with results.

**T-07 · Usability** · APP · Do: Nielsen heuristic review, sessions with 3 users on four tasks (register and profile, generate a plan, scan a meal, read analytics), SUS questionnaire. Done: severity 1–2 findings fixed or accepted.

**Z-02 · Release build** · APP · Done: signed Android build works against the production-like server.

**T-09 · Release acceptance (6 Dec)** · ALL · Do: demo scenario end to end on the release build; sign the matrix below.

After 6 Dec (besides stage 6): **W-01** thesis documentation in Polish (diagrams and chapters matching the code, test results, user manual); **W-02** developer docs (README, OpenAPI docs, seed guide).

---

## Stage 6 · After the course (from 7 Dec)

Post-course features (D28, D29) with the split of D30: Kyryl writes the DATA and API tasks, Oleksandr the APP tasks, and every PR is reviewed by another member. Order: D-10, DB-19, DB-17 → B-30, DB-18 → B-31. APP starts each task after the matching contract PR is merged.

**D-10 · Spec for own plans, own foods and sports supplements** · DATA (D30), reviewed by API and APP · Reqs: FR-P11–P16 · Depends: T-08 · Status: merged (PR #131).
Do: `requirements.md` FR-P11–P16; D28–D30; `algorithms.md` 13 and the changes in 0, 4.6, 5.2, 6 and 10; `api-rules.md` "Own plans", "Own foods" and the Plans and Sync bullets; this stage. No code and no contract change.
Done: every new ID is cited consistently; API and APP approved.

**DB-19 · Sports supplements seed** · DATA · Reqs: FR-P15, P8 · Depends: DB-04 · Status: merged (PR #133).
Do: the category "Sports supplements", given as a second category to the 4 existing rows (Protein bar, Whey protein powder, Soy protein powder, Sports drink; their values and portions unchanged). 11 new rows: whey isolate, casein, pea, rice and egg white protein powder, mass gainer, dextrose, energy gel, ready-to-drink protein shake, electrolyte powder, collagen peptides. Values per 100 g from FDC SR Legacy or FNDDS, else from Branded Foods: one product per brand, each passing the kcal rule of `algorithms.md` 0 on its own; the per-nutrient median of 5 products when at least 5 brands qualify, otherwise 3; values as FDC stores them; a food with fewer than 3 qualifying brands is left out. The products' ids are listed in `source` (the loader's `source` format gains `FDC:<id1>;<id2>;<id3>`, at least 3 ids, for these rows). Generic names only; allergens and the vegetarian and vegan flags filled; `recognition_label` as A-01; `food_coverage.md` regenerated. The new dairy-role powders join the breakfast and snack rotation of `algorithms.md` 5.3, so generated diets change.

| Rows | Role, meal types | Portion g (min–max, step) |
| --- | --- | --- |
| whey isolate, casein, pea, rice, egg white protein powder | dairy; breakfast, snack | 30 (10–60, 5) |
| dextrose | other; snack | 30 (10–100, 10) |
| mass gainer | other; breakfast, snack | 100 (50–150, 10) |
| electrolyte powder | other; snack | 10 (5–20, 5) |
| collagen peptides | other; breakfast, snack | 10 (10–30, 5) |
| energy gel | other; snack | 40 (20–80, 20) |
| ready-to-drink protein shake | other; breakfast, snack | 330 (250–500, 10) |

Done: `food_check` passes; two loads give identical data; the B-12 property test still passes; a sample is spot-checked against its source.

**DB-17 · Own plans: data layer** · DATA · Reqs: FR-P11, P12, P16, U5 · Depends: DB-14, DB-16 · Status: merged (PR #134).
Do: a migration with the enum `plan_source` and `source plan_source NOT NULL DEFAULT 'generated'` on `training_plan` and `diet_plan`, and the models. Repositories: create an own draft from one structure (replacing the previous draft, D28); add and delete sessions; rename; merge-by-id replace of a session's exercises and of a diet day's meals (`algorithms.md` 13.3); update name, goal and targets; recompute `num_training_days`, `session_order`, `estimated_duration` and meal planned values; the query for the injury flag (4.3). Every write of an `exercise_id` checks D26 visibility; every write of a `food_item_id` checks visibility (D29) and `is_active`; writes are locked per user.
Done: tests for a round trip with own exercises; another user's rows rejected; a merge keeps ids, adjustments and workout links; the last session and archived plans refused; the 13.1 vector; generate replacing an own draft; account deletion (`deletion_audit` clean); `query_review` with no sequential scan.

**DB-18 · Own foods and one-off items: data layer** · DATA · Reqs: FR-P13, P14, U5, N3 · Depends: DB-06, DB-09 · Status: merged (PR #136).
Do: a migration: `food_item.user_id` (FK to `app_user`, ON DELETE CASCADE, indexed); the name uniqueness split as migration 0004 did for exercises (database names unique; own names unique per user on `lower(name)` among active rows, D29); `meal_food_item.food_item_id` and `nutrition_log_food_item.food_item_id` `DEFERRABLE INITIALLY DEFERRED` (D29); the table `nutrition_log_custom_item` (id, `nutrition_log_id` FK ON DELETE CASCADE, `name` VARCHAR(150), `grams` NUMERIC(6,1) NULL and > 0, `kcal`, `protein`, `fat` and `carbs` NUMERIC(6,2) ≥ 0). An owner-scoped repository: create, update, delete or deactivate (D29), at most 500 active, allergens. `visible_to` applied to every food read. The generator's `foods()`, eligibility, single-food suggestions and the recognition label list limited to database foods. One-off items in logs, totals and the sync feed. The seed loader, its label fill included, limited to database rows. `deletion_audit`: `food_item`, `food_item_allergen` and `food_item_category` leave `REFERENCE_TABLES` (the coverage guard requires it), and `nutrition_log_custom_item` is covered.
Done: tests for isolation; own foods never generated, suggested as single foods or labelled; deactivate versus delete; the 13.4 and 13.5 vectors; the account deletion audit; two seed loads leaving own foods untouched.

**B-30 · Own plan endpoints** · API (Kyryl, D30) · Reqs: FR-P11, P12, P16, A4, A5 · Depends: DB-17, B-11, B-12, B-13 · Status: merged (PR #135).
Do: a contract PR (`api-rules.md` "Own plans", reviewed by API and APP), then the services with the rules of `algorithms.md` 13.1–13.3 and a macro split domain function next to `calculate_targets` (section 2 steps 2–4 for a given kcal). Also the section 6 fixes for a planned single set and for bodyweight reps of 20 or more, the `PATCH /session-exercises` ranges and duration recompute, and the `session_order` recompute on a move (`api-rules.md` Plans). The code TODOs citing `questions.md [B-29] custom-exercise-generator` are removed (answered by D28).
Done: the 13.1 and 13.2 vectors and vectors L and M pass; vector A adapts an own plan; a targets-only plan drives the daily summary, suggestions and compliance; 404 for other users' plans and sessions.

**B-31 · Own food endpoints and one-off items** · API (Kyryl, D30) · Reqs: FR-P13, P14, N3 · Depends: DB-18, B-09, B-21 · Status: merged (PR #137).
Do: a contract PR (`api-rules.md` "Own foods", the sync shapes included, reviewed by API and APP), then the services with the rules of `algorithms.md` 13.4 and 13.5, and own foods in the recognition pick (review and confirm).
Done: the 13.4 and 13.5 vectors pass end to end; 404 for other users' foods, added to the T-05 checklist; a log with only one-off items counts in the daily summary and analytics.

**M-25 · Training plan builder** · APP · Reqs: FR-P11, P16 · Depends: M-10, B-30 contract PR
Do: build an own plan (weekdays, library and own exercises with sets, reps, rest and weight), edit the structure of a draft or active plan, show the injury warning, ask "Replace your unsaved custom plan?" before generating over an own draft. Built against the mock until B-30 is merged.
Done: an own plan is saved, accepted and logged like a generated one; the 409 and 422 messages are shown.

**M-26 · Own targets and diet builder** · APP · Reqs: FR-P12, P16 · Depends: M-11, B-30 contract PR
Do: own targets with optional macros and the below-minimum warning; own meals for the days of the week from database and own foods, with the allergy warning; replace the meals of a day. Built against the mock until B-30 is merged.
Done: a targets-only plan drives the daily totals; displayed values equal the API response.

**M-27 · Own foods and quick add** · APP · Reqs: FR-P13, P14 · Depends: M-14, B-31 contract PR
Do: an own-food form (per 100 g or per serving, converted as `algorithms.md` 13.4), a "My foods" filter, deleting an own food, a one-off item in a log with "save as own food". Built against the mock until B-31 is merged.
Done: a logged own food and a one-off item show in the daily totals with the API's values.

**D-11 · Documentation for stage 6 and offline sync** · DATA (Kyryl, D30, D31), reviewed by APP · Reqs: FR-P11–P16, NFR-OFF · Depends: D-10, DB-17–19, B-30, B-31, B-27
Do: W-01 and W-02 for these features: `README.md` features; statuses in this file; `docs/database/erd/` (DBML); the thesis (`docs/Project_documentation.docx`): scope and team split, glossary, functional and non-functional requirements, user stories, use case scenarios, database schema, tools; PlantUML sources in `docs/diagrams/`.
Done: the thesis describes only what is merged or in review, with the names of the specs; the document opens in Word; APP approved.

---

## Traceability

| Req | Build | Verify |
| --- | --- | --- |
| FR-U1, U2 | B-02, B-03, DB-14, DB-15, M-03, M-04 | T-02, T-05 |
| FR-U3 | B-04, DB-14, M-05 | T-02, T-05 |
| FR-U4 | B-05, DB-14, M-08 | T-02 |
| FR-U5 | DB-01, DB-07, DB-17, DB-18, B-05, M-08 | T-08 |
| FR-U6, U7 | DB-01, DB-02, DB-14, B-06, B-10, M-06, M-08 (recovery reminder: S-05) | T-02 |
| FR-U8 | S-01 | T-02, T-05 |
| FR-P1–P3 | DB-03, DB-06, DB-14, B-11, M-10 | T-02 |
| FR-P4, P5 | B-10, M-11 | T-02 |
| FR-P6 | DB-04, DB-06, DB-14, B-12, M-11 | T-02 |
| FR-P7 | DB-14, B-11, B-12, M-10, M-11 | T-02 |
| FR-P8 | DB-03, DB-04, DB-06, DB-19, B-08, B-09, M-09 | T-02 |
| FR-P9 | DB-14, B-14, M-12 (push: S-03) | T-02 |
| FR-P10 | DB-16, B-29, M-24 | T-02, T-05 |
| FR-P11, P16 | DB-17, B-30, M-25, M-26 | T-02, T-05 |
| FR-P12 | DB-17, B-30, M-26 | T-02 |
| FR-P13, P14 | DB-18, B-31, M-27 | T-02, T-05, T-08 |
| FR-P15 | DB-19 | T-02 |
| FR-A1 | DB-06, B-08, B-13, M-10 | T-02 |
| FR-A2 | DB-09, B-15, M-13 | T-02 |
| FR-A3 | DB-09, B-21, M-14 | T-02 |
| FR-A4, A5 | B-16, M-13 | T-02 (A4 negative test) |
| FR-N1–N3 | D-05, A-01, DB-04, DB-08, B-19, M-15 | T-02, T-03 |
| FR-N4 | DB-07, DB-08, B-20, B-26, M-15 | T-02 |
| FR-N5 | B-22, M-16 | T-02 |
| FR-R1–R3, R5 | DB-09, DB-10, B-23, B-25, M-17, M-18, M-19 | T-02 |
| FR-R4 | DB-11, B-23, M-18 | T-02 |
| FR-R6 | S-04 | T-02 |
| FR-R7 | S-03 | T-02 |
| NFR-PERF | B-11, B-12, A-01, DB-12, M-21 | T-04 |
| NFR-SCALE | B-01, DB-12 | T-04 |
| NFR-COMP | M-21 | T-06 |
| NFR-SEC | B-02, Z-01 | T-05 |
| NFR-REL | DB-01, DB-08 | T-02, Z-01 |
| NFR-UX | M-02, M-23 | T-06, T-07 |
| NFR-OFF | S-02 | T-02 |
