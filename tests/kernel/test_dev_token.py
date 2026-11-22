import json
import stat
from pathlib import Path

import jwt
import pytest

from kshitij.kernel.auth import LocalKeys, TokenVerifier
from tools import dev_token


def test_init_writes_a_private_key_only_the_owner_can_read(tmp_path: Path) -> None:
    jwks = dev_token.init(tmp_path)

    mode = stat.S_IMODE((tmp_path / "private.pem").stat().st_mode)
    assert mode == 0o600
    (key,) = json.loads(jwks.read_text())["keys"]
    assert (key["kid"], key["alg"], key["kty"]) == (dev_token.KID, "RS256", "RSA")
    assert "d" not in key  # the public set never carries the private exponent


def test_minted_tokens_verify_like_identity_platform_tokens(tmp_path: Path) -> None:
    jwks = dev_token.init(tmp_path)
    verifier = TokenVerifier(LocalKeys(jwks), "https://securetoken.google.com/p", "p")

    assert verifier.verify(dev_token.mint(tmp_path, "uid-7", "p")) == "uid-7"


def test_claims_can_be_overridden_or_removed(tmp_path: Path) -> None:
    dev_token.init(tmp_path)

    minted = dev_token.mint(tmp_path, "u", "p", claims={"aud": "x", "auth_time": None})
    claims = jwt.decode(minted, options={"verify_signature": False})

    assert claims["aud"] == "x"
    assert "auth_time" not in claims


def test_cli_init_and_mint(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert dev_token.main(["init", str(tmp_path)]) == 0
    assert dev_token.main(["mint", str(tmp_path), "--uid", "u", "--project", "p"]) == 0

    jwks_path, minted = capsys.readouterr().out.split()
    assert jwks_path.endswith("jwks.json")
    assert jwt.get_unverified_header(minted)["kid"] == dev_token.KID
