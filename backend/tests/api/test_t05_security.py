"""T-05 security review (tasks.md T-05), the checklist items that need no database: token
tampering, brute force, reset enumeration, upload abuse, injection and HTTPS only.

User A against user B and injection into queries run on PostgreSQL in
tests/db/test_t05_object_access.py.
"""

import base64
import io
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image

from app.core.security import create_access_token
from app.main import create_app
from tests.conftest import TEST_JWT_SECRET, FakeHealthChecker, make_settings
from tests.fakes import fake_repositories
from tests.services.test_recognition_service import FakeBuffer, FakeProvider, FakeStore

REPO = Path(__file__).resolve().parents[3]
PASSWORD = "secret123"
EMAIL = "ann.secret@example.com"


class _Mails:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def api(tmp_path, provider):
    buffer = FakeBuffer()
    app = create_app(
        settings=make_settings(photo_dir=tmp_path),
        health_checker=FakeHealthChecker(),
        repositories=fake_repositories(recognition=FakeStore()),
        mail_sender=_Mails(),
        recognitions=buffer,
        recognition_provider=provider,
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        client.buffer = buffer
        yield client


def _register(api, email: str = EMAIL) -> dict:
    response = api.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "name": "Ann", "surname": "Nowak"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _me(api, token: str) -> int:
    return api.get("/api/v1/users/me", headers=_bearer(token)).status_code


# ---------------------------------------------------------------- token tampering


def _segments(token: str) -> list[str]:
    return token.split(".")


def _b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def test_a_valid_access_token_reaches_a_protected_route(api):
    assert _me(api, _register(api)["access_token"]) == 200


def test_a_token_with_a_changed_user_id_is_401(api):
    pair = _register(api)
    header, payload, signature = _segments(pair["access_token"])
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    forged = ".".join((header, _b64(claims | {"sub": "2"}), signature))

    assert _me(api, forged) == 401


@pytest.mark.parametrize(
    "token",
    [
        # signed with another secret
        create_access_token(1, "x" * 40, timedelta(minutes=15), datetime.now(UTC)),
        # alg none: no signature at all
        jwt.encode({"sub": "1", "exp": 9999999999, "type": "access"}, None, algorithm="none"),
        # expired an hour ago
        create_access_token(
            1, TEST_JWT_SECRET, timedelta(minutes=15), datetime.now(UTC) - timedelta(hours=1)
        ),
        "",
        "a.b.c",
    ],
    ids=["other-secret", "alg-none", "expired", "empty", "garbage"],
)
def test_forged_or_expired_tokens_are_401(api, token):
    _register(api)
    assert _me(api, token) == 401


def test_a_refresh_token_is_not_an_access_token(api):
    pair = _register(api)

    assert _me(api, pair["refresh_token"]) == 401


# ---------------------------------------------------------------- brute force


def test_password_guessing_is_stopped_even_for_the_right_password(api):
    _register(api)
    for guess in range(10):
        wrong = api.post("/api/v1/auth/login", json={"email": EMAIL, "password": f"guess{guess}x"})
        assert wrong.status_code == 401

    right = api.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})

    assert right.status_code == 429
    assert right.json()["code"] == "rate_limited"
    assert int(right.headers["Retry-After"]) >= 1


def test_password_reset_does_not_reveal_whether_an_email_exists(api):
    _register(api)
    known = api.post("/api/v1/auth/password/forgot", json={"email": EMAIL})
    unknown = api.post("/api/v1/auth/password/forgot", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code
    assert known.content == unknown.content


def test_password_reset_is_rate_limited(api):
    body = {"token": "made-up", "new_password": "newsecret123"}
    for _ in range(10):
        assert api.post("/api/v1/auth/password/reset", json=body).status_code == 422

    response = api.post("/api/v1/auth/password/reset", json=body)

    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited"


def test_a_made_up_reset_token_costs_no_password_hash(api, monkeypatch):
    def no_hash(*_: object) -> str:
        raise AssertionError("hashed before the token was checked")

    monkeypatch.setattr("app.services.password_reset.hash_password", no_hash)

    response = api.post(
        "/api/v1/auth/password/reset", json={"token": "made-up", "new_password": "newsecret123"}
    )

    assert response.status_code == 422
    assert response.json()["details"][0]["code"] == "invalid_token"


# ---------------------------------------------------------------- upload abuse


def _jpeg(size=(32, 32)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "green").save(out, format="JPEG")
    return out.getvalue()


def _upload(api, token, content: bytes, filename="meal.jpg", content_type="image/jpeg"):
    return api.post(
        "/api/v1/meals/recognitions",
        files={"photo": (filename, content, content_type)},
        data={"meal_type": "lunch"},
        headers=_bearer(token),
    )


def test_upload_needs_a_token(api, provider):
    response = api.post(
        "/api/v1/meals/recognitions",
        files={"photo": ("m.jpg", _jpeg(), "image/jpeg")},
        data={"meal_type": "lunch"},
    )

    assert response.status_code == 401
    assert provider.calls == []


@pytest.mark.parametrize(
    ("content", "content_type", "status"),
    [
        (b"x" * (9 * 1024 * 1024 + 1), "image/jpeg", 413),  # over the request limit
        (b"\xff\xd8" + b"x" * (8 * 1024 * 1024), "image/jpeg", 413),  # over 8 MB
        (b"<?php system($_GET['c']); ?>", "image/jpeg", 422),  # a script named .jpg
        (b"%PDF-1.7\n", "application/pdf", 422),
        (b"<svg onload=alert(1)>", "image/svg+xml", 422),
    ],
    ids=["request-over-9mib", "photo-over-8mb", "script-as-jpeg", "pdf", "svg"],
)
def test_oversized_or_non_image_uploads_never_reach_the_ai(
    api, provider, content, content_type, status
):
    token = _register(api)["access_token"]

    response = _upload(api, token, content, content_type=content_type)

    assert response.status_code == status, response.text
    assert provider.calls == []


def test_a_decompression_bomb_is_refused(api, provider, monkeypatch):
    # a real 50-megapixel JPEG would slow the suite; the limit is lowered instead
    monkeypatch.setattr("app.services.photos.MAX_PIXELS", 100)
    token = _register(api)["access_token"]

    response = _upload(api, token, _jpeg(size=(11, 10)))

    assert response.status_code == 422
    assert provider.calls == []


def test_the_client_file_name_never_reaches_the_disk(api, tmp_path):
    token = _register(api)["access_token"]

    response = _upload(api, token, _jpeg(), filename="../../../etc/passwd.jpg")

    assert response.status_code == 201, response.text
    photo_url = response.json()["photo_url"]
    assert re.fullmatch(r"meals/1/[0-9a-f]{32}\.jpg", photo_url)
    assert [p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()] == [
        photo_url
    ]


def test_another_users_recognition_is_404(api):
    ann = _register(api)["access_token"]
    bob = _register(api, "bob.secret@example.com")["access_token"]
    recognition = _upload(api, ann, _jpeg()).json()
    url = f"/api/v1/meals/recognitions/{recognition['id']}"

    assert api.get(url, headers=_bearer(bob)).status_code == 404
    assert api.delete(url, headers=_bearer(bob)).status_code == 404
    assert api.get(url, headers=_bearer(ann)).status_code == 200


# ---------------------------------------------------------------- injection in request data


@pytest.mark.parametrize(
    "email",
    ["' OR '1'='1", "ann@example.com'; DROP TABLE app_user;--", "a@b.c\x00", '{"$gt": ""}'],
)
def test_injection_in_the_login_email_is_rejected_not_executed(api, email):
    _register(api)

    response = api.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})

    assert response.status_code in (401, 422), response.text
    assert response.json()["code"] in ("invalid_credentials", "validation_error")


NUL = "a\x00b"


@pytest.mark.parametrize(
    ("method", "path", "request_args", "field"),
    [
        ("post", "/auth/register", {"json": {"name": NUL}}, "body.name"),
        ("patch", "/users/me", {"json": {"surname": NUL}}, "body.surname"),
        ("get", "/exercises", {"params": {"q": NUL}}, "query.q"),
        ("get", "/foods", {"params": {"q": NUL}}, "query.q"),
        ("post", "/exercises", {"json": {"name": NUL}}, "body.name"),
        ("post", "/exercises", {"json": {"instruction": NUL}}, "body.instruction"),
        ("post", "/foods", {"json": {"name": NUL}}, "body.name"),
        ("post", "/training-plans", {"json": {"plan_name": NUL}}, "body.plan_name"),
        ("post", "/diet-plans", {"json": {"name": NUL}}, "body.name"),
        (
            "post",
            "/diet-plans/generate",
            {"json": {"meals_per_day": 3, "dietary_restrictions": NUL}},
            "body.dietary_restrictions",
        ),
        ("put", "/reminders", {"json": [{"message": NUL}]}, "body.0.message"),
        (
            "post",
            "/nutrition-logs",
            {"json": {"custom_items": [{"name": NUL}]}},
            "body.custom_items.0.name",
        ),
    ],
)
def test_a_nul_in_free_text_is_422_at_the_field(api, method, path, request_args, field):
    # PostgreSQL text cannot hold NUL: refused before it reaches psycopg (api-rules.md)
    token = create_access_token(1, TEST_JWT_SECRET, timedelta(minutes=15), datetime.now(UTC))

    response = getattr(api, method)(f"/api/v1{path}", headers=_bearer(token), **request_args)

    assert response.status_code == 422, response.text
    details = {(d["field"], d["code"]) for d in response.json()["details"]}
    assert (field, "invalid_value") in details


def test_a_mongo_operator_as_a_recognition_id_is_422(api):
    token = _register(api)["access_token"]

    response = api.get("/api/v1/meals/recognitions/" + '{"$ne":null}', headers=_bearer(token))

    assert response.status_code in (404, 422)


# ---------------------------------------------------------------- HTTPS only


def test_the_proxy_listens_only_on_https_with_hsts():
    conf = (REPO / "deploy" / "nginx" / "default.conf").read_text(encoding="utf-8")
    listens = re.findall(r"^\s*listen\s+([^;]+);", conf, re.M)

    assert listens and all("443" in listen and "ssl" in listen for listen in listens)
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in conf
    assert re.search(r'add_header Strict-Transport-Security "max-age=\d{8,}', conf)


class _ComposeLoader(yaml.SafeLoader):
    """Compose's own tags (`!reset`, `!override`) read as plain values."""


def _compose_tag(loader, suffix, node):
    return loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode) else None


_ComposeLoader.add_multi_constructor("!", _compose_tag)


def test_in_production_only_the_proxy_publishes_a_port():
    text = (REPO / "docker-compose.prod.yml").read_text(encoding="utf-8")
    compose = yaml.load(text, Loader=_ComposeLoader)
    published = {name for name, service in compose["services"].items() if service.get("ports")}

    assert published <= {"proxy", "nginx"}, published
