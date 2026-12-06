import logging
import uuid

import psycopg
import pytest
from fastapi import APIRouter, Query
from fastapi.testclient import TestClient
from sqlalchemy.exc import DataError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.core.errors import AppError, ErrorCode
from app.main import create_app
from app.services.health import HealthReport
from tests.conftest import FakeHealthChecker, make_settings


def test_health_ok(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "postgres": "ok", "mongo": "ok", "version": "test"}


def test_health_degraded_when_a_store_is_down(client, health_checker):
    health_checker.report = HealthReport(postgres="ok", mongo="down", version="test")
    body = client.get("/api/v1/health").json()
    assert body["status"] == "degraded"
    assert body["mongo"] == "down"


def test_unknown_route_uses_error_model(client):
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    assert response.json() == {"code": "not_found", "message": "Not Found", "details": []}


def test_wrong_method_uses_error_model(client):
    response = client.post("/api/v1/health")
    assert response.status_code == 405
    assert response.json()["code"] == "method_not_allowed"


def _add_test_routes(client):
    router = APIRouter()

    @router.get("/_test/validate")
    async def validate(age: int = Query(ge=16, le=100)) -> dict:
        return {"age": age}

    @router.get("/_test/app-error")
    async def app_error() -> dict:
        raise AppError(409, ErrorCode.CONFLICT, "Already exists", [{"field": "body.email"}])

    @router.get("/_test/crash")
    async def crash() -> dict:
        raise RuntimeError("secret detail")

    client.app.include_router(router, prefix="/api/v1")


def test_validation_error_is_422_with_field_details(client):
    _add_test_routes(client)
    response = client.get("/api/v1/_test/validate", params={"age": 15})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["details"][0]["field"] == "query.age"
    assert body["details"][0]["code"] == "greater_than_equal"


def test_app_error_keeps_code_and_details(client):
    _add_test_routes(client)
    response = client.get("/api/v1/_test/app-error")
    assert response.status_code == 409
    assert response.json() == {
        "code": "conflict",
        "message": "Already exists",
        "details": [{"field": "body.email"}],
    }


def test_unhandled_error_hides_internals(client):
    _add_test_routes(client)
    response = client.get("/api/v1/_test/crash")
    assert response.status_code == 500
    assert response.json() == {
        "code": "internal_error",
        "message": "Internal server error",
        "details": [],
    }


def test_openapi_is_served_under_prefix(client):
    spec = client.get("/api/v1/openapi.json").json()
    assert spec["paths"]["/api/v1/health"]["get"]["operationId"] == "getHealth"


def test_405_lists_every_method_of_the_path(client):
    router = APIRouter()

    @router.get("/_test/things")
    async def list_things() -> dict:
        return {}

    @router.post("/_test/things")
    async def create_thing() -> dict:
        return {}

    client.app.include_router(router, prefix="/api/v1")
    response = client.delete("/api/v1/_test/things")

    assert response.status_code == 405
    assert response.headers["Allow"] == "GET, POST"


def test_409_descriptions_follow_the_logs_rule(client):
    """api-rules.md "Logs": another user's identical client_uuid is that user's own row."""
    paths = client.app.openapi()["paths"]
    texts = [
        paths["/api/v1/workouts"]["post"]["responses"]["409"]["description"],
        paths["/api/v1/body-metrics"]["post"]["responses"]["409"]["description"],
    ]
    assert all("user's deleted" in text for text in texts), texts
    assert not any("another user" in text or "foreign" in text for text in texts), texts


# ---------------------------------------------------------------- database errors, 500, start


def _raise_on_get(client, path, exc):
    router = APIRouter()

    @router.get(path)
    async def failing() -> dict:
        raise exc

    client.app.include_router(router, prefix="/api/v1")


def test_a_value_the_database_refuses_is_422_without_the_driver_text(client):
    orig = psycopg.DataError("PostgreSQL text fields cannot contain NUL (0x00) bytes: a\x00b")
    _raise_on_get(client, "/_test/data-error", DataError("INSERT ...", {"name": "a\x00b"}, orig))

    response = client.get("/api/v1/_test/data-error")

    assert response.status_code == 422
    body = response.json()
    assert (body["code"], body["details"][0]["code"]) == ("validation_error", "invalid_value")
    assert "NUL" not in response.text and "INSERT" not in response.text


def test_an_exhausted_pool_is_503_with_retry_after_and_one_warning(client, caplog):
    _raise_on_get(client, "/_test/pool", PoolTimeoutError("QueuePool limit of size 10 reached"))

    with caplog.at_level(logging.WARNING, logger="app.core.errors"):
        response = client.get("/api/v1/_test/pool")

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert response.json()["code"] == "service_unavailable"
    records = [r for r in caplog.records if r.name == "app.core.errors"]
    assert [(r.levelno, r.exc_info) for r in records] == [(logging.WARNING, None)]


def test_a_500_carries_the_request_id_and_the_security_headers(client):
    _add_test_routes(client)
    request_id = str(uuid.uuid4())

    response = client.get("/api/v1/_test/crash", headers={"X-Request-ID": request_id})

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert response.headers["X-Request-ID"] == request_id
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "Content-Security-Policy" in response.headers


@pytest.mark.parametrize("secret", ["", "short-secret"])
def test_the_app_refuses_to_start_without_a_valid_jwt_secret(secret):
    app = create_app(settings=make_settings(jwt_secret=secret), health_checker=FakeHealthChecker())

    with pytest.raises(RuntimeError) as error, TestClient(app):
        pass

    assert "JWT_SECRET" in str(error.value) and "32" in str(error.value)
    assert secret == "" or secret not in str(error.value)


def test_the_app_starts_with_a_valid_jwt_secret():
    app = create_app(settings=make_settings(), health_checker=FakeHealthChecker())

    with TestClient(app) as api:
        assert api.get("/api/v1/health").status_code == 200
