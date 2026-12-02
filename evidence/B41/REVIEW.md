# B41 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.24. Brick definition: §13 (Studio row), §15.5, Milestone 4.

**Exit criterion:** faculty review staged items in the Studio.

**Tests must cover:**
- review actions;
- the keyboard flow;
- rolling back an optimistic update.

**Result: met.** `demo.txt` runs this branch's whole stack on this machine: Postgres with fixture v2, the API, the chat service on the fake model, and the web app. Sign-in goes through dev Identity Platform with the demo accounts' test numbers.

1. **Seed:** stages the **eight demo drafts**. A second seed stages none.
2. **The student loop and tutor tests** from B42 and B43 pass.
3. **Demo 1 plays end to end** (37 seconds, recorded as `demo1-local.webm`). After the student part, the demo admin, who holds the faculty role, works in the Studio:
   - **The queue:** the eight pending drafts (`screens/13-studio-queue.png`).
   - **A refusal:** on the flagged draft FIX_Q08:B, the source sits beside the draft with the option under review marked. Pressing `a` is refused ("why_held: a non-empty string is required"), and the screen rolls back to pending (`14-studio-refused.png`).
   - **An edit:** `e`, add the missing why_held, **Save and approve** → "Edited and approved" (`15-studio-edited.png`).
   - **A rejection:** `n` to the next pending draft, `r`, code *Duplicate* with a reason → "Rejected".
   - **A bulk approval:** `u` back to the queue, then `x` `j` `x` and **Approve selected** → "2 decided" (`16-studio-bulk.png`).
   - **The stats** count the decisions (`17-studio-stats.png`). **The manifest** says it waits for B10. `/ops` is the B44 placeholder.
4. **In the database afterwards:**
   - **Drafts:** 2 approved, 1 edited, 1 rejected, 4 pending.
   - **Audit:** 4 rows (approve, approve, edit, and reject with the code `duplicate`).
5. **Reset:**
   - **Students:** Asha is back to 13 answers, 53%, confirmed.
   - **Drafts:** the four decided drafts are **staged again**, so all 8 are pending, while their decisions stay in the audit trail.

**Offline:**
- **Python:** 655 tests at 99% coverage. ruff and mypy --strict are clean.
- **Web:** 149 Vitest tests (42 new). ESLint shows no warnings; tsc and the generated-client check are clean.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **Review queue** `/studio` | `web/src/components/studio/QueueView.tsx` | **Ordering:** oldest first.<br>**Filters:** status, kind, subject, layer and concept (the topic filter), kept in the URL.<br>**Each row:** the draft's statement in KaTeX, and its flags.<br>**Keyboard:** `j`/`k` move, `x` selects, Enter opens.<br>**Bulk:** approve or reject the selected items. The result reports each refusal, for example a stale version. |
| **Record view** `/studio/items/[id]` | `RecordView.tsx`, `SourcePanel.tsx` | **Source beside draft:** text, an https page image, or a question's options with the one under review marked.<br>**Also shown:** the producer's flags, the approved version of an edit, and the history (who, which version, the code and reason, the number of changes).<br>**Keys:** `a`, `e`, `r`, `n` (next pending item), `u` (queue), Esc. |
| **Optimistic actions** | `components/studio/hooks.ts` | **Feedback:** approve, edit and reject show at once.<br>**Refusal:** the screen rolls back, with the server's own reason (which validator failed, or which version the item is at now).<br>**Safety:** each action sends the item's version and an Idempotency-Key. |
| **Edit form** | `EditForm.tsx`, `lib/studio.ts` | **Fields:** one per draft key, as text with a live maths preview, a number, true/false, or JSON for lists and objects.<br>**Raw JSON:** a fallback editor for the whole draft.<br>**Guards:** "Save and approve" stays off until something changes, and names a field that is not a number or not JSON. |
| **Manifest board** `/studio/manifest` | `ManifestBoard.tsx` | **Grid:** concept × layer status, with each subject's lock.<br>**Access:** read-only.<br>**In dev:** says it is empty until the concept graph (B10) fills it. |
| **Stats** `/studio/stats` | `StatsView.tsx` | **The queue now:** per kind, subject and layer, with waiting counts, ages, rates and reject codes.<br>**Reviewers:** throughput over 30 days. |
| **Frame and access** | `StudioShell.tsx`, `lib/guard.ts`, `Shell.tsx` | **Layout:** a wide layout with the Studio nav, and `?` for the shortcut list.<br>**Ops:** may open the Studio (read-only, with a note) but still start in `/ops`.<br>**Students:** sent to their own area. |
| **Bulk endpoint** | `review/api.py` | **Route:** `POST /v1/review/items/bulk`, approve or reject, 1–50 items, faculty only.<br>**Per item:** each item is its own action (version check, audit row, decision), and results come back per item.<br>**Rejections:** need a code and a reason.<br>**Refused:** a duplicate id, and edit as an action. |
| **Manifest layer states** | `orchestrator/api.py`, `manifest.py` | `GET /v1/manifest?layers=true` adds each node's layer → state map in one query. The default response is unchanged apart from a `layers: null` field. |
| **Demo drafts** | `demo/review.py`, `demo/api.py`, `demo/seed.py`, `main.py` | **The kind:** `demo_review`, registered only in dev and staging.<br>**The drafts:** eight, each a fixture v2 wrong option beside the misconception it is matched to. FIX_Q08:B is staged with an empty `why_held` and a flag.<br>**Seeding:** seed and reset stage every draft with no pending item and report `review_items_staged`. The CLI does the same. |
| **Demo 1** | `docs/DEMO1.md`, `web/e2e/demo1.spec.ts` | Steps 12–17: the faculty part described above, with screenshots for the evidence |

## Tests

- **Review actions:**
  - **API:** bulk approve decides two items and reports a stale version for the third. A replay decides nothing again. There is exactly one audit row and one decision per item.
  - **Bulk reject:** carries its code and reason to every item.
  - **Refusals:** no reason, a duplicate id, 51 items, none, edit, an unknown item, ops, admin.
  - **Web:** approve, edit (fields and raw JSON) and reject send the right body, version and Idempotency-Key. Bulk sends one request and shows the per-item result.
- **Keyboard flow:**
  - **Queue:** `j`/`k`/`x`/Enter.
  - **Item:** `a`/`e`/`r`/`n`/`u`/Esc, and `?` help.
  - **Off while typing:** shortcuts are ignored in inputs, with modifier keys, and for Enter on a focused button.
- **Optimistic rollback:** an approval shows "Approved… saving" at once. When the server refuses with 422, the item is pending again, with "Not saved: why_held: …".
- **Access:** ops and admin read but get 403 on bulk. In the web app, ops see no actions, no selection and a read-only note.
- **Demo drafts:**
  - **Seeding:** stages 8, then 0. As the demo admin, approving the flagged draft is refused; editing it succeeds.
  - **Reset:** stages 2 again, keeps the decisions, and leaves 8 pending.
  - **Validator:** checked on its own.
  - **Prod:** registers no `demo_review` kind; dev does.
- **Manifest:** without `layers`, each node's `layers` is null. With it, each node's states are returned, and subject-scope rows are left out.
- **Rendering:** text, image, options, none and unknown sources. A non-https image URL is shown as data, never loaded. Stats formatting, layer columns, and the empty and error states.
- **End to end:** Demo 1 on the whole stack, above.

## Found and fixed while building

1. **Next.js's route announcer is an `alert` too:** the recorded demo's first run matched it instead of the refusal message. The test now finds the alert that says "Not saved".
2. **Going back to the queue could offer a draft just decided:** the first full evidence run failed here, with only one of two selections approved. The queue showed its cached list for a moment, with the just-edited draft still pending. A selection made then landed on it, and the refetch removed it.
   - **The fix:** a decision now updates the queue's cached list at the same moment as the item, and rolls back with it. The queue also shows only items whose state matches its filter.
   - **Tests:** a unit test checks both. The recorded demo now also checks that the decided draft is gone before selecting.
3. **Enter on a focused button:** it would have opened the queue's current item as well as pressing the button. Enter is now a shortcut only when no button or link has focus.

## What was not built, and why

- **The vocabulary lock screen:** comes with B22, which owns the vocabulary (§13 now says so).
- **Per-kind renderers and edit forms:** come with the kinds' own bricks. Graph nodes arrive at B10, transcriptions at B12, layers from B20.
- **Signed page-image URLs:** B11/B12 store the pages. The panel shows an https URL from `source_ref` today.
- **Paging past 200 items in the queue:** the queue says when there are more. With oldest-first order, deciding them brings the rest up.
- **Locking the manifest from the board:** it stays an admin API call (B07).

## Deviations from the baseline

None beyond v0.24.
- **`?layers=true` on `GET /v1/manifest`:** an additive query parameter, recorded in §12.
- **The concept filter:** this is §13's "topic" filter, matched on the concept id.

## Dependencies added

None.

## After merge (dev)

1. **Deploy:** the CI deploy ships the API and web images. No migration in this brick.
2. **Reset:** `gcloud run jobs execute kshitij-smoke --args=demo-reset --region asia-south1 --wait` stages the eight drafts in dev.
3. **Recording:** I record Demo 1 against dev again with its new faculty part, the same as after B45 (about $0.01 for the tutor steps). I add it to this evidence in a follow-up, then reset again.

**Trying it yourself:**
1. Run the reset in step 2.
2. Sign in on https://kshitij-web-548372255010.asia-south1.run.app as `demo-admin`. Its number and code are in `kshitij-dev-demo-accounts`.
3. Work the queue. Press `?` for the shortcuts.

## Open questions

None.

## If it fails, check

**The queue is empty in dev:** the drafts aren't staged. Run `demo-reset`.

**Approve is refused for every item:** the account lacks the `faculty` role. Admin alone may read, not act.

**"Not saved: … is at version N":** someone else decided or changed the item first. Reload it.

**A 403 on `/v1/review/items/bulk`:** as above, faculty only.

## The decision I need from you

Approve B41 by merging the PR once CI passes. I'll then reset dev, record Demo 1 with its faculty part live, and add the recording.

Next is **B18, the build loop** (Generate → Validate → Repair → escalate → human queue) on the fake model. It needs nothing from you. B11 onward needs the NTA papers.

## Demo 1, live in dev (after merge, 2 Dec 2026)

**Result: met in dev.** Demo 1, now with its faculty part, played end to end against dev and was recorded.

1. **Deploy:** the main run for `cfce7d3` passed every job, including the deploy and the live `e2e` job.
2. **Reset:** `demo-reset` seeded the demo accounts and staged the eight Studio drafts.
3. **Recording:** `demo1.spec.ts` passed in 45 seconds against `https://kshitij-web-548372255010.asia-south1.run.app`.
   - **Files:** the video is `demo1-dev.webm`, the log is `demo1-dev.txt`, and the Studio screens are in `screens-dev/`.
   - **The tutor:** the live model answered Asha's question and declined to solve a new problem.
   - **The Studio:**
     - Approving the flagged draft was refused, and the screen rolled back.
     - Faculty edited the draft, rejected one with *Duplicate*, and bulk-approved two.
     - The stats showed the decisions.
4. **Reset again:**
   - **Students:** Asha is back to her 13 seeded answers.
   - **Drafts:** the four decided drafts are staged again, so all 8 are pending.
   - **Audit trail:** the decisions stay.

**Found on the way:** the first live attempt failed before the Studio, in the student part. The practice page showed a second "Topics" link in its text, so the test's "click Topics" was ambiguous. That was a fragile locator from B45. Both e2e specs now click the links in the student nav only.
