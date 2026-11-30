# B29 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.15. Brick definition: §15.5, Milestone 2.
Exit criterion: **fixture loads in dev; prod config rejects it.**

**Result: met.** `demo.txt` runs in the built image against a real Postgres:

1. **The contract accepts the fixture:** `fixture check` reports 26 cards valid.
2. **Prod is refused at load:** with `DEPLOY_ENVIRONMENT=prod`, the loader prints "refused: fixture content is loaded only in dev and staging, not prod" and exits 2.
3. **The fixture loads in dev, once:** 26 cards are loaded and published under `fixture-functions-domain-v1`. A second load reports "already loaded".
4. **It sits in the shared tables, marked fixture:** 10 misconception cards, 9 slip cards and 7 fallback cards. All 5 concepts and 10 questions are fixture rows, and no fixture row is `faculty_approved`. The transcript prints one card in full (FIX_Q01, option B).
5. **A published card cannot change:** an UPDATE is refused by the trigger.
6. **Prod is refused at readiness:** an API container pinned to the fixture version answers `/readyz` with `ready` in dev. The same image with a prod configuration answers 503 "prod refuses fixture content (fixture-functions-domain-v1)".
7. **Unload removes everything:** 26 cards, 4 probes, 32 options, 10 questions, 4 misconceptions, 5 concepts and the version.

No live Gemini call is involved.

Offline: 531 tests pass (50 new since B09) at 99.0% coverage: 100% on the contract and 99% on the fixture module. ruff and mypy --strict are clean.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0013 | `db/sql/0013_cards.sql` | `content_versions` moves forward only (draft → published → retired), and a fixture version's id starts `fixture-`. `diagnostic_cards` holds one row per wrong option, and one per numeric question. A trigger keeps published cards frozen; a fixture version can be removed whole. The five shared tables get a `fixture` flag, tied to the id prefix or, by trigger, to the parent row. `diagnostic_probes` gains its options, key and version. Reversible |
| Contract | `content/cards.py` | Three card types under one discriminated union, with unknown fields refused. Every text field must have balanced `$`, `$$`, `\(`, `\[` and braces. At most 2 prerequisite hints and 3 top misconceptions. A probe's key must be one of its options. A misconception card, its provenance and its probe name the same misconception |
| Fixture | `content/fixtures/functions_domain.json`, `content/fixture.py` | 10 original questions on the domain of a function: 4 misconceptions, 4 probes with keys, 3 slip patterns. `check` validates without a database. `load` validates first, then writes everything in one transaction and publishes; it is idempotent. `unload` also removes answers and gap rows that point at the fixture. `sheet` prints the review sheet. Loading and unloading run only where `DEPLOY_ENVIRONMENT` is dev or staging |
| Runtime guard | `kernel/config.py`, `kernel/health.py` | `KSHITIJ_CONTENT_VERSION` pins the served version. `/readyz` refuses a version that is missing or not published, and in prod a fixture one |
| Exclusions | `llm/vectors.py` | B05's embedding backfill and both searches skip fixture rows |

## Tests

- **Contract:** each type validates and survives a JSON round trip. Fifteen wrong shapes are refused, among them an unknown type, a missing probe, extra fields, too many hints, misconceptions that disagree, a key that isn't an option, repeated labels, an open `$` and padded text. Balanced and unbalanced LaTeX are tested case by case.
- **Fixture file:** a card for every wrong answer (26, with the expected mix by type). A wrong key, missing options, options on a numeric question and an undiagnosed wrong option are each refused. The sheet lists every question and card.
- **Database:**
  - **Load:** it loads once, and the counts and flags are right in every table.
  - **Approval:** no fixture row is approved.
  - **Cards:** a card agrees with its option and probe; numeric cards have no option.
- **The flag cannot be faked:** a flag without its prefix, a prefix without the flag, an option unlike its question, and a misnamed fixture version are each refused.
- **Immutability:**
  - **Published cards:** they can't be updated or added to.
  - **Versions:** they can't go back to draft, and a retired version can't be republished.
- **Unload:** it removes dev answers and gap rows, keeps real concepts, and allows a clean reload.
- **Environments:** the command refuses prod and an unnamed environment, and runs in staging.
- **Readiness:** ready in dev and staging; 503 in prod with a fixture version, for a missing version and for a draft one.
- **Exclusions:** fixture concepts and questions are never embedded. Even when given copied vectors, they never appear in concept or question search.

## Found and fixed while building

1. **A cross-table rule the schema couldn't express.** Options and probes have serial ids, so their `fixture` flag can't be tied to an id prefix with a CHECK. A trigger ties each to its parent instead (a question or a misconception), and a test covers it.
2. **A numeric question has no option, so a card per (version, question, option) would not be unique.** The unique key uses `NULLS NOT DISTINCT`, so each numeric question gets exactly one card.

## What was not built, and why

- **Serving cards, submitting answers and the chapter test:** B30. It will set `KSHITIJ_CONTENT_VERSION` on the dev services and load the fixture there through the `kshitij-db-admin` job. Pinning it now would make the post-deploy readiness check fail until the fixture is loaded.
- **The gap-profile update, and marking probe answers:** B31. Probes already carry their keys.
- **Real cards:** compiled from faculty-approved layers at B25, against this same contract.
- **The fixture banner in the UI:** B40.

## Deviations from the baseline

- **No new endpoints:** the catalogue has none for B29.
- **`content/fixture.py` is about 520 lines**, over the 300-line guideline (§15.4). Most of it is the fixture file's typed schema, which reads best beside the code that turns it into cards. I can split the schema into its own module if you prefer.
- **`questions.exam_type` is `JEE Main`** for fixture questions. Their id prefix and `fixture` flag, not the exam type, keep them apart from past papers.

## Dependencies added

None.

## Your check (decision 5)

**Approved by the project owner on 30 Nov 2026**, on the review page with the maths rendered: <https://claude.ai/artifact/WPpGcDBCiEyvDDH3fmLUKn>. `fixture_sheet.md` is the same content as text. Every card's provenance now reads "fixture, checked by the project owner", with `approved_at` set to 2026-11-30.

## Open questions

1. **Changing a card after merge:** the fixture is published, so to change a card after merge you unload, edit and load again, which needs a new version id. Is that acceptable for the demo period, rather than editing the published version in place?

## If it fails, check

**Load or check fails:** the error names the question, option or field and the contract rule it broke. A load that fails writes nothing.

**`/readyz` fails:**
- **Pin and version:** check `KSHITIJ_CONTENT_VERSION` against `SELECT version_id, state, fixture FROM content_versions`.
- **Prod:** a fixture version is refused there by design.

**Fixture rows appear in a build or search:** the query is missing `NOT fixture` (baseline v0.15 lists which bricks must add it).

## The decision I need from you

Approve B29 by merging the PR once CI passes (the fixture content itself is approved).

Next is **B30, practice and report**, with its brief first.
