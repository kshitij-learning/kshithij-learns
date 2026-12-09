# B21 review: L2 exam overlay, L3 learning objectives, L4 prerequisite strength

**Scope.** This brick adds three layers to the B20 runner, so one locked concept can be built from L1 through L4. Each layer is checked by its own rules, staged as one review item per concept, and written to its table only when faculty approve.

**Sources:**
- `docs/ARCHITECTURE_BASELINE.md` v0.36, which records the decisions below;
- §6.1 (layer order), §15.5 (B21), S1 and C6;
- docs 07 (L2), 08 (L3) and 09 (L4).

**Your answers (8 Dec):**
- The pilot chapter is Conic Sections.
- The B21 brief is approved as recommended (decisions 1–6 in the v0.36 row).
- There's no faculty reviewer for now. The tagging sheet was filled by Claude for the demo. B15's agreement exit is **deferred, not passed** (`evidence/M4/tagging/README.md`).

## The demo

`demo.txt` runs the built image locally with the fake model, so no live call is made. It uses B20's three-concept chapter, with the locked edge ROOT → LOG added. LOG appears in 2 of 3 ingested sessions.

| Step | What happened |
|---|---|
| L2 before L1 is approved | Every concept is `blocked` ("L1 is not approved"), with no call. |
| L1 built and approved | As in B20. |
| L2 | **LOG:** one call. Its prompt carries the SQL facts ("Sessions ingested: 3; this concept appeared in 2 of them"), its question and its approved factsheet. The draft has one question shape with slots `ARGUMENT`, `BASE`, and "Easy-Medium" with a reason.<br>**RANGE and ROOT:** they have no mapped question, so each is staged with 0 attempts and flagged `no_evidence`. |
| An L2 edit stating a count | 422 `no_counts`: "counts come from SQL (S1)". |
| L3 on the fill tier | One objective per concept. |
| An L3 edit with a vague mastery | 422 `mastery_has_number`. |
| L4 | **LOG:** its one locked edge from ROOT is annotated `hard`, weight 0.8, with a rationale.<br>**RANGE and ROOT:** they have no locked prerequisite, so each is staged with no call, flagged `no_prerequisites`. |
| An L4 edit drawing a new edge | 422 `locked_edges`: RANGE → LOG "is not a locked edge; list it under missing". |
| Approve, then read back | **L2 read:** weightage `high` (2 of 3 sessions is at least 60%), computed on approval.<br>**L3 read:** the objective.<br>**L4 read:** the annotated edge. |
| Run L2 again | All three are skipped as `approved`, with no call. |
| Database rows | **`exam_overlays`:** LOG is high, Easy-Medium, range [1,4), with 2/3 in its evidence; RANGE and ROOT are low, with no templates.<br>**`learning_objectives`:** 3 rows.<br>**`concept_edges`:** ROOT → LOG is hard, 0.8.<br>**`concept_prerequisite_reviews`:** 3 rows.<br>**`layer_status`:** L1–L4 are approved for all three concepts. |

**Offline checks** (`pytest.txt`, `lint.txt`):
- 838 tests pass (817 at B20), at 96.85% coverage overall. By file: `l2.py` 100%, `l3.py` 97%, `l4.py` 98%, `builder.py` and `api.py` 97%, `specs.py` 90%.
- ruff and mypy --strict are clean.
- The OpenAPI change is additive only (`openapi.diff`). The web client is regenerated and tsc is clean.

**New tests:**
- **12 unit tests** (some parametrized) in `tests/layers/test_l2_l4_rules.py`, one per failure each rule exists for.
- **3 database tests** in `tests/layers/test_l2_l4_api.py`. They cover:
  - the order and blocking;
  - SQL facts in the prompt, and weightage from the counts;
  - L3 on Flash-Lite;
  - the L4 annotation;
  - faculty edits checked by the same rules;
  - approval checking the counts and the locked edges;
  - row-level security for students.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **L2 contract** | `layers/l2.py` | **Written by the model:** 0–5 question shapes (name, shape, 1–6 UPPER_SNAKE slots), and a difficulty label with a reason.<br>**Rules:** the concept is named; shapes are not questions (no options, no question sentence); names and slots are distinct; no count in any text. The model must give shapes; a faculty edit need not, but approval refuses an empty overlay for a concept that has questions. |
| **L3 contract** | `layers/l3.py` | **Written by the model:** 1–3 objectives, each with technical text, student-facing text, a Bloom level, a mastery threshold and a weekly volume of 1–20.<br>**Rules:** the mastery threshold has a number and no vague words; the student-facing text uses "you" and differs from the technical text; objectives are distinct. |
| **L4 contract** | `layers/l4.py` | **Written by the model:** exactly the locked incoming edges, each with strength, blocking weight and rationale, plus up to 5 missing prerequisites with reasons.<br>**Rules:** the edges are exactly the locked set, with no duplicates; hard means a weight of 0.5 or more; a missing prerequisite isn't already an edge, isn't the concept itself, and isn't listed twice. |
| **Layer specs** | `layers/specs.py` | One spec per layer, giving its tier, the layer that must be approved first, its context, record, validation and approval. The context helpers and the SQL counts are shared. |
| **Runner** | `layers/builder.py` | B20's runner, generalised to any spec. A concept is `blocked` until its previous layer is approved. Some concepts are staged directly with no call (`no_evidence` for L2, `no_prerequisites` for L4). |
| **Approval** | `layers/specs.py` | **L2:** writes `exam_overlays`, with weightage and evidence from SQL at approval time.<br>**L3:** replaces the concept's `learning_objectives` as a set.<br>**L4:** re-checks the locked edges, updates the strength, weight and rationale on `concept_edges`, and upserts `concept_prerequisite_reviews`. |
| **API** | `layers/api.py` | `POST /v1/layers/{L1..L4}/generate` and `GET /v1/layers/{L1..L4}/{concept_id}`. The read adds a `record` field; `factsheet` is kept for L1. |
| **Migration 0023** | `db/sql/0023_*` | **Approval columns** on `exam_overlays` and `learning_objectives`, with their checks.<br>**`concept_edges`:** strength and rationale, plus a check that the weight is 0–1.<br>**New table:** `concept_prerequisite_reviews`.<br>**Row-level security:** students read approved objectives only for concepts they can see. `exam_overlays` and the reviews table are revoked from students.<br>**Down migration:** tested. |
| **Prompts** | `llm/prompts/layer_l{2,3,4}/v1.md` | Docs 07–09, reconciled to the contracts. None asks the model for a count. |
| **Smoke command** | `ops/smoke.py` | `kshitij-smoke layer L2\|L3\|L4 SCOPE_ID [CAP]` works as it does for L1. |
| **Docs** | baseline v0.36, `docs/REVIEW_RUNBOOK.md` §D | The decisions, and how faculty review each layer's items in the Studio. |
| **Tagging sheet** | `evidence/M4/tagging/` | The AI stand-in for the demo, clearly labelled as not faculty and not blind. |

## What was not built, and why

- **Paper composition rules (doc 07).** These are faculty policy for mock exams, outside the MVP (decision 3).
- **L4 drawing new edges (doc 09).** The graph is locked; L4 only annotates it. Missing prerequisites are recorded for the next graph version (decision 5).
- **The Batch API.** A chapter is about 15–20 calls per layer (decision 6).
- **Studio views made for each layer.** The generic draft form shows them, as it does for L1.

## Deviations from the baseline and docs 07–09

1. **No count comes from the model.** Doc 07's frequency fields and the hard-coded 13 sessions are replaced by SQL counts. Weightage is computed on approval (S1; decision 1).
2. **L4 annotates the locked edges and does not draw edges** (decision 5).
3. **Difficulty is a labelled model judgement**, because NTA publishes no per-question difficulty. Faculty may edit it.

## Live exit (after merge, each layer on your OK)

1. The L2 run for Conic Sections needs the 7 L1 factsheets approved in the Studio first.
2. Then run `kshitij-smoke layer L2 MAT.CONICS <cap>`, review it, then L3 and L4 the same way.
3. **Cost estimate:**
   - The L1 run was $0.082 for 7 concepts on the reason tier.
   - L2 and L4 are likely similar, about $0.05–0.10 each, and L3 on Flash-Lite less.
   - Concepts with no question or no prerequisite cost nothing.
   - I'll quote each run before starting it.

## If it fails, check

- **Every concept is `blocked`:** the previous layer isn't approved for those concepts. Review its items first.
- **Every L2 concept is flagged `no_evidence`:** the mapping isn't applied, or its questions aren't approved.
- **An L4 approval is refused with `locked_edges`:** the graph changed after the item was built. Reject it and run L4 again.
- **A concept lands as `human`:** the reason lists the broken rules. Faculty fix it with **Edit**, which is checked by the same rules.

## The decision I need from you

Review and merge this PR. Then approve the Conic Sections L1 factsheets in the Studio, so L2 can run.
