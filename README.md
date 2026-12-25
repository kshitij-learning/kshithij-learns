# Kshitij

JEE Main misconception diagnosis, Gemini edition. The architecture and the brick plan are in
[docs/ARCHITECTURE_BASELINE.md](docs/ARCHITECTURE_BASELINE.md); that file is the baseline every
brick is built and reviewed against.

## Local setup

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker. No cloud account is needed for
unit or integration tests.

```bash
uv sync          # create .venv from uv.lock
make check       # ruff, mypy, pytest (incl. migration tests in Docker), OpenAPI snapshot
make up          # Postgres + pgvector and the API in Docker
make migrate     # apply all migrations, from inside the image; TARGET="downgrade base" to undo
make smoke       # the container answers on :8080
make down
```

The migration tests start their own Postgres container through
[testcontainers](https://testcontainers.com). With Colima instead of Docker Desktop, export:

```bash
export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
export TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock
```

## Configuration

Settings come from environment variables only (`src/kshitij/kernel/config.py`); an unknown
`KSHITIJ_*` variable is an error, so a typo cannot silently fall back to a default.

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | `postgresql://…`; shared with the migration runner |
| `KSHITIJ_GCP_PROJECT` | yes | Identity Platform tokens must be issued for this project |
| `KSHITIJ_ENVIRONMENT` | no | `dev` (default), `staging`, `prod`; staging and prod accept Google-signed tokens only |
| `KSHITIJ_AUTH_JWKS_FILE` | dev only | Local key set from `make dev-keys` |
| `KSHITIJ_TRACE_EXPORTER` | no | `none` (default), `console` or `cloud_trace` |
| `KSHITIJ_LLM_PROVIDER` | no | `fake` (default) or `vertex`; staging and prod must use `vertex` |
| `KSHITIJ_QUEUE_PROVIDER` | no | `local` (default) or `cloud_tasks`, which needs `KSHITIJ_WORKER_URL` and `KSHITIJ_TASKS_SERVICE_ACCOUNT` |
| `KSHITIJ_SERVICE_ACCOUNTS` | no | JSON list of service-account emails whose Google-signed ID tokens are accepted; needs `KSHITIJ_SERVICE_AUDIENCE` (this service's URL) |
| `KSHITIJ_DB_POOL_MAX_SIZE` | no | `10` (default); the dev database allows about 25 connections, so dev uses 4 |
| `KSHITIJ_LOG_LEVEL` | no | `INFO` (default) |

A dev token for local calls, after `make up`:

```bash
uv run python -m tools.dev_token mint .dev-auth --uid demo-student --project local-dev
```

## Cloud

`infra/gcp` is the Terraform for every environment (baseline §14, B09, B50); only dev exists so
far. [docs/ENVIRONMENTS.md](docs/ENVIRONMENTS.md) covers creating, releasing, rolling back and
restoring. It is planned and applied
by hand, after review, as the signed-in owner account (this machine's application-default
credentials impersonate the app's service account, which cannot create infrastructure):

```bash
infra/tf dev plan -out=dev.tfplan  # uses the signed-in gcloud account
```

A merge to `main` deploys to dev from GitHub Actions: the image, then the `kshitij-migrate`
job, then both services, then the `kshitij-smoke` job (readiness and sign-in, as the smoke
account). `gcloud run jobs execute kshitij-smoke --args=demo` runs the B09 demo: a dummy
pipeline run through Cloud Tasks.

## Working on a brick

One branch and one pull request per brick (`brick/b00-...`). Merging the pull request is the
gate approval (baseline §15.1). Before asking for review:

```bash
make evidence BRICK=B00
```

writes `evidence/B00/` (lint, tests, coverage, size, OpenAPI diff, demo transcript) next to the
hand-written `REVIEW.md`. It exits non-zero if any check failed.

## Layout

| Path | Contents |
|---|---|
| `src/kshitij/` | The application package; one subpackage per brick from B01 on |
| `src/kshitij/kernel/` | Config, logs, tracing, errors, auth, health (B02) |
| `src/kshitij/resilience/` | Timeout, retry, circuit breaker, bulkhead, rate limiter, idempotency (B03); kept at 100% branch coverage |
| `src/kshitij/db/` | Migrations: one SQL file per revision in `sql/`, Alembic revisions in `migrations/` |
| `tests/` | pytest suites, mirroring `src/` and `tools/` |
| `tools/` | Developer tooling: evidence pack, OpenAPI snapshot |
| `evidence/<brick>/` | The evidence pack reviewed at each gate |
| `reference/pack/` | Python files from the design pack, unchanged; adopted by B11 (its SQL moved into `src/kshitij/db/sql/` at B01) |
| `docs/` | The architecture baseline |
