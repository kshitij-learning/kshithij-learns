# B11 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.26. Brick definition: §15.5 (B11), §11, §12, Milestone 4.

**Exit criterion:** reproduces doc 05 §8's results on the five real PDFs: 75 = 60 + 15, four option ids per MCQ, numbers contiguous; a duplicate file and a duplicate session are rejected. Doc 05 isn't in this folder, so the check is against the numbers the exit names.

**Result: met.** `demo.txt` runs the built image locally on the five April 2026 PDFs in `sources/nta/` (not committed):

| Paper | Pages | After parse and validate |
|---|---|---|
| `JEE_APR26_4S2` (4 Apr, shift 2) | 30 | **valid**: 75; Mathematics, Physics, Chemistry 20 MCQ + 5 numeric each |
| `JEE_APR26_5S1` | 30 | **valid**, the same split |
| `JEE_APR26_5S2` | 30 | **valid**, the same split |
| `JEE_APR26_6S1` | 28 | **valid**, the same split |
| `JEE_APR26_6S2` | 31 | **valid**, the same split |

- **Ids:** 375 questions with 375 distinct NTA question ids; 1,200 option ids (four per MCQ), all distinct.
- **Refused:**
  - the same file renamed (409 `duplicate_file`, naming `JEE_APR26_5S1`);
  - the same shift as a different file, i.e. the PDF re-saved (409 `duplicate_session`);
  - the 2023 paper (422 `unsupported_layout`, saying why);
  - a file that isn't a PDF (415 `not_pdf`);
  - faculty uploading (403).
- **Re-parse:** a second parse replaces the layout (still 75 questions).
- **Stored:** five objects, one per file, named by hash.
- **No model calls:** 0 ledger rows.

**Offline:**
- **Python:** 699 tests pass (26 new in `tests/papers`, plus updated pins). ruff and mypy --strict are clean.
- **pdftotext tests:** 8 tests need `pdftotext`, so they skip on the Mac. They ran in a bookworm container with the image's poppler 22.12: 24 of 24 layout and store tests pass, including **the five real PDFs read through pdftotext matching their committed text layers**. CI installs poppler, so they run there too.
- **Web:** the generated client is updated (additive only); tsc is clean.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **Layout parser** | `src/kshitij/papers/layout.py` | **Ported from:** the reference `nta_layout.py`, typed.<br>**`extract`:** `pdftotext -layout`, split into pages; refuses a non-PDF and an unreadable PDF.<br>**`header`:** reads page 1's "Question Paper Name" for the exam, date and shift → paper id `JEE_APR26_4S2` and session `2026-04-04 Shift 2`; refuses anything that isn't B.E./B.Tech or has no date and shift.<br>**`parse`:** the reference loop (section heading → subject and section; question line; option ids under an MCQ).<br>**`check`:** the structure validation, with a named issue per problem. |
| **Storage** | `papers/store.py` | **Cloud Storage** (`kshitij-dev-papers`) when `KSHITIJ_PAPERS_BUCKET` is set; otherwise a local folder.<br>**Objects:** named `papers/<sha256>.pdf` and written once (`if_generation_match=0`).<br>**Reads:** only from its own bucket or folder. |
| **Intake** | `papers/intake.py` | **upload:** refuses the same hash; reads the header; refuses the same shift or paper id; stores the file, then inserts the paper.<br>**parse:** locks the paper, replaces its layout rows, state → `parsed`.<br>**validate:** checks the stored rows, state → `valid` or `invalid` with issues.<br>**Off the event loop:** the PDF reader runs in a thread.<br>**Tracing:** spans `papers.upload`, `papers.parse` and `papers.validate`. |
| **API** | `papers/api.py`, `main.py` | **Routes:** `POST /v1/papers` (raw `application/pdf` body, ≤ 25 MB, `?filename=`, Idempotency-Key), `GET /v1/papers` (cursor), `GET /v1/papers/{id}` (paper and layout), `POST …/parse` and `POST …/validate`.<br>**Roles:** ops and admin write; faculty read.<br>**No new dependency:** a raw body avoids adding `python-multipart`. |
| **Migration 0018** | `db/sql/0018_papers.sql` | **On `papers`:** state, issues, storage URI, file name, size, pages, paper name, uploader, timestamps.<br>**New tables:** `paper_questions` and `paper_question_options`, keyed by read order, so a malformed layout is stored and named rather than refused by a key.<br>**Grants:** none to `student_api_role`. |
| **Settings** | `kernel/config.py` | `KSHITIJ_PAPERS_BUCKET` and `KSHITIJ_PAPERS_DIR`. Staging and prod refuse to start without a bucket. |
| **Image and CI** | `Dockerfile`, `ci.yml` | `poppler-utils` in the runtime image (bookworm, 22.12) and on the CI runner. |
| **Terraform** | `infra/dev/papers.tf`, `run.tf`, `variables.tf` | **Bucket:** private, Mumbai, Standard, uniform access, public access prevented.<br>**Access:** the runtime identity gets `roles/storage.objectUser` on that bucket only.<br>**Services:** `KSHITIJ_PAPERS_BUCKET` is set on all three. |
| **Fixtures** | `tests/papers/fixtures/*.txt`, `pdfgen.py` | **The text layers:** of the five 2026 papers and one 2023 paper, about 27 KB each. That's metadata only: no question text (the questions are images) and no answers.<br>**`pdfgen`:** writes a text layer back into a PDF, so CI tests the real `pdftotext` without a committed NTA PDF. |

## Tests

- **Layout (unit, committed text layers):**
  - **Each 2026 paper:** the header gives its id and session, and the page count is right. 75 questions, numbered 1–75. Per subject, 20 MCQ in Section A then 5 numeric in Section B. Four option ids per MCQ and none per numeric question. No issues.
  - **Question 1 of 4 Apr shift 2:** checked field by field.
  - **The 2023 layout:** refused, with the reason. The parser reports `count`, `numbering` and `duplicate_question_id`, which is what the reference parser reported for it.
  - **Header refusals:** no paper name; not B.Tech. Other dates are read (`1st February 2027 Shift-1`).
  - **Every structure check fires on a broken layout:** `count`, `numbering`, `duplicate_question_id`, `duplicate_option_id`, `options`, `section`, `section_type`, `subject_split`.
- **pdftotext (CI and container):**
  - A PDF written from a text layer reads back to the same layout.
  - A broken PDF is `unreadable_pdf`.
  - **The real PDFs** match their text layers (run locally, from `sources/nta`).
- **Storage:** local and Cloud Storage (fake client) write once and read back; reads outside the folder or bucket are refused.
- **API (integration, real database):**
  - **The exit:** five upload, parse and validate. Rows: 375 questions and 1,200 options. Files stored by hash.
  - **Duplicates:** a duplicate file and a duplicate shift are refused, and only one row is kept.
  - **The 2023 paper:** refused, with nothing stored.
  - **An invalid paper:** validate before parse is 409. A broken stored layout is `invalid` with `options` named. A re-parse resets it, and validate is `valid` again.
  - **Roles:** faculty can't upload or parse (403) but can read; no token is 401; unknown ids are 404; a missing or path-like file name is 422.
  - **Media:** a wrong content type and a non-PDF are 415; an empty body is 422; an oversized body is 413.
  - **Idempotency-Key:** a replay returns the same paper; another body under the same key is a 409.
  - **Grants:** the student role can't read the three tables; the studio role can write them.
  - **The real pdftotext through the API** (CI).
- **Settings:** staging needs `KSHITIJ_PAPERS_BUCKET`.

## Found and fixed while building

1. **The papers were in `sources/cbse/`.** They're NTA question papers, not the CBSE syllabus. Moved to `sources/nta/` on your OK; `sources/` is now git-ignored.
2. **The demo printer broke on the Mac's Python 3.9** (nested quotes in f-strings need 3.12). Moved it to `show.py`, written for 3.9.

## What was not built, and why

- **Transcription:** B12.
- **Answer keys:** B13, which needs D7.
- **The 2023 two-language layout:** each question is printed twice, in two languages, and the paper names no date or shift on page 1. Whether to read those papers is a B16 decision.
- **A screen for papers:** the Ops Console (B44).
- **Intake as B07 pipeline steps:** see the deviation below.

## Deviations from the baseline

**One, recorded in v0.26 and worth your attention.** The brief said parse and validate would also run as B07 pipeline steps. They don't yet.

- **Why:** the B07 engine runs steps per manifest node of a locked subject, and a paper is neither, so wiring it in would mean changing the engine.
- **Now:** intake runs through the API.
- **Next:** B12 (transcription, which is model work on the `transcription` queue) decides how intake is queued.
- **If you want it in B11:** say so, and I'll add a paper scope to the engine before merging.

## Dependencies added

- **Python:** none.
- **System:** `poppler-utils` (GPL-2.0, run as a separate program, not linked), in the image and on the CI runner.

## After merge (dev)

**The order matters**, because Settings refuses unknown `KSHITIJ_*` variables. A service started from the current image with `KSHITIJ_PAPERS_BUCKET` set would refuse to start.

1. **Merge:** the CI deploy runs migration 0018 and ships the new image. Until step 2, dev keeps papers in the instance's temp folder.
2. **Then apply the Terraform**, as your gcloud account, with your OK. The plan is reviewed: **2 to add, 5 to change, 0 to destroy**:
   - the bucket `kshitij-dev-papers` and its access grant;
   - `KSHITIJ_PAPERS_BUCKET` on the api, worker and chat services;
   - the usual harmless dashboard drift.
3. **Check:** `/readyz` reports schema 0018.
4. **No papers are uploaded to dev** unless you ask. Uploading the five would store about 12 MB, which costs under $0.01 a month.

## Open questions

None, apart from the deviation above.

## If it fails, check

**An upload returns 422 `unsupported_layout`:** page 1's "Question Paper Name" must name B.E./B.Tech with a date and shift, for example "B Tech 4th Apr 2026 Shift 2".

**An upload returns 409:** the response names the paper that already holds this file or shift.

**A paper is `invalid`:** `GET /v1/papers/{id}` lists each issue with its code. The layout shows what was read, page by page.

**`unreadable_pdf` in dev:** the image is missing `pdftotext`. Check that the deployed image is from this build.

**Uploads fail with 403 from Cloud Storage:** the Terraform step hasn't been applied, or the runtime identity lacks `roles/storage.objectUser` on the bucket.

## The decision I need from you

Approve B11 by merging the PR once CI passes, and tell me whether the pipeline-step deviation is fine to leave to B12.
