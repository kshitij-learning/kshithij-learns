# B24 + B25 review: L6+7, L8 with an independent key check, back-links, option matching, and the first real release of cards

**Scope.** You asked for B24 and B25 to be built together (one brief, one PR, one budget), with B26 left out, so **D3b stays open**. This PR adds everything between approved L5 misconceptions and cards that students can be served:
1. **L6+7 distractor templates** (`layer_l6`, fill tier): one template per eligible misconception × L9-template pair.
2. **L8 diagnostic probes** (`layer_l8`, fill tier). Before an item is staged, every probe's key is solved independently on the reason tier with Gemini's code-execution tool (§6.4).
3. **L1 back-links** (`layer_l1b`, fill tier): each misconception is placed on the solution-path step where it goes wrong.
4. **Option matching** (`option_match`, reason tier): each wrong option of a keyed past-paper MCQ is labelled a misconception (confidence ≥ 0.75), one of 10 execution slips, or unmapped.
5. **Compile and release**, with no model call. One card per wrong option, plus a concept fallback per numeric question, all checked against the B29 contract and written to a draft version. Approving one `content_release` item publishes the version.

**Sources:**
- `docs/ARCHITECTURE_BASELINE.md` v0.40 records the decisions;
- §6.4 (key verifier), §6.5 C1–C4 (cards), §8 (publish);
- §15.5 (B24, B25);
- doc 11 (L6+7), doc 12 (L8), doc 02 §3.5 (matching).

**Your answers (11 Dec):**
- B23's exit is met: Flash was chosen and the promoted L5 items are approved.
- You chose "Leave B26 out" and "One brief, one PR, one budget".
- The combined brief is approved as recommended (decisions 1–10, in the v0.40 row).

**Not in the brief, added for safety:**
- **Build-time calls wait for a model slot.** The build loop and the verifier now queue for a free slot on their tier instead of failing with `model_busy` (the B23 lesson). Live traffic still fails fast.
- **Re-approvals can't orphan later work.**
  - Re-approving L5 refuses to drop a misconception that L6+7, L8 or a matched option uses.
  - Re-approving L6 refuses to drop a template that a matched option uses.
- **Compiling the same draft again** withdraws its stale pending release item (rejected, code `other`, audited).
- **Template ids are text.** Card provenance accepts L6+7 ids such as `DT.<concept>.NN`.
- **Code layout.** The shared spec parts moved to `layers/base.py` so that the new specs (`layers/cardspecs.py`) don't import `specs` in a circle.

## The demo

`demo.txt` runs the built image locally with the fake model, so no live call is made. It uses B23's three-concept chapter, plus one keyed numeric question.

| Step | What happened |
|---|---|
| L1–L5 | Approved after the vocabulary lock, as in B20–B23. |
| L6+7 | 3 items. The first template's chain is a worked calculation, with `[PARAM_BASE]` and a default for it. Approval wrote 9 `distractor_templates` per concept, and L9's `wrong_option_sources` were filled by code. |
| L8 | 3 items, no flags. **9 probes × 2 parts were solved independently, and all 18 agreed** (`GET /v1/content/key-checks`). Each approved probe keeps its check (`key_check`). |
| Back-links | Approved. Each concept's misconceptions sit on step S1 of its factsheet. |
| Match as faculty | 403: only ops and admin can run it. |
| Match | One item for `DEMO_Q1` (cost $0.0015 on fake prices).<br>Option A is a misconception (0.90), via `DT.MAT.DEMO.DOM.LOG.01`, with "what you calculated".<br>Option B is a `sign_error` slip; option D is unmapped. Approved. |
| Compile | `mat-demo-v1` is a draft with 4 cards: 1 misconception, 1 slip and 2 concept fallbacks (D unmapped, and the numeric `DEMO_Q2`). None was left out and there were no problems. |
| Approve the release | The version is published.<br>`DEMO_Q1` and `DEMO_Q2` are published, along with their concept and the two concepts above it.<br>The two concepts with no cards stay unpublished. |
| Compile again | 409: "mat-demo-v1 is published; name a new one". |
| Students | Read the 2 published questions and the 4 cards. They can't read `probe_key_checks` or `option_diagnoses`. |
| Model calls | Fill tier: `layer_l6` ×3, `layer_l8` ×3, `layer_l1b` ×3.<br>Reason tier: `layer_l8_verify` ×9 (with code execution), `option_match` ×1. |

**Offline checks** (`pytest.txt`, `lint.txt`):
- 889 tests pass (867 at B23), at 96% coverage overall.
- ruff and mypy --strict are clean.
- The OpenAPI change is additive only (`openapi.diff`): L6, L8 and L1B join the layer list, three `/v1/content` routes are added, and the template id widens to `string | number`. The web client is regenerated and tsc is clean.

**New tests:**
- **16 unit tests** in `tests/content/test_card_rules.py`:
  - every L6+7 rule (pairs, triggers, slots, worked numbers, LaTeX);
  - the L8 real-MCQ, coverage and no-diagram rules;
  - the back-link rules;
  - option-match outcomes, thresholds and known templates;
  - the waiting bulkhead;
  - the verifier's three flags.
- **2 database tests** in `tests/content/test_cards_api.py`:
  - **End to end:** L6 needs L5; each eligible pair is in the prompt; templates and L9 sources are written; L8 makes one verify call per probe with code execution, and the practice answer is shown only after the solve; back-links; compile leaves out an unmatched MCQ; matching skips the pending-key question; the release publishes only carded questions and concepts; a published version can't be recompiled.
  - **A disputed key:** the solver disagrees, so the item is flagged `key_mismatch`; approving it unchanged gets 422; approving it edited succeeds; the report counts the disagreement and the faculty change. L5 then can't drop a misconception that L6+7 uses.
- **Updated tests:** migration, route and head tests for 0027, and two tests that used `L6` as an unknown layer (now `L7`).

**Not yet done (live, after merge, within the approved $3 cap):**
1. L6+7 and L8 on Conic Sections.
2. Your Studio review.
3. Back-links and matching.
4. Your review.
5. Compile `mat-conics-v1` and your release approval.
6. The switch-over: one Terraform apply pins `mat-conics-v1`, the fixture is unloaded, and smoke, e2e and the demo seed move to Conic Sections.
7. Demo 2, recorded live.
