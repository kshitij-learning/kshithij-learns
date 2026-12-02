"""Create the demo accounts in Identity Platform with fixed ids (B45 decision 1).

Run once per environment by the owner, like `terraform apply`, with the owner's own
credentials, so no service needs admin rights over Identity Platform:

    GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token) \\
      uv run python -m kshitij.demo.accounts --project <project> --secret kshitij-dev-demo-accounts

The secret (written by Terraform) maps each account id to its test phone number. An account
that already exists is left alone, so running it twice changes nothing. Each account then
signs in with its test number and arrives as the fixed id the seed gave roles and history.
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from kshitij.demo.seed import ACCOUNTS

API = "https://identitytoolkit.googleapis.com/v1/projects/{project}"
Post = Callable[[str, dict[str, Any]], dict[str, Any]]


def ensure(post: Post, project: str, phones: dict[str, str]) -> list[str]:
    """Create each demo account that does not exist yet; returns a line per account."""
    base = API.format(project=project)
    out = []
    for account in ACCOUNTS:
        phone = phones.get(account.auth_uid)
        if phone is None:
            out.append(f"{account.auth_uid}: no test number in the secret, skipped")
            continue
        found = post(f"{base}/accounts:lookup", {"localId": [account.auth_uid]})
        if found.get("users"):
            out.append(f"{account.auth_uid}: already present")
            continue
        post(
            f"{base}/accounts",
            {"localId": account.auth_uid, "phoneNumber": phone, "displayName": account.name},
        )
        out.append(f"{account.auth_uid}: created")
    return out


def http(token: str, project: str) -> Post:  # pragma: no cover - the owner's live call
    import requests

    def post(url: str, body: dict[str, Any]) -> dict[str, Any]:
        reply = requests.post(
            url,
            json=body,
            headers={"Authorization": f"Bearer {token}", "x-goog-user-project": project},
            timeout=30,
        )
        reply.raise_for_status()
        result: dict[str, Any] = reply.json()
        return result

    return post


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - run by the owner
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--secret", default="kshitij-dev-demo-accounts")
    args = parser.parse_args(argv)
    token = os.environ.get("GOOGLE_OAUTH_ACCESS_TOKEN")
    if not token:
        print("set GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)", file=sys.stderr)
        return 2
    read = ["gcloud", "secrets", "versions", "access", "latest", f"--secret={args.secret}"]
    read.append(f"--project={args.project}")
    # The owner's own gcloud, a fixed command with no shell.
    secret = subprocess.run(read, check=True, capture_output=True, text=True).stdout  # noqa: S603
    phones = {uid: v["phone"] for uid, v in json.loads(secret).items()}
    for line in ensure(http(token, args.project), args.project, phones):
        print(line)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
