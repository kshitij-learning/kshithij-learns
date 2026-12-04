# B12 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.28. Brick definition: §15.5 (B12), §11, §12, S6, D5, doc 05 (Paper Extraction) §3 S2–S3 and §6.

**Exit criterion (baseline B12 row):** a live run on 2 papers, with the **measured** tokens and cost per paper replacing the estimates in doc 05 §5.

**Result: the offline part is met. The live run has not been made**, because it waits for your OK (see "The decision I need from you"). Everything up to the model call was run for real on your 4 April Shift 2 PDF, in the built image: the text layer, the page cut, the page renders and the diagram crops.

`demo.txt` runs the built image locally, with the fake model:

| Step | What happened |
|---|---|
| Import from the store | 201 `JEE_APR26_4S2`, 30 pages. The same file again gives 200 and the same paper. |
| Transcribe before validation | 409 `not_valid` |
| Parse and validate | `valid`: 20 MCQ and 5 numeric questions per subject |
| Faculty try to transcribe | 403 |
| Transcribe | 3 subjects staged, one call each.<br>• **Mathematics:** pages 1–10<br>• **Physics:** pages 10–19<br>• **Chemistry:** pages 19–30<br>Each subject's last page is the page the next subject starts on. |
| Transcribe again | 3 skipped (`pending`); no calls |
| Page 17 for the Studio | PNG, 827×1170 |
| Mathematics item | **Flags:** Q7 `uncertain`, Q10 `diagram`, Q20 `diagram`.<br>**Answer-key joins:** Q1's NTA question id and its four option ids, A to D, are carried through for B13.<br>**Q21:** numeric, with no options. |
| Ops try to approve | 403: only faculty review |
| Faculty approve Physics | `approved` |
| Faculty edit with broken LaTeX | 422 `the LaTeX has an odd number of $ delimiters` |
| Faculty edit Mathematics Q1 | `edited` |
| Faculty reject Chemistry, then re-run it | `rejected`, then staged again |
| What the database holds | **Approved:** 50 questions, `approved`, 3 + 3 of them `needs_review`, 160 options.<br>**Assets:** 5 diagram crops with their boxes, and 50 page-image assets.<br>**Raw text:** 50 rows in `source.question_text_raw`.<br>**Model output:** 4 `source.transcriptions` rows.<br>**Pages:** 30 `paper_pages`, and 30 page PNGs plus 7 diagram crops in the store. |
| What a student can see | 0 questions. `source.*` is refused. |

**Offline checks:**
- **Python:** 770 tests pass, 28 of them new for B12. Coverage is 97.3% overall: `transcript.py` 100%, `transcriber.py` 99%, `approval.py` 93%. `pdf.py` shows 46% on the Mac, because poppler isn't installed there.
- **Poppler tests:** they ran in a Debian container with poppler and passed. CI installs poppler, so they run there too.
- **Lint and types:** ruff and mypy --strict are clean.
- **Web:** 151 tests pass, tsc and eslint are clean, and the generated client is regenerated and additive only.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **Gateway: documents and thinking** | `llm/types.py`, `gateway.py`, `vertex.py`, `build/contract.py`, `build/loop.py` | **Documents:** a `Call`, and a build-loop `Context`, can carry documents (bytes plus MIME type). They are sent ahead of the prompt as inline parts.<br>**Repair:** documents are resent on the repair call.<br>**Cache key:** includes each document's SHA-256, so other pages give another key. Calls without documents keep their old keys.<br>**Batch:** a batch line refuses documents rather than drop them silently.<br>**Thinking level:** a call or a contract can set its own; transcription uses `low` (doc 05). |
| **Pages** | `papers/pdf.py` | Poppler only, so no new dependency:<br>• **Cut:** `pdfseparate`/`pdfunite` cut a page range into its own PDF.<br>• **Render:** `pdftoppm` renders pages at 100 dpi.<br>• **Crop:** `pdftoppm`'s window crops a 0..1000 box at 150 dpi. A box that is empty or leaves the page is refused. |
| **Checks** | `papers/transcript.py` | **Model output:** exactly the expected questions, in order. Missing, extra and repeated numbers are named.<br>• An MCQ has 4 non-empty options; a numeric question has none.<br>• No empty text.<br>• No copied "Question Number", "Question Id" or "Options" lines.<br>• `$` delimiters and braces balance; `\$`, `\{` and `\}` are literals.<br>• `[illegible]` only when `uncertain` is set.<br>**Review drafts:** the same text rules, plus unique numbers and options labelled A–D. |
| **Chunks** | `papers/transcript.py` | **Range:** a chunk runs from its first question's page to the page the paper's next question starts on.<br>**Shrinking:** subject → sections → halves, down to one question. |
| **Transcriber** | `papers/transcriber.py` | **Per subject**, in parallel:<br>1. Cut the subject's pages.<br>2. Run the B18 loop: generate, then one repair, with no escalation to Argon.<br>3. If the chunk still fails, shrink it and read each part.<br>4. A single question that still fails is kept, empty, with its failures as flags.<br>5. Record every chunk in `source.transcriptions`.<br>6. Crop the diagrams.<br>7. Stage one `paper_subject` item, with the pages as its source.<br>**Flags:** `uncertain`, `diagram`, `diagram_box` (the page image stands in), `retried`, and the rule that failed.<br>**Re-runs:** a subject that is pending or approved is skipped without a call. |
| **Approval** | `papers/approval.py` | **The `paper_subject` kind:** validates the draft.<br>**On approve or edit:**<br>• checks that the questions, NTA ids and option ids still match the paper's layout, so an edit can change text but never which question it is;<br>• then writes `questions` (`approved`, `answer_status='pending'`, `needs_review` from the flags), `question_options` (with NTA option ids), `question_assets` (the diagrams with their boxes, plus the page image) and `source.question_text_raw`.<br>**On reject:** writes nothing. |
| **Migration 0020** | `db/sql/0020_transcription.sql` | **`source` schema:** the studio role can use it; students have no grant.<br>**New table:** `paper_pages`.<br>**New columns:**<br>• `questions.status`, `transcribed_by`, `updated_at`<br>• `question_options.position`<br>• `question_assets.box`<br>**Row-level security** on `questions` and `question_options`: students see fixture or published rows only. The down migration restores 0019 exactly, which is tested. |
| **API** | `papers/api.py` | • `POST /v1/papers/import` (ops, admin)<br>• `POST /v1/papers/{id}/transcribe` (ops, admin; `subjects`, `run_cap_usd`)<br>• `GET /v1/papers/{id}/transcription`<br>• `GET /v1/papers/{id}/pages/{n}` (PNG; faculty, ops, admin) |
| **Studio** | `web/src/lib/studio.ts`, `SourcePanel.tsx`, `lib/api.ts` | **New source kind, `pages`:** each page is fetched with the signed-in token and shown beside the draft.<br>**Input checks:** the paper id must be plain, and there can be at most 40 pages. |
| **Prompt and fake model** | `llm/prompts/paper_transcribe/v1.md`, `llm/fake.py` | **Prompt:** doc 05 §6.1, plus the page range and diagram boxes.<br>**Fake model:** reads every expected question from the prompt. Q7 is uncertain, and every tenth question has a diagram. |
| **Live runner** | `ops/smoke.py` | **`kshitij-smoke paper gs://…`:** import, parse, validate.<br>**`kshitij-smoke transcribe ID [CAP]`:** one subject per request, then the states. |

## What was not built, and why
- **The live run on two papers.** It waits for your OK.
- **Batch mode for the historical backlog.** Moved to B16 (decision 1). A batch request now refuses documents.
- **Doc 05's sample-based review**, where faculty see only flagged questions plus a sample. For now every subject is reviewed. This is decided at B16, once we have the error rate (decision 4).
- **Answer keys (S4).** That's B13: `correct_answer` and `is_correct` stay empty, and `answer_status` stays `pending`.
- **Re-cropping after a faculty edit to a box.** The crop is made at transcription. If faculty edit a box, the record changes but the image doesn't. Rejecting and re-running the subject re-crops it.

## Deviations from the baseline
1. **The crop uses poppler's `pdftoppm` window, not Pillow.** Same result, and no new dependency.
2. **`POST /v1/papers/import` is added.** Cloud Run takes no PDF from the CLI. You copy a paper into the bucket with `gcloud storage cp`, and the smoke job imports it. The API reads only its own papers bucket, and the same file twice returns its paper. B16 can load the corpus the same way.
3. **Before B12 (PR 24):** Vertex refuses `maxItems` in a response schema, so the gateway leaves it out of what the model is sent.

All three are recorded in §16 v0.28.

## Size
- **`transcriber.py` is 515 lines**, against the 300-line guideline. It holds the run, the chunk loop, the per-question assembly, diagrams, pages and state, which are one service's steps around one `Paper`. Review and approval were split out into `approval.py` (124 lines). Every function is under 40 lines except `_read`, at about 45, which is the shrink loop kept in one place.
- **`papers/api.py` grows by about 170 lines** for the four routes and their response models.

## Open questions
1. **Exam-day load.** A paper is about 3 calls, plus repairs, and the whole run fits in one request well inside the 600 s timeout. B16 runs it through Batch.
2. **Image tokens per page are unmeasured.** Doc 05 assumed about 1,000 per page. The live run measures them per call (`llm_calls`), and the table in doc 05 §5 is then replaced.

## If it fails, check
- **`400 INVALID_ARGUMENT` from Vertex:** first compare the schema keywords in `gateway.UNSUPPORTED_SCHEMA_KEYWORDS` with what was sent. PR 24 found `maxItems` this way.
- **A subject keeps shrinking:** read `source.transcriptions.violations` for that subject. They are the exact rule texts the repair saw.
- **No pages in the Studio:** `paper_pages` must hold the paper's pages, and `GET /v1/papers/{id}/pages/{n}` must return a PNG. Pages render on the first transcription.
- **An approval refused with "no longer match the paper's layout":** the edit changed a question's number or an NTA id. Only text, options' text, `uncertain` and the diagram fields may change.

## The decision I need from you
1. **Approve B12** for commit and PR, as built.
2. **Then the live exit run in dev, on 2 papers**, for example 4 April Shift 2 and 5 April Shift 1:
   - **Uploading the papers:** you, or I with your OK, copy the two PDFs to `gs://kshitij-dev-papers/incoming/`.
   - **The run:** `kshitij-smoke paper …`, then `kshitij-smoke transcribe … 1`.
   - **Cost:** about **$0.15–0.30** in total at December's rates, with each subject capped at $1, against the $5 daily cap.
   - **Your review:** you review the 6 subject items as faculty.
