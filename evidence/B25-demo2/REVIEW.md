# Demo 2: the MVP demo, live on real content (B25 exit)

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.47. Criteria: §3 ("the MVP demo is passed
when"), B25's exit in §15.5. Script: `docs/DEMO2.md`.

**Your answers (14 Dec):** you approved the Demo 2 brief as written, so **D3b stays open**
(option a): B26 was left out, so there is no measurement of the old bank to decide it on. It
is decided at Milestone 6.

## Result: Demo 2 passed in dev (the cost and decision chain since v0.48, 15 Dec)

`demo1.spec.ts` played the walkthrough end to end against
`https://kshitij-web-548372255010.asia-south1.run.app` in **53 seconds** on
14 Dec 2026, with the live tutor, on `mat-conics-v1`. Log: `demo2-dev.txt`. Screens: `screens/`.

**Video (25 Dec 2026): `demo-dev-v065.webm`** (93 seconds). The walkthrough of `docs/DEMO2.md`
recorded on dev at v0.65 (`b2ee87b`), on `mat-conics-v4`, with the live tutor. It adds the Papers
and Chapters tabs, the message before a release goes live (cancelled), and the Ops Console's
status, cost and decisions. The test numbers and codes are hidden, because this repository is
public. It replaces the 16 Dec recording (v0.53), and `screens/` is from the new one. The table
below is the 14 Dec result, so its version and percentages can differ from the new screens.

| §3 criterion | Seen in the recording | Screen |
|---|---|---|
| Sign in, practise by topic | Asha signs in by test number; Topics lists Conic Sections; no fixture banner | — |
| Gap profile | Progress: *Standard Equations of a Parabola* at 87%, **confirmed**, with the evidence lines behind it | `03-progress-confirmed` |
| A card for every wrong answer | A **misconception** card on `JEE_APR26_6S1_Q012`: what she calculated (cos α = 4/5 where sin α was asked), why it felt right, the belief, the fix, what to revisit | `04-misconception-card` |
| "Why am I seeing this?" | `mat-conics-v1`, the misconception id, "checked by demo-admin, 2026-12-11" | `05-why-am-i-seeing-this` |
| A probe moves the gap | Wrong probe answer: the gap moved to 89%, still confirmed | `06-probe-moves-gap` |
| The tutor on her own cards | "Why was my last answer wrong?" answered from her card, with the **Your answer** chip; "Solve this for me: find the foci of…" **declined** ("I can only explain your own practice…", D9) | `07-tutor-answer`, `08-tutor-declines` |
| Numeric questions: concept-level card (C3) | Parabola's numeric question (`JEE_APR26_4S2_Q024`, key 16), wrong answer: **"Let's go through this one"** with how to solve it and the common mistakes | `09-numeric-fallback` |
| Chapter test | 5 questions on Conic Sections, score at the end, a card for every wrong answer | `10-chapter-test` |
| Faculty review in the Studio | Eight drafts drawn from `mat-conics-v1`; the flagged `JEE_APR26_6S1_Q003:B` refused as it stands (no *why_held*), edited and approved; one rejected *Duplicate*; two bulk-approved; Stats count them | `13`–`17` |
| Cost and decision chain through `/v1/cost` and `/v1/decisions` | **Met since v0.48** (`explain-card.txt`): `explain` on Asha's card reaches 19 records and 59 decisions, $0.737 in all. On 14 Dec it was partly met (`explain.txt`, below) | — |

The fresh student's Progress was empty, as it should be.

## Resolved share (the go/no-go figure, §3)

From the committed key sheet (`web/e2e/content/mat-conics-v1.json`), computed the same way as
the compile: 12 MCQs, 36 wrong options.

| Concept | Misconception | Execution slip | Unmapped |
|---|---|---|---|
| Circle (standard and general forms) | 3 | 2 | 4 |
| Parabola | 3 | 1 | 5 |
| Ellipse | 2 | 1 | 3 |
| Hyperbola | 3 | 3 | 6 |
| **All** | **11 (31%)** | **7 (19%)** | **18 (50%)** |

Every wrong option is resolved or covered: unmapped options and the 3 numeric questions get the
concept fallback card, so no wrong answer is left without a card. One keyed MCQ
(`JEE_APR26_6S2_Q011`) is left out of v1: its match was rejected twice (reasoning over the
length limit, replayed from the cache).

**Answer-key checks** (§6.4, `GET /v1/content/key-checks?scope_id=MAT.CONICS`): the
independent solver agreed with **81 of 95** probe keys and **59 of 95** practice answers.
Disputed probes were never approved unchanged.

## What changed in this PR

| Part | Where | Behaviour |
|---|---|---|
| Numeric step | `web/e2e/demo1.spec.ts` | After the tutor, practise the focus topic until its numeric question, answer it wrongly, and expect a `concept_fallback` card. Skipped if the pinned version has no numeric question |
| Evidence screens | `web/e2e/demo1.spec.ts` | Screenshots of the student steps as well as the Studio |
| `explain` smoke command | `src/kshitij/ops/smoke.py` | Read only. `--args=explain,ENTITY` prints the decision chain behind a record and what every call in it cost, from `/v1/decisions/explain`. Tested with a fake API, including a refusal |
| Script | `docs/DEMO2.md` | The presenter's walkthrough on real content, mapped to §3's criteria, with the numeric card said out loud and the provenance step |
| Pointer | `docs/DEMO1.md` | Points to DEMO2 for the real-content demo |
| Baseline | v0.47 row | Demo 2 passed in dev; resolved share; D3b open |

## Found on the way

**The first recording failed at the Studio: the queue was empty.** The reset at 05:59 UTC
staged all 8 drafts, but two Studio bulk actions at 06:03 decided them before the recording
started (API log: two `POST /v1/review/items/bulk`, both 200). That is the queue working:
decided drafts leave it. A second `demo-reset` put them back and the recording passed.
`DEMO2.md` now says not to use the Studio between the reset and the demo.

**Content worth a faculty look (not a demo failure):** the parabola card's *How to fix it*
reads as advice to a teacher ("Always train students to…"), not to the student. It passed
review as written. Raise it as a prompt or review-guideline fix for `mat-conics-v2`.

## Cost

Only the tutor made live model calls (two questions on the flash-lite tier); no build-time
call was made. The live total stays at about **$2.73 of the $5 cap**.

## After merge (dev): the cost and decision chain (14 Dec)

The deploy of `d0f989e` passed every job, including e2e. Two read-only `explain` runs
(`explain.txt`):

1. **The card's question, `questions:JEE_APR26_6S1_Q012`:** 1 decision (the faculty approval
   of the option match, by demo-admin on 11 Dec), 1 model call, **$0.0188**.
2. **The misconception's L5 record**, for the parabola concept: 1 decision (the approval on
   11 Dec), but **0 calls and $0**.

**What is missing for §3's "every card's cost and decision chain":**
- **The chain stops at the match.** The match decision does not reference the records the card
  rests on (the L5 misconception, the L6+7 template, the L8 probe), so `explain` cannot walk
  from a card to them. Each can be read on its own, as in run 2.
- **L5's cost is not on the concept.** Conic Sections' L5 came from the B23 bake-off, whose
  calls are charged to the bake-off run, not to the concept or the record it promoted.

So a card's decisions can be found one record at a time, but its full chain and full cost
can't be read in one query. Fixing it is a code change (references in the match and compile
decisions, and cost attribution for promoted bake-off items). It is proposed as a follow-up,
not part of this PR.

## v0.48 (15 Dec): the full chain from a card

PR 51 (`d96024f`) deployed with every job passing. Then, with the owner's OK:

1. **Backfill** (`kshitij-db-admin-bzf9p`): 39 `card_compile` decisions (one per card of
   `mat-conics-v1`) and 5 `bakeoff_promote` decisions. Only decision-log rows were added.
2. **Key sheet** (`kshitij-db-admin-w5mtf`, read only): every card's id, now in
   `web/e2e/content/mat-conics-v1.json`. Nothing else in the sheet changed.
3. **`explain` on Asha's card** (`kshitij-smoke-dp2nh`, read only,
   `diagnostic_cards:4f0421e8-…`): 59 decisions over 19 records, **$0.737**, not truncated:

| Record | Calls | Cost |
|---|---|---|
| Option match, `questions:JEE_APR26_6S1_Q012` | 1 | $0.0188 |
| L5 bake-off, `l5_bakeoff:<parabola>` (both arms, every run) | 6 | $0.1568 |
| L6+7 templates, `distractor_templates:<parabola>` | 3 | $0.1032 |
| L8 probes, `diagnostic_probes:<parabola>` | 15 | $0.4073 |
| The card's probe key check, `diagnostic_probes:<parabola>#0` | 8 | $0.0510 |
| Concept embeddings, `concept:<parabola>` | 2 | $0.00001 |
| L5 record, release, review items | 0 | $0 |

The chain shows each faculty approval and rejection (demo-admin), every validator retry and
escalation, the release approval (13 Dec) and where the L5 came from. The L8 cost includes the
rejected rounds before the probes were approved. The L6+7 and L8 costs are for the whole
concept and are shared by its cards, not split between them.
