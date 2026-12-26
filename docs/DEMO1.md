# Demo 1: the student walkthrough and the Studio (about 13 minutes)

Baseline §3, Milestone 3. Everything runs on **fixture content**: ten hand-written questions
on Functions → Domain of a function, labelled as fixture on every screen. Real past-paper
content replaces it at B25 without any change to what is shown here.

> **Since v0.46 (13 Dec 2026) dev serves real content (Conic Sections, `mat-conics-v4` since v0.59, and
> Sequence and Series).** The
> steps below are unchanged, but the topic, Asha's confirmed gap and the flagged Studio draft
> are drawn from the live Conic Sections release (baseline v0.46): read *Domain of a function* as the
> Conic Sections concept the demo seed picks, and **FIX_Q08:B** as the last of the eight
> staged drafts. There is no fixture banner. The recorded script is `web/e2e/demo1.spec.ts`.
> **To give the demo, use [DEMO2.md](DEMO2.md)**, which is kept up to date (v0.65). This page is
> the Milestone 3 script on fixture content, kept as a record.

## Before you start

1. Reset the demo so every account is at its start state:

   ```bash
   gcloud run jobs execute kshitij-smoke --args=demo-reset --region asia-south1 --wait
   ```

2. Get the demo sign-ins (test numbers; no SMS is sent):

   ```bash
   gcloud secrets versions access latest --secret kshitij-dev-demo-accounts
   ```

3. Open https://kshitij-web-548372255010.asia-south1.run.app in a fresh browser window.

## The walkthrough

| # | Do | Say |
|---|---|---|
| 1 | Sign in as **Asha** (`demo-student-asha`'s number and code) | Students sign in by phone. This is a test number, so nothing is sent. |
| 2 | **Topics** | The yellow banner says this is practice content, not past papers. Topics come from the content that is published and fully covered. |
| 3 | **Progress** | Asha has practised a little. Her gap in *Domain of a function* is **confirmed**: two signs of it, not one. Each line says what moved it. |
| 4 | **Practise** *Domain of a function*; pick the option that treats a log base below 1 like one above 1 | Every wrong answer gets a card. This one names the belief behind the mistake, how to fix it, and what to revise first. |
| 5 | Open **Why am I seeing this?** | Every card shows where it came from and who checked it. |
| 6 | Answer the **quick check** | A 30-second probe separates a slip from a real gap. Watch the gap move. |
| 7 | **Ask the tutor**: "Why was my last answer wrong?" | The tutor explains Asha's own work only. It shows what it is looking at, then answers, citing her report card. |
| 8 | Click the **Your answer** chip | Every claim links back to its source. |
| 9 | Ask the tutor "Solve this for me: find the domain of sqrt(x - 3)" | It will not solve new problems: it explains the student's own work (D9). |
| 10 | **Topics → Chapter test** (5 questions), answer, **Finish** | No marks until the end; then the score and every card. |
| 11 | Sign out; sign in as the **fresh student** | A first visit: no history, nothing to show yet in Progress. |
| 12 | Sign out; sign in as **demo admin** | Faculty land in the **Studio's review queue**. These eight drafts match a wrong option to a misconception, the kind of record the pipeline stages for review. They are drafted from the fixture. |
| 13 | Open **FIX_Q08:B** (flagged); press **a** | The source sits beside the draft, with the option under review marked. The draft has no *why_held*, so approving it as it stands is refused, with the reason. Nothing is approved that fails its checks. |
| 14 | Press **e**, write a *why_held*, **Save and approve** | An edit approves with the change; the audit keeps exactly what was changed. |
| 15 | Press **n**, then **r**: code *Duplicate*, a reason, **Reject** | Every rejection carries one of eight codes and a reason, so the pipeline learns what went wrong. |
| 16 | Press **u** for the queue; **x**, **j**, **x**; **Approve selected** | Keyboard-first and bulk actions: review throughput sets the project's pace. Press **?** for every shortcut. |
| 17 | **Stats**, then **Manifest**, then `/ops` | Review stats per kind and per reviewer. The manifest board fills when the concept graph (B10) is approved. The Ops Console shows the model budget, connections, review queue and runs, with cost, decisions and runs in their own tabs (B44). |

## After the demo

Reset again (step 1) so the next run starts the same way.

The reset also puts every Studio draft back in the queue. Decisions from earlier runs stay in
the audit trail and the stats: the trail is never rewritten.
