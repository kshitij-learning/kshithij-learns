# B10 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.27. Brick definition: §15.5 (B10), §11, §12, D3, doc 04 (Concept Graph Pipeline).

**Exit criterion (B10 decision 6):** every check passes offline on the fake model. A live run in dev, with your OK, stages all three graphs with no cycles. The doc 00 P1 gate (no cycles, manifest locked) is recorded when faculty review is done.

**Result: the offline part is met. The live run has not been made**, because it waits for your OK (see "The decision I need from you").

`demo.txt` runs the built image locally on the committed syllabus text, with the fake model:

| Step | What happened |
|---|---|
| Mathematics, Pass 1 | 27 chapters, 27 calls, 27 items staged, one per chapter |
| Pass 1 again | 27 skipped; 0 calls, $0 |
| Pass 3 before review | 409 `hierarchy_not_approved`, naming the chapters still waiting |
| Faculty approve 27 chapters | 80 concepts approved, all in the manifest |
| Pass 2 | phrasings written for all 80 |
| Pass 3 | 27 edge items staged |
| Lock, edges unapproved | 409 `gate_not_met`, naming each chapter |
| Approve edges, then lock | **locked**: 80 nodes, 53 edges, no cycle |
| Pass 1 on the locked subject | 409 `locked` |
| Physics, Pass 1 | 29 chapters staged, including the JEE-only `PHY.EXPERIMENTAL`, which cites `JEE.148` |
| What a student can see | 0 of the graph's nodes |

**The flags work on real text.**
- **`near_duplicate` (1):** "Relations and Functions" appears in both Class XI and Class XII, so the fake gave those chapters identical concepts, and they were flagged as near-duplicates.
- **`cbse_only` (3) and `no_jee` (1)** were also raised.

**Offline checks:**
- **Python:** 739 tests pass: 41 new (40 in `tests/graph`, 1 in `tests/ops`), plus updated pins. Coverage is 97.6% overall and 77–99% across the new graph modules. ruff and mypy --strict are clean.
- **Web:** the generated client is regenerated and additive only; tsc is clean.
- **gitleaks:** clean on every new path.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **Pass 0, sources** | `src/kshitij/graph/sources.py`, `graph/data/` | **The cut:** `python -m kshitij.graph.sources cut` runs your PDFs (`sources/cbse/`, not committed) through `pdftotext -layout`. It keeps Paper 1's three subject sections of the JEE 2026 syllabus and the whole CBSE syllabus per subject, and drops blank lines.<br>**What's committed:** the text, with its hashes in `sources.json`.<br>**Citations:** `JEE.<n>` or `CBSE.<n>`, the n-th line of that file.<br>**JEE units:** read from the headings, which gives 14, 20 and 20. One heading is printed "UNITS 15:" and is still read. |
| **Chapter lists** | `graph/data/<subject>/chapters.json` | **Coverage:** 27 Mathematics, 29 Physics and 21 Chemistry chapters, in teaching order (Class XI first), each with its span of CBSE lines (decision 1).<br>**JEE-only chapters:** Physics "Experimental Skills" (JEE unit 20); Chemistry "s & p Block Elements" (JEE unit 10, plus CBSE's formative s & p block lines); Chemistry "Principles Related to Practical Chemistry" (JEE unit 20).<br>**Tested:** each span starts at its chapter's heading. |
| **Checks** | `graph/rules.py` | **Pass 1:**<br>• ids are the chapter id plus 1–3 upper-case segments, and unique;<br>• each parent is one level up;<br>• every branch ends in a level-5 concept;<br>• sibling names are distinct;<br>• cited lines exist;<br>• CBSE citations stay inside the chapter's span.<br>**Pass 2:** exactly the concepts given, with 2–3 stems of 10–300 characters each.<br>**Pass 3:**<br>• edges end in the chapter and start at a known concept or a new `EXT.` node;<br>• no self-edges and no repeats;<br>• no cycle with the approved edges.<br>**Flags:** `cbse_only`, `no_jee`, `near_duplicate` (cosine ≥ 0.92), `later_chapter`, `ext_node`. |
| **Builder** | `graph/builder.py` | **Pass 1:** runs per chapter, 4 at a time, on the B18 loop (`reason` tier, repair, escalation to `author`).<br>**A passing chapter:** written as draft nodes with their source lines; its concepts are embedded, near-duplicates flagged, and it is staged as one `graph_chapter` item.<br>**A failing chapter:** goes to the human queue as-is, flagged.<br>**Pass 2:** batches of up to 20 per chapter on `fill`; passing output is written directly.<br>**Pass 3:** per chapter, in teaching order, on `reason`, with every approved concept of the subject as a candidate; staged as `graph_edges`.<br>**Lock:** the P1 gate, then the manifest lock. |
| **Review kinds** | `graph/builder.py` (`GRAPH_KINDS`), `graph/store.py` | **Approving a chapter:** writes approved nodes, their source lines and manifest rows (topic group = the level-3 node), with stable ids.<br>**Approving edges:** re-checks endpoints and cycles against the subject as it is now (an edit that closes a cycle is 422), then writes the edges and any `EXT.` node.<br>**Rejections:** `off_syllabus` leaves the chapter out; any other reason allows a rebuild. |
| **API** | `graph/api.py` | **Read:** `GET /v1/graph/{subject}` (faculty, ops, admin).<br>**Run:** `POST …/hierarchy\|properties\|edges` (ops, admin; `chapters` and `run_cap_usd` optional).<br>**Lock:** `POST …/lock` (admin). |
| **Migration 0019** | `db/sql/0019_graph.sql` | **`concept_nodes`:**<br>• new columns `status` (`draft`/`approved`/`published`), `chapter_id`, `position`, `built_by`, `updated_at`;<br>• `typical_phrasing` changes from TEXT (0002) to a JSON array.<br>**New tables:** `concept_sources` (line text plus the source's hash) and `graph_sources`.<br>**`concept_edges`:**<br>• new columns `reason`, `flags`, `approved_by`, `approved_at`;<br>• a `prior_tier` check and a no-self-edge check.<br>**Row-level security on `concept_nodes`:** students see fixture and `published` concepts only; the studio role sees and writes everything. |
| **Prompts** | `llm/prompts/graph_hierarchy\|graph_properties\|graph_edges/v1.md` | Written from doc 04 §3–§5, with doc 04 §5.1's foundational-skill checklist in Pass 3. Ids and citations are spelled out exactly as the checks read them. |
| **Fake model** | `llm/fake.py` | Plays all three passes from the prompt, so the whole build runs locally and in CI with no cloud account. |
| **Live runner** | `ops/smoke.py` | `kshitij-smoke graph SUBJECT PASS [CAP]` runs one pass as the smoke account (ops and admin), four chapters per request, each request capped at CAP dollars, then prints the report. |

## Tests

- **Sources (unit):**
  - the committed text matches its recorded hashes;
  - each subject's JEE units are found in order and tile the section;
  - unit titles are read correctly ("UNITS 15");
  - every chapter span starts at its heading;
  - the JEE-only chapters are as described;
  - cites resolve, and bad ones do not;
  - the cut keeps Paper 1's subject sections only.
- **Checks (unit):**
  - a well-formed chapter passes;
  - each hard rule fires on its own break;
  - a JEE-only chapter refuses CBSE citations;
  - the flags fire;
  - Pass 2 checks the exact set of concepts;
  - edge targets, sources, self-edges, repeats and cycles (including through approved edges);
  - new `EXT.` nodes: format, already existing, unused;
  - edge flags;
  - `find_cycle`.
- **API (integration, real database, fake model):**
  - **The whole build:**
    - Pass 1 stages 27 items with 27 calls;
    - a re-run skips all 27 at $0;
    - edges and the lock wait;
    - faculty approve;
    - Pass 2 writes;
    - Pass 3 stages 27;
    - the lock names the unapproved edges, then locks;
    - a locked subject refuses a rebuild.
    - Rows checked: node, manifest and phrasing counts, cited line text and hashes, and the report's figures, including cost against the ledger.
  - **Human queue:** a chapter failing on every attempt goes to the queue (3 attempts); it cannot be approved as-is (422), and a faculty edit writes it.
  - **Stable ids:** a rejected chapter rebuilt with renamed ids keeps its earlier ids.
  - **Near-duplicates** are flagged.
  - **Off-syllabus:** a chapter rejected as `off_syllabus` is left out of Pass 1, Pass 3 and the manifest.
  - **Cycles:** an edge edit that closes a cycle across two chapters is refused (422), and nothing is written.
  - **The lock:** refused while the manifest holds a node outside the graph (dev's `K1`).
  - **Roles and inputs:** faculty can't run, but can read; ops can't lock; no token is 401; an unknown subject is 422; an unknown chapter is 422.
  - **Row security:**
    - a student sees only fixture and published concepts;
    - a draft node is `not_found` to a student;
    - a student can't read `concept_sources`;
    - a login in the studio role reads and writes drafts.
- **Live runner:** `graph` sends four chapters per request with the cap, refuses an unknown pass, and stops on a 409.

## Found and fixed while building

1. **`typical_phrasing` already existed** as TEXT, from the v5 schema (0002). Migration 0019 converts it to a JSON array rather than adding it, and `enrichment_status` (also 0002) becomes `done` when phrasings are written.
2. **Pass 1 output was too large** (decided with you mid-build): a subject's whole hierarchy with citations would not fit the reason tier's 8,192-token output. Pass 1 now runs per chapter.
3. **Two existing tests assumed students see every concept.** They now insert a `published` concept, plus a draft one that must stay invisible.
4. **A subject's root node** was created as approved by a draft run. It is now draft until its first chapter is approved.

## What was not built, and why

- **Faculty review of the real graph and the lock:** this needs the live run and a reviewer (decision 5).
- **Publishing concepts to students:** B25 (content release).
- **`co_tested_with` edges** (doc 04 Pass 4): B15, from mapped questions.
- **Turning `prior_tier` into starting Beta priors:** this waits for the gap model to use edges (B31's note).
- **Graph passes as B07 pipeline steps:** decision 4, settled with B11's at B12.
- **A Studio screen for the graph:** the generic review screen shows each chapter's draft (JSON) beside its CBSE lines. A tree view is a B41 follow-up if faculty want one.

## Deviations from the baseline

All recorded in v0.27:
1. **Chapter order comes from the CBSE syllabus's chapter lists,** not the NCERT tables of contents (decision 1).
2. **Pass 1 and Pass 3 run per chapter,** not per subject. You approved this during the build. Because of it, whether every JEE unit is cited is a subject-level report (`uncovered_units`), not a per-call rule.
3. **The graph runs over the API,** not B07 (decision 4).
4. **Spend is reported per subject from the ledger** (`GET /v1/graph/{subject}` → `cost_usd`), not from the per-subject `cost_estimates` row, because calls are tagged per chapter.

## Dependencies added

None.

## After merge (dev)

1. **Merge:** the CI deploy runs migration 0019 (schema → 0019) and ships the image. Nothing is built in dev yet.
2. **Live run, only with your OK:**

   ```
   gcloud run jobs execute kshitij-smoke --region asia-south1 --wait --args=graph,Mathematics,hierarchy,1
   ```

   Run it per subject, then read the report. **Estimated cost:**

   | Step | Estimate |
   |---|---|
   | Pass 1, 77 chapters | ≈ $1.70 |
   | Pass 3, 77 chapters | ≈ $0.90 |
   | Pass 2 | ≈ $0.05 |
   | **All three subjects** | **≈ $2.50–3.50** at December 3.8 Flash rates |

   - **Escalations add cost:** each one to Argon costs up to about $0.30.
   - **From 1 January** the 3.8 Flash rates double.
   - **The daily cap:** the API service's model spend is capped at $5 a day (`KSHITIJ_LLM_DAILY_CAP_USD`). All three subjects may need two days, or a one-off raise.
   - **If the cap is reached,** the run stops with 402 and is safe to run again later.
3. **Review:** the chapters appear in the Studio queue (`kind` `graph_chapter`), with their CBSE lines beside each draft.
4. **Before Mathematics can lock,** dev's manifest holds the B09 demo's dummy nodes `K1`–`K3`. The lock refuses them by name. Removing them is a small database change and needs your OK.

## Open questions

1. **The live run in dev:** which subjects, in what order, and may the daily cap rise for it?
2. **Who reviews as faculty:** you, until a reviewer is named (decision 5)?
3. **Removing `K1`–`K3`** from dev's manifest, when Mathematics is ready to lock.

## If it fails, check

- **409 `hierarchy_not_approved` on edges:** some chapter is still pending or rejected; the detail names it.
- **409 `gate_not_met` on lock:** the detail lists every unmet condition: unapproved chapters or edges, missing phrasings, pending items, a cycle, or foreign manifest nodes.
- **402 from a run:** the daily or per-request cap was reached; run it again later, or with a higher `run_cap_usd`.
- **A chapter in the human queue:** its flags name each broken rule. Edit it in the Studio (the edit must pass the same checks) or reject it.
- **`stale_citations` above 0, or `sources_match_cut` false:** the committed syllabus text has changed since nodes cited it. Re-cut from the PDFs and review again.

## The decision I need from you

Approve B10 by merging the PR once CI passes. After that, give the go-ahead for the live run in dev: which subjects, and whether the $5 daily cap may rise.
