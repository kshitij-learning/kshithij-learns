# Demo 2: the MVP demo on real content (about 15 minutes)

Baseline §3, Milestone 5; updated for v0.65 (25 Dec 2026). Everything runs on real JEE Main
April 2026 questions with faculty-approved cards. Two chapters are live:

- **Conic Sections** (`mat-conics-v4`): 16 questions, 13 multiple choice and 3 numeric. The
  walkthrough uses this one.
- **Sequence and Series** (`mat-seq_series-v2`): 10 questions, built entirely from the Studio.

The recorded script is `web/e2e/demo1.spec.ts` with `web/e2e/demo.ts`; it reads the release's
key sheet, `web/e2e/content/mat-conics-v4.json`. The recording is in `evidence/B25-demo2/`.

What the demo shows (baseline §3, "the MVP demo is passed when"):

| Criterion | Steps |
|---|---|
| A seeded student signs in, practises by topic and takes a chapter test | 1–4, 11 |
| A card for every wrong answer: misconception, concept fallback or execution slip, never nothing | 4, 10, 11 |
| A probe moves the gap profile | 6 |
| The tutor answers about the student's own cards | 7–9 |
| "Why am I seeing this?" | 5 |
| Faculty review and approve in the Studio | 13–17 |
| Every card's cost and decision chain through `/v1/cost` and `/v1/decisions` | 24 |
| A new paper and a new chapter reach students from the Studio (v0.54 to v0.59) | 19–21 |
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

3. In dev the tutor's server sleeps when nobody uses it, and its first answer then takes about
   10 seconds. Ask it any question as Asha a few minutes before you start, **then** do step 1.

4. Open https://kshitij-web-548372255010.asia-south1.run.app in a fresh browser window.

## The walkthrough

| # | Do | Say |
|---|---|---|
| 1 | Sign in as **Asha** (`demo-student-asha`'s number and code) | Students sign in by phone. This is a test number, so nothing is sent. |
| 2 | **Topics** | These are real JEE Main questions on Conic Sections, published only after faculty approved every card. Two chapters are live: Conic Sections, and Sequence and Series (scroll down). |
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
| 13 | Sign out; sign in as **demo admin** | Faculty land in the **Studio's review queue**. These eight drafts are drawn from the live release's misconception cards: a real wrong option beside the misconception it was matched to. |
| 14 | Open **JEE_APR26_6S1_Q003:B** (flagged); press **a** | The source question sits beside the draft, with the option under review marked. The draft has no *why_held*, so approving it as it stands is refused, with the reason. |
| 15 | Press **e**, write a *why_held*, **Save and approve** | An edit approves with the change; the audit keeps exactly what was changed. |
| 16 | Press **n**, then **r**: code *Duplicate*, a reason, **Reject** | Every rejection carries one of eight codes and a reason. |
| 17 | Press **u**; **x**, **j**, **x**; **Approve selected** | Keyboard-first and bulk actions. Press **?** for every shortcut. |
| 18 | **Stats** | Review decisions per kind and per reviewer. |
| 19 | **Papers**; upload a file that is not a question paper; then open a paper in the list | A new past paper starts here. A wrong file is refused and nothing is saved. A paper's page has its steps in order: layout check, answer key, transcription, concept mapping. |
| 20 | **Chapters** | Every chapter and how far it has got. Sequence and Series went from past questions to a live chapter on this screen, for $1.89 of model calls. |
| 21 | Open **Conic Sections**; beside `mat-conics-v2` press **Go live**, read the message, press **Cancel** | Approval publishes a release; only an admin makes it live. The screen says what students would get before anything changes, and an earlier release can be put back the same way. **Always cancel here, and never make `mat-conics-v3` live: three of its cards have garbled maths.** |
| 22 | **Ops Console** | Today's model spend against its cap, whether the models are answering, the review queue and what is live. |
| 23 | **Cost** | What each step was estimated to cost, and what it did cost. Some cost more than planned, such as the concept graph at about 4 times; reading a paper cost less. |
| 24 | **Decisions**; paste the card's record (below) and press **Explain** | Everything behind one report card: each approval, rejection and retry, who made it, and the cost of every model call: 62 decisions over 22 records, $0.74. |

**The record for step 24** is the card for question `JEE_APR26_6S1_Q012`, option B:

```
diagnostic_cards:10cceb04-5e7e-4ea2-a90d-890ca48c569c
```

Any other card's id is in the key sheet (`card_id`). The ids change with each release.

## If someone asks

- **Is it safe if Gemini goes down?** Practice and report cards keep working: they make no model
  calls. The tutor and content building stop until it is back. This is tested by breaking it (`docs/HARDENING.md`).
- **Can other AI assistants use it?** The API has a read-only MCP server (v0.62). It has not
  been tried with a real assistant yet, so do not demo it.
- **Are there alerts?** Yes, by email: slow or failing requests, a slow tutor, malformed model
  answers, a dependency down, spending, and drafts waiting for faculty (`docs/RUNBOOKS.md`).
- **Can real students use it?** Not yet. Consent, age checks and data deletion come first
  (`docs/HARDENING.md`, section 4).

## What the numbers say

**Resolved share** (the go/no-go figure for widening beyond the chapter, baseline §3): of
the **39 wrong options** in the 13 multiple-choice questions of `mat-conics-v4`, **11 (28%)**
resolve to a faculty-approved misconception, 9 (23%) to an execution slip, and 19 (49%) are
unmapped and get the concept fallback card.

## After the demo

Reset again (step 1) so the next run starts the same way. Decisions from earlier runs stay in
the audit trail and the stats.
