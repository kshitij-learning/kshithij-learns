# Fixture v2 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.20. A fix to the B29 fixture, raised by the owner after using the app on 2 Dec 2026.

**The problem:** in fixture v1, the right option of every multiple-choice question was A, and every probe's key was B. A student who always picked A scored full marks. The app's code was fine; the content was not.

**Result: fixed.**

1. **Keys spread:** `fixture-functions-domain-v2` re-letters the options so the keys spread across A–D. Every option keeps its own text and diagnosis, so each wrong option still gets the same card.
2. **Guard:** the fixture checker now refuses keys that all share one letter.
3. **Proof:** the whole student loop still plays in a browser on v2. `demo.txt` runs this branch's stack (Postgres, API, web) with sign-in through dev Identity Platform; screenshots are in `screens/`.

## The new keys (for you to confirm)

| Question | v1 key | **v2 key** | Wrong options in v2 (diagnosis) |
|---|---|---|---|
| FIX_Q01 | A | **C** | A misconception (.01), B misconception (.03), D slip |
| FIX_Q02 | A | **B** | A misconception (.02), C slip, D unmapped |
| FIX_Q03 | A | **D** | A misconception, B misconception, C slip |
| FIX_Q04 | A | **A** | B misconception, C slip, D unmapped |
| FIX_Q05 | A | **B** | A slip, C slip, D unmapped |
| FIX_Q06 | A | **D** | A misconception, B slip, C unmapped |
| FIX_Q07 | A | **C** | A misconception, B misconception, D slip |
| FIX_Q08 | A | **A** | B misconception, C slip, D unmapped |
| FIX_Q09, FIX_Q10 | numeric 5, 6 | unchanged | |

**Count:** two keys each on A, B, C and D.

**Probes:** P1 → **C**, P2 → **A**, P3 → **D**, P4 → **B**. In v1 every probe key was B.

**Content:** no question, option, card or probe text changed, and none of it mentions a letter. The version records the check date as 2 Dec 2026. Merging is your confirmation of this table.

## What changed

| Part | Where | Change |
|---|---|---|
| Fixture | `src/kshitij/content/fixtures/functions_domain.json` | v2: options and probe options re-lettered, keys updated, version id and check date |
| Guard | `src/kshitij/content/fixture.py` | `spread()`: `check()` refuses a fixture whose multiple-choice keys, or probe keys, are all one letter |
| Dev pin | `infra/dev/variables.tf` | `content_version` default is now `fixture-functions-domain-v2` |
| Tests | `tests/practice/conftest.py` and others | New helpers `right()`, `option()`, `probe_key()` and `probe_miss()` read letters from the fixture, so no test assumes where a key sits |
| E2E | `web/e2e/sign-in.spec.ts` | Reads the right and misconception options for each question from the fixture file |
| Web test data | `web/src/test/fixture-cards.json` | Regenerated from v2 |

## Tests

- **New:** the fixture's keys are two each on A–D and its probe keys are A–D once each; keys all on one letter are refused, for questions and for probes.
- **Python:** 603 pass. ruff and mypy --strict are clean.
- **Web:** 86 pass. Lint, types and the generated-client check are clean.
- **End to end:** the B42 loop on v2.

## Not changed

- **App code:** the app's code, the API and the cards' content.
- **Old evidence:** the B30 and B31 evidence walkthroughs. They ran against v1 and stay as the record of that run.

## Dev rollout, after merge

The rollout runs in this order:

1. **Remove v1:** `kshitij-db-admin` runs `kshitij.content.fixture unload`. This deletes the fixture practice history in dev: answers, probe answers, gap rows and chapter tests. It is test and smoke data only; B45 seeds demo history.
2. **Load v2:** `kshitij-db-admin` runs `kshitij.content.fixture load --by owner`.
3. **Pin it:** `terraform apply` pins `KSHITIJ_CONTENT_VERSION=fixture-functions-domain-v2` on the API. Until then, the CI deploy's smoke and `e2e` steps would fail, since v1 is gone and v2 not yet pinned. So I run the rollout right after the merge, then re-run them.
4. **Re-check:** run the smoke job, then re-run the `e2e` job against dev.

The unload must come first: question options are shared across versions, so v2 cannot load beside v1.

## The decision I need from you

Confirm the key table above by merging the PR. Then I roll out v2 in dev and start B32.
