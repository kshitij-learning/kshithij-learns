# M4 live exits in dev (6 Dec 2026)

Run after PR 29 deployed (`ad28c32`, schema 0021, deploy and e2e green), on your OK ("Yes run live").

## B14: dedupe threshold calibration

`kshitij-smoke calibrate JEE_APR26_4S2 JEE_APR26_5S1` (execution `kshitij-smoke-zmr2b`), at a cost of **$0.0055** in embeddings.

The "same" pairs are one question transcribed twice. 5 April Shift 1 Chemistry's chunk-shrink runs read the same questions many times, which supplies them. The "different" pairs are other questions from the same paper and subject, sampled to the same count.

| Pairs (1,149 each) | Min | 5th pct | Median | 95th pct | Max |
|---|---|---|---|---|---|
| One question read twice | **0.9659** | 0.9943 | 0.9987 | — | 0.9999 |
| Different questions | 0.6893 | — | 0.7706 | 0.8284 | **0.8729** |

- **The two groups separate cleanly.** The gap runs from 0.873 to 0.966 and the midpoint is **0.919**.
- **The previous threshold of 0.95 missed no "same" pair here.** It sits 0.016 above the lowest one and 0.077 above the highest "different" pair.
- **Caveat:** a re-read is a closer match than a question reused across years with new wording or numbers. A real cross-paper duplicate may score lower than these pairs. The corpus has no known reused question yet to measure that.
- **Decision (owner, 6 Dec 2026):** the threshold is now **0.92**, the midpoint, which catches lightly reworded reuse. Every flag still goes to faculty and nothing is merged, so a false flag costs a faculty click, not data.

## B16: corpus load over the two papers in dev

`kshitij-smoke corpus gs://…/jeemains-4th_april26_shift2.pdf gs://…/jeemains-5th_april26_shift1.pdf` (execution `kshitij-smoke-48xgx`), at a cost of **$0**.

| Paper | Transcription | Key | Approved | Duplicates | Mapping |
|---|---|---|---|---|---|
| JEE_APR26_4S2 | 3 subjects pending review, none re-read | none | 0 | 0 / 0 | waiting for the graph lock |
| JEE_APR26_5S1 | 3 subjects pending review, none re-read | none | 0 | 0 / 0 | waiting for the graph lock |

The report reads: 2 loaded, 0 failed, 0 keyed, six subjects awaiting review, and "only 2 papers: L5 depth is at risk before B23".

## Still open for Milestone 4's exit

| Item | Waits on |
|---|---|
| Approved questions, so the corpus embeds and dedupes them | your review of the six subjects in the Studio |
| B15 live mapping and its agreement on a tagged sample | the Mathematics graph lock (B10: 27 chapters to review, Passes 2 and 3, the lock) and about 20 questions you tag |
| B13 against a real NTA key | a real key (D7) |
| More papers (the other three April 2026 papers) | your OK to upload, at about $0.10–0.50 each to transcribe |
