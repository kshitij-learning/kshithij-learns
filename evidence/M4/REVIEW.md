# M4 review

**Scope.** This is the rest of Milestone 4, built together as one PR at your request: B13 answer key, B14 embed and dedupe, B15 concept mapper and B16 corpus load.

- **Baseline:** `docs/ARCHITECTURE_BASELINE.md` v0.30.
- **Definitions:** §15.5, §11, §12, and doc 05 S4–S7.
- **Doc 02 §3.4** describes the concept mapper's four signals.
- **Doc 16b Calls 4 and 5** are the prompts for the model's pick (Signal 3) and for supporting concepts (Signal 4).

**Your answers that shaped it (5 Dec):**

- **B13** is built on a hand-written key in NTA's form, because there's no real key yet (D7).
- **B15 and B16** cover Mathematics only.
- **The live exits** run after you merge, so this PR carries offline evidence only.

**Also in this PR:**

- **B12's live exit is now met.** See `evidence/B12/LIVE.md`: all six subjects of the two papers are staged, with the measured cost per paper.
- **A bug fix in B05 code:** `embed_many` couldn't embed more than 16 texts at once. The fix is described under B14 below.

## The demo

`demo.txt` runs the built image locally on the real 4 April Shift 2 and 5 April Shift 1 PDFs, with the fake model.

| Step | What happened |
|---|---|
| **Corpus run 1** (B16) | **Imported:** both papers, 75 questions each, `valid`.<br>**Transcribed:** six subjects staged. A missing file fails on its own and the next paper still loads.<br>**Report:** `key: none` and `waiting for the graph lock`. It flags the risk: "only 2 papers: L5 depth is at risk before B23". |
| **Faculty approve** | Mathematics and Physics of 4 April Shift 2 approved. |
| **Key v1** (B13) | 201: 73 matched and 50 joined.<br>**Reported:** Q3 missing, a foreign id, and the label `B` refused as not an option id.<br>**Awaiting approval:** 25 keyed questions not yet approved. |
| **Same key again** | 409 `same_key`. |
| **Key v2** | Q8 `DROP` gives version 2. The report shows the change, and Q8 goes back to `pending`. |
| **Faculty upload a key** | 403. |
| **Dedupe** (B14) | 50 questions hashed and embedded, with no duplicates among them. A second run embeds nothing. |
| **Calibrate** | 20 pairs of different questions.<br>No "same" pairs, because the fake model reads each question once; live runs have re-read chunks (see below). |
| **Map Mathematics** (B15) | 25 questions mapped onto a small locked graph that SQL sets up in the demo, because B10's graph is still under review. Each question gets 5 candidates, all locked.<br>**Written:** 8 L2 rows for the session and 25 `concept_mapping` decisions. |
| **Map again** | All 25 skipped, no calls. |
| **Map Physics** | 409 `not_locked`. |
| **Agreement** | 1 of 2 tagged questions agree, with a breakdown by signal. |
| **Question history** | One mapping row, with its candidates and the reason. |
| **Corpus run 2** | Resumes: nothing is transcribed twice. 50 approved questions; one paper keyed. |
| **Students** | Refused on `answer_keys` and `concept_mappings`. |

**Offline checks:**

- **Python:** 797 tests pass, 23 of them new for M4, at 97.0% coverage overall.

  | Module | Coverage |
  |---|---|
  | `keys.py` | 99% |
  | `dedupe.py` | 98% |
  | `mapper.py` | 96% |
  | `mapping/api.py` | 95% |
  | `keys_api.py` | 97% |
  | `dedupe_api.py` | 88% |
  | `mapping/approval.py` | 88% |
  | `lexical.py` | 88% |
  | `corpus.py` | 83% |

- **Lint and types:** ruff and mypy --strict are clean.
- **OpenAPI:** additive only. No schema or path was removed or changed.
- **Web:** the generated client is regenerated and tsc is clean.

## What was built

| Brick | Where | Behaviour |
|---|---|---|
| **B13** answer key | `papers/keys.py`, `keys_api.py`, `approval.py` | **Entries:** `{nta_question_id, answer}`, where the answer is one of:<br>• an MCQ's NTA option id, or several comma-separated after a challenge, kept in option order;<br>• a numeric answer;<br>• `DROP`.<br>**Versions:** every upload is a new version; an identical key gets 409.<br>**The join** uses NTA ids only and writes `is_correct`, `correct_answer` (A–D) and `answer_status = 'nta_key'` with the key's version.<br>**Pending:** a question the key doesn't cover, or that was dropped, goes back to `pending`.<br>**Approval:** when faculty approve a subject, it joins that subject as it is written.<br>**The report** lists matched, missing, foreign, invalid, dropped and changed, plus `awaiting` (keyed but not yet approved). |
| **B14** dedupe | `papers/dedupe.py`, `dedupe_api.py` | **Exact duplicates:** the normalised-text hash removes LaTeX spacing commands, `$`, whitespace and case, and sorts the options.<br>**Near duplicates:** B05 vectors at or above the threshold.<br>**Flagged, never merged:** pairs go to `question_duplicates` newer→older, once each.<br>**`calibrate`:** embeds pairs where one question was read twice (from `source.transcriptions`) against pairs of different questions from the same paper and subject, and suggests the midpoint when they separate.<br>**Bug fixed:** `embed_many` started every text at once against a bulkhead with no queue, so a backfill of more than 16 failed with 503. It now waits its turn; this is tested, and the old code fails the test. |
| **B15** concept mapper | `mapping/` | **Precondition:** the subject's graph must be locked, else 409.<br>**Signal 1:** patterns from `data/lexical.toml`. The run refuses a pattern that names an unlocked concept, or a bad regex (422). The file ships empty.<br>**Signal 2:** the 5 nearest locked concepts. An unlocked concept is never a candidate.<br>**Signal 3:** Flash-Lite picks one of the 5 when no pattern matched, with a rule that it must name a candidate (one repair).<br>**Signal 4:** supporting concepts from the same 5, kept at 0.75 or more.<br>**Records:** every mapping writes a `concept_mappings` row and a `decision_log` row.<br>**Faculty review:** mappings below 0.7 go into one `concept_map` item per paper. Faculty can edit them to any locked concept, and applying them refreshes L2 and the co-tested edges.<br>**Re-runs** skip mapped questions unless `remap` is set.<br>**L2 rows:** one per locked concept per session, whether it appeared or not; the counts come from SQL.<br>**`co_tested_with` edges:** counted from concepts tested in the same question.<br>**Agreement:** checked against a faculty-tagged sample. |
| **B16** corpus | `ops/corpus.py`, `smoke.py` | **`kshitij-smoke corpus URI...`:** each paper through import, transcription, key, dedupe and mapping, with a line per paper and a report.<br>**Failures:** a failed paper doesn't stop the run.<br>**Job limit:** it starts nothing new after 380 s and says to execute the job again, which resumes.<br>**New commands:** `dedupe`, `calibrate` and `map`. |
| Migration 0021 | `db/sql/0021_*` | **New tables:** `answer_keys`, `question_duplicates` and `concept_mappings`.<br>**New columns:** `questions.answer_key_version` and `text_hash`.<br>**Replaced:** the first-80-characters dedupe index (M2).<br>**Students:** refused on all three new tables.<br>**Down migration:** restores 0020, which is tested. |

## What was not built, and why

- **Reading a key from an NTA PDF.** Doc 05 says to use a small model call if the key is a PDF. Its format is unverified until there's a real key (D7). The JSON route takes any key once it has been read.
- **Physics and Chemistry mapping.** You chose Mathematics only. Those graphs aren't built.
- **Lexical patterns.** The file is empty, because its ids must be real locked ids. Patterns get written once the Mathematics graph is locked, and reviewed like any other content change.
- **Batch API for the corpus.** A transcription batch refuses documents (B12). Mapping calls could use batch, but at about $0.0002 per question there's nothing worth saving yet.

## Deviations from the baseline

1. **One PR for four bricks.** §15.1 says approvals aren't batched; you set that aside for this milestone (v0.30).
2. **New routes under `/v1/dedupe` and `/v1/mapping`, not `/v1/papers/...`.** This keeps them from colliding with `GET /v1/papers/{paper_id}`.
3. **The pick and supporting-concept prompts run on the B18 loop** (rules plus one repair), like every other model step, not as bare calls.

## Live exits after merge (your OK: "Yes run live")

1. **B14 calibration:** `kshitij-smoke calibrate JEE_APR26_4S2 JEE_APR26_5S1`. 5 April Shift 1 Chemistry has many re-read chunks, which gives the "same" pairs. A few cents of embeddings.
2. **B16 corpus:** `kshitij-smoke corpus gs://kshitij-dev-papers/incoming/...` over the two papers already in dev. Transcription is done, so it costs $0. Dedupe embeds whatever you have approved by then.
3. **Upload the other three April papers.** Copying them in is an upload; it waits for your OK and costs about $0.10–0.50 each for transcription.
4. **B15 live and its agreement exit** wait for the Mathematics graph lock (B10 review), and for about 20 questions you tag.

## Open questions

1. **The dedupe threshold** stays 0.95 until calibration measures it.
2. **The review threshold of 0.7 and the supporting threshold of 0.75** come from doc 02's conservative wording. Measure agreement before tuning them.

## If it fails, check

- **The key report says `invalid`:** NTA keys give option ids, not A–D labels. Compare the answer with the paper's layout (`GET /v1/papers/{id}`).
- **Mapping gives 409 `not_locked`:** the subject has no `manifest_locks` row.
- **Mapping gives 422 `bad_patterns`:** a pattern names a concept that isn't in `node_manifest`.
- **Every question goes to review:** check `concept_mappings.candidates`. Empty means no locked concept has a vector: run `POST /v1/embeddings/backfill {kind: concepts}`.
- **A dedupe or backfill 503 `model_busy`:** this should no longer happen (`embed_many` waits); check that the embed route's `max_concurrent` was not lowered.

## The decision I need from you

1. **Review and merge this PR.**
2. **After merge:** I run the B14 calibration and the B16 corpus live, at a few cents, and put the measured results in a short follow-up.
3. **Separately, in the Studio:**
   - review the six staged transcription subjects;
   - review the 27 Mathematics graph chapters, which leads to the lock that B15's live run needs.
