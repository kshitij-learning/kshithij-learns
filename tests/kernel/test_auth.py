"""Sign-in and role checks (B02: auth accept/reject per role)."""

import base64
import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kshitij.kernel.config import Settings
from kshitij.main import create_app
from tests.kernel.conftest import STUDENT_ID, FakePrincipals, make_settings, token
from tools import dev_token


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


def test_me_returns_the_verified_identity(
    client: TestClient, keys: Path, principals: FakePrincipals
) -> None:
    principals.roles["user-1"] = frozenset({"student"})

    response = client.get("/v1/me", headers=bearer(token(keys)))

    assert response.status_code == 200
    assert response.json() == {
        "user_id": "user-1",
        "roles": ["student"],
        "student_id": str(STUDENT_ID),
    }


def test_me_for_a_user_without_roles(client: TestClient, keys: Path) -> None:
    response = client.get("/v1/me", headers=bearer(token(keys, "new-user")))

    assert response.json() == {"user_id": "new-user", "roles": [], "student_id": None}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Basic dXNlcjpwYXNz"}, {"Authorization": "Bearer"}],
    ids=["no header", "basic scheme", "empty bearer"],
)
def test_requests_without_a_bearer_token_are_rejected(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get("/v1/me", headers=headers)

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["code"] == "unauthenticated"


@pytest.fixture(scope="module")
def other_keys(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("other-keys")
    dev_token.init(directory)
    return directory


def hs256_forgery(secret: bytes) -> str:
    """The classic algorithm-confusion attack, built by hand: PyJWT refuses to sign it."""

    def encode(part: bytes) -> str:
        return base64.urlsafe_b64encode(part).rstrip(b"=").decode()

    header = encode(json.dumps({"alg": "HS256", "typ": "JWT", "kid": dev_token.KID}).encode())
    claims = {
        "sub": "user-1",
        "aud": "test-project",
        "iss": "https://securetoken.google.com/test-project",
    }
    payload = encode(json.dumps({**claims, "iat": 1, "exp": 4102444800}).encode())
    signature = hmac.new(secret, f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{encode(signature)}"


def forged_tokens(keys: Path, other_keys: Path) -> dict[str, str]:
    public = (keys / "jwks.json").read_bytes()
    return {
        "expired": token(keys, lifetime=-60),
        "wrong audience": token(keys, claims={"aud": "another-project"}),
        "wrong issuer": token(keys, claims={"iss": "https://securetoken.google.com/other"}),
        "signed by another key": dev_token.mint(other_keys, "user-1", "test-project"),
        "unknown key id": token(keys, kid="not-a-known-key"),
        "no subject": token(keys, claims={"sub": None}),
        "empty subject": token(keys, claims={"sub": ""}),
        "no expiry": token(keys, claims={"exp": None}),
        "HS256 with the public key": hs256_forgery(public),
        "not a JWT": "not.a.jwt",
    }


@pytest.mark.parametrize(
    "case",
    [
        "expired",
        "wrong audience",
        "wrong issuer",
        "signed by another key",
        "unknown key id",
        "no subject",
        "empty subject",
        "no expiry",
        "HS256 with the public key",
        "not a JWT",
    ],
)
def test_invalid_tokens_are_rejected(
    client: TestClient, keys: Path, other_keys: Path, case: str
) -> None:
    response = client.get("/v1/me", headers=bearer(forged_tokens(keys, other_keys)[case]))

    assert response.status_code == 401, response.text
    assert response.json()["code"] == "unauthenticated"


def test_unreachable_signing_keys_are_a_503_not_a_401(keys: Path) -> None:
    # Port 1 on loopback refuses at once: no external network is touched.
    settings = make_settings(keys, auth_jwks_url="http://127.0.0.1:1/jwks")
    app = create_app(settings.model_copy(update={"auth_jwks_file": None}))
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/v1/me", headers=bearer(token(keys)))

    assert response.status_code == 503
    assert response.json()["code"] == "auth_unavailable"


@pytest.mark.parametrize(
    ("roles", "path", "status"),
    [
        ({"student"}, "/test/faculty", 403),
        ({"faculty"}, "/test/faculty", 200),
        ({"admin"}, "/test/faculty", 403),
        ({"student", "faculty"}, "/test/faculty", 200),
        ({"ops"}, "/test/staff", 200),
        ({"admin"}, "/test/staff", 200),
        ({"faculty"}, "/test/staff", 403),
        (set(), "/test/staff", 403),
    ],
)
def test_role_rules(
    client: TestClient,
    keys: Path,
    principals: FakePrincipals,
    roles: set[str],
    path: str,
    status: int,
) -> None:
    principals.roles["user-1"] = frozenset(roles)

    response = client.get(path, headers=bearer(token(keys)))

    assert response.status_code == status
    if status == 403:
        assert response.json()["code"] == "forbidden"


def test_role_checks_need_a_token_first(client: TestClient) -> None:
    assert client.get("/test/faculty").status_code == 401


def test_settings_type_is_used_by_the_app(keys: Path) -> None:
    app = create_app(make_settings(keys))

    assert isinstance(app.state.settings, Settings)
    assert app.state.verifier.audience == "test-project"
