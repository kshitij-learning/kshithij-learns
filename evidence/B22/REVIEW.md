# B22 review: L9 core question templates and the vocabulary lock

**Scope.** This brick adds the last two steps before L5, in the order set by doc 00 §4 (steps 5 and 6):
1. **L9 core.** Question templates for each concept, built after L4.
2. **The vocabulary lock.** Once per subject: the fixed set of trigger tokens that L5 misconceptions will be keyed to.

**Sources:**
- `docs/ARCHITECTURE_BASELINE.md` v0.37, which records the decisions below;
- §6.1 (layer order), §6.2 (L9 validators), §15.5 (B22) and C6;
- doc 13 (L9) and doc 10 Step 0 (the vocabulary lock).

**Your answers (9 Dec):**
- The B22 brief is approved as recommended (decisions 1–6 in the v0.37 row).
- B21's exit is met: Conic Sections is complete to L4 in dev.

## The demo

`demo.txt` runs the built image locally with the fake model, so no live call is made. It uses B21's three-concept chapter.

| Step | What happened |
|---|---|
| L9 before L4 is approved | Every concept is `blocked` ("L4 is not approved"), with no call. |
| Propose before L9 | 409: "every concept in scope needs approved L9 templates first". |
| L9 | 3 templates per concept, each a generator instruction with `[PARAM_X]` slots, for example "find the domain of log base [PARAM_BASE] of ([PARAM_ARGUMENT])".<br>The prompt includes the approved L2 shapes.<br>The two concepts without a question are flagged `no_evidence` but still built. |
| An edit in prose | 422 `param_notation`: "write every changing value as a [PARAM_X] slot". Also `slots_match`: a slot is listed but not used. |
| Propose | 1 call ($0.0007). Version 1 is proposed with 3 new tokens, staged as one `vocabulary` item. Faculty trying to propose get 403. |
| An edit dropping a token without an alias | 422 `covers`: "add or alias: log_argument". |
| An edit merging `log_argument` into `domain_condition` | 200. This approval is the lock.<br>Version 1 is locked with 2 tokens, and the alias is recorded.<br>The approved templates are rewritten: `log_argument` becomes `domain_condition`, which isn't repeated. |
| Propose again | 409 `nothing_new`. |
| After the lock, an L9 edit with a new token | 422 `in_vocabulary`: "'new_idea' is not in locked vocabulary v1; use a locked token, or propose an addition". |
| Changing a locked version in SQL | Refused by the database: "a locked vocabulary version never changes". |
| Students | Can't read `question_type_templates` or `trigger_vocabulary`. |

**Offline checks** (`pytest.txt`, `lint.txt`):
- 852 tests pass (838 at B21), at 97% coverage overall. By file: `l9.py` 100%, `vocabulary.py` 94%, `api.py` 98%.
- ruff and mypy --strict are clean.
- The OpenAPI change is additive only (`openapi.diff`). The web client is regenerated and tsc is clean.

**New tests:**
- **10 unit tests** in `tests/layers/test_l9_vocabulary_rules.py`, one per failure each rule exists for. They include LaTeX braces and intervals, which are *not* treated as placeholders.
- **3 database tests** in `tests/layers/test_l9_vocabulary_api.py`:
  - **Order, build and lock:** L9 waits for L4; templates are built from the L2 shapes; the proposal is gated; version 1 is locked; a locked version can't be changed; students can't read it.
  - **A new token after the lock:**
    - The model uses a token outside version 1, and approval refuses it.
    - The next proposal reads the waiting draft's tokens.
    - Version 2 repeats version 1 and adds one token; another token is aliased to a locked one.
    - Faculty then fix the draft and approve it.
  - **Aliases:** they rewrite the approved templates.
- **One smoke command test**, plus updated migration, route and head tests for 0024.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **L9 contract** | `layers/l9.py` | **Written by the model:** 3–5 templates. Each has a name, MCQ or numeric, a difficulty, a `prompt_structure`, `parameter_slots`, a difficulty calibration (`easier` and `harder`), 1–6 snake_case `required_components`, and a Bloom level.<br>**Rules:**<br>• `[PARAM_X]` notation, and no other placeholder style;<br>• the slots equal the names in the text, each once, UPPER_SNAKE;<br>• tokens are snake_case;<br>• names and structures are distinct;<br>• the templates cover the past questions' types (SQL counts);<br>• after the lock, every token is in it. |
| **Spec** | `layers/specs.py` | L9 runs after L4 on the reason tier.<br>**Context:** the concept's facts, factsheet, overlay with the approved shapes, past questions, and the locked tokens if any.<br>**Approval:** replaces the concept's templates (ids `L9.<concept>.NN`), re-checks the type coverage and the lock, and records who approved. |
| **Vocabulary** | `layers/vocabulary.py` | **Proposal:** one reason-tier call over the scope's template tokens. It returns additions with definitions, and aliases.<br>**Rules:** every template token is added or aliased once; no locked token is proposed again; aliases point at kept tokens; at least one token for the first version.<br>**Approval:** locks the next version, with every earlier token repeated, and rewrites the approved templates through the aliases. |
| **API** | `layers/api.py` | `POST /v1/layers/L9/generate` and `GET /v1/layers/L9/{id}`.<br>`POST /v1/vocabulary/lock {scope_id}` (ops, admin): 409 `l9_not_approved` or `nothing_new`.<br>`GET /v1/vocabulary/{subject}` (faculty, ops, admin). |
| **Migration 0024** | `db/sql/0024_*` | **`question_type_templates`:** type, difficulty, Bloom, position and approval columns, plus array checks.<br>**`vocabulary_locks` and `trigger_vocabulary`:** triggers refuse update, delete and truncate.<br>**Students:** revoked from both tables.<br>**Down migration:** tested. |
| **Prompts** | `llm/prompts/layer_l9/v1.md`, `vocabulary/v1.md` | Doc 13's prompt and doc 10's Step 0, reconciled to the contracts. |
| **Smoke commands** | `ops/smoke.py` | `kshitij-smoke layer L9 SCOPE [CAP]` and `kshitij-smoke vocabulary SCOPE [CAP]`. |
| **Docs** | baseline v0.37, runbook §D | The decisions, and how to review `layer_l9` and `vocabulary` items. The runbook warns that approving the vocabulary item locks it. |

## What was not built, and why

- **Paper composition rules:** faculty policy (decision 4).
- **`wrong_option_sources`:** needs L6+7, so it comes in B25.
- **Composite templates:** outside the MVP.
- **The Batch API:** the pilot is about 8 calls.
- **L1 and L9's second pass:** this is B25's back-link pass (doc 00 §4).

## Deviations from the baseline and docs 10 and 13

1. **Vocabulary version 1 comes from the pilot chapter, not every node of the subject** (decision 1). Later chapters add versions.
2. **The baseline's `POST /v1/vocabulary/lock` proposes; approving the review item is the lock** (decision 5). There's no separate lock page in the Studio.
3. **Known limit:** after the lock, a faculty edit can't introduce a brand-new token directly. Approval refuses it, and a proposal reads tokens only from templates (approved, or drafts waiting for review). New tokens therefore arrive through a model-built L9 draft, then the next version.

## Live exit (after merge, each step on your OK)

1. Run `kshitij-smoke layer L9 MAT.CONICS <cap>`, for 7 concepts on the reason tier, which I estimate at about $0.05–0.08. Then you review the 7 `layer_l9` items.
2. Run `kshitij-smoke vocabulary MAT.CONICS <cap>`: 1 call, about $0.01. Then you review and approve the `vocabulary` item, which locks Mathematics vocabulary version 1.

I'll quote each run before starting it.

## If it fails, check

- **L9 concepts are `blocked`:** L4 isn't approved for them.
- **409 `l9_not_approved`:** the named concepts have no approved templates yet.
- **409 `nothing_new`:** every template token is already locked. Nothing to do.
- **An L9 approval refused with `in_vocabulary`:** the token is outside the lock. Edit it to a locked token, or propose the next version.
- **A proposal approval refused with `covers`:** a template changed since the proposal. Reject the proposal and propose again.

## The decision I need from you

Review and merge this PR.
