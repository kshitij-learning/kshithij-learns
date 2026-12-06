# B12 live exit run (dev), and the time-budget fix

Run on 4 Dec 2026 (UTC), on the owner's OK, against dev with Gemini on the reason tier, with thinking set to low and a $1 cap per subject.

## What was run

1. Both PDFs were copied to `gs://kshitij-dev-papers/incoming/`.
2. `kshitij-smoke paper gs://…` ran for each one. The 4 April Shift 2 paper became `JEE_APR26_4S2` and 5 April Shift 1 became `JEE_APR26_5S1`. Each has 30 pages, and both are `valid`.
3. `kshitij-smoke transcribe <id> 1` ran for each paper, one subject per request.

## Measured results

| Paper | Subject | Result | Chunks (label, passed, attempts) | Questions flagged | Cost (USD) |
|---|---|---|---|---|---|
| 4 Apr Shift 2 | Mathematics | staged | all, yes, 1 | 0 | 0.0202 |
| | Physics | staged | all, yes, 1 | 4 | 0.0214 |
| | Chemistry | staged | all, yes, 2 (one repair) | 25* | 0.0545 |
| 5 Apr Shift 1 | Mathematics | staged | all, yes, 1 | 1 | 0.0187 |
| | Physics | staged | all, yes, 1 | 7 | 0.0217 |
| | Chemistry | **504** | all failed, then about 30 smaller calls one after another | | not measured |

\* After a repair, every question in the chunk is flagged `retried`.

- **4 April Shift 2:** $0.096 for the whole paper, 3 to 4 calls.
- **5 April Shift 1:** $0.040 so far, for Mathematics and Physics.
- **Per subject:** a clean subject costs about $0.02 in one call of about 25 to 35 s.

The per-paper cost and tokens for doc 05 §5 will be recorded once 5 April Shift 1 Chemistry completes.

## What failed, and the fix

5 April Shift 1 Chemistry failed the whole-subject read and its repair. The chunk then shrank, and its parts were read one after another. The request passed Cloud Run's 300 s limit, so the smoke job got a 504 at 17:30 UTC. The server carried on calling until about 17:35 and then hit an SSL error at 17:37: Cloud Run cuts the CPU once a response has been sent. Nothing was staged.

The fix is baseline v0.29:

- **Parallel reads.** The parts of a failed chunk are read in parallel, up to four at a time per subject.
- **A 150 s budget per request.** After 150 s no new chunk starts, the calls in flight finish, and the subject comes back `partial` with nothing staged.
- **Resuming.** The next request starts over, but every call that already finished replays free from the gateway's result cache. A request always makes at least one new call before it can stop.
- **The smoke runner** asks again while a subject is `partial`, up to 8 times per subject.

## Re-run after deploy (5 Dec, 17:38 UTC), and two more fixes

Mathematics and Physics were skipped as pending. Chemistry ran three requests, and each one stopped at its time budget and returned `partial`. There were no 504s:

| Request | Chunks (label, passed, attempts) | Cost |
|---|---|---|
| 1 | all ✗2, Section A ✗2, A 1/2 ✓1, A 2/2 ✗2, A 2/2 1/2 ✗2, A 2/2 2/2 ✓1, Section B ✓1 | $0.0880 |
| 2 | all ✗2, Section A ✗2, A 1/2 ✓1, A 2/2 ✗2, Section B ✓1 | $0.0722 |
| 3 | the same as request 2 | $0.0831 |

The smoke job was then stopped by its own 600 s task limit. Two causes:

1. **Nothing replayed from the cache.** Poppler writes a fresh `/ID` into every PDF it cuts, so two cuts of the same pages differ byte for byte. The document's hash in the cache key changed every time, and each request paid for the same calls again. The test stand-in returned identical bytes, which hid this.
   - **Fix:** a `Document` can carry a stable `key`, which the cache key uses in place of the bytes. The transcriber names each cut by the paper's SHA-256 and its page range.
   - **Tests:** the stand-in now gives every cut a fresh ID, as poppler does. Under it, the old code fails the resume test the same way dev did, and the fix passes. A gateway test covers the key.
2. **The job's own 600 s limit.** It fits only about three 160 s requests.
   - **Fix:** the runner starts no new request after 380 s, then fails with "execute the job again to carry on". A job executed again carries on from the cache.

5 April Shift 1 Chemistry has failed to transcribe four times, the first run and three re-run requests, at about $0.24 for the re-run's three requests plus an unmeasured amount on 4 Dec. One question in Section A's second half fails every read.

## Third re-run after PR 27 (5 Dec, 18:30 UTC), and the fix

This time the smoke job stopped cleanly at its own budget ("execute the job again to carry on") rather than being killed, but Chemistry still paid again on every request:

| Request | Chunks (label, passed, attempts) | Cost |
|---|---|---|
| 1 | all ✗2, Section A ✗2, A 1/2 ✓1, A 2/2 ✗2, A 2/2 1/2 ✗2, A 2/2 2/2 ✓1, Section B ✓1 | $0.0935 |
| 2 | the same | $0.0700 |
| 3 | all ✗2, Section A ✗2, A 1/2 ✓1, A 2/2 ✗2, Section B ✓1 | $0.0611 |

- **Likely cause, not confirmed from dev's ledger:** the chunks that fail are failing the gateway's own JSON or schema check. A response the gateway refuses is never stored in the result cache, so a stable cache key doesn't help: the call is made again.
- **Fix, which holds whatever the cause:** every chunk's outcome, passed or failed, is already recorded in `source.transcriptions`. A request now reuses this transcription's recorded chunks at no cost before calling the model. Records from before the subject's latest review item, such as a rejected subject being read again, are not reused.
- **Test:** the whole-subject read returns invalid JSON. Under the old code the second request stays `partial`, as in dev. Under the fix it reuses the recorded failure, reads only the two sections and stages the subject.

5 April Shift 1 Chemistry has now cost about $0.46 across the two re-runs, plus an unmeasured amount on 4 Dec.

## Final run after PR 28 (6 Dec, 03:37 UTC): the exit is met

Mathematics and Physics were skipped as pending. Chemistry finished in 2 seconds at $0. Every chunk was reused from `source.transcriptions`, including the smaller ones that the cut-off requests had finished in the background:

- **Chunks:** all ✗2, Section A ✗2, A 1/2 ✓, A 2/2 ✗2, A 2/2 1/2 ✗2, A 2/2 1/2 1/2 ✓, A 2/2 1/2 2/2 ✗2, A 2/2 1/2 2/2 1/2 ✓, A 2/2 1/2 2/2 2/2 ✗2, A 2/2 1/2 2/2 2/2 1/2 ✗2, A 2/2 1/2 2/2 2/2 2/2 ✓, A 2/2 2/2 ✓, Section B ✓.
- **One question** failed every read down to a single question. It is staged empty, with its failures as flags (`failed: 1`).
- **All six subjects are now staged** for faculty review in the Studio:

Flagged questions per subject:

| Paper | Mathematics | Physics | Chemistry |
|---|---|---|---|
| 4 Apr Shift 2 | 0 | 4 | 25 (all retried) |
| 5 Apr Shift 1 | 1 | 7 | 25, of which 1 is empty |

**Measured cost per paper** (this replaces the estimate in doc 05 §5):

| Paper | Cost | Calls |
|---|---|---|
| 4 April Shift 2 | $0.096 | 4 |
| 5 April Shift 1, Mathematics and Physics | $0.040 | 2 |
| 5 April Shift 1, Chemistry | $0.47 measured, plus an unmeasured amount on 4 Dec | about 30 per run |

A clean paper costs about $0.06–0.10. A hard one costs several times that, until its failing question is isolated.

The tokens per call are in dev's `llm_calls`. They weren't read out here, because the jobs don't print them.

## Tests

- **Python:** 772 pass and coverage is 97.3%.
  - `test_a_failing_subject_shrinks_to_its_sections`: the two section cuts wait on a shared barrier, so the test passes only if they are read in parallel.
  - `test_a_request_that_runs_out_of_time_comes_back_partial_and_the_next_carries_on`: with a budget of 0, the first request returns `partial` after the whole chunk and its repair. The second replays that chunk at $0 from the cache, reads both sections and stages the subject. Only 4 calls reach the model in all.
  - `test_transcribe_asks_again_while_a_subject_comes_back_partial`: the smoke loop, including giving up after 8 requests.
- **Lint and types:** ruff and mypy --strict are clean.
- **Web:** the OpenAPI snapshot and the generated web client are updated; the only change is `partial` added to the status. tsc is clean.

## Still to do after merge and deploy

1. Re-run `kshitij-smoke transcribe JEE_APR26_5S1 1`. Mathematics and Physics are skipped because they are pending. Chemistry runs again, replaying its cached calls.
2. Record the measured per-paper tokens and cost in doc 05 §5.
