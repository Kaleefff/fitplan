# API rules

Behaviour the OpenAPI contract (`docs/api/openapi.yaml`, D-03) must follow and that `algorithms.md` does not cover. Also the security checklist for T-05.

## Conventions

- Prefix `/api/v1`. JSON field names are snake_case, as in the schema (only the internal Mongo documents use camelCase).
- Error body `{code, message, details[]}`; `details[]` items have `field` (path), `code`, optional extra keys. Validation and database data errors (SQLSTATE class 22, ids outside the column range, NUL in text) are 422 `validation_error` / `invalid_value`, never 500.
- A value that passes validation but is refused by PostgreSQL (SQLSTATE class 22) gives one `details[]` item with code `invalid_value` and no `field`: the database does not say which parameter it refused, and naming it from the value would put the value in the answer. `field` is absent whenever a value cannot be tied to a field; the app shows such an item as a form-level error.
- Status codes: 401 `unauthorized` / `invalid_credentials`, 405 `method_not_allowed`, 404 for missing rows and for other users' rows (no difference), 409 `conflict` on every operation that can conflict (archived plan, deleted `client_uuid`, occupied day or weekday), 413 `payload_too_large`, 429 `rate_limited` with `Retry-After`, 503 `service_unavailable` with `Retry-After` when the DB pool is exhausted.
- Lists of library data are ordered by name, then id, and paginated. Inactive foods (`is_active = false`) are hidden (detail 404) and cannot be logged.
- Dates: `log_date`, `measured_on` and similar may be at most tomorrow in the user's time zone (`future_date`). Time zone = IANA name on `app_user.timezone`, validated.
- Object-level authorization on every query: a user reads and writes only their own rows.

## Auth and account (FR-U1–U5, U8)

- bcrypt cost 12 (`BCRYPT_ROUNDS`); passwords 8–72 bytes, never logged or returned.
- Access token 15 min; refresh token 30 days, sliding (each rotation gives a fresh 30 days), rotated on every use; reuse of a rotated token revokes its whole family. Access tokens stay valid until expiry after logout (no deny list).
- Logout with the caller's own refresh token (even an already rotated one) revokes its family, 204; an unknown or foreign token is 401 and revokes nothing.
- Rate limit on register, login, forgot password, password reset and the password-checking account routes: 10 requests per 60 s per client IP and route (`AUTH_RATE_LIMIT`, `AUTH_RATE_WINDOW_SECONDS`), per process; the hard limit is at the reverse proxy. No per-account lockout.
- Registration: `name` and `surname` required, 1–100 characters after trimming. Wrong password and unknown email give the same response.
- Email addresses are lowercased as a whole (local part and domain) on register, login and email change: one account per mailbox.
- Password reset: token stored hashed, single use, 1 h expiry, same response whether the email exists or not; a reset revokes all refresh tokens.
- Change email or password needs the current password (wrong: 401 `invalid_credentials`, not a session error). Password change revokes all refresh tokens; email change keeps sessions, is not verified, same email is a no-op 200. Social-only accounts get 422 `no_password` for both and delete their account without a password.
- Account deletion: PostgreSQL first (`app_user` cascades), then the Mongo buffer and the photos in `PHOTO_DIR/meals/<user id>/`. If the second step fails it is logged and the cleanup job removes the leftovers.
- Social sign-in (stretch): verify the provider ID token server-side, link by verified email, store `oauth_identity`, issue the normal token pair.

## Profile (FR-U6, U7)

- Profile fields and ranges as `algorithms.md` 0; one error per invalid or missing field.
- Injuries: no count limit, `start_date` not in the future; listed active first, then newest start date. `expected_end_date` = `start_date` + the injury type's `avg_healing_time_days`, computed and returned in `Injury` (no column). An injury is never ended automatically; only the user sets `is_active: false`.
- Allergies and excluded foods are replaced as a whole (PUT): duplicate ids dropped; an unknown or inactive id is 422 `not_found` and nothing changes.

## Plans (FR-P1–P9, FR-A1)

- Generation, acceptance, swap: `algorithms.md` 4 and 5. A missing plan or another user's plan is 404.
- `PATCH /session-exercises/{id}` edits sets, reps, rest, weight (0–999.99) of a draft or active plan; archived is 409. From B-30 the ranges of `algorithms.md` 0 "Own plans" apply (sets 1–10, reps 1–100, rest 0–600 s) and the session's `estimated_duration` is recomputed (13.1).
- `PATCH /training-sessions/{id}` moves a session to another weekday; a weekday already used in the plan is 409, and so is a session of an archived plan. From B-30 a move recomputes the plan's `session_order` in weekday order (`algorithms.md` 13.3).
- Adding, editing or ending an injury never changes a plan. When it happens and an active training plan exists, the app asks "Your injuries changed. Generate a new plan?"; yes calls generate with the active plan's goal, days, level and equipment (`algorithms.md` 4.8). The active plan stays until the new draft is accepted; logged workouts are not touched.
- `GET /sessions/next`: each session of the active plan recurs on its weekday from `start_date` to `end_date`; the next date is today or later in the user's time zone, skipping dates on which that session already has a workout; earliest date wins, ties by `session_order`; 404 without one.

## Custom exercises (FR-P10)

- Ownership as D26. Every exercise read (list, search, detail, alternatives, eligibility, workout validation) returns `user_id IS NULL OR user_id = current user`.
- Another user's custom exercise answers exactly like a missing row: 404 on reads; on writes the existing unknown-exercise error (swap 422 `unknown_exercise`, workout 422 `not_found`).
- Only the owner can edit or delete a custom exercise. Library exercises are read-only.
- A custom exercise has exactly one primary muscle group; the secondary groups do not include it.
- Names are unique per user after `lower()` (409 `conflict`, `body.name` `duplicate`); a name equal to a library exercise's or another user's is allowed.
- At most 200 custom exercises per user; one more is 409 `conflict` with code `limit_reached`.
- `difficulty_level` is required on create, as for library exercises (a swap checks it, `algorithms.md` 4.9). `description` and `instruction` are optional and stored as an empty string.
- `PATCH` or `DELETE` of a library exercise answers 404, like another user's custom exercise. Deleting a custom exercise that a session exercise (also as `original_exercise_id`), a logged workout (soft-deleted ones included) or a personal record still references is 409 `conflict` with code `in_use`; an unused one is deleted for real.
- Ordering and pagination stay as in Conventions, with library and own exercises mixed.

## Own plans (FR-P11, P12, P16, post-course)

The endpoint and field names are a proposal; the B-30 contract PR fixes them (`docs/api/openapi.yaml`, reviewed by API and APP). Rules: `algorithms.md` 13.1–13.3, D28.

- `POST /training-plans` and `POST /diet-plans` create the whole draft and answer 201; the previous draft is replaced, as by generate.
- `TrainingPlan` and `DietPlan` gain `source` (`generated` / `custom`). Planned exercises gain `injury_warning`, meal items gain `allergy_warning`, and a diet plan may carry `warnings[]`.
- Structural edits, on a draft or active plan of either source; an archived plan is 409:
  - `PATCH /training-plans/{id}`: name, goal.
  - `POST /training-plans/{id}/sessions`: a new session with its 1–15 exercises, in one transaction; a weekday already used in the plan is 409.
  - `DELETE /training-sessions/{id}`: deleting the last session is 409.
  - `PATCH /training-sessions/{id}` gains `session_name`, beside the weekday move.
  - `PUT /training-sessions/{id}/exercises`: the whole list of 1–15 entries, merged by id. An entry with an `id` that leaves out `planned_weight` keeps the stored weight; an explicit null clears it; a new entry without `planned_weight` is NULL. The service fills the left-out weights from the current rows before the store replaces the list.
  - `PATCH /diet-plans/{id}`: name, goal, targets.
  - `PUT /diet-plans/{id}/days/{day_index}`: the meals of the day, merged by id.
- Before generating over an own draft, the app asks "Replace your unsaved custom plan?".
- `POST /training-plans` also takes 1–15 exercises per session, so no route leaves a session empty. In a merged list the same `id` twice is 422 `duplicate` at the second entry's `id`.
- `planned_time` of a meal is optional; the default is `algorithms.md` 13.2.
- Errors: 422 `validation_error` with `details[].code` one of `unknown_exercise`, `unknown_food`, `duplicate`, `unknown_id`, `macros_mismatch`, `empty_plan`, `too_large` (a meal's protein, fat or carbs above 9999.99, at `body.meals.<i>.items`) (or a field validation code); 409 `conflict`. `details[].field` is the body path in the dotted form of Conventions, for example `body.sessions.1.exercises.0.exercise_id`.
- Own plans are cached offline like any plan (Sync).

## Own foods (FR-P13, P14, post-course)

Contract: `docs/api/openapi.yaml` (B-31), the sync shapes included through `NutritionLogInput` and `NutritionLog`. Rules: `algorithms.md` 13.4, 13.5, D29.

- Ownership as D26: every food read returns `user_id IS NULL OR user_id = current user`. Another user's food answers like a missing one: 404 on reads, 422 `validation_error` with `details[].code` `not_found` in a log (`unknown_food` in a plan).
- `POST /foods`, `PATCH /foods/{id}`, `DELETE /foods/{id}` for the owner only; a database food gives 404 on writes. A name already used by one of the user's active own foods is 409 `conflict` (`details[].code` `duplicate`); more than 500 active own foods is 409 `conflict` (`details[].code` `limit_reached`), as for custom exercises. `DELETE` is 204 whether the food is deleted or deactivated.
- A deactivated own food is gone for its owner too: `GET`, `PATCH` and `DELETE` answer 404, and its name is free again for a new own food. Logs and plan meals that use it keep showing its name.
- Values are per 100 g. 422 `validation_error` with `details[].code` `macros_over_100` when protein + fat + carbs is above 100, `vegan_not_vegetarian` when vegan is set without vegetarian (13.4; on `PATCH`, for the food after the change), and `not_found` on `body.allergen_ids` for an unknown allergen.
- `PUT /users/me/excluded-foods` takes database foods only: an own food id answers like an unknown one (422 `not_found`), because excluded foods only filter the generator (5.2, D29). `GET` still returns the user's list.
- `GET /foods` gains `is_custom` on each food and the filter `custom_only`, as `/exercises`. Inactive own foods are hidden like any inactive food (Conventions).
- `NutritionLogInput` gains `custom_items[]` (name, grams, kcal, protein, fat, carbs). `items` may be empty, but a log with no item at all is 422 `empty_log` on `body.items`. The response returns the one-off items ordered by id. `PATCH` replaces them when `custom_items` is sent; the kind not sent keeps its stored values.
- "Save for later" is `POST /foods` followed by a normal log item; there is no combined endpoint.

## Logs (FR-A2, A3, R1 data)

- Every create carries a client `client_uuid`, unique per user (`UNIQUE (user_id, client_uuid)` on `workout_log`, `nutrition_log`, `body_metrics`): another user's identical UUID is stored as that user's own row. Repeating it returns the first answer (201, nothing applied twice); the `client_uuid` of the user's own deleted row is 409. Deletes are soft (`deleted_at`) and keep the adjustments and records they produced.
- `POST /workouts`: sets matched to planned exercises by `session_exercise_id`, else by `exercise_id`; 422 for a repeated `(exercise_id, set_number)`, an unknown exercise or session, or a `session_exercise_id` outside the given session. Editing a workout (`PUT`) keeps its `client_uuid`, does not adapt the plan and does not recompute records.
- `POST /body-metrics`: one measurement per day; saving again for the day replaces it (fields not sent become null); the same `client_uuid` may move it to another free day. The newest live measurement is copied to `user_profile.current_weight` and `tdee` is recomputed; a backdated one does not change the profile; deleting the newest restores the previous. A later profile update wins until the next measurement. History newest first.
- Nutrition logs: macros computed from the food database (grams to 0.1, values half up to 2 places), totals = sum of the rounded items. Items are listed by `food_item_id`. The same food twice in one log is 422 `duplicate`; an item whose grams round to 0.0 is 422 `invalid_value`; a log whose kcal, protein, fat or carbs total is above 9999.99 is 422 `too_large`. `planned_meal_id` may point to any meal of the user's diet plans. `PATCH` replaces all items when `items` is sent.
- `GET /nutrition/daily-summary`: targets of the active diet plan for any date (null without one), totals, `remaining` (may be negative), average hunger before and after ignoring empty values, rounded half up to one decimal in the response (the repository returns them unrounded); `logs` ordered by id.

## Recognition (FR-N1–N4)

- Upload: type and size checked, EXIF stripped, stored as `PHOTO_DIR/meals/<user id>/<uuid>.<ext>`; `ai-service` calls the Gemini API (D25) with a timeout chosen so the whole request stays within NFR-PERF (10 s); Gemini errors and timeouts are returned directly (no `failed` document). Only the photo is sent to Gemini: no user data, allergies or ids. `ai-service` uses a Gemini API key from a project with billing enabled (paid tier): paid-tier content is not used to train or improve Google's models, Google logs it for a limited period for abuse detection, security and legal reasons, and the terms allow only the paid tier for an app offered to users in the EEA.
- Deleted account: an access token stays valid until it expires (up to 15 min) after the account is deleted, so `POST /meals/recognitions` first checks that the user still exists and answers 401 `unauthorized` if not, before the Gemini call and before a photo or buffer document is stored. Other routes do not look the user up: their PostgreSQL writes fail on the foreign key.
- Labels: the backend sends the active `food_item.recognition_label` values with every `/predict` call and caches the list for 10 minutes; `ai-service` has no database access and holds only the Gemini key.
- Review: add, remove, replace items, change grams (nutrition recalculated, `corrected = true`). An item added by hand gets `confidence` 1.0, so `low_confidence` is false; the document's `overall_confidence`, stored at upload, does not change. Adding or picking a food the review already lists is 422 `duplicate` at once; the user changes the grams of the existing item instead. Confirm as `algorithms.md` 11. A failure inside confirm leaves PostgreSQL unchanged and the document intact.
- `nutrition_log.meal_photo_url` holds the relative `meals/<user id>/<uuid>.<ext>`; any download URL is built at response time (`algorithms.md` 11).
- Photos of confirmed meals are kept until account deletion; orphaned photos (no unexpired recognition and no nutrition log references them) are removed by the cleanup job as in `mongo_buffer.md` "Photo cleanup", which deletes nothing when MongoDB or PostgreSQL cannot be read.

## Reports and notifications (FR-R1, R6, R7, P9)

- `report_type` is derived from the period; generating the same period again replaces the stored report. Fewer than 7 days of history is 422 `insufficient_data`. Goal prediction fields are taken as of the generation day; `training_sessions_planned` is the compliance denominator rounded.
- Export (stretch): CSV `section,key,value`, UTF-8 with BOM; PDF with an embedded Unicode font (Polish letters must print). Same figures as the report.
- Reminders: the app proposes reminders from the accepted plan's weekdays and meal times and saves them with `PUT /reminders` (whole list replaced, at most 50); the server creates none by itself. `time_of_day` is wall-clock time, never converted.
- `GET /notifications`: rows with `scheduled_at <= now`, dismissed ones included, ordered by `scheduled_at` then id, both newest first; paginated with `limit`/`offset`. There is no dismiss endpoint.
- Push tokens (stretch): Expo format only, unique per device (re-registering refreshes it; a token used by another user moves to the new user), at most 10 per user (least recently seen dropped), invalid tokens removed. `DELETE /devices/push-token` is 204; for an unknown token or another user's token nothing changes.
- Push delivery (stretch): the `notification` row is the queue (`is_sent = false`); retried for 24 h; `PUSH_ENABLED=false` disables delivery. Producers: weekly report (`progress_update`), new personal record (`achievement`).

## Sync (NFR-OFF, stretch)

- Offline entities: plans (read), workout logs, nutrition logs, body metrics.
- `POST /sync/push`: at most 200 items, each in its own transaction; result per item `applied`, `unchanged`, `conflict` (with `server_copy`) or `rejected` (Error body, fields relative to the item).
- Workout and nutrition logs are append-only in sync (create and delete); body metrics can be edited. An edit or delete with a stale or missing `base_updated_at` on an edited row is a `conflict`; re-sending an identical item is `unchanged`; a deleted item stays deleted.
- `GET /sync/pull?cursor=`: changes ordered by (`updated_at`, kind, id), `limit` across kinds, tombstones included; the last page's cursor is `now − 60 s`, so the client applies items idempotently.
- Synced workouts update personal records but never adapt the plan.
- Offline scope: workout logs, nutrition logs and body metrics are synced. Plans and libraries are not synced: the app caches `GET /training-plans/active`, `GET /diet-plans/active`, the exercises of the active training plan, and the foods of the active diet plan plus the 50 most recently logged foods and the user's active own foods, and refreshes them after every sync run. One-off items travel inside `NutritionLogInput` (`custom_items`). Search, plan generation and plan edits, recognition, analytics and reports are online-only.
- Push item: `entity`, `client_uuid` (the entity's own), `deleted`, `base_updated_at`, `data` = `WorkoutInput`, `NutritionLogInput` or `BodyMetricsInput` (null when `deleted`). Items are applied in array order; `data` follows the same rules and errors as the online endpoints. An item's shape is checked before any lookup: a delete with `data` is `rejected` (422 `validation_error` at `data`, code `not_allowed`), a create or edit without `data` too (at `data`, code `missing`), and so is a `data.client_uuid` other than the item's (at `data.client_uuid`, code `mismatch`); the same value or none is accepted.
- Push outcomes, checked in this order: (a) `base_updated_at` null means a create, set means an edit (body metrics) or a delete. (b) An item whose result equals the current server state is `unchanged`: a create or edit whose data equals the live row, a delete of a tombstone or of an unknown `client_uuid`. (c) Create with an unknown `client_uuid` → `applied`; create with a known `client_uuid` and different data → `conflict`. (d) Any change to a deleted `client_uuid` → `conflict` with the tombstone as `server_copy` (a deleted item stays deleted). (e) Delete or body-metrics edit of a live row → `applied` when `base_updated_at` equals its `updated_at`, otherwise `conflict` with `server_copy`. (f) A body-metrics create on a day that already has a live row with another `client_uuid` → `conflict` with that row as `server_copy` (one live row per day); sync never rewrites a row's `client_uuid`, while the online `POST /body-metrics` keeps replacing the day's row. (g) Invalid `data` → `rejected`, as in the existing bullet; so is a value that passes validation and is then refused by PostgreSQL (SQLSTATE class 22): 422 `validation_error` with one `invalid_value` item without `field` ("Conventions"), that item's transaction rolled back, the items before and after it applied as usual. Not listed in (a)–(g): an edit (body metrics) that moves a live row to a day with another live row is a `conflict` with that day's row as `server_copy`, as (f); a body-metrics edit of an unknown `client_uuid` is handled as a create ((c), (f)), so the measurement is kept; an edit of a workout or nutrition log that is not `unchanged` (b) and not on a tombstone (d) is `rejected`, 422 `validation_error` at `base_updated_at` with code `append_only` (send a delete and a create).
- A create and a delete of the same `client_uuid` in one push: the delete needs the row's `updated_at` as `base_updated_at` (e), which the client learns only from that push's result, so the delete is a `conflict` and the row stays live. The app compacts such a pair away before pushing (M-20); a client that pushes it anyway pushes the delete again with the create's `updated_at`.
- `applied` and `unchanged` results carry the row's current `updated_at` (null for a delete of an unknown `client_uuid`); the client stores it as the item's next `base_updated_at`.
- Workout and nutrition log edits made offline are pushed as a delete and a create (append-only). Online `PUT /workouts/{id}` and `PATCH /nutrition-logs/{id}` stay as they are and show up in the next pull.
- Pull: `cursor` is opaque (the server's encoding of the last key); without it the pull starts from the beginning and sends tombstones like any other pull (a first or full download included), so a client may reinstall over old local data; a malformed cursor is 422 `validation_error`; `limit` 1–100, default 100 (not the list default of 20). Kind order: `body_metrics`, `nutrition_log`, `workout`. A live item's `data` has the shape of the GET response (`Workout`, `NutritionLog`, `BodyMetrics`); a tombstone has `deleted_at` and `data: null`. The client stores `next_cursor` and applies items by `client_uuid`, newer `updated_at` wins; the app keys body metrics by `measured_on` (one live row per day), so a pulled live row replaces the local live row of that day, whatever its `client_uuid`. A pulled item is not pushed back as is: the app builds the push `data` (the Input schema) from its own local data; the last page's cursor may be earlier than the cursor sent (the 60 s overlap); the client still stores it.
- `updated_at` and `base_updated_at` are returned and compared with microsecond precision.
- A sync run is push first, then pull; changes made online or on another device arrive through the pull.

## Hardening (NFR-SEC, NFR-SCALE)

Request IDs, CORS limited to the app origins, security headers, body limit 1 MiB (9 MiB on upload), HTTPS only with HSTS at the proxy, no secrets, tokens or full emails in logs (user id only), dependency audit in CI, DB pool and workers sized for 500 sessions.
