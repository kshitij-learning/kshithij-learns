# B09 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.14. Brick definition: §15.5, Milestone 1.
Exit criterion: **services live in `dev`, traces visible.**

**Result: met, live.** `demo.txt` runs against the real dev project:

1. **What exists:**
   - **Database:** `kshitij-dev-pg16`, PostgreSQL 16 on `db-f1-micro`, HDD, no public IP, backups on. It is the only Cloud SQL instance.
   - **Services and jobs:** `kshitij-api` and `kshitij-worker`, plus three jobs.
   - **Queues:** five Cloud Tasks queues.
2. **The API is up:**
   - **Readiness:** `/readyz` answers `ready` at schema `0012`.
   - **Sign-in:** a request without a token gets 401.
   - **Worker:** refuses an unsigned caller with 403.
3. **The exit demo:** the `kshitij-smoke` job runs as the smoke service account, with its own Google-signed token.
   - **Sign-in and lock:** it signs in with `ops` and `admin`, then locks the three-node dummy manifest.
   - **Run:** it starts the dummy pipeline. Cloud Tasks delivers each step to the worker, and the run ends `succeeded` with 9 of 9 steps.
4. **Trace visible:** in Cloud Trace, the run's trace holds the API's `POST /v1/runs` and all 9 worker `POST /v1/steps/{step_id}/execute` requests, with their database statements. The W3C trace context is carried through Cloud Tasks (B07 decision 1, verified live here).

The live Cloud Tasks check deferred from B07 is therefore met.

**Also live, 26 Nov:** all seven live LLM tests passed: the three B04a tiers, the B04b batch and cache, B05 embeddings and the B06 cost API. That closes the live checks deferred at B04b, B05 and B06.

Offline: 481 tests pass (21 new since B08), at 98.9% coverage; ruff and mypy --strict are clean.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| Terraform | `infra/dev/` | State in `gs://kshitij-dev-tfstate`, private and versioned. Creates:<ul><li>15 Google APIs</li><li>a VPC with private service access</li><li>Cloud SQL (private IP, encrypted connections only, daily backups kept 7, deletion protection)</li><li>three secrets</li><li>Artifact Registry, keeping 20 images</li><li>four service accounts with only the roles they need</li><li>GitHub Workload Identity Federation, limited to `main` of this repository</li><li>two Cloud Run services and three jobs</li><li>five queues, two dashboards, a ₹8,500 budget alert</li></ul> |
| CI/CD | `.github/workflows/ci.yml` | **Every PR:** `terraform fmt` and `validate`, and every module imported inside the built image.<br>**A merge to `main`:** build and push, run `kshitij-migrate`, deploy both services, run `kshitij-smoke` |
| Service sign-in | `kernel/auth.py`, `kernel/config.py` | Google-signed ID tokens of listed service accounts. The audience must be this service's URL and the email verified. The email is the user id, with roles from `user_roles`. Identity Platform tokens work as before |
| Traces | `kernel/telemetry.py`, `main.py` | Export to Cloud Trace. A trace is kept even when Cloud Run's edge did not sample it. Spans are flushed at shutdown |
| Database role | migration 0012 | `studio_api_role` reads and writes rows, including rows of tables created later. It cannot change the schema or disable the audit triggers |
| Admin commands | `db/roles.py`, `db/demo_seed.py` | `login` creates the services' login inside a group role, taking the password from Secret Manager. `grant` gives app roles, idempotently and audited. The dummy manifest is seeded in dev only |
| Smoke and demo | `ops/smoke.py` | Runs as a job, with the account's own token. `smoke` checks readiness and roles; `demo` runs the dummy pipeline through Cloud Tasks |

## Tests

- **Service sign-in:** a listed account signs in as its email. An unlisted account, an unverified email, another audience, a missing email or an expired token is refused. Production uses Google's keys. The settings are validated.
- **Traces:** the exporter targets the settings' project. A remote parent that was not sampled is still recorded.
- **Database role:** the services' login can write rows but not `ALTER`, `DROP` or `CREATE`, or disable a trigger. Re-running `login` changes the password. Unknown group roles and short passwords are refused. `grant` is idempotent.
- **Smoke and demo:**
  - **Against the real app:** the demo runs in process against the real app, with a migrated database seeded by `demo_seed`.
  - **Failures:** the smoke test fails on missing roles or a bad reply. The demo fails when a run is blocked or times out.
  - **Seed:** it refuses outside dev.
- **Migrations:** 0012 is reversible and re-applies to the same schema.

## Found and fixed while building

1. **A B04a bug: the image could not import the Vertex provider.** `llm/vertex.py` imported `httpx`, a test-only dependency, so the first live revision crashed at startup. It also caught the wrong library's error: `google-genai` 3.x uses `httpx2`, so a real network failure would have escaped as an unknown error, not a retryable provider error. It now catches `httpx2.TransportError`, and `httpx2` and `requests` are declared. CI now imports every module inside the built image.
2. **Cloud Run reserves `/healthz` on `run.app` URLs** (Google's front end answers 404). Only the startup probe, inside the instance, uses it; the smoke test checks `/readyz`.
3. **The organization's domain policy** (`iam.allowedPolicyMemberDomains`) refuses `allUsers` and outside accounts. The API is public through Cloud Run's `invoker_iam_disabled`, and the smoke test and demo run as a job inside the project (owner, 29 Nov; baseline v0.14).
4. **Terraform state:** the first apply outlived its one-hour token and could not save its state. The stale lock was cleared and the saved state restored, so nothing was created twice.

## What was not built, and why

- **Staging and prod:** at B50, together with the load balancer, Cloud Armor, canary releases and the restore drill.
- **Alert policies, SLOs and domain metrics:** B51.
- **Identity Platform sign-in for people:** the web bricks (B40/B45).
- **Per-service runtime accounts and the runtime database login:** with the runtime, chat and studio split (one runtime account today).

## Deviations from the baseline

- **No load balancer in dev:** Cloud Run URLs directly, until B50 (decision 2).
- **Request-billed CPU:** queued spans reach Cloud Trace on later requests or at shutdown, so traces can arrive minutes late (owner's least-expensive choice).
- **Shared-core database:** `db-f1-micro` has no SLA, about 0.6 GB of memory and about 25 connections; pools are capped at 4.
- **Images built locally, not by Cloud Build:** Cloud Build's default account lacks rights in this project; CI builds on GitHub's runners.

## Dependencies added

- `opentelemetry-exporter-gcp-trace`: OpenTelemetry's exporter to Cloud Trace (§10).
- `httpx2`: what `google-genai` 3.x sends requests with. Imported to catch its network errors.
- `requests`: HTTP for the smoke job (already installed by Google's libraries; now declared).

## Costs

At Mumbai list prices, from Google's billing catalog:

| Item | Cost |
|---|---|
| Database | about $11 a month |
| Cloud Run, queues, Trace, Logging, Secrets, Registry | about $0–1 at dev traffic |
| Old `kshitij-edtech-app` | **was about $905 a month; deleted 30 Nov** on your OK, after zero application connections all week |

## Open questions

1. **Dashboards:** Terraform plans a small in-place change to both on every run, because Google rewrites their JSON. It is harmless; I can pin the rewritten form if you want plans to show no changes.
2. **Merge = deploy:** the first merge of this PR runs the real deploy job (GitHub sign-in through Workload Identity Federation) for the first time. If it fails, Auto-fix will take it.

## If it fails, check

**After a deploy:**
- **The `kshitij-smoke` job's log:** one JSON line per step. A failed step names the reply.
- **A revision that won't start:** read its Cloud Run log for the Python error.

**For a run:**
- **`GET /v1/runs/{id}`:** shows the run's state and steps.
- **The `layers` or `default` queue:** in the Cloud Tasks console, look at the attempts and response codes.
- **The worker's log:** look for the step id.

**For infrastructure:** `terraform plan` in `infra/dev`, run as the owner account:

```bash
export GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)
```

## The decision I need from you

Approve B09 by merging the PR once CI passes. Merging also runs the first real deploy from GitHub. Next is **B29, the card contract and fixture** (Milestone 2's first brick, per §15.6), with its brief first.
