"""Sign-in and roles (baseline §8, D8): verify the Identity Platform ID token, then load the
caller's roles and student id from the database.

Service accounts (the Cloud Tasks caller, the deploy smoke test) present Google-signed ID
tokens instead (B09). Only listed accounts are accepted, the token must name this service as
its audience, and the account's email is its user id, so its roles come from `user_roles`
like anyone else's.

Identity is never a request argument: endpoints receive a Principal built from the verified
token, so no caller can act as someone else.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Protocol, get_args
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from kshitij.kernel.config import GOOGLE_OIDC_JWKS_URL, Settings
from kshitij.kernel.db import WAIT_SECONDS
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel

Role = Literal["student", "faculty", "ops", "admin", "worker"]
ROLES: frozenset[str] = frozenset(get_args(Role))
CHALLENGE = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str]
    student_id: UUID | None


class LocalKeys:
    """A key set read from a file (dev only; Settings refuses it in staging and prod)."""

    def __init__(self, path: Path) -> None:
        self.keys = jwt.PyJWKSet.from_json(path.read_text())

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK:
        kid = jwt.get_unverified_header(token).get("kid")
        for key in self.keys.keys:
            if key.key_id == kid:
                return key
        raise jwt.PyJWKClientError(f"no local key with kid {kid!r}")


Keys = jwt.PyJWKClient | LocalKeys
GOOGLE_OIDC_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class ServiceIdentities:
    """Google-signed ID tokens of listed service accounts; returns the account's email."""

    def __init__(self, keys: Keys, audience: str, accounts: frozenset[str]) -> None:
        self.keys = keys
        self.audience = audience
        self.accounts = accounts

    def verify(self, token: str) -> str:
        claims = _decode(
            self.keys, token, self.audience, list(GOOGLE_OIDC_ISSUERS), ["email", "sub"]
        )
        email = claims.get("email")
        if claims.get("email_verified") is not True or email not in self.accounts:
            raise ApiError(401, "unauthenticated", "Not an accepted service account.", CHALLENGE)
        return str(email)


class TokenVerifier:
    """Checks signature, expiry, issuer and audience; returns the user id (the `sub` claim),
    or a listed service account's email for a Google-signed service token."""

    def __init__(
        self, keys: Keys, issuer: str, audience: str, services: ServiceIdentities | None = None
    ) -> None:
        self.keys = keys
        self.issuer = issuer
        self.audience = audience
        self.services = services

    @classmethod
    def from_settings(cls, settings: Settings) -> "TokenVerifier":
        keys: Keys
        if settings.auth_jwks_file is not None:
            keys = LocalKeys(settings.auth_jwks_file)
        else:
            keys = jwt.PyJWKClient(settings.auth_jwks_url, cache_keys=True, timeout=5)
        services = None
        if settings.service_accounts and settings.service_audience:
            # Dev may sign service tokens with its local keys too; Google's otherwise.
            service_keys: Keys = (
                keys
                if isinstance(keys, LocalKeys)
                else jwt.PyJWKClient(GOOGLE_OIDC_JWKS_URL, cache_keys=True, timeout=5)
            )
            services = ServiceIdentities(
                service_keys, settings.service_audience, frozenset(settings.service_accounts)
            )
        return cls(keys, settings.issuer, settings.audience, services)

    def verify(self, token: str) -> str:
        if self.services is not None and _issuer(token) in GOOGLE_OIDC_ISSUERS:
            return self.services.verify(token)
        claims = _decode(self.keys, token, self.audience, [self.issuer], ["sub"])
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject:
            raise ApiError(401, "unauthenticated", "Token has no subject.", CHALLENGE)
        return subject


def _issuer(token: str) -> object:
    """The unverified `iss`, only to choose which keys verify the token."""
    try:
        return jwt.decode(token, options={"verify_signature": False}).get("iss")
    except jwt.PyJWTError as exc:
        raise ApiError(401, "unauthenticated", "Invalid or expired token.", CHALLENGE) from exc


def _decode(
    keys: Keys, token: str, audience: str, issuers: list[str], required: list[str]
) -> dict[str, object]:
    try:
        key = keys.get_signing_key_from_jwt(token).key
        claims: dict[str, object] = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuers,
            options={"require": ["exp", "iat", "aud", "iss", *required]},
        )
    except jwt.PyJWKClientConnectionError as exc:
        raise ApiError(503, "auth_unavailable", "Signing keys could not be fetched.") from exc
    except jwt.PyJWTError as exc:
        raise ApiError(401, "unauthenticated", "Invalid or expired token.", CHALLENGE) from exc
    return claims


class PrincipalStore(Protocol):
    async def load(self, user_id: str) -> Principal: ...


class PostgresPrincipalStore:
    def __init__(self, pool: AsyncConnectionPool[AsyncConnection[tuple[object, ...]]]) -> None:
        self.pool = pool

    async def load(self, user_id: str) -> Principal:
        async with self.pool.connection(timeout=WAIT_SECONDS) as conn:
            roles = await conn.execute(
                "SELECT role FROM user_roles WHERE auth_uid = %s AND revoked_at IS NULL",
                (user_id,),
            )
            role_names = frozenset(str(row[0]) for row in await roles.fetchall())
            student = await conn.execute(
                "SELECT student_id FROM students WHERE auth_uid = %s", (user_id,)
            )
            row = await student.fetchone()
        student_id = row[0] if row is not None and isinstance(row[0], UUID) else None
        return Principal(user_id, role_names, student_id)


bearer = HTTPBearer(auto_error=False)


async def current_principal(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> Principal:
    if credentials is None:
        raise ApiError(401, "unauthenticated", "A bearer token is required.", CHALLENGE)
    return await principal_of(request.app, credentials.credentials)


async def principal_of(app: FastAPI, token: str) -> Principal:
    verifier: TokenVerifier = app.state.verifier
    # PyJWKClient fetches keys with blocking I/O on a cache miss.
    user_id = await asyncio.to_thread(verifier.verify, token)
    # Per person, before any query (§8). Service accounts are ours: Cloud Tasks sends every
    # pipeline step as one of them.
    if user_id not in app.state.settings.service_accounts:
        app.state.requests.acquire(user_id)
    store: PrincipalStore = app.state.principals
    return await store.load(user_id)


def require_roles(*roles: Role) -> Callable[..., Awaitable[Principal]]:
    """Dependency allowing any of `roles`. No role implies another; admin is not a superuser."""
    allowed = frozenset(roles)

    async def dependency(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if not principal.roles & allowed:
            raise ApiError(403, "forbidden", f"Requires one of: {', '.join(sorted(allowed))}.")
        return principal

    return dependency


class Me(StrictModel):
    user_id: str
    roles: list[Role]
    student_id: UUID | None


router = APIRouter(prefix="/v1", tags=["identity"])


@router.get("/me", response_model=Me)
async def me(principal: Annotated[Principal, Depends(current_principal)]) -> Me:
    """Who the verified token says you are, and what you may do."""
    roles: list[Role] = [r for r in get_args(Role) if r in principal.roles]
    return Me(user_id=principal.user_id, roles=roles, student_id=principal.student_id)
