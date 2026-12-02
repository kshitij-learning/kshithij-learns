# B43 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.22. Brick definition: §13 ("tutor panel"), §15.5, Milestone 3.

**Exit criterion:** a Playwright run, with stream handling and the error and limit states tested.

**Result: met.** `demo.txt` runs this branch's whole stack on this machine and signs in through dev Identity Platform with the test number:
- Postgres with fixture v2;
- the API;
- the chat service, on the fake model with a cap of 3 messages a day;
- the web app.

Playwright passed all three tests:
1. **Signed out:** a visitor is sent to sign in.
2. **The student loop:** as in B42.
3. **The tutor:**
   - **Ask:** open the panel from the "Ask the tutor" button and ask "Why was my last answer wrong?". The reply streams after the tool step; the answer cites the student's answer, shown as a **"Your answer" chip** linking to the report card.
   - **Follow-up:** a second question in the same conversation.
   - **Reload:** the conversation comes back.
   - **Limit:** two more messages, and the fourth of the day ends in the server's fixed "today's limit" reply.

**Afterwards, in the database:** 3 tutor replies answered and 1 at the limit, with 3 tool steps (`get_my_recent_reports`).

**Screenshots:** `screens/10-tutor-answer.png`, `11-tutor-restored.png` and `12-tutor-limit.png`. Screenshots 01–09 are the student loop.

**The live model** is checked by the CI `e2e` job against dev after every deploy (decision 4). The first run comes with this merge.

**Web:** 107 Vitest tests (21 new) at 98% coverage. ESLint shows no warnings; tsc and the generated-client check are clean.

**Python:** the full suite passes. The changes are the fake model's canned turn (tested) and one stream header.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| Panel | `web/src/components/tutor/TutorPanel.tsx`, `TutorContext.tsx` | **Layout:** a side panel on desktop, a full sheet on a phone, with an accessible log (`aria-live`).<br>**While waiting:** progress lines as tools run ("Opening your report card…").<br>**The reply:** the answer in its pieces with KaTeX maths, then source chips.<br>**Composer:** limited to 1000 characters; Enter sends, Shift+Enter adds a line; disabled while waiting or offline.<br>**Controls:** "New conversation" and Close |
| Entry points | `components/student/StudentShell.tsx`, `app/app/report/[answerId]/page.tsx` | **Button:** "Ask the tutor" on every `/app` screen, where the chat service is configured.<br>**Report card:** for a wrong answer, "Ask the tutor about this", which suggests "Why was my answer N wrong?" |
| Stream client | `web/src/lib/tutor.ts` | **Reading:** SSE over a fetch POST; events split across chunks are joined, and malformed ones skipped.<br>**Closing:** cancels when the panel closes.<br>**No resending:** a message is never sent twice.<br>**Messages:** plain words for busy, offline, a dropped stream, a lapsed sign-in, and the tutor being unavailable |
| Citation chips | `web/src/lib/tutor.ts` | `answer:` → "Your answer" (the report card); `gap:` → "Your gaps" (Progress); `concept:` → "About this concept" (practice); `card:`, `misconception:` and `probe:` → labels only. One chip per page |
| History | `TutorPanel.tsx` | The conversation id is kept in session storage per student. Reopening or reloading reads it back from `GET /v1/tutor/conversations/{id}` |
| Proxy | `web/src/lib/config.ts`, `app/api/v1/[...path]/route.ts`, `lib/proxy.ts` | **Routing:** `/api/v1/tutor/*` goes to `KSHITIJ_CHAT_URL`, everything else to the API.<br>**Headers:** `Cache-Control` passes through.<br>**Visibility:** the tutor shows only where the chat URL is set |
| Unbuffered stream | `src/kshitij/tutor/api.py` | The stream says `Cache-Control: no-cache, no-transform`, so the web server's compression passes it through as it comes |
| Fake model | `src/kshitij/llm/fake.py` | The canned turn now looks up the student's recent answers and cites the first, or says `[[none]]`. Local development and the demo play the whole loop without a cloud account |
| Infrastructure | `infra/dev/web.tf` | `KSHITIJ_CHAT_URL` on `kshitij-web`. *Applied*: the current web image ignores it until this merge's image arrives |
| E2E | `web/e2e/sign-in.spec.ts`, `evidence/B43/` | **The tutor test:** passes on the fake model locally and the live model in CI. It requires an error-free finish, and a visible chip when there are sources. The limit step runs only locally (`KSHITIJ_E2E_TUTOR_LIMIT`) |

## Tests

- **Stream parsing:**
  - **Chunks:** an event split across chunks waits for the rest; order is kept.
  - **Bad input:** CRLF is accepted; malformed and empty events are skipped.
- **Send:**
  - **Request:** posts the message, the token and the conversation id, and streams the events as they arrive.
  - **Refusals:** a refusal raises its code, with **exactly one request** (no resend).
  - **Connection:** offline is named; a cancel is silent; a broken stream and a non-JSON failure are named.
- **Chips:** every citation kind's label and link, with one chip per page.
- **Messages:** busy, sign-in, unavailable and the default.
- **Panel:**
  - **A full reply:** progress, then the streamed answer with KaTeX, then a "Your answer" chip to `/app/report/7`; the conversation id is saved.
  - **Caps and refusals:** a limit reply carries its outcome, and a 409 shows "Wait for the tutor's reply" without resending.
  - **Failures:** a stream that ended without a reply, and a server error event.
  - **History:** restored from the session, with chips; "New conversation" clears it; Close; a suggested question fills the box.
  - **Input:** offline disables the composer; Enter sends, Shift+Enter doesn't.
- **Shell:** the button opens the panel and hides itself while it is open.
- **Proxy:** tutor paths go to the chat service when it is set and to the API otherwise; the tutor shows only with a chat URL.
- **Fake model:** looks up recent answers, cites the first id, or says `[[none]]` when there is nothing.
- **End to end:** the tutor test above, on the whole stack.

## Found and fixed while building

1. **The limit message showed twice:** the server's fixed reply, then a note of mine saying the same. The notes are gone; caps and guards speak through the server's fixed replies, and the turn carries its outcome for styling.
2. **Compression could hold back the stream:** Next.js compresses responses by default, and that can buffer a stream. The tutor's stream is now marked `no-transform`, which compressors pass through unbuffered.

## What was not built, and why

- **Demo accounts and seeded history for the tutor to talk about:** B45.
- **Voice and images:** after the MVP.
- **Tutor dashboards and alerts:** B51.
- **Consent:** D8.
- **A clickable link in the fallback reply:** the server's fallback text names the report card's path as plain text. The "Your answer" chips cover linking for answered replies.

## Deviations from the baseline

None beyond v0.22.

## Dependencies added

None.

## After merge (dev)

The CI deploy ships the new API, chat and web images.

**The `e2e` job** then signs in to the deployed app and plays the student loop, then the tutor test on the **live** model (about $0.002). The live model may answer or decline; the test requires the stream to finish without an error, and checks the chips when there are sources. I report the result.

**Trying it yourself:** sign in on the dev URL with the test number, open "Ask the tutor", and ask about one of your answers.

## Open questions

None.

## If it fails, check

**No "Ask the tutor" button:** `KSHITIJ_CHAT_URL` is unset on `kshitij-web`.

**"The tutor isn't available right now":** the proxy got 404 or 503.
- **Chat service:** `kshitij-chat` must be up with `KSHITIJ_TUTOR_ENABLED=true`.
- **Readiness:** its `/readyz` must report the current schema.

**The reply appears all at once instead of in pieces:** something between the browser and the chat service is buffering. The response must carry `Cache-Control: no-cache, no-transform`.

**"Wait for the tutor's reply":** the previous message is still in flight (one request per student).

**Replies end in the fixed decline or limit:** see the B32 review's checks (grounding reasons in the span and the log; the daily cap).

## The decision I need from you

Approve B43 by merging the PR once CI passes. Merging also runs the first live tutor check in the browser against dev.

Next is **B45, demo seed**: demo accounts for each role, seeded history and the scripted Demo 1 walkthrough. That's the last brick of Milestone 3.
