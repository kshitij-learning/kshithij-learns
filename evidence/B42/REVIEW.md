# B42 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.19. Brick definition: §3, §13, §15.5, Milestone 2.
Exit criterion: **a Playwright run of the full loop on fixture content**, with card rendering, the probe flow, and offline and error states tested.

**Result: met.** `demo.txt` runs the whole student stack from this branch on this machine: Postgres with the fixture, the API and the web app. Sign-in goes through dev Identity Platform with the test number (decision 2). Playwright played the loop in one session; the screenshots are in `screens/`:

1. **Topics** (`01`): Mathematics, then Functions, then Domain of a function, 10 questions each, under the fixture banner.
2. **A wrong answer** (`02`) gives a **misconception card**: what you calculated, why it felt right, the belief, the fix and a prerequisite hint, all with KaTeX maths. **"Why am I seeing this"** opens its provenance: the content version, the misconception, and who checked it and when.
3. **Its probe** (`03`) is answered wrong, and the gap moves on screen: "Domain of a function: 67% → 75%, gap confirmed".
4. **A right answer** (`04`) shows "Correct", the key, and no card.
5. **A numeric answer** (`05`) of `0` gets the numeric concept-fallback card.
6. **Progress** (`06`) shows the gap meter, how many answers stand behind it, and the latest evidence in words.
7. **A five-question chapter test** (`07`, `08`): no marks while it is open, then the score and every card once finished.
8. **A report reopened** (`09`) from the finished test at `/app/report/{id}`.
9. **Studio and sign-out:** the Studio is refused to a student, and sign-out works.

**Afterwards, in the database** (from `demo.txt`): 14 answers (3 wrong, 5 in the chapter test, whose questions are drawn at random), 1 probe answer, the gap row for Domain of a function, and 1 finished chapter test. That is exactly what the run did.

**Web:**
- **Tests:** 86 Vitest tests (40 new) at 98.6% line coverage.
- **Static checks:** ESLint shows no warnings, and tsc is clean.
- **Generated client:** current.
- **Audit:** no production vulnerabilities.

**Python:** 601 tests (4 new) at 98.9%. ruff and mypy --strict are clean.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| Topics API | `src/kshitij/practice/topics.py`, `content.py` | `GET /v1/topics`: subjects, chapters and topics with covered questions in the pinned version. Each count includes everything below the topic, in tree order. Students only. The covered set is loaded once per version into the content cache |
| Topics screen | `web/src/app/app/page.tsx` | A tree with counts. **Practise** on any topic; **Chapter test** on chapters, with a size of 5, 10 or 20 |
| Player | `app/app/practice/[concept]`, `components/student/AnswerBox.tsx`, `QuestionView.tsx` | **Multiple choice:** options as an accessible radio group.<br>**Numeric:** a number field checked against the API's own format.<br>**Submit:** one Idempotency-Key per attempt.<br>**Next question:** served by `/v1/practice/next`, unseen questions first |
| Report card | `components/student/ReportCard.tsx` | **Right answer:** "Correct" and the key.<br>**Wrong answer:** the card by type: misconception (four fields and hints), execution slip (the pattern, what happened, the correct step), or concept fallback (the solution path, common mistakes and hints).<br>**Open test:** "saved, marks when you finish" |
| Probe | `components/student/ProbePanel.tsx` | The card's probe: pick an option, then Check. It shows right or wrong with the key, and each concept's gap before and after. It locks after one answer, and a second try reads "already answered" |
| Why am I seeing this | `components/student/WhyPanel.tsx` | Provenance on every card: content version (flagged as practice fixture), misconception, template, and who checked it and when |
| Progress | `app/app/progress`, `components/student/GapList.tsx` | One meter per concept for the gap probability, the confirmed flag, "from N answers", and the latest three pieces of evidence in words |
| Chapter test | `app/app/test/[testId]` | Questions in order, with no marks. A reload resumes at the first unanswered question. **Finish** early or after the last question; then the score and every answer's card, each with a link to its report |
| Report by id | `app/app/report/[answerId]` | `/v1/reports/{id}` read back, with its probe if it has one |
| States | `lib/errors.ts`, `lib/online.ts`, `components/student/States.tsx` | **Failures:** one `ApiFailure` type, and a plain message for each API code (`no_content`, `no_questions`, `already_answered`, `test_finished`, `test_not_finished`, `invalid_answer`, `not_in_test`, `idempotency_conflict`, `no_student_profile`), 401, 403, 5xx and offline.<br>**Offline:** a banner, and Submit disabled.<br>**Dropped connection:** retried up to three times with the same key.<br>**Loading:** skeletons |
| Shell | `components/student/StudentShell.tsx`, `app/app/layout.tsx` | Every `/app` screen is guarded by the student role, with Topics and Progress navigation, the offline banner, and the fixture banner taken from `/v1/topics` |
| CI e2e | `.github/workflows/ci.yml` (`e2e`), `infra/dev/web.tf` | **When:** after each deploy from `main`.<br>**What:** Playwright signs in with the test number and plays the loop against the deployed dev app. The code is masked in logs.<br>**Access:** the deployer may read the one secret `kshitij-dev-test-phone` (applied) |
| Test data | `web/src/test/fixture-cards.json` | One card of each type, generated from the B29 fixture, so the component tests render real content |

## Tests

- **Card rendering:**
  - **Misconception:** all four fields, the hint, the maths, the provenance and the misconception id.
  - **Slip:** shown as a slip, not a gap.
  - **Fallbacks:** both kinds, unmapped option and numeric, with the solution path and common mistakes.
  - **Other answers:** a right answer shows the key and no card; an open-test answer withholds marks.
- **Answering:**
  - **Request:** the choice and an Idempotency-Key are sent, and the marked answer is handed back.
  - **Dropped connection:** retried with **the same key**, so it is recorded once.
  - **Refusal:** a refusal is explained.
  - **Offline:** Submit is disabled.
- **Probe flow:** a wrong probe shows the gap moving and locks; a right probe is read as "probably a slip"; a second answer gets 409 and is explained.
- **Input:** only the question's own options, or a number in the API's format (`1e5`, `five` and seven decimals are refused). The radio choice and number entry work, and a bad number is flagged.
- **Errors and retry:** every API code's message, plus 401, 403, 5xx, unknown and non-API errors. `unwrap` handles success, a coded refusal, a bodiless failure and a thrown fetch. A retry happens only on a network failure, and gives up after three.
- **Online:** follows the browser's online and offline events; the banner appears only offline.
- **Progress:** the meter value, the confirmed flag, the evidence in words, slips described without a move, and the empty state.
- **Shell:** the navigation marks the current page, and the fixture banner comes from `/v1/topics`.
- **Topics API:**
  - **Tree:** counts roll up, empty nodes drop, siblings sort by name, and a bad self-parent never loops.
  - **Fixture:** a student sees Mathematics, Functions and Domain with 10 each.
  - **Coverage:** a version missing one card for FIX_Q01 counts 9.
  - **Access:** faculty and no-profile get 403, no token 401, no pinned version 503.
- **End to end:** the loop above, in a browser.

## Found and fixed while building

1. **The local run needs this branch's API, not dev's:** `/v1/topics` reaches dev only with this merge. The demo runs Postgres, the API and the web app from the branch. Sign-in still uses dev Identity Platform, and the API verifies those tokens as dev does.
2. **The test account keeps history in dev:** practice serves unseen or oldest questions first, so the loop test reads each served question's id and answers it on purpose instead of assuming an order.
3. **The Identity Platform plan showed drift** on an email sign-in block that Google stores as "off". It is now stated explicitly in Terraform, so plans show no change.

## What was not built, and why

- **Diagrams:** the fixture has none. They arrive with real content (B12), and a card renders without one if it fails to load (§7).
- **The tutor panel:** B43.
- **Demo accounts per role and seeded history:** B45.
- **Mastery tiers, "ready to advance" and `/v1/me/progress`:** a pedagogy decision (v0.17). Progress shows the gap profile.
- **Consent, the age gate and real phone sign-in:** D8.

## Deviations from the baseline

- **§12 gains `GET /v1/topics`** (v0.19).
- **The exit runs the branch's stack locally, not deployed dev** (decision 2), because the new endpoint reaches dev only on merge. From then on, CI plays the same loop against dev after every deploy.

## Dependencies added

None. The screens use the B40 dependencies.

## After merge (dev)

The deploy ships the API (with `/v1/topics`) and the web app. The new `e2e` job then plays the loop against dev as the test account, and its result is the live check. You can also play it yourself on the dev URL with the test number, as you did for B40.

## Open questions

None.

## If it fails, check

- **The topics list is empty:** `GET /v1/topics` lists only covered questions in the pinned version. Check `KSHITIJ_CONTENT_VERSION` and the cards for that version.
- **Submit stays disabled:** the browser is offline, no option is chosen, or the number doesn't match the API's format (digits, an optional `-`, up to six decimals).
- **"already answered" on a probe:** each wrong answer's probe takes one answer.
- **The chapter test shows no marks:** they appear only once the test is finished.
- **The CI `e2e` job fails at sign-in:** the deployer must be able to read `kshitij-dev-test-phone`, and the test number must still be listed in Identity Platform.
- **The CI `e2e` job fails mid-loop:** its screenshots are in the job's `web/test-results`. Compare them with `screens/` here.

## The decision I need from you

Approve B42 by merging the PR once CI passes. Merging also runs the first live `e2e` job against dev.

With B42, **Milestone 2 (student loop on fixture content) is complete.** Next is **Milestone 3: B32, the tutor agent**, which makes the first LLM calls at runtime. Its brief comes first.
