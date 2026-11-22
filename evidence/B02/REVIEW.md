# B02 review: platform kernel

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.6. Brick definition: §15.5, Milestone 1.
Exit criterion: **a traced, authenticated hello endpoint.**

**Result: met.** `GET /v1/me` runs in the built image against a migrated database (`demo.txt`):
- no token gives `401` problem+json with `WWW-Authenticate: Bearer`;
- a student token returns that student's id, roles and pseudonymous student id;
- a faculty token returns the faculty role;
- the response `traceparent` continues the trace id the request sent (`4bf92f…`), and the same trace id appears in the exported server span.

## What was built

| Piece | Where | Notes |
|---|---|---|
| Config | `kernel/config.py` | Environment only. An unknown `KSHITIJ_*` variable is an error. Staging and prod refuse any non-Google key URL, local key file, issuer or audience |
| Logs | `kernel/logs.py` | Cloud Logging JSON with `trace_id`, `logging.googleapis.com/trace` and `spanId` |
| Tracing | `kernel/telemetry.py` | OpenTelemetry for FastAPI and psycopg, W3C `traceparent` in and out, probes untraced. Exporter: `none` or `console` (Cloud Trace at B09) |
| Errors | `kernel/errors.py` | RFC 9457 problem+json with a stable `code` and the `trace_id`. Validation errors list fields and never echo input values. Unhandled errors are logged with detail, and the response shows none |
| Strict input | `kernel/models.py` | `StrictModel`: `extra="forbid"`, frozen |
| Database | `kernel/db.py` | Async pool (opened without waiting, so liveness never depends on the database), 2 s statement timeout (§7.1), `student_transaction` using `set_config(…, true)` (M5) |
| Auth | `kernel/auth.py` | Identity Platform ID tokens checked for RS256 signature, `exp`, `iat`, `sub`, `aud`, `iss`. Roles and student id come from the database. `require_roles(...)` dependency. `GET /v1/me` |
| Health | `kernel/health.py` | `/healthz` liveness. `/readyz` checks the database and that the schema is at head, separating "unreachable" from "not migrated" |
| Migration 0005 | `db/sql/0005_*.sql` | `students.auth_uid`, `user_roles` (audited, one active grant per role), `consents`, and `student_api_role` with RLS (doc 15 §5.1, corrected) |
| App factory | `main.py` | `uvicorn --factory kshitij.main:create_app` |
| Dev tokens | `tools/dev_token.py` | Local RSA keys and Identity-Platform-shaped tokens, for tests and the demo only |

## Tests (75 new, 118 total, all passing; coverage 98%)

- **Auth (unit):** a valid token gives the identity; a user with no roles; missing, Basic and empty bearer give 401; **10 forged or invalid tokens** give 401 (expired, wrong audience, wrong issuer, another key, unknown key id, no or empty subject, no expiry, the HS256 algorithm-confusion attack, garbage); unreachable signing keys give 503, not 401; **role matrix** of 8 cases (admin is not a superuser; any listed role is enough); role checks need a token first.
- **Strict input and errors (unit):** an unknown field gives 422 `invalid_request`, and the phone number sent is not echoed; 404 and 405 are problems; 500 hides the exception text but logs it; the problem's `trace_id` matches the response `traceparent`.
- **Trace propagation (unit):** incoming context is continued (same trace id, the server span's parent is the caller's span); without context a new trace starts; probes create no spans.
- **Config and logs (unit):** derived issuer and audience; environment loading; misspelt variable rejected; staging and prod × 4 unsafe overrides rejected; key URL must be http(s); database URL must be plain Postgres; JSON log lines with and without a span; one handler after repeated setup.
- **Integration (real Postgres):**
  - each student sees only their own answers;
  - **M5**: on a one-connection pool, the next query after a student transaction fails instead of seeing that student's rows;
  - a fresh connection with no student fails closed;
  - a student can't insert another student's answer but can insert their own;
  - 6 interleaved concurrent transactions stay isolated;
  - the student role can't read names, authoring tables or consents;
  - the role store ignores revoked roles;
  - `user_roles` rules (one active grant, re-grant after revoke, unknown role, half-filled revocation);
  - `/readyz` reports "none", "0005" and "0004" correctly.
- **Migrations:** the chain now ends at 0005. The P0 gate test is pinned to 0004, where the pack's schema ends. Round trips now also compare grants, column grants, policies and RLS flags.

## Doc 15 §5.1 corrections (recorded in baseline v0.6)

1. Its `REVOKE` named `content_review_comments`, `edit_log`, `regeneration_queue`, which exist nowhere, so the statement fails as written. They're left out.
2. It grants `INSERT` on `student_gap_profiles` but defines no INSERT policy, so every insert would be refused. 0005 adds the policy. `UPDATE` comes in B31 with its logic.
3. No `USAGE` on `student_answers_answer_id_seq`, so no answer could be inserted. 0005 grants it.

## Deviations from the baseline

None. Choices inside B02's scope:
- `KSHITIJ_AUTH_JWKS_FILE` for dev keys, because PyJWT rightly refuses `file://` key URLs.
- Uvicorn access logs are off, because Cloud Run already logs every request.
- No role cache. A role lookup is one indexed read per request; caching waits until B30's latency test shows it's needed.

## Dependencies added

| Dependency | Group | Reason |
|---|---|---|
| pydantic-settings | runtime | Typed, validated configuration from the environment |
| psycopg-pool | runtime | §5 async connection pool |
| pyjwt[crypto] | runtime | Token verification (lighter than the Firebase Admin SDK); brings `cryptography` |
| opentelemetry-sdk | runtime | §10 tracing |
| opentelemetry-instrumentation-fastapi, -psycopg | runtime | §10 auto-instrumentation for HTTP and database spans |
| pytest-asyncio | dev | §5 async tests |

## Open questions

1. The Google key URL and the token claims follow Identity Platform's documented format. They're tested here only against locally minted tokens. **The first real Google token is checked at B40** (web sign-in), or earlier if you enable Identity Platform in the dev project.
2. The Starlette `httpx2` warning is still there. I haven't switched packages, because I haven't verified that one. It's harmless for now.
3. Database spans are on (psycopg instrumentation), but no test asserts them, because the only database route, `/readyz`, is deliberately untraced. The first traced database route (B30) will carry that test.

## If it fails, check

The `trace_id` in the problem body or log line (§15.9), then the token claims (`aud`, `iss`, `kid` against the key set) and the database role in use (`SELECT current_user`). RLS errors: `invalid input syntax for type uuid: ""` means a query ran outside `student_transaction`. Locally, `make dev-keys` must run before `make up`.

## The decision I need from you

Approve B02 by merging the PR once CI passes. Next is **B03, the resilience kit** (timeout, retry, circuit breaker, bulkhead, rate limiter, idempotency store; a pure library with 100% branch coverage). Its brief comes before any code.
