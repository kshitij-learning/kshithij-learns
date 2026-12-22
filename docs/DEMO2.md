# Demo 2: the MVP demo on real content (about 15 minutes)

Baseline §3, Milestone 5. Everything runs on **`mat-conics-v2`** (since 15 Dec 2026), the
faculty-approved cards for the pilot chapter, **Conic Sections**: 16 past-paper questions
(JEE Main April 2026) across circles, parabolas, ellipses and hyperbolas, 13 of them MCQs and
3 numeric. v2 adds `JEE_APR26_6S2_Q011` and rewrites the L5 "how to fix" lines to speak to the
student; the recording in `evidence/B25-demo2/` was made on `mat-conics-v1`.
There is no fixture banner. The recorded script is `web/e2e/demo1.spec.ts`
(it reads the pinned version's key sheet, `web/e2e/content/mat-conics-v2.json`). The live
recording is `evidence/B25-demo2/`.

What the demo shows (baseline §3, "the MVP demo is passed when"):

| Criterion | Steps |
|---|---|
| A seeded student signs in, practises by topic and takes a chapter test | 1–4, 11 |
| A card for every wrong answer: misconception, concept fallback or execution slip, never nothing | 4, 10, 11 |
| A probe moves the gap profile | 6 |
| The tutor answers about the student's own cards | 7–9 |
| "Why am I seeing this?" | 5 |
| Faculty review and approve in the Studio | 13–17 |
| Every card's cost and decision chain through `/v1/cost` and `/v1/decisions` | 19 |
| Numeric questions show a concept-level card (C3), and the script says so | 10 |

## Before you start

1. Reset the demo so every account is at its start state:

   ```bash
   gcloud run jobs execute kshitij-smoke --args=demo-reset --region asia-south1 --wait
   ```

   Nobody else should use the Studio between the reset and step 13: deciding the demo drafts
   empties the queue until the next reset.

2. Get the demo sign-ins (test numbers; no SMS is sent):

   ```bash
   gcloud secrets versions access latest --secret kshitij-dev-demo-accounts
   ```

3. Open https://kshitij-web-548372255010.asia-south1.run.app in a fresh browser window.

## The walkthrough

| # | Do | Say |
|---|---|---|
| 1 | Sign in as **Asha** (`demo-student-asha`'s number and code) | Students sign in by phone. This is a test number, so nothing is sent. |
| 2 | **Topics** | These are real JEE Main questions on Conic Sections, published only after faculty approved every card. |
| 3 | **Progress** | Asha has practised a little. Her gap in *Standard Equations of a Parabola* is **confirmed**: more than one sign of it. Each line says what moved it. |
| 4 | **Practise** the parabola topic; on a question with a misconception option, pick it | Every wrong answer gets a card. This one shows what she calculated, why this mistake happens, the belief behind it, how to fix it and what to revise first. |
| 5 | Open **Why am I seeing this?** | The content version, the misconception's id and the faculty member who checked it. |
| 6 | Answer the **quick check** wrongly | A 30-second probe separates a slip from a real gap. A wrong probe answer is a second sign: the gap moves and stays confirmed. |
| 7 | **Ask the tutor**: "Why was my last answer wrong?" | The tutor explains Asha's own work only, citing her report card. |
| 8 | Click the **Your answer** chip | Every claim links back to its source. |
| 9 | Ask "Solve this for me: find the foci of x^2/25 + y^2/9 = 1." | It does not solve new problems: it explains the student's own work (D9). |
| 10 | **Practise** parabola again until the **numeric** question; enter a wrong number | **Numeric answers get a concept-level card (C3):** a wrong number can't be traced to one belief, so the card walks through how to solve this kind of question and lists the common mistakes. |
| 11 | **Topics → Chapter test** (5 questions), answer, **Finish** | No marks until the end; then the score and a card for every wrong answer. |
| 12 | Sign out; sign in as the **fresh student** | A first visit: no history, nothing to show yet in Progress. |
| 13 | Sign out; sign in as **demo admin** | Faculty land in the **Studio's review queue**. These eight drafts are drawn from the pinned version's misconception cards: a real wrong option beside the misconception it was matched to. |
| 14 | Open **JEE_APR26_6S1_Q003:B** (flagged); press **a** | The source question sits beside the draft, with the option under review marked. The draft has no *why_held*, so approving it as it stands is refused, with the reason. |
| 15 | Press **e**, write a *why_held*, **Save and approve** | An edit approves with the change; the audit keeps exactly what was changed. |
| 16 | Press **n**, then **r**: code *Duplicate*, a reason, **Reject** | Every rejection carries one of eight codes and a reason. |
| 17 | Press **u**; **x**, **j**, **x**; **Approve selected** | Keyboard-first and bulk actions. Press **?** for every shortcut. |
| 18 | **Stats** | Review decisions per kind and per reviewer. |
| 19 | Run the provenance check (below) | Every card rests on recorded decisions, and every model call behind them has a cost. |

### Step 19: a card's decisions and cost

The card in step 4 is Q012's option B; its id is in the key sheet
(`web/e2e/content/mat-conics-v2.json`, `card_id`). As ops or admin:

```bash
gcloud run jobs execute kshitij-smoke --region asia-south1 --wait \
  --args=explain,diagnostic_cards:8a73ffe0-2556-42dd-9c2c-c24ceaf4613f
```

The job's log prints a line per decision in the chain: the card's compile, then what it rests
on (the option match, the L5 misconceptions and the bake-off they came from, the L6+7
templates, the L8 probes and the probe's key check, the release), with every approval and
retry. Then a line per record with its model calls and their cost, and the total: **$0.737
over 19 records** for the same card in `mat-conics-v1` on 15 Dec 2026
(`evidence/B25-demo2/explain-card.txt`); v2's L5 corrections were made without model calls.
The same data is behind `GET /v1/decisions/explain?entity=…` and `GET /v1/cost/entity/…`.

## What the numbers say

**Resolved share** (the go/no-go figure for widening beyond the chapter, baseline §3): of
the **36 wrong options** in the 12 MCQs, **11 (31%)** resolve to a faculty-approved
misconception, 7 (19%) to an execution slip, and 18 (50%) are unmapped and get the concept
fallback card. One keyed MCQ (`JEE_APR26_6S2_Q011`) is left out of v1: its match was never
approved.

## After the demo

Reset again (step 1) so the next run starts the same way. Decisions from earlier runs stay in
the audit trail and the stats.
