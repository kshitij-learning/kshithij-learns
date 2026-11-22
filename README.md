# Kshitij

JEE Main misconception diagnosis, Gemini edition. The architecture and the brick plan are in
[docs/ARCHITECTURE_BASELINE.md](docs/ARCHITECTURE_BASELINE.md); that file is the baseline every
brick is built and reviewed against.

## Local setup

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker. No cloud account is needed for
unit or integration tests.

```bash
uv sync          # create .venv from uv.lock
make check       # ruff, mypy, pytest with the coverage gate, OpenAPI snapshot
make up          # Postgres + pgvector and the API in Docker
make smoke       # the container answers on :8080
make down
```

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
| `tests/` | pytest suites, mirroring `src/` and `tools/` |
| `tools/` | Developer tooling: evidence pack, OpenAPI snapshot |
| `evidence/<brick>/` | The evidence pack reviewed at each gate |
| `reference/pack/` | SQL and Python files from the design pack, unchanged; adopted by B01 and B11 |
| `docs/` | The architecture baseline |
