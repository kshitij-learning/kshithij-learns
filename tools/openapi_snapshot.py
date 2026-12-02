"""Keep the committed openapi.json in step with the code (baseline §14, OpenAPI diff).

CI runs `check`; a developer runs `write` after changing the API, so every API change
shows up as a reviewed diff in the pull request.
"""

import argparse
import json
import sys
from pathlib import Path

from kshitij.kernel.config import Settings
from kshitij.main import create_app

SNAPSHOT = Path("openapi.json")

# The schema does not depend on configuration; the app is built but never started. The
# tutor is mounted too (only the chat service serves it, B32), so the one contract covers
# every service.
SCHEMA_ONLY = Settings(
    gcp_project="openapi", database_url="postgresql://openapi@localhost/none", tutor_enabled=True
)


def render() -> str:
    return json.dumps(create_app(SCHEMA_ONLY).openapi(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "write"])
    parser.add_argument("--path", type=Path, default=SNAPSHOT)
    args = parser.parse_args(argv)

    current = render()
    if args.mode == "write":
        args.path.write_text(current)
        return 0
    if not args.path.exists() or args.path.read_text() != current:
        print(f"{args.path} is out of date: run `make openapi` and commit it", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
