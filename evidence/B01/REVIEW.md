# B01 review: database baseline

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.5. Brick definition: §15.5, Milestone 1.
Exit criterion: **matches doc 00 P0 gate**, "code/01, 02, 03 run on an empty database with zero
errors and create 24 tables, one view and the HNSW index."

**Result: met.** From an empty Postgres 16 + pgvector 0.8.1 database, `upgrade head` creates
24 tables, 1 view and `idx_questions_embedding` (HNSW) with no errors. That's checked in
`test_from_empty_creates_24_tables_one_view_and_the_hnsw_index` and shown in a real run inside the
built image in `demo.txt`.

## What was built

| Piece | Where | Notes |
|---|---|---|
| Migrations 0001–0003 | `src/kshitij/db/sql/0001–0003_*.sql` | code/01–03 **moved** from `reference/pack/` (git rename), byte-identical to the design pack (SHA-256 checked in a test) |
| Migration 0004 | `src/kshitij/db/sql/0004_fixes.sql` | M1: `session` default `''`; `exam_overlay_current` trend subqueries filtered by `exam_type`. `concept_signal` check: `lexical`, `lexical+semantic`, `llm` or NULL |
| Downgrades | `src/kshitij/db/sql/NNNN_down.sql` | One per revision, hand-written; each proven to restore the previous schema exactly |
| Alembic wiring | `src/kshitij/db/migrations/` | Online mode only, one transaction per migration; each revision runs one SQL file |
| Runner | `src/kshitij/db/migrate.py` | `python -m kshitij.db.migrate upgrade [rev] \| downgrade <rev> \| current`, reading `DATABASE_URL`. Ships in the image, so B09 can run it as a Cloud Run job |
| CI | `.github/workflows/ci.yml` | Integration tests run in `checks` (testcontainers on the runner's Docker); `image` job runs upgrade → downgrade base → upgrade → current **with the built image** against a fresh pgvector |
| Local | `docker-compose.yml`, `Makefile` | `api` gets `DATABASE_URL` and waits for a healthy `db`; `make migrate` runs inside the image |
| Baseline | `docs/ARCHITECTURE_BASELINE.md` | v0.5: the `main` working rule; the three brief decisions; §11 migration mechanics |

## Tests (27 new, 43 total, all passing)

- **Unit (no database):** one linear revision chain `0001 → 0004`; exactly one upgrade and one downgrade file per revision; pack SQL is byte-identical (3 hash checks); URL handling (3 accepted schemes, 3 rejected); a percent-encoded password survives Alembic's config interpolation; missing `DATABASE_URL` exits with a usage error; each CLI command reaches the right Alembic call (4 cases).
- **Integration (real Postgres + pgvector, a fresh database per test):**
  - the P0 gate counts, and the version is `0004`;
  - upgrading again changes nothing;
  - every downgrade restores the previous schema **exactly**, by a catalogue fingerprint of columns, defaults, indexes, constraints, views, comments and the extension. Each step is redone after it's undone, and `base` leaves an empty schema with no `vector` extension;
  - M1: an exam with no shifts is stored with `session = ''`;
  - M1: the view keeps BITSAT and JEE Main rates apart (`0.0` and `1.0`; the old view would have mixed them);
  - `concept_signal` accepts the three values and NULL, and rejects `haiku`.

## What was not built, and why

- No HTTP endpoint (decision 1 of the brief). B02's `/readyz` reports the schema version.
- Tables from later bricks (`llm_calls` in B04, `decision_log` in B06, …) arrive in their own bricks' migrations.
- The concept-embedding HNSW index arrives with B05, the first brick that searches it. Only the question-embedding index exists, as the pack defines.
- The 80-character duplicate-check index (M2) is still imported unchanged; B14 replaces it.

## Deviations from the baseline

None. One detail: the M1 fix doesn't add `NOT NULL` to `session`, because Postgres already enforces it for primary-key columns. 0004 adds the `''` default and a column comment. An explicit `NULL` is still rejected, deliberately.

## Dependencies added

| Dependency | Group | Reason |
|---|---|---|
| alembic | runtime | §5 migration tool. It brings SQLAlchemy, which only the migration runner uses; the application uses psycopg directly (§5, "no ORM") |
| psycopg[binary] | runtime | §5 database driver (psycopg 3) |
| testcontainers[postgres] | dev | §5 integration tests against a real Postgres + pgvector |

## Open questions

1. The Starlette `httpx2` warning from B00 is still there (B02 item).
2. 0003's downgrade restores `NOT NULL` on `correct_answer` and `is_correct`. On a database that holds questions still waiting for an answer key, that downgrade will fail, deliberately: inventing answers would be worse. Downgrading past 0003 is only for empty or test databases.

## If it fails, check

The migration error line, then run that SQL file alone (§15.9):
`psql -f src/kshitij/db/sql/<file>.sql` on an empty database. For a schema mismatch after a round trip, the failing assertion names the revision; compare the `snapshot()` sections it prints. Locally with Colima, the integration tests need `DOCKER_HOST` and `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE` (see README).

## The decision I need from you

Approve B01 by merging the PR once CI passes. Next is **B02, the platform kernel**: config, logging, OpenTelemetry, error model, health, JWT auth and roles, and the RLS session helper. Its brief comes before any code.
