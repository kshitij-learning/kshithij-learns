# B23 review: L5 misconceptions, the model bake-off and the golden set

**Scope.** This brick adds L5, the layer every later layer depends on, plus the tools to choose its model and measure it:
1. **L5 misconceptions.** Built after L9 core, keyed to the locked vocabulary.
2. **The bake-off** (doc 99 §5). Gemini 3.8 Flash and Gemini 4 Argon on the same concepts, judged blind in the Studio, scored by a rule fixed before the run.
3. **The golden set** (§6.6). The old bank is loaded into a separate `eval` schema, matched against each model's output, and never sent to a prompt.

**Sources:**
- `docs/ARCHITECTURE_BASELINE.md` v0.38, which records the decisions below;
- §6.6 (golden set), §15.5 (B23), C6 and the S7 price note;
- doc 10 (L5) and doc 99 §5 (the bake-off).

**Your answers (10 Dec):**
- B22's exit is met: Conic Sections L9 is approved and Mathematics vocabulary v1 is locked.
- The B23 brief is approved as recommended (decisions 1–7 in the v0.38 row).

## The demo

`demo.txt` runs the built image locally with the fake model, so no live call is made. It uses B22's three-concept chapter, with the log question's answer key in.

| Step | What happened |
|---|---|
| L5 before the vocabulary lock | 409: "the Mathematics trigger vocabulary is not locked; L5 needs it". This is doc 10's hard gate, enforced in code. |
| Bake-off as faculty | 403: only ops and admin can start one. |
| Bake-off | 6 arms: 3 concepts × 2 models, each staged as a blind item labelled A or B.<br>The response names no model. The blind item holds only `arm`, `concept_id`, `misconceptions` and `vocabulary_gaps`. |
| Score before review | 409: "6 blind item(s) still wait for review". |
| Blind review | Every A approved; every B edited, with its last record removed. |
| Golden set | Loading as ops: 403 (admin only). Loading as admin: 2 records added.<br>Recall: each model recovered 1 of 2 (0.5); the match was confirmed in one `l5_recall` item. |
| Score | **Flash** 6 accepted and 3 rejected (0.667); **Argon** 9 of 9 accepted (1.0). The rule chose Argon: "Flash's accept rate is more than 10 points below Argon's".<br>(The labels are random per run, so in a rerun the other model can come out ahead.) |
| Promote | 3 `layer_l5` items staged from Argon's reviewed records, flagged `bakeoff` with the verdicts, with no further model call. Promoting again: 409. |
| A faculty edit citing an unknown question and an unlocked token | 422: `in_vocabulary` ("'made_up' is not in locked vocabulary v1") and `evidence_known` ("'Q_NOPE' is not a keyed past question of this concept"). |
| Approve | 9 misconceptions written (`MIS.<concept>.NN`), each with its concept link and tokens, severity marked `estimated`. Only the log concept cites `DEMO_Q1`; the two without questions cite nothing. |
| Students | Can't read `misconceptions` or anything in the `eval` schema. |

**Offline checks** (`pytest.txt`, `lint.txt`):
- 867 tests pass (852 at B22), at 97% coverage overall. By file: `l5.py` 100%, `bakeoff.py` 93%, `layers/api.py` 97%.
- ruff and mypy --strict are clean.
- The OpenAPI change is additive only (`openapi.diff`): L5 joins the layer list, and the new routes are added. The web client is regenerated and tsc is clean.

**New tests:**
- **11 unit tests** in `tests/layers/test_l5_rules.py`:
  - each L5 rule;
  - the blind-edit check;
  - verdicts from what the reviewer kept;
  - the scoring rule both ways (including the golden-set clause);
  - recall counts;
  - the old-bank CSV, including 6 malformed files.
- **3 database tests** in `tests/layers/test_l5_bakeoff_api.py`:
  - **L5:** waits for the lock; leaves out questions whose key is pending; refuses evidence from another concept and an unlocked token; approval writes and replaces the concept's set.
  - **The bake-off end to end:**
    - each model is called once per concept, with no escalation, and nothing reaches the content tables;
    - the blind items name no model;
    - the golden set is admin-only, and loading it twice is harmless;
    - recall finds the record only Argon wrote;
    - scoring by the rule chooses Argon;
    - promotion makes no further call and can't run twice;
    - **no prompt contains a golden-set statement**;
    - students can't read `eval`.
  - **The gate:** no bake-off before L9 is approved.
- **One smoke command test**, plus updated migration, route and head tests for 0025.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **L5 contract** | `layers/l5.py` | **All nine fields of doc 10's table:** statement, correct conception, why held, symptom, `paper_evidence` (question ids), remediation, student-friendly explanation, 1–3 trigger features, severity (Critical/High/Medium/Low). Up to 12 per concept, with no floor. Gaps go in `vocabulary_gaps`.<br>**Rules:**<br>• the correct conception contradicts the statement rather than restating it;<br>• no two records state the same belief;<br>• tokens are locked;<br>• evidence cites only this concept's keyed questions;<br>• gaps are described. |
| **Spec** | `layers/specs.py` | L5 runs after L9 on the reason tier, and only with the vocabulary locked.<br>**Context:** the newest 20 keyed past questions, with every option marked right or wrong and their ids; the factsheet; the overlay; the L9 templates and their components; the locked tokens.<br>**Approval:** re-checks tokens and evidence against the database, then writes `misconceptions`, `misconception_concept_links` and `trigger_features`, replacing the concept's set. |
| **Bake-off** | `layers/bakeoff.py` | Both arms per concept, with a repair on the arm's own tier and no escalation. Labels are random; outputs are kept in `eval.l5_bakeoff`.<br>**Blind decisions:** each becomes a verdict per record (`accept`, `edit`, `reject`, `added`).<br>**Scoring:** by `RULE`.<br>**Promotion:** stages the chosen arm's reviewed records.<br>**Recall:** embeddings (cosine ≥ 0.80), confirmed in one `l5_recall` item. |
| **API** | `layers/api.py` | `POST /v1/layers/L5/generate` and `GET /v1/layers/L5/{id}`.<br>`POST /v1/l5/bakeoff`, `GET /v1/l5/bakeoff/{run}`, and `POST …/score`, `…/promote`, `…/recall` (ops, admin).<br>`POST /v1/eval/legacy-bank/import` (admin; a CSV in the papers bucket). |
| **Migration 0025** | `db/sql/0025_*` | **`misconceptions`:** `evidence_question_ids`, `severity_basis`, position and approval columns.<br>**Schema `eval`:** bake-off runs and arms, `legacy_bank`, `l5_recall`.<br>**Students:** no access.<br>**Down migration:** tested. |
| **Prompt** | `llm/prompts/layer_l5/v1.md` | Doc 10's prompt, reconciled to the contract. It says "never pad", "never invent a token", and to cite only the ids shown. |
| **Smoke commands** | `ops/smoke.py` | `layer L5 SCOPE [CAP]`, `bakeoff SCOPE [CAP]`, `bakeoff-score RUN`, `bakeoff-promote RUN`, `bakeoff-recall RUN`, `legacy URI SUBJECT SCOPE`. |
| **Docs** | baseline v0.38, runbook §D | The decisions, and how to review `l5_bakeoff`, `l5_recall` and `layer_l5` items, including how your edits become the score. |

## What was not built, and why

- **Cross-concept L5:** post-MVP (§5, author tier).
- **L6+7 and L8 drafts on save** (doc 10 §4): that is B24.
- **Measured severity:** this needs student answers, so severity is stored as `estimated`.
- **Real-student selection frequency** (doc 10 §3): there are no answers yet; the context uses the exam setters' wrong options.

## Deviations from the baseline and docs 10 and 99

1. **The bake-off sample is the 7 pilot concepts, judged by you alone**, not 20 nodes judged by two faculty (decision 1).
2. **There is no count floor:** at most 12 per concept, not "at least 38" (decision 4).
3. **No escalation inside the bake-off**, so the two arms stay separate (decision 2).
4. **If the old-bank files haven't arrived, recall is reported as pending**, and moves to the B25 gate for D3b (decision 7).

## Live exit (after merge, each step on your OK)

1. Run `kshitij-smoke bakeoff MAT.CONICS 3`: 7 concepts × 2 models. Flash should cost about $0.15–0.30 and Argon about $0.80–1.50 at the December rate, so about $1–2 in total, with a $3 cap. Then you review 14 blind items in the Studio.
2. **The golden set, if you send the files:** I convert them to the CSV format, upload them to the papers bucket (on your OK), and run `legacy` and `bakeoff-recall`. Then you confirm one `l5_recall` item.
3. Run `bakeoff-score`. The rule chooses the model. If it chooses Argon, the L5 spec moves to the author tier in a one-line PR.
4. Run `bakeoff-promote`, at no model cost. Then you approve the 7 `layer_l5` items. That meets the exit.
