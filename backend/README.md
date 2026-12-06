# FitPlan Pro backend

FastAPI application, API prefix `/api/v1`. Uses Python 3.12 and [uv](https://docs.astral.sh/uv/).

## Run

```bash
cd backend
uv run alembic upgrade head               # create or update the PostgreSQL schema
uv run python -m app.db.seed              # load or refresh the reference data
uv run python -m app.db.demo_seed         # demo users for the Stats screen (password demo12345)
uv run uvicorn app.main:app --reload      # http://localhost:8000/api/v1/docs
```

Settings come from the repository `.env` (see `.env.example`). Start the data stores first with `docker compose up -d` from the repository root; without them `/api/v1/health` answers `degraded`.

Auth needs `JWT_SECRET` (at least 32 random bytes, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`) in `.env`; without it, or with a shorter one, the app refuses to start and names the variable. Other auth settings (`BCRYPT_ROUNDS`, `AUTH_RATE_LIMIT`, `AUTH_RATE_WINDOW_SECONDS`) have the defaults of `api-rules.md`.

Docker image: `docker build -t fitplan-backend backend` from the repository root; the compose service comes with DB-05.

### Hardening (api-rules.md)

`app/core/middleware.py`, in the order a request passes them:

- `X-Request-ID` ([asgi-correlation-id](https://github.com/snok/asgi-correlation-id)): a valid UUID from the client is kept, otherwise a new one; returned on every response and added to every log line as `request_id`.
- CORS only for `CORS_ORIGINS`, a JSON list (empty by default; the native Android app sends no `Origin`). Expo web: `CORS_ORIGINS='["http://localhost:8081"]'`.
- Security headers: the defaults of [secure](https://github.com/TypeError/secure); the Swagger UI page has no CSP, because it loads from a CDN.
- Body limit 1 MiB, 9 MiB on `POST /meals/recognitions` (`MAX_BODY_BYTES`, `MAX_UPLOAD_BODY_BYTES`): 413 `payload_too_large`, by `Content-Length` or by the bytes read.

## Check

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

CI (DB-05) runs the same commands.

### Contract conformance (B-28)

`tests/contract/` fails when the app drifts from `docs/api/openapi.yaml`:

- every served operation must exist in the contract with the same `operationId`, parameters, request body and response schemas (`drift.py`); contract operations that are not implemented yet must be listed in `tests/contract/pending.py`, and that list must equal what the app does not serve (remove an operation there when you implement it);
- schemathesis generates requests from the contract for every implemented operation and validates the responses.

A route with parameters or a body passes `responses=VALIDATION_ERROR_RESPONSE` (from `app.core.errors`), so its 422 is documented with the contract `Error` model instead of FastAPI's `HTTPValidationError`.

## Layout

| Path | Contents |
| --- | --- |
| `app/main.py` | App factory, lifespan (MongoDB client), routers |
| `app/core/` | Settings, JSON logging, error model of the contract, hardening middleware |
| `app/api/v1/` | Routers, one module per tag |
| `app/services/` | Use cases that combine the domain with storage |
| `app/domain/` | Pure functions of `docs/instructions/algorithms.md`; `constants.py` holds every constant |
| `app/db/` | DATA: `base.py` (declarative base, naming convention), `enums.py`, `session.py` (sync and async engines, D17), `models/` (one module per schema module) |
| `alembic/` | DATA: migrations; `0001_baseline` creates the whole schema |
| `app/db/seed.py` | DATA: loads `database/seed/*.csv` (one file per table, header = column names); upsert by name, one transaction (DB-02) |

Drivers (decisions D17, D18): psycopg 3 for PostgreSQL, PyMongo async for MongoDB.
