# B00 review: repo and quality gates

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.4. Brick definition: §15.5, Milestone 1.
Exit criterion: **CI green on an empty service.**

## What was built

| Piece | Where | Notes |
|---|---|---|
| Repository layout | `src/kshitij/`, `tests/`, `tools/`, `evidence/`, `docs/`, `reference/pack/` | One Python project, `src` layout; one subpackage per brick from B01 on (§4.1) |
| Empty service | `src/kshitij/main.py` | FastAPI app with no routes. Health endpoints belong to B02 |
| Tooling | `pyproject.toml`, `uv.lock` | uv (v0.4 decision); ruff (lint + format), `mypy --strict`, pytest with branch coverage, gate at 85% (§5) |
| Container | `Dockerfile` | Multi-stage, base image pinned by digest, runs as uid 10001, honours Cloud Run's `PORT` (§14) |
| Local stack | `docker-compose.yml` | Postgres 16 + pgvector 0.8.1 (pinned by digest) and the API; ports bound to `127.0.0.1` only (§14 local dev) |
| CI | `.github/workflows/ci.yml` | ruff, format check, mypy, pytest + coverage gate, OpenAPI snapshot check, dependency audit (pip-audit), secret scan (gitleaks), image build and container smoke test (§14) |
| OpenAPI snapshot | `tools/openapi_snapshot.py`, `openapi.json` | Every API change shows as a reviewed diff in the PR; CI fails if the snapshot is stale |
| Evidence script | `tools/evidence.py`, `make evidence BRICK=…` | Writes every §15.2 file; runs every check even after a failure; non-zero exit if any check failed |
| Baseline | `docs/ARCHITECTURE_BASELINE.md` | v0.4 change-log entry (region split, dev project, identity, repo, uv); this copy is now canonical |

## What was not built, and why

- **CI has not run yet.** There is no GitHub repository yet (the `gh` CLI is not installed or signed in on this Mac). Every CI step was run locally instead: lint, types, tests, OpenAPI check, gitleaks (`no leaks found`) and pip-audit (`No known vulnerabilities found`), plus the image build and smoke test in `demo.txt`. **The exit criterion is met only once the first PR shows CI green.**
- Migration dry-run (§14 CI): arrives with B01, which has the first migration.
- Vitest: arrives with B40, the first TypeScript.
- `cost.txt`, `evals/`: no model calls in B00.

## Deviations from the baseline

None in architecture. Choices made inside B00's scope:

- The container smoke test reads `/openapi.json`, not `/healthz`, because health endpoints are B02 scope and the empty service has no routes.
- Host ports are configurable (`API_PORT`, `DB_PORT`) because port 8080 is already used on this Mac by another project. The demo ran on 8180.
- `COMPOSE` can be overridden in the Makefile (`make up COMPOSE=docker-compose`) because this Mac uses Colima with a standalone Compose binary. CI uses `docker compose`.

## Dependencies added

| Dependency | Group | Reason |
|---|---|---|
| fastapi | runtime | D1 web framework (§5) |
| uvicorn[standard] | runtime | ASGI server inside the container |
| ruff | dev | Lint and format (§15.4) |
| mypy | dev | `--strict` type checking (§15.4) |
| pytest, pytest-cov | dev | Tests and the coverage gate (§15.3) |
| httpx | dev | Required by FastAPI's `TestClient` |

CI-only tools, run pinned and not installed in the project: `pip-audit 2.10.1`, `gitleaks v8.24.0`.

## Open questions

1. **Starlette deprecation warning.** The test run shows one warning: Starlette recommends `httpx2` over `httpx` for `TestClient`. I did not switch, because I have not verified that package. I suggest checking it at B02, when the API tests start in earnest.
2. **GitHub Actions pinned by version tag** (`actions/checkout@v4`, `astral-sh/setup-uv@v6`), not by commit SHA. SHA pinning is stronger supply-chain hygiene. I suggest doing it in B52 hardening, unless you want it now.
3. Coverage is 97.5%. The only uncovered lines are the two `if __name__ == "__main__":` entry lines.

## If it fails, check

The CI log for the failing step, then tool versions: uv 0.13.9 (`uv --version`), Python 3.12 (`.python-version`). Locally, `make check` reproduces every CI step except the image job; `bash evidence/B00/demo.sh` reproduces that one. If `make up` fails with "port is already allocated", set `API_PORT` or `DB_PORT`.

## The decision I need from you

1. Approve B00 as built.
2. Then the GitHub step: you install and sign in to `gh`. I create the private repo `kshitij`, make the first commit on branch `brick/b00-repo-quality-gates`, push it and open the PR. A green CI run on that PR closes the B00 exit criterion. After it passes, protect `main` to require CI.
