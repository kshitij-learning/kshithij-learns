"""Local signing keys and ID tokens shaped like Identity Platform's, for tests and the demo.

Staging and prod accept only Google's signing keys (Settings validation), so a token minted
here works against a dev service and nowhere else.

    uv run python -m tools.dev_token init .dev-auth
    uv run python -m tools.dev_token mint .dev-auth --uid demo-student --project local-dev
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from kshitij.kernel.config import GOOGLE_ISSUER_PREFIX

KID = "kshitij-dev"


def init(directory: Path) -> Path:
    """Write a new RSA key pair; returns the JWKS file a dev service verifies against."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    directory.mkdir(parents=True, exist_ok=True)
    private = directory / "private.pem"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    private.chmod(0o600)
    public = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    public.update(kid=KID, alg="RS256", use="sig")
    jwks = directory / "jwks.json"
    jwks.write_text(json.dumps({"keys": [public]}))
    return jwks


def mint(
    directory: Path,
    uid: str,
    project: str,
    lifetime: int = 3600,
    kid: str = KID,
    claims: dict[str, Any] | None = None,
) -> str:
    """An RS256 ID token. `claims` overrides the standard ones; a None value removes one."""
    issued = int(time.time())
    payload: dict[str, Any] = {
        "iss": GOOGLE_ISSUER_PREFIX + project,
        "aud": project,
        "sub": uid,
        "iat": issued,
        "auth_time": issued,
        "exp": issued + lifetime,
    }
    payload.update(claims or {})
    payload = {name: value for name, value in payload.items() if value is not None}
    key = (directory / "private.pem").read_bytes()
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": kid})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init").add_argument("directory", type=Path)
    minting = commands.add_parser("mint")
    minting.add_argument("directory", type=Path)
    minting.add_argument("--uid", required=True)
    minting.add_argument("--project", required=True)
    args = parser.parse_args(argv)

    if args.command == "init":
        print(init(args.directory))
    else:
        print(mint(args.directory, args.uid, args.project))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
