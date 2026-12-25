# Kshitij (JEE Main) — Architecture Baseline & Brick-by-Brick Build Plan

**Edition:** Gemini + Gemini embeddings · **Status:** APPROVED BASELINE v0.59 (v0.3 approved by the project owner 17 Nov 2026, v0.4–v0.8 decisions 22 Nov 2026, v0.9–v0.13 25 Nov 2026, v0.14 26 Nov 2026, v0.15 30 Nov 2026, v0.16–v0.19 1 Dec 2026, v0.20–v0.25 2 Dec 2026, v0.26–v0.27 3 Dec 2026, v0.28 4 Dec 2026, v0.29–v0.30 5 Dec 2026, v0.31 6 Dec 2026, v0.32 7 Dec 2026, v0.33–v0.36 8 Dec 2026, v0.37 9 Dec 2026, v0.38 10 Dec 2026, v0.39–v0.42 11 Dec 2026, v0.43–v0.44 12 Dec 2026, v0.45–v0.46 13 Dec 2026, v0.47 14 Dec 2026, v0.48–v0.53 15 Dec 2026, v0.54–v0.55 21 Dec 2026, v0.56–v0.57 22 Dec 2026, v0.58–v0.59 25 Dec 2026; D8 still open; D3b decided in v0.52 (fresh, no seeding); pilot chapter Conic Sections (v0.36); D7 settled in v0.33) · **Date:** 22 Nov 2026
**Source reviewed:** all 19 documents, 3 SQL files and 2 Python files in this pack (docs 00–17, 99). A fourth SQL file, `code/04_fixed_l67_input_query.sql`, is referenced by docs 00, 10 and 15; it exists in your wider developer pack but not in this working folder, and must be copied in before B24.
**v0.2** folds in the external review of 16 Nov 2026 (`Kshitij_Baseline_Review_and_Execution_Plan.pdf`); see §16.
**v0.3** reorders the plan around a demoable application and fixes two dependency errors; see §16.
**v0.4** records the cloud, repository and tooling decisions taken before B00; **v0.5** the `main` working rule and the B01 decisions; **v0.6** the B02 decisions; **v0.7** the B03 decisions; **v0.8** splits B04 into B04a and B04b and records verified model facts; **v0.9** the B04b decisions (batch bucket, reservations, cache costing); **v0.10** the B05 decisions (embedding task types, region, backfill); **v0.11** the B06 decisions (explain chain, append-only log, task-name prefixes); **v0.12** the B07 decisions (queues, redelivery, worker role, resume); **v0.13** the B08 decisions (edit approves, faculty-only actions, two-person rule deferred, no auto-resume, fixed reject codes); **v0.14** the B09 decisions (least-expensive dev plans, no load balancer in dev, service-account sign-in, Terraform by hand and CI deploys); **v0.15** the B29 decisions (card contract, fixture in the shared tables with an explicit flag, pinned content version); **v0.16** the B30 decisions (runtime as `student_api_role`, chapter-test endpoints, covered questions only, local load test gates the exit); **v0.17** the B31 decisions (the gap model's numbers, the evidence table, probe answers, chapter tests count at finish); **v0.18** the B40 decisions (Identity Platform in dev on test numbers, a same-origin proxy with client-side data reads, the web service); **v0.19** the B42 decisions (`GET /v1/topics`, the student loop played against dev after every deploy, no offline answer queue); **v0.20** fixture v2 (answer keys spread across A–D); **v0.21** the B32 decisions (LangGraph over the gateway, Model Armor in Mumbai, the chat service, the answer held until the guards pass, dev chat caps); **v0.22** the B43 decisions (the tutor panel on every student screen, citation chips, the proxy to the chat service, a live tutor check after each deploy); **v0.23** the B45 decisions (three demo accounts with fixed ids, Asha's seeded story, admin-only demo reset limited to demo students, Demo 1 recorded); **v0.24** the B41 decisions (bulk review endpoint, generated edit form, dev-only demo drafts, ops may read the Studio, single-key shortcuts); **v0.25** the B18 decisions (shared repair prompt, the review queue as the human queue, decisions per broken rule and escalation, outages and budget stops are not human work, re-runs skip); **v0.26** the B11 decisions (papers in a private bucket, text layers as test fixtures, poppler in the image, the layout tables, ops and admin upload); **v0.27** the B10 decisions (Pass 1 per chapter, CBSE chapter lists for chapter order, all three subjects, two review rounds per chapter, the graph runs over the API, students see published concepts only); **v0.28** the B12 decisions (transcription over the API by subject, the subject's pages sent as a PDF, an internal `source` schema, one review item per subject, diagrams cropped by the model's box, an import route for papers already in the bucket); **v0.29** a time budget per transcription request (found in the live B12 run); **v0.30** the rest of Milestone 4 built together and reviewed as one PR (B13 answer keys, B14 dedupe, B15 concept mapper, B16 corpus load); see §16.

This file is the single architectural baseline. Every brick is built against the latest approved version, and any deviation is recorded in §16 (change log) before code is written.

---

## 0. How to read this

| Section | Answers |
|---|---|
| 1 | What I found wrong or missing in the documents |
| 2 | Decisions I need from you before brick B00 starts |
| 3 | MVP scope: what is in, what is deferred |
| 4–6 | System architecture, stack, AI/agent architecture |
| 7–10 | Resilience, guardrails, explainability, telemetry |
| 11–12 | Data model additions, API catalogue |
| 13 | UI architecture |
| 14 | Deployment |
| 15 | **The brick plan**, the gate protocol and the evidence pack |
| 16 | Change log |

---

## 1. Critical review of the document pack

The pack is honest about its own limits (doc 00 §7–8, doc 99 §5) and the core idea is sound: do the expensive reasoning once at build time, have faculty approve it, and serve diagnoses as database reads. The findings below are what the documents do not resolve. Each one is assigned to the brick that fixes it.

### 1.1 Blockers (the design does not work as written)

| # | Finding | Evidence | Resolution |
|---|---|---|---|
| C1 | **The Report Engine cannot run on the schema.** It joins `distractor_templates.question_type_id` to `questions.question_type` (which is `MCQ`/`numeric`, not an L9 template id) and reads `questions.parameters`, a column that exists only on `generated_questions`, so past-paper questions have no parameters. | Doc 02 §5 code vs code/01 | Replace runtime assembly with a **compile step at publish time** that writes one ready-to-serve row per wrong option into `diagnostic_cards`. Runtime becomes one indexed read (B25, B30). |
| C2 | **Nothing links a past-paper wrong option to a misconception in the original build.** `question_options.misconception_id` is "the field that makes zero-AI reports possible", but only the *new-paper* matching flow (doc 02 §3.5) writes it. | Doc 01 §13.2, doc 15 §8 | Run the match-first flow for every paper, including the initial corpus, as part of B25. |
| C3 | **Numeric (Section B) questions have no options**, so 15 of 75 questions per paper can never produce an option-based diagnosis. Not mentioned anywhere. | Doc 05 §2 | MVP: numeric wrong answers get a concept-level card (solution path, top misconceptions, probe). Value-matching against computed distractors is post-MVP. |
| C4 | **`if (!misconceptionId) return null // correct answer`** treats an unmapped wrong option as a correct answer. | Doc 02 §5 | Explicit card types: `misconception`, `concept_fallback`, `execution_slip`. Unmapped rate is a monitored metric. |
| C5 | **Generated questions have no trustworthy answer key.** The generator is told "do not solve it"; wrong options are "string substitution" of a prose reasoning template, which does not yield a numeric option; the 8-check validator asks Flash-Lite to judge solvability. | Doc 02 §6 | Question generation is **deferred from MVP**. When built, correctness is verified by tool-executed maths (code execution), not by model opinion (§6.4). |
| C6 | **Prompt output schemas do not match the tables.** L1 prompt emits `jee_evidence`, `traps`, `freq`, `section` (no columns); L5 prompt emits 6 fields against a 9-field table; L3 `weekly_volume` is a sentence against an `INT`; L6+7 emits `fix_cue` vs `surgical_deflection`, neither stored. | Docs 06–13 §4 vs §5 | One Pydantic contract per layer is the single source of truth for prompt schema, validator and table. Each layer brick starts by reconciling its contract. |
| C7 | **Circular layer order** and a pre-flight gate that hard-codes the wrong order (`L1..L5,L6L7,L8,L9`). | Doc 00 §4 vs doc 02 §4.0 | Adopt the two-pass sequence from doc 00 §4 as a data-driven DAG in the gate engine (B07). Needs your sign-off (D4). |

### 1.2 Serious (will produce wrong data or wrong budgets)

| # | Finding | Resolution |
|---|---|---|
| S1 | **The LLM is asked to count.** L1 `jee_evidence` and L2 `freq_data` ("X/13 papers") are arithmetic over rows we already hold. A model will hallucinate counts, and "13" is hard-coded. | Counts come from SQL and are injected into the prompt as facts. The model only clusters and names templates. |
| S2 | **"At least 38 misconceptions per node"** (docs 03, 10, 16a) contradicts "do not force a fixed count; real range 2–55, average ~18" (doc 02 §4 L5). A floor makes the model pad the most quality-critical layer. | Remove the floor. Use the doc 02 rule plus the "re-examine if heavily tested and < 10" check. Confirm per subject (D6). |
| S3 | **Chatbot cost is stale.** Doc 17 prices the chatbot at $0.10/$0.40 per MTok on an older-generation Flash-Lite that doc 99 itself flags as unconfirmed. On Gemini 3.5 Flash-Lite at doc 99's rates ($0.30/$2.50), the same 2-call exchange costs about $0.0012, roughly **6–8x** doc 17's figure depending on the input/output mix (input is 3x, output 6.25x): up to about $11.5K–$57K/yr at 90K daily actives instead of $1.4K–$7.2K. | My arithmetic on doc 99's prices, not a measurement. Mitigated by context caching, a per-student message cap and a hard budget guard (§7.3). Measured in B32. |
| S4 | **Cost figures disagree between documents.** Doc 01 §11 says build ~$31 and ~$42/yr; doc 17 says ~$129.9 and ~$52/yr. Physics is "not started" in doc 01 §1.1 and "90 nodes built" in §3.1. | Doc 17 and doc 00 are treated as current. Every estimate is replaced by ledger actuals as bricks land (§9.1). |
| S5 | **Faculty review time is the real cost and the critical path, and it is not costed anywhere.** Every L5 record needs expert approval; Math alone is thousands of records. Model spend is about 5% of Year 1. | The Faculty Studio is an MVP-critical brick (B41), built before bulk layer generation, with throughput metrics. |
| S6 | **Copyright policy contradicts the pipeline.** "Regenerate before storage" (doc 01 §4.2) vs L5 `paper_evidence` citing real question ids, L1/L9 mining real text, and report cards using "this question's numbers". It also depends on the generator in C5. | Verbatim source text lives in an internal `source` schema used only for mining. What students see is a decision for you and counsel (D5). |
| S7 | **Price cliff:** Gemini 4 Argon doubles on 1 Dec 2026 and Gemini 3.8 Flash on 1 Jan 2027 (doc 99 §3). | Budget at post-introductory rates. Prices live in an effective-dated table so the ledger stays correct across the change (§9.1). |
| S8 | **Only 19 of 48 base documents are in this pack.** The API/chatbot architecture, security reference, student backend, onboarding, QA and maintenance documents are referenced but absent. So are `code/04` and the syllabus/NCERT source files that B10 needs (D3): they exist in your wider files but must be copied into this working folder, because bricks are built and tested only from what is here. | This baseline defines those areas for the MVP. If you have those documents, share them and I will reconcile before the affected brick. |

### 1.3 Defects to fix in passing

| # | Finding | Fix in |
|---|---|---|
| M1 | `exam_overlay_yearly_frequency` has `session` in the primary key but documents it as nullable; a NULL insert will fail. The `exam_overlay_current` trend subqueries ignore `exam_type`. | B01 |
| M2 | Deduplication on the first 80 characters breaks on LaTeX spacing differences. Use a normalised-text hash for exact duplicates and embedding similarity (flag only) for near duplicates. | B14 |
| M3 | `gemini-embedding-001` returns 3072-d unless `output_dimensionality=768` is set. Truncated vectors should be L2-normalised before cosine search, and `task_type` set per use. **Verified in B05 (25 Nov 2026):** Google's embeddings guide says non-3072 outputs of this model must be normalised by the caller, and a live 768-d vector came back with squared length 0.33; the service normalises every vector. | B05 |
| M4 | Gap profile is keyed by concept but `processProbeAnswer` updates by misconception. The Bayesian weights and thresholds are in a document not in this pack. **Settled in B31 (v0.17):** probes update by concept through the misconception's links; the owner approved proposed numbers in place of the missing document | B31 |
| M5 | Row-level security via `current_setting('app.current_student_id')` leaks across pooled connections unless set with `SET LOCAL` inside each transaction. | B02 |
| M6 | `extraction_runs` logs tokens only for extraction. Every other model call is unaudited. | Generalised to `llm_calls` (B04) |
| M7 | Per-student question generation (`generated_for_student`) would make AI cost scale with students, contradicting the "flat cost" claim. | Deferred with the generator |
| M8 | Doc 01 chooses Node.js/TypeScript "because all documented backend code is JavaScript", but the only *tested* code in the pack (`nta_layout.py`, `loader.py`) and the QA tool (DeepEval) are Python. | D1 |

---

## 2. Decisions needed before B00

Each has a recommended default. Approving this document approves the defaults unless you say otherwise, **except D7, D8 and D3b**, which need explicit answers. D7 is needed by B13. D8 is needed before any real student signs in; demo sign-in does not wait for it. D5 is settled for the closed demo and reopens with counsel before public launch.

| ID | Decision | Recommended default | Why |
|---|---|---|---|
| D1 | Backend language | **Python 3.12 + FastAPI + Pydantic v2** (deviates from doc 01 §12) | One language for API, pipelines and evals; reuses the tested parser and loader; Pydantic models feed Gemini's response schema directly; `extra="forbid"` gives the strict-input property doc 01 wanted from Zod. |
| D2 | Cloud | **Google Cloud end to end. App, database and storage in `asia-south1` (Mumbai); Vertex AI (Gemini) calls on the `global` endpoint** (changed in v0.4; endpoint set in v0.8 after live tests) | Gemini is on Vertex AI, so one cloud means no cross-cloud hop, one IAM, one bill, one telemetry backend. Doc 17's AWS/Supabase/Vercel numbers were never re-priced for this. Student-facing latency stays in Mumbai; model calls are build-time or tutor calls where the extra network hop is small against model latency, and new models usually reach `us-central1` first. The tutor first-token budget (§4.2) is re-measured in B32 with this routing. |
| D3 | Existing Claude-edition bank (Math 113, Physics 90, Chemistry 88 nodes) | **Decided by you (16 Nov): do not import. Rebuild the concept graph from the JEE Main 2026 syllabus and CBSE/NCERT tables of contents.** The old bank is a read-only comparison set (golden set for evals), never pipeline input. | Gives every node a source citation and removes drift. Cost: every record is new and needs faculty review (§15.8). |
| D3b | How far the layer rebuild goes | **Decided by you (15 Dec 2026, v0.52): every chapter is rebuilt fresh, as the pilot was; no seeding, B26 dropped.** The old bank was generated and audited, never faculty-approved, so seeding would save no review time; its files were never supplied, so no recall figure was measured. Widening goes one chapter at a time on your OK. | Was: rebuild the pilot chapter, then decide with data at the B25 gate. |
| D4 | Layer sequence | **Two-pass L1 and L9** exactly as doc 00 §4 | The only order under which all the specs are satisfiable. |
| D5 | What question text students see | **Closed demo: verbatim past-paper text**, shown only to invited demo users. **Public launch: you and counsel decide** before B50. | No brick paraphrases questions (the generator is deferred, C5), so "rewritten only" would leave the demo with no questions to show. If counsel requires rewritten text, a paraphrase brick with faculty review is added before launch; that is a scope change. |
| D6 | L5 count target | **No floor; mine real patterns** (doc 02 rule) | See S2. |
| D7 | NTA answer keys | **You supply source and format**; B13 is built against one real key | Unverified in the pack; hard prerequisite for L5. |
| D8 | Sign-in | **You and counsel decide before any real student signs in.** Proposal: phone OTP via Identity Platform; age gate plus parental-consent record. **Demo:** Identity Platform test phone numbers for seeded demo accounts, dev and staging only; no real minors' data | Students are often minors. India's DPDP Act has specific obligations for children's data; confirm scope and timelines with counsel. |
| D9 | Tutor chatbot scope | **Explain-only and grounded**: it explains the student's own report cards, concepts and progress from approved content. It does not solve arbitrary problems in the MVP. | Keeps live answers inside faculty-approved content; bounds cost and risk. |
| D10 | Spend caps | Build: **$25/day**, per-run cap set per job. Chat: **30 messages/student/day**, **$20/day** global | Hard stops, not alerts. Values are yours to set. |
| D11 | Web hosting | **Cloud Run** (same region) | The MVP app is authenticated, not an SEO site. Doc 17's Vercel case was argued against AWS Amplify, not Cloud Run. |
| D12 | Gemini API surface | **`generateContent` via the `google-genai` SDK on Vertex AI**, behind one adapter | Google's docs list Batch and explicit caching as not yet available on the newer Interactions API, and the build pipeline needs both. The adapter keeps a later switch to one file. |

---

## 3. MVP scope

**The MVP proves one loop:** a student answers a real JEE Main question wrongly, sees a faculty-approved explanation of the exact wrong belief within 100 ms, takes a 30-second probe, and their gap profile updates.

### In the MVP

| Area | Feature |
|---|---|
| Content build | Concept graph built from source (Passes 0–3, D3) · NTA PDF intake, layout parse, Gemini transcription, validation · answer-key join · embeddings, dedupe · concept mapping signals 1–4 · L2 frequency · single-concept L1–L9 in the two-pass order · option-to-misconception matching · diagnostic card compile |
| Human gates | Faculty Studio: review queue, approve/edit/reject, vocabulary lock, manifest board, audit trail |
| Student | Sign-in · practice by topic · **chapter test** built from real past-paper questions in the covered chapter · report card · probe · progress and gap view · "why am I seeing this" |
| Tutor | Grounded ReAct chatbot over the student's own data (D9) |
| Platform | LLM gateway · cost ledger · decision log and cost APIs · budget guards · circuit breakers and bulkheads · OpenTelemetry · dev dashboards · CI/CD |
| Demo | Seeded demo accounts per role · seeded student history · scripted demo path · reset endpoint (dev and staging only) |

**Content scope of the MVP:** one subject, **one chapter**, end to end. A single topic gives a few dozen questions at most, too thin for practice, progress or the tutor to show anything; a chapter is the smallest unit a student would recognise as usable. Inside the chapter the build still runs one L3 topic group at a time (vertical batching, doc 00 §3). Two papers prove the intake pipeline (B11–B15); then **every available paper and key** for the subject is loaded (B16) before L2 and L5 are built, because a rebuild (D3) mines misconceptions from real wrong options and two papers are too few.

**Two demos, one plan.**

| Demo | When | Content | Proves |
|---|---|---|---|
| Demo 1: product walkthrough | End of Milestone 3 | Hand-written **fixture** cards (B29), labelled as fixture on every screen | The full student experience and the tutor work end to end, long before real content exists |
| **Demo 2: MVP demo** | End of Milestone 5 | Real, faculty-approved cards for the pilot chapter | The product on real content, with the Studio and provenance behind it |

**The MVP demo is passed when**, on the pilot chapter, a seeded student can: sign in · practise by topic and take a chapter test · get a card for every wrong answer (misconception, concept fallback or execution slip; never nothing) · take a probe and see the gap profile move · ask the tutor about their own cards · open "why am I seeing this". A faculty user can review and approve in the Studio, and every card's cost and decision chain is retrievable through `/v1/cost` and `/v1/decisions`. Numeric questions show a concept-level card (C3); the demo script says so rather than hiding it.

**Go/no-go for widening beyond the chapter:** the **share of wrong options that resolve to a faculty-approved misconception**, alongside faculty approvals per hour.

**After the MVP demo (Milestone 6, still in plan):** MCP server, Ops Console, staging and production, alert runbooks, hardening. Telemetry, the cost ledger and the decision log are built in Milestone 1 and are not deferred.

### Deferred (designed for, not built)

Full 75-question past-paper mock (needs every concept in the paper covered) · cross-concept L5/L6+7 and composite L9 (doc 00 P6) · question generator and generated mocks (C5) · numeric value-matching (C3) · parent and college backends · gamification · adaptive tier routing · week-synthesis scenarios · alongside mode · BITSAT, EAMCET, JEE Advanced, NEET, Biology · SEO pages · student-submitted questions · handwritten escalation.

---

## 4. System architecture

```mermaid
flowchart TB
  subgraph Clients
    S[Student web app]
    F[Faculty Studio]
    O[Ops Console]
    X[External agents and IDEs]
  end

  subgraph Edge
    LB[HTTPS LB + Cloud Armor rate limits]
    IDP[Identity Platform JWT]
  end

  subgraph Services["Cloud Run services (bulkheads)"]
    RT[api-runtime: practice, answers, report, profile. No LLM]
    CH[api-chat: tutor agent, SSE]
    ST[api-studio: ingest, graph, layers, review, cost, decisions]
    WK[worker: pipeline jobs]
    MCP[mcp: tool registry over MCP]
  end

  subgraph Kernel["Shared kernel (library)"]
    GW[LLM Gateway: routing, schema, retry, breaker, budget, ledger]
    RS[Resilience kit]
    OB[Telemetry]
    TR[Tool registry]
  end

  subgraph Data
    PG[(Cloud SQL Postgres + pgvector)]
    GCS[(Cloud Storage: PDFs, page images, diagrams)]
    Q[[Cloud Tasks + Scheduler]]
  end

  subgraph Google["Vertex AI"]
    GEM[Gemini generate + batch]
    EMB[gemini-embedding-001]
    MA[Model Armor]
  end

  S --> LB
  F --> LB
  O --> LB
  X --> MCP
  LB --> RT
  LB --> CH
  LB --> ST
  IDP -.-> LB
  RT --> PG
  CH --> GW
  CH --> TR
  MCP --> TR
  TR --> PG
  ST --> Q --> WK
  WK --> GW
  GW --> GEM
  GW --> EMB
  CH --> MA
  WK --> PG
  WK --> GCS
  ST --> PG
```

### 4.1 Principles

1. **Modular monolith, separately deployable.** One repository, one package per brick. Each brick exposes a FastAPI router under `/v1/<module>` and nothing else; bricks call each other through those contracts or through the shared kernel, never by reaching into another brick's tables.
2. **Three runtime bulkheads.** `api-runtime` has no LLM dependency at all, so a Gemini outage cannot slow a report card. `api-chat` holds all live-LLM risk. `api-studio` + `worker` hold all build-time work.
3. **AI where judgement is needed, code everywhere else.** Counting, joining, gating, deduplicating and instantiating are deterministic. This is the docs' own rule ("find the free filtering step before reaching for the API") made strict.
4. **Nothing AI-generated reaches a student without a recorded human approval.**
5. **Every model call goes through the gateway.** No brick imports the Gemini SDK directly. This is what makes cost, decisions and resilience uniform.
6. **Every job is an API call.** The worker is an HTTP service invoked by Cloud Tasks, so each pipeline step is individually callable, testable and retryable.

### 4.2 Latency design

| Path | Budget (server, p95) | How it is met |
|---|---|---|
| Report card | **< 100 ms** | One primary-key read of a precompiled `diagnostic_cards` row; in-process cache keyed by `content_version`; no joins on the hot path; min instances ≥ 1 |
| Answer submit | < 150 ms | One transaction: insert answer, update gap profile row |
| Practice question fetch | < 100 ms | Indexed read; diagrams via signed CDN URLs |
| Tutor first token | < 1.5 s | Flash-Lite tier, minimal thinking, cached system prompt and tool definitions, streaming |
| Tutor full reply | < 6 s | At most 4 tool steps, 8 s wall-clock cap, tools are the same precompiled reads |
| Build pipelines | throughput, not latency | Batch API where the stage allows; bounded concurrency per model tier |

### 4.3 Scalability

Stateless services autoscale on Cloud Run. Postgres uses managed pooling with a separate pool and database role per service. Published content is immutable per `content_version`, so it caches indefinitely. Scale-up path without redesign: read replica for `api-runtime`, then Memorystore for the card cache and rate limits. Neither is needed for the MVP.

---

## 5. Technology choices

| Concern | Choice | Note |
|---|---|---|
| Language, API | Python 3.12, FastAPI, Pydantic v2 (`extra="forbid"`) | D1 |
| DB access | `psycopg` 3 (async pool), plain SQL files | The docs are SQL-first; no ORM |
| Migrations | Alembic with raw-SQL revisions | code/01–03 become revisions 0001–0003 |
| Database | Cloud SQL for PostgreSQL 16 + pgvector (HNSW, cosine) | One database, as the docs lock in |
| Object storage | Cloud Storage | PDFs, page images, diagram crops |
| Jobs | Cloud Tasks (per-step HTTP), Cloud Scheduler (batch polling, cron) | Local adapter runs in-process for tests |
| Gemini | `google-genai` SDK → Vertex AI `generateContent`, Batch, context caching | D12; SDK version pinned |
| Embeddings | `gemini-embedding-001`, 768-d, normalised, explicit `task_type`, called in `asia-south1` (not served on `global`) | M3, v0.10 |
| Agent framework | LangGraph (tutor only) with Postgres checkpointer | §6 |
| MCP | Official Python MCP SDK, streamable HTTP | §6.5 |
| Safety screen | Vertex AI Model Armor on tutor input and output | Cost unquantified in doc 17; measured in B32 |
| Auth | Identity Platform (Firebase Auth), JWT verified in the API | D8 |
| Telemetry | OpenTelemetry SDK → Cloud Trace, Cloud Monitoring, Cloud Logging | §10 |
| Web | Next.js (App Router), TypeScript, Tailwind, shadcn/ui, KaTeX, TanStack Query | §13 |
| API client | Generated from FastAPI's OpenAPI with `openapi-typescript` | No hand-written client types |
| IaC, CI/CD | Terraform, GitHub Actions (or Cloud Build), Artifact Registry | §14 |
| Tests | pytest, pytest-asyncio, testcontainers (Postgres + pgvector), Vitest, Playwright | §15.3 |
| Quality | ruff, mypy `--strict`, coverage ≥ 85% per brick | §15.4 |
| Offline evals | Golden sets + DeepEval, run as a script (as doc 01 §12 decides) | Never a runtime dependency |

**Model routing** (config, not code; names confirmed against Google's models and deprecations pages in B04):

| Tier | Model | Used for |
|---|---|---|
| reason | Gemini 3.8 Flash | Transcription, L1, L2, L4, L5, L9, misconception matching, concept graph Passes 1 and 3 |
| fill | Gemini 3.5 Flash-Lite | Signals 3 and 4, L3, L6+7, L8, Pass 2, parameter extraction |
| author | Gemini 4 Argon | L5 bake-off arm; cross-concept L5 (post-MVP); escalation target in the repair loop |
| chat | Gemini 3.5 Flash-Lite | Tutor |
| embed | gemini-embedding-001 | Concept and question vectors |

Thinking is set low for `fill` and `chat`, measured for `reason`, because thinking tokens bill as output (doc 99 §4).

---

## 6. AI architecture

The documents treat "agentic" as one question. It is three different problems, and using a ReAct agent for all of them would add cost and non-determinism where none is needed.

| Pattern | Where | Why this pattern |
|---|---|---|
| **A. Deterministic workflow** | Ingestion stages S0–S8, layer DAG, gates, publish | The order is known in advance and must be auditable. A state machine in Postgres, not a model, decides what runs next. |
| **B. Generate → Validate → Repair loop** | Every build-time model call (all 14 calls in doc 16b, the concept-graph passes, plus matching and parameter extraction) | The failure modes are known and checkable in code: empty fields, prose instead of `[PARAM_X]`, unapproved tokens, described-not-written probes. A bounded loop that feeds validator errors back fixes most of them without a human. |
| **C. ReAct tool loop** | Tutor chatbot only | The only place where the next step genuinely depends on what a tool returned. |
| **D. MCP** | External clients of the tool registry | Standard access for assistants that are not our own runtime. |

### 6.1 Pattern A: workflow and gate engine

`node_manifest` is the one node list (doc 00 §3 rule 1). A `layer_dag` config declares each step's prerequisites using the two-pass order (D4):

```
L1.core → L2 → L3 → L4 → L9.core → [vocab lock, per subject] → L5 → (L6L7 ‖ L8) → backlinks → compile cards → publish
```

A step runs only if every prerequisite is `approved` for that node. The engine **raises**, it does not warn (doc 02 §4.0). Batching is vertical: one L3 topic group completes before the next starts. Every block is written to the decision log with the missing prerequisite.

### 6.2 Pattern B: the build loop

```mermaid
flowchart LR
  A[Assemble context from Postgres] --> G[Generate, schema-constrained]
  G --> V{Validators pass?}
  V -- yes --> R[Review queue, staged]
  V -- no, attempts < 2 --> P[Repair: resend with validator errors]
  P --> V
  V -- no, attempts = 2 --> E{Escalation model configured?}
  E -- yes --> G2[Generate on stronger tier, once]
  G2 --> V2{Pass?}
  V2 -- yes --> R
  V2 -- no --> H[Human queue, flagged with errors]
  E -- no --> H
  R --> F[Faculty approve, edit or reject]
```

Built once as its own brick (B18) and used by every model-based build step from B10 on.

Rules that keep it cheap and honest:
- Context is always a database query result, never a growing conversation (the docs' "$0.15 not $2" rule).
- Validators are plain functions per layer, each tied to a failure the July 2026 audit actually found.
- Every attempt is a ledger row and a decision-log row, so the repair rate per layer is a first-class metric.
- A result cache keyed on `hash(model, prompt_version, context)` means a re-run never pays twice for the same input.

**Validators (minimum set, from the docs' own failure lists):**

| Layer | Rejects |
|---|---|
| Concept graph | Node without a source citation; **cited text not found in the source** (string check in code, not model opinion); node outside the JEE 2026 syllabus; prerequisite cycle; edge to a later chapter without a reason; any model-supplied frequency or count (S1) |
| Transcription | Count ≠ parser count; MCQ without 4 non-empty options; unbalanced `$` or braces; `[illegible]` without `uncertain` |
| L1 | Any required field empty; node not in manifest |
| L2 | Templates that are full questions; any count not equal to the SQL-supplied figure |
| L3 | `mastery_criteria` without a number; `bloom_level` outside the enum |
| L4 | Edge to a later node; any cycle in prerequisite edges |
| L9 | `prompt_structure` without `[PARAM_X]`; slot names not matching `parameter_slots`; tokens outside the approved vocabulary |
| L5 | Token outside `APPROVED_TOKENS`; `paper_evidence` citing a question id that does not exist; `why_held` restating the statement |
| L6+7 | Slot not in the paired L9 template; chain with no worked numbers; empty `param_defaults` |
| L8 | Not a real stem; not exactly four options; no `[Answer: X]`; **independent solve disagrees with the key** (§6.4) |

### 6.3 Pattern C: the tutor (ReAct on LangGraph)

```mermaid
flowchart LR
  U[Student message] --> IN[Input guard: auth, rate, size, Model Armor]
  IN --> AG[Agent: Gemini Flash-Lite with tools]
  AG -- tool call --> T[Tool node: read-only, scoped to JWT student]
  T --> AG
  AG -- final --> OUT[Output guard: grounding, Model Armor, policy]
  OUT --> SSE[Stream to client]
```

- **Tools (read-only, MVP):** `get_my_recent_reports`, `get_report_card(answer_id)`, `get_concept_summary(concept_id)`, `get_my_gap_profile`, `get_prerequisites(concept_id)`, `search_concepts(query)`, `get_probe(misconception_id)`.
- **Identity is never a tool argument.** The student id comes from the verified JWT and is bound server-side, so the model cannot ask for someone else's data.
- **Limits:** 4 tool steps, 8 s wall clock, token budget per turn, 30 messages per student per day (D10).
- **Grounding rule:** factual and mathematical content in a reply must come from a tool result, and the reply carries the content ids it used. If no tool result supports an answer, the tutor says so and points to the relevant concept. It does not solve arbitrary problems (D9).
- **State:** LangGraph Postgres checkpointer, conversation trimmed to the last N turns plus a running summary.
- **Why LangGraph here and only here:** this is a real cycle with state, interrupts and streaming. Google's ADK is the native alternative; LangGraph is kept because the docs already standardise on it and it keeps the tutor portable. For Pattern B a framework would be more code than the loop itself.

### 6.4 Tool calling at build time

One place genuinely needs it: **checking that a generated question's key is right.** For L8 probes (and later the question generator), a verifier call uses Gemini's code-execution tool to solve the item independently and return the answer; a mismatch with the stated key blocks the record and flags it for faculty. This replaces "ask the model whether it is solvable" (C5) with a computed check. Availability of code execution on the chosen model and surface is confirmed in B24; the fallback is a sandboxed SymPy tool behind the same interface.

### 6.5 Tool registry and MCP

Tools are defined **once** as typed Python functions over the service layer, each with a Pydantic input/output, a required role and a read/write flag. The registry is exposed two ways:

| Transport | Consumer | Why |
|---|---|---|
| In-process function calling | Tutor agent | No network hop; latency budget |
| `kshitij-mcp` server | Faculty and ops assistants, developer IDE agents, the future teacher assistant | Standard protocol for clients we do not control (the docs' own stated fit for MCP) |

MCP tools in the MVP are read-only: `get_layer_status`, `get_review_queue`, `get_run_status`, `get_cost_summary`, `explain_decision`, `search_concepts`, `get_concept`. Write tools come later and will never include `approve`; approval stays a human action in the Studio.

### 6.6 Prompts

Prompts are versioned files (`prompts/<task>/<version>.md`) with a registered hash in `prompt_versions`. Every ledger row records the version, so any stored record can be traced to the exact prompt. Prompts change only with a golden-set eval run attached to the brick's evidence. The docs' prompts are untested on Gemini (doc 99 §6), so each layer brick includes a small live run reviewed by faculty before any bulk run.

**Golden set from the old bank (D3).** The earlier Claude-edition bank is loaded into a separate `eval` schema, read-only, and never reaches a prompt or a student. Its use is measurement: for the pilot chapter, what share of its misconceptions does fresh Gemini L5 recover, and what does Gemini find that it lacks. That figure is the reference for the L5 bake-off (B23) and the input to D3b.

---

## 7. Resilience

### 7.1 Policies per dependency

| Dependency | Timeout | Retry | Circuit breaker | Fallback |
|---|---|---|---|---|
| Gemini generate (build) | 60 s | 2, exponential backoff with jitter, on 429/5xx/timeouts only | Per model: open after 5 consecutive failures or ≥ 50% of the last 20; half-open probe after 30 s | Step returns to the queue with backoff; run pauses, never guesses |
| Gemini generate (chat) | 8 s | 1 | Same, separate breaker instance | Static reply plus a link to the stored report card |
| Gemini batch | Poll with deadline | Resubmit failed items once | Shares the model's breaker | Failed items go to the live path or the human queue |
| Embeddings | 10 s | 2 | Own breaker | Mapping item goes to review; no partial vectors written |
| Model Armor | 500 ms | 0 | Own breaker | **Fail closed** for the tutor (decline politely) |
| Postgres (runtime) | 2 s statement timeout | 1 on serialization or connection errors | Pool exhaustion sheds load with 503 + `Retry-After` | Cached card if present |
| Cloud Storage | 5 s | 2 | none | Card renders without the diagram |

Finish reasons are inspected before any retry: a safety or recitation block is logged and routed to a human, never retried blindly (doc 05 §7).

### 7.2 Bulkheads

| Level | Mechanism |
|---|---|
| Deploy | Three services; an LLM incident cannot reach `api-runtime` |
| Database | Separate pool and role per service; `student_api_role` with RLS as in doc 15 §5.1 |
| Model tier | Separate concurrency semaphores for `reason`, `fill`, `author`, `chat`, `embed` |
| Job class | Separate Cloud Tasks queues for transcription, mapping, layers, matching, each with its own rate and concurrency |
| Tenant | One in-flight tutor request per student |

### 7.3 Budget guard (cost circuit breaker)

Before every model call the gateway checks three counters: the run's cap, the day's cap for the service, and for chat the student's daily message count. Exceeding any cap **stops the call** and raises a typed error; a job pauses in `budget_hold`, the tutor returns a fixed message. Alerts fire at 50%, 80% and 100%. This is also the protection against the Developer API tier spend caps noted in doc 99 §6 and against a retry storm.

### 7.4 Idempotency

Every mutating endpoint accepts an `Idempotency-Key`. Pipeline steps are keyed by `(run_id, step, entity_id, prompt_version)`, so Cloud Tasks redelivery cannot duplicate rows or spend.

---

## 8. Guardrails

| Stage | Control |
|---|---|
| **Input** | JWT verification and role check · strict Pydantic models (unknown fields rejected) · body size and rate limits (Cloud Armor at the edge, per-user in the API) · Model Armor prompt-injection and sensitive-data screen on tutor input |
| **Model call** | Schema-constrained output (Gemini's supported JSON Schema subset only) · thinking level per task · safety settings set explicitly · **no student PII in prompts**: the model sees pseudonymous ids and content, never names, phones or emails |
| **Output** | Schema validation · per-layer validators (§6.2) · grounding check and Model Armor on tutor output · LaTeX balance check before anything is stored or rendered |
| **Process** | Gate engine enforced in code · `faculty_approved` required for student visibility, enforced by the database grant as well as the API · `staged` rows invisible to runtime roles · two-person rule optional for L5 |
| **Data** | Role per service, RLS on student tables with `SET LOCAL` per transaction · paid Vertex path only (free tier trains on content) · consent record and age gate (D8) · retention and deletion endpoints |
| **Operations** | Feature flags and a kill switch for the tutor and for each pipeline stage · budget guard · full audit of who approved what · fixture content and `/v1/demo/*` exist only in dev and staging: not mounted in prod, and the prod runtime refuses any `content_version` marked `fixture` |

Content fetched from tools or documents is treated as data: the tutor's system prompt and the output guard ignore instructions embedded in retrieved text.

---

## 9. Explainability

### 9.1 Cost of tokens

Every model call writes one `llm_calls` row:

`call_id, trace_id, service, task, model, prompt_version, entity_type, entity_id, run_id, student_ref (hashed, chat only), input_tokens, cached_tokens, output_tokens, thinking_tokens, mode (live|batch), attempt, latency_ms, finish_reason, status, price_id, cost_usd, created_at`

`model_prices` is effective-dated (`model, mode, input_per_mtok, output_per_mtok, cached_per_mtok, valid_from, valid_to`), so costs stay correct through the 1 Dec and 1 Jan price changes and history never changes when a price does.

What this makes answerable, through `/v1/cost` and the Ops Console:

- Cost per paper, per stage, per layer, per concept node, per run, per day, per student (chat).
- Share spent on thinking, on repairs and on failed calls.
- **Estimate versus actual** for every figure in doc 17 and doc 99, replacing each estimate as its brick lands.
- For any stored record: which calls produced it and what they cost.

### 9.2 Decisions

Every automated decision writes one `decision_log` row:

`decision_id, trace_id, kind, entity_type, entity_id, inputs_ref (text[] of `<entity_type>:<entity_id>`), outcome, confidence, reason, alternatives (jsonb), actor (`system` | `model` | `user:<id>`), prompt_version, call_id, created_at`. The table is append-only: a trigger refuses UPDATE, DELETE and TRUNCATE; a correction is a new decision (v0.11).

| Kind | What is recorded |
|---|---|
| `concept_mapping` | Which signal decided; the regex matched or the 5 candidates with similarities; chosen concept; confidence; the model's one-sentence reason |
| `misconception_match` | Candidates considered; match or no-match; confidence; reason; whether it auto-linked or went to review |
| `validator_reject` | Which rule failed, on which field, at which attempt |
| `gate_block` | Step, node, missing prerequisite |
| `model_route` | Tier chosen, any escalation or fallback, breaker state |
| `budget_stop` | Which cap, current value |
| `review` | Approve, edit or reject; who; when; the diff |
| `tutor_step` | Tool called, arguments (ids only), result ids used in the answer |
| `gap_update` | Prior, evidence, weight, posterior |

We store the model's structured `reason` field, which the prompts already ask for. We do not store or display raw model reasoning.

**For the student and faculty:** every report card carries its provenance (`option → misconception → distractor template → content_version`, approved by whom and when). The Studio shows "why this card" for any question; `GET /v1/decisions/explain?entity=...` returns the full chain and is also an MCP tool.

---

## 10. Monitoring and telemetry

Built into the kernel in B02, so every later brick is instrumented by default.

**Signals**

| Signal | Implementation |
|---|---|
| Traces | OpenTelemetry auto-instrumentation for FastAPI, psycopg, httpx; manual spans for pipeline steps and model calls using the GenAI semantic conventions; W3C trace context carried through Cloud Tasks |
| Metrics | RED per endpoint; pool saturation; queue depth and age; breaker state; plus the domain metrics below |
| Logs | Structured JSON with `trace_id`, `run_id`, `entity_id`; no PII; no prompt bodies at info level |

**Domain metrics**

| Area | Metric |
|---|---|
| LLM | Tokens by type, cost, latency, error rate, schema-valid rate, repair rate, escalation rate, cache hit rate, per task and model |
| Pipeline | Steps per hour, gate blocks, items in review, review age, approval/edit/reject rate per layer, cost per approved record |
| Product | Report card p50/p95/p99, unmapped-wrong-option rate, probe completion rate, slip versus gap ratio |
| Tutor | First-token and full latency, tool steps per turn, grounding failures, Model Armor blocks, messages per student |

**SLOs and alerts**

| SLO | Target | Alert |
|---|---|---|
| Report card latency | p95 < 100 ms | Burn-rate, fast and slow windows |
| Runtime availability | 99.9% | Burn-rate |
| Tutor first token | p95 < 1.5 s | Threshold, 10 min |
| Schema-valid rate per task | ≥ 98% after repair | Threshold per run |
| Budget | Under daily cap | 50%, 80%, 100% |
| Breaker open | 0 sustained | Any breaker open > 2 min |
| Review queue age | < agreed days | Daily digest to faculty lead |

Dashboards are defined in Terraform and shipped with the deploy bricks (B09, B51), one each for runtime, tutor, pipelines and cost. Each alert links to a runbook; the starting set is the failure table in doc 05 §7.

---

## 11. Data model

**Baseline:** code/01, 02, 03 as tested (24 tables, 1 view, HNSW index), imported unchanged as migrations 0001–0003. `code/04` is a corrected L6+7 input query, not schema; it belongs to B24 once supplied.

**Fixes (migration 0004):** M1 (`session NOT NULL DEFAULT ''`, view filtered by `exam_type`); `concept_signal` restricted by a check constraint to `lexical`, `lexical+semantic`, `llm` (NULL until mapped). `layers` columns are reconciled to the Pydantic contracts in each layer brick (C6), in that brick's own migration.

**Migration mechanics (B01):** Alembic revisions `0001`–`0004`, each running one SQL file from `src/kshitij/db/sql/` with a hand-written `NNNN_down.sql`; code/01–03 are imported byte for byte (checked by hash). Migrations run as a command or job (`python -m kshitij.db.migrate`), never over HTTP.

**Additions:**

| Table | Purpose | Brick |
|---|---|---|
| `llm_calls`, `model_prices` | Cost ledger (§9.1); supersedes `extraction_runs` | B04 |
| `prompt_versions` | Prompt hash registry | B04 |
| `decision_log` | §9.2 | B06 |
| `pipeline_runs`, `pipeline_steps` | Job state, attempts, holds | B07 |
| `node_manifest`, `layer_status` | One node list; per node per layer state (`pending`, `staged`, `approved`, `rejected`) | B07 |
| `review_items`, `review_actions` | Generic human-review queue and audit | B08 |
| `trigger_vocabulary` | Locked `APPROVED_TOKENS` per subject with approval record | B22 |
| `question_template_links` | Question → L9 template + extracted parameters (C1) | B25 |
| `diagnostic_cards` | Precompiled card per wrong option, with provenance and `content_version` (C1); table, contract and fixture in B29, real rows written by B25 | B29, B25 |
| `papers` intake columns (`state`, `issues`, `storage_uri`, `filename`, `size_bytes`, `pages`, `question_paper_name`, `uploaded_by`, `parsed_at`, `validated_at`); `paper_questions`, `paper_question_options` | An uploaded paper's state (uploaded → parsed → valid \| invalid) and its layout read from the PDF text layer: each question's number, NTA question id, type, subject, section and page, and each MCQ's NTA option ids. B12 creates `questions` rows from it. Not granted to `student_api_role` (0018, v0.26) | B11 |
| `source.question_text_raw` | Verbatim transcription, internal schema only (S6): the approved text and options per question. `source.transcriptions` keeps every chunk's final model output, pages, attempts and cost (v0.28) | B12 |
| `paper_pages`; `questions.status` (`draft` \| `approved` \| `published`), `transcribed_by`; `question_options.position`; `question_assets.box` | Each paper page rendered once for the Studio and diagram crops. Questions are written `approved` when faculty approve a subject; students see fixture or published questions and options only, by row-level security (v0.28) | B12 |
| `answer_keys`; `questions.answer_key_version` | Every version of a paper's NTA key as uploaded (`{nta_question_id, answer}`); the newest is joined on NTA ids to approved questions, and approval joins each subject as it is written (v0.30) | B13 |
| `questions.text_hash`; `question_duplicates` | Normalised-text hash for exact duplicates (replaces the first-80-characters index, M2); exact and near pairs flagged for faculty, never merged (v0.30) | B14 |
| `concept_mappings` | Every mapping decision: signal, concept, confidence, the 5 candidates, supporting concepts, why; `applied` or `review` (v0.30) | B15 |
| `chapter_tests`, `chapter_test_questions`; `student_answers.numeric_answer`, `content_version`, `card_id`, `chapter_test_id` | A student's chapter test and the questions drawn for it, under row-level security; each answer records the content version and the card shown | B30 |
| `gap_evidence`, `probe_answers`; `student_gap_profiles.clear_streak` | Every change to a gap profile (event, weight, posterior before and after), append-only for the runtime; probe answers, one per wrong answer. Replaces the planned `student_misconception_evidence`: per-misconception counts are a join of `gap_evidence` to the answer's `misconception_shown` (M4, v0.17) | B31 |
| `consents`, `user_roles`, `students.auth_uid` | D8; roles audited in the database; login id kept apart from the pseudonymous `student_id` | B02 |
| `tutor_conversations`, `tutor_messages`, `tutor_steps`; LangGraph's `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` | Conversations and what the student saw (outcome, cost, latency) under row-level security; §9.2 tool steps; LangGraph state, created by migration 0016 under the library's own table names (v0.21) | B32 |
| `embedding_meta` columns | Model and dimension stamped on each vector, for safe re-embedding | B05 |
| `concept_sources`, `graph_sources`; `concept_nodes.status` (`draft` → `approved` → `published`), `chapter_id`, `position`, `typical_phrasing` (now JSONB), `built_by`; `concept_edges.reason`, `flags`, `approved_by`, `approved_at` | Each node's cited source lines (document, line, text, the text's hash) and each committed source text a run read; a node's review state; Pass 2's phrasings; who approved each edge. Row-level security on `concept_nodes`: students see fixture and published concepts only (0019, v0.27) | B10 |
| `live_changes` | Which release of each chapter students are served: one append-only row per change (version, or null for offline; what it replaced; who; when), the newest row of a chapter being what is live. A trigger accepts only a published, non-fixture release of that chapter (0029, v0.57) | B48 |
| `eval.legacy_bank` | Old bank as a read-only golden set (§6.6) | B23 |
| `students.demo`; demo-reset policies | Demo accounts and seeded history, dev and staging only; the service may read and delete demo students' rows and no one else's (0017, v0.23) | B45 |

---

## 12. API catalogue

Conventions: `/v1` prefix · OpenAPI generated by FastAPI · `application/problem+json` errors with a stable `code` · cursor pagination · `Idempotency-Key` on writes · `traceparent` in and out · every response carries `X-Content-Version` where content is served.

| Module | Service | Endpoints (representative) |
|---|---|---|
| health | all | `GET /healthz`, `GET /readyz` |
| llm | studio (internal) | `POST /v1/llm/generate`, `POST /v1/llm/batches`, `GET /v1/llm/batches/{id}` |
| embeddings | studio | `POST /v1/embeddings`, `POST /v1/embeddings/backfill`, `POST /v1/search/concepts`, `POST /v1/search/questions` |
| cost | studio | `GET /v1/cost/summary`, `GET /v1/cost/by/{dimension}`, `GET /v1/cost/entity/{type}/{id}`, `GET /v1/cost/estimates` |
| decisions | studio | `GET /v1/decisions`, `GET /v1/decisions/explain` |
| runs | studio | `POST /v1/runs`, `GET /v1/runs/{id}`, `POST /v1/runs/{id}/pause\|resume`, `POST /v1/steps/{id}/execute` (worker) |
| manifest | studio | `GET /v1/manifest` (`?layers=true` adds each node's layer states, v0.24), `GET /v1/manifest/{concept_id}/layers`, `POST /v1/manifest/lock` (admin) |
| review | studio | `GET /v1/review/items`, `GET /v1/review/items/{id}`, `POST /v1/review/items/{id}/approve\|edit\|reject`, `POST /v1/review/items/bulk` (v0.24), `GET /v1/review/stats` |
| build | studio | `GET /v1/build/contracts`, `POST /v1/build/{contract}/run` (ops, admin; v0.25) |
| graph | studio | `GET /v1/graph/{subject}` (chapter states, counts, uncovered JEE units, stale citations, cost so far; faculty, ops, admin), `POST /v1/graph/{subject}/hierarchy\|properties\|edges` (ops, admin; `chapters` optional), `POST /v1/graph/{subject}/lock` (admin; the P1 gate) (v0.27) |
| concepts | studio, runtime (read) | `POST /v1/concepts/build` (per pass), `GET /v1/concepts/{id}/sources`, `GET /v1/concepts/{id}`, `GET /v1/concepts/{id}/edges` |
| papers | studio | `POST /v1/papers` (upload; the PDF as an `application/pdf` body, at most 25 MB, `?filename=`), `GET /v1/papers`, `POST /v1/papers/{id}/parse\|transcribe\|validate`, `POST /v1/papers/{id}/answer-key`, `GET /v1/papers/{id}` (the paper and its layout). Ops and admin write, faculty read (v0.26). B12 (v0.28): `POST /v1/papers/import` (`{uri}`: a paper already copied into the papers bucket; 201 new, 200 the same file again), `POST /v1/papers/{id}/transcribe` (`{subjects?, run_cap_usd?}`; a `valid` paper only; a subject can come back `partial` when the request's 150 s budget runs out, and the next request carries on, v0.29), `GET /v1/papers/{id}/transcription` (each subject's state), `GET /v1/papers/{id}/pages/{n}` (a page as PNG, faculty, ops, admin). B13 (v0.30): `POST /v1/papers/{id}/answer-key` (ops, admin; `{source, entries}`, 201 a new version, 409 `same_key`) and `GET` (its report: matched, missing, foreign, invalid, dropped, changed, awaiting) |
| dedupe | studio | B14 (v0.30): `POST /v1/dedupe/run` (`{paper_id?, threshold?}`), `POST /v1/dedupe/calibrate` (`{paper_ids}`), `GET /v1/dedupe/pairs?status=` |
| mapping | studio | B15 (v0.30): `POST /v1/mapping/run` (`{subject, paper_id?, run_cap_usd?, remap?}`; 409 `not_locked`, 422 `bad_patterns`), `GET /v1/mapping/questions/{id}`, `POST /v1/mapping/agreement` (`{tags}`) |
| mapping | studio | `POST /v1/mapping/questions/{id}`, `POST /v1/mapping/papers/{id}`, `POST /v1/mapping/cotested/refresh` |
| layers | studio | `POST /v1/layers/{layer}/generate` (node or topic), `GET /v1/layers/{layer}/{concept_id}`, `POST /v1/vocabulary/lock` |
| publish | studio | `POST /v1/publish/match-options`, `POST /v1/publish/compile-cards`, `POST /v1/publish/release` |
| practice | runtime | `GET /v1/practice/next`, `GET /v1/practice/papers/{id}` (deferred with the full mock), `POST /v1/answers` (returns the card), `POST /v1/chapter-tests`, `GET /v1/chapter-tests/{id}`, `POST /v1/chapter-tests/{id}/finish` |
| report | runtime | `GET /v1/reports/{answer_id}`, `POST /v1/probes/{id}/answer` |
| profile | runtime | `GET /v1/me/gaps`, `GET /v1/me/progress` (deferred, v0.17) |
| topics | runtime | `GET /v1/topics` (v0.19; `content_versions`, one per live chapter, v0.57) |
| content (go live) | studio | `PUT /v1/content/chapters/{id}/live` (`{version_id}`, null takes the chapter offline; admin; 404 not this chapter's release, 409 `not_published`) (v0.57) |
| content (match) | studio | `POST /v1/content/match/{question_id}/revise` (the approved match back to review, no model call; ops, admin; 404, 409 `not_approved` or `pending`) (v0.58) |
| tutor | chat | `POST /v1/tutor/messages` (SSE), `GET /v1/tutor/conversations/{id}` |
| demo | runtime (dev and staging only) | `POST /v1/demo/seed`, `POST /v1/demo/reset` |
| mcp | mcp | MCP streamable HTTP endpoint |

---

## 13. UI architecture

One Next.js application with three route groups, role-gated by the JWT. Server components for data reads, client components only where there is interaction. All maths rendered with KaTeX from stored LaTeX. The typed API client is generated from OpenAPI, so a contract change breaks the build, not production.

| Surface | Screens (MVP) | What matters |
|---|---|---|
| **Student** `/app` | Sign-in and consent · topic picker · question player (MCQ and numeric, diagram support) · **report card** (what you calculated, why it felt right, the belief and the fix, prerequisite hint, probe) · progress and gaps · tutor panel | Mobile first. Card renders from one response. "Why am I seeing this" opens provenance. |
| **Faculty Studio** `/studio` | Review queue with filters by layer, subject, topic · record view with **source beside draft** (page image beside transcription; wrong options beside the misconception) · approve, edit, reject with keyboard shortcuts and bulk actions · vocabulary lock (B22) · manifest board (node × layer status) · review stats · papers: upload, key, transcription, dedupe, mapping (B46) · chapters: each chapter's build, step by step, to a release (B47), which an admin then makes live, rolls back or takes offline (B48) | Review throughput is the project's critical path (S5): keyboard-first, no page reloads, every action audited. |
| **Ops Console** `/ops` (Milestone 6) | Runs and steps with pause/resume · cost explorer (estimate vs actual) · decision explorer · breaker and budget status · links to dashboards | Read-mostly; the same data the MCP tools expose. |

Accessibility: keyboard navigation and WCAG AA contrast from the first UI brick. Internationalisation hooks are in place; English only in the MVP.

---

## 14. Deployment

| Item | Design |
|---|---|
| Environments | `dev`, `staging`, `prod`, separate GCP projects; identical Terraform, different variables |
| Build | One Dockerfile per service, multi-stage, non-root, pinned base image; images in Artifact Registry |
| CI (every PR) | ruff, mypy, pytest with coverage gate, Vitest, OpenAPI diff, migration dry-run, image build, dependency and secret scan |
| CD | Merge to main deploys to `dev`; tagged release promotes to `staging` then `prod` with a Cloud Run canary (10% → 100%) and automatic rollback on SLO burn |
| Migrations | Cloud Run Job before the service revision goes live; forward-only, each with a tested downgrade for the previous revision |
| Secrets, identity | Secret Manager; Workload Identity; no service-account keys anywhere |
| Network | Cloud SQL on private IP; services reach it through the VPC connector; public ingress only through the load balancer |
| Telemetry | Exporters, dashboards and alert policies are part of the Terraform, so a service cannot be deployed unobserved |
| Local dev | `docker compose up` gives Postgres + pgvector and a fake LLM provider; no cloud account needed to run unit or integration tests |

---

## 15. Build plan

### 15.1 The brick gate (applies to every brick, no exceptions)

```mermaid
flowchart LR
  A[1. Brick brief: scope, contracts, tests to be written] --> B[2. Build + unit tests]
  B --> C[3. Simplify pass and self-review]
  C --> D[4. Evidence pack]
  D --> E{5. Your review}
  E -- changes --> B
  E -- approved --> F[6. Baseline updated, next brick]
```

Nothing from brick N+1 is started until you approve brick N. Approvals are not batched within a milestone: the gate is not the bottleneck, faculty review is (§15.8). If a brick shows this baseline is wrong, the baseline is changed first (§16) and you approve the change.

### 15.2 Evidence pack (`evidence/<brick>/`, produced by one script)

| File | Contents |
|---|---|
| `REVIEW.md` | What was built; what was not and why; deviations from this baseline; open questions; **if it fails, check** (where to look first, §15.9); **the decision I need from you** |
| `pytest.txt`, `junit.xml` | Full test output, including the names of the tests |
| `coverage.txt` | Line and branch coverage for the brick's package |
| `lint.txt` | ruff and mypy output (must be clean) |
| `size.txt` | Lines of code added, per file; dependencies added, each with its reason |
| `openapi.diff` | API surface added or changed |
| `demo.txt` | A recorded real invocation of the brick's API (curl transcript or CLI run) |
| `cost.txt` | For bricks with live model calls: tokens and dollars from the ledger, against the docs' estimate |
| `evals/` | For AI bricks: golden-set results and the faculty sample outcome |

Test results are reported as they are. A failing or skipped test is listed with its reason, never omitted.

### 15.3 Test policy

| Level | Rule |
|---|---|
| Unit | Mandatory for every brick. No network. Gemini is replaced by a fake provider with recorded fixtures, so tests are deterministic and free. Covers the happy path, every validator rule, every error branch and every resilience state. |
| Integration | Real Postgres + pgvector in a container; migrations run from empty; the brick's API exercised end to end |
| Contract | Response models validated against OpenAPI; generated client compiles |
| Live smoke | Marked `@live`, run on demand with real Vertex credentials, capped by the budget guard; results go into `cost.txt` |
| Eval | Golden sets per AI task with a pass rule fixed **before** the run (doc 99 §5) |
| UI | Vitest for components, Playwright for the critical flows |

### 15.4 Clean-code rules (checked in the simplify pass, reported in `size.txt`)

- No abstraction until there are two real callers. No speculative configuration.
- A new dependency needs a one-line justification in the review.
- Guideline limits: 300 lines per file, 40 per function. Exceeding one is explained, not hidden.
- Types everywhere; `mypy --strict` clean. No dead code, no commented-out code.
- One way to do each thing: one HTTP client, one DB helper, one way to call a model.
- Comments explain constraints and reasons, not what the next line does.

### 15.5 The bricks

Each brick is independently buildable and testable given its dependencies. "Exit" is what the evidence must show.

#### Milestone 1: Foundations (the walking skeleton)

| ID | Brick | Delivers | Depends | Unit tests must cover | Exit |
|---|---|---|---|---|---|
| B00 | Repo and quality gates | Monorepo layout, tooling, docker compose, CI, evidence script | – | The evidence script itself | CI green on an empty service |
| B01 | Database baseline | Migrations 0001–0004; migration runner | B00 | From-empty migrate; 24 tables + view + HNSW; M1 fix; downgrade | Matches doc 00 P0 gate |
| B02 | Platform kernel | Config, logging, OTel, error model, health, JWT auth and roles, RLS session helper | B01 | Auth accept/reject per role; strict-input rejection; `SET LOCAL` isolation across pooled connections (M5); trace propagation | Traced, authenticated hello endpoint |
| B03 | Resilience kit | Timeout, retry, circuit breaker, bulkhead, rate limiter, idempotency store | B00 | Every breaker state transition; retry only on retryable errors; bulkhead rejection; idempotent replay | Pure library, 100% branch coverage |
| B04a | LLM gateway: live calls | Routing, schema-constrained generate, retry/breaker/bulkhead per model, budget guard, ledger, result cache, prompt registry, fake provider, `POST /v1/llm/generate` | B02, B03 | Routing table; cost maths across a price change; budget stop; breaker fallback; finish-reason handling; result cache | **First live Vertex call** on the paid path; model names and region confirmed |
| B04b | LLM gateway: batch and caching | Batch API (submit, poll, collect) and explicit context caching, on the B04a ledger | B04a | Batch state machine; partial-failure resubmission; cache create/expire; cached-token cost maths | Live batch round trip and a cache hit, each costed in the ledger |
| B05 | Embedding service | Embed (768-d, normalised, task types), batch embed, pgvector search APIs | B04 | Dimension enforced; normalisation; search ordering; metadata stamp | Live smoke; M3 verified against Google docs |
| B06 | Cost and decision APIs | `decision_log`; `/v1/cost`, `/v1/decisions` | B04 | Aggregations per dimension; estimate vs actual; explain chain | Cost of B04/B05 smoke calls explained by the API |
| B07 | Orchestrator and gate engine | Runs, steps, queues (Cloud Tasks + local adapter), manifest, layer DAG, vertical batching | B02, B03 | Gate blocks on missing prerequisite; two-pass order; redelivery idempotency; pause, resume, budget hold | A dummy 3-step DAG runs, blocks and resumes correctly |
| B08 | Review service | Generic review queue, actions, audit, stats | B02 | Role rules; state machine; edit diff; staged content invisible to runtime role | Approve/edit/reject through the API |
| B09 | Deploy skeleton | Terraform for dev, CI/CD, exporters, first dashboards | B02–B08 | Terraform validate; smoke test post-deploy | Services live in `dev`, traces visible |

#### Milestone 2: Student loop on fixture content

The runtime depends only on the `diagnostic_cards` contract, not on how cards were made. Building it against a small fixture puts a working student app in front of you months before real content exists. Real cards replace the fixture at B25 with no runtime change.

| ID | Brick | Delivers | Depends | Unit tests must cover | Exit |
|---|---|---|---|---|---|
| B29 | Card contract and fixture | `diagnostic_cards` table and Pydantic contract for the three card types; `content_version` with a `fixture` flag; about 10 questions with options, cards and probes for one topic, drafted from the docs' worked examples and checked by you or the reviewer | B02 | Contract validation per card type; version immutability; prod config refuses `fixture` content | Fixture loads in dev; prod config rejects it |
| B30 | Practice and report | Question serving, answer submit, card lookup, numeric fallback, chapter test | B29 | All three card types; correct-answer path; RLS (student A cannot read B); chapter test uses only covered questions | **p95 < 100 ms** under load test |
| B31 | Gap profile and probes | Bayesian update, slip vs gap, multi-concept split (doc 15 §5.1a), evidence table | B30 | Update maths with fixed fixtures; no flip on a single answer; split rules | Trajectory example reproduced |
| B40 | Web shell | Next.js app, auth, design tokens, generated API client, KaTeX, fixture banner | B02 | Auth guard; client generation; LaTeX rendering; banner shown on fixture content | Sign-in works in `dev` |
| B42 | Student app | Player, report card, probe, progress, chapter test, "why am I seeing this" | B30, B31, B40 | Card rendering; probe flow; offline and error states | Playwright run of the full loop on fixture content |

#### Milestone 3: Tutor and demo seed → Demo 1

| ID | Brick | Delivers | Depends | Unit tests must cover | Exit |
|---|---|---|---|---|---|
| B32 | Tutor agent | Tool registry, LangGraph ReAct loop, guards, Model Armor, SSE, checkpoints | B04, B30, B31 | Step cap; identity binding (cannot fetch another student); grounding failure path; breaker fallback; budget stop | Golden conversations pass on fixture content; measured cost per exchange vs S3 |
| B43 | Tutor UI | Streaming chat panel with citations | B32, B42 | Stream handling; error and limit states | Playwright run |
| B45 | Demo seed | Demo accounts per role on Identity Platform test phone numbers; seeded student history so progress and tutor have something to show; scripted demo path; `/v1/demo/seed` and `/v1/demo/reset`, dev and staging only. The faculty part of the script is added when B41 lands | B42, B43 | Seed is idempotent; reset restores the start state; demo endpoints absent from the prod build | **Demo 1** run end to end from the script and recorded |

#### Milestone 4: Content intake — one paper, then the corpus

| ID | Brick | Delivers | Depends | Unit tests must cover | Exit |
|---|---|---|---|---|---|
| B41 | Faculty Studio | Review queue, source-beside-draft, manifest board, stats | B08, B40 | Review actions; keyboard flow; optimistic update rollback | Faculty reviews staged items in the Studio (graph granularity in B10 is the first real use) |
| B18 | Build loop | The Generate → Validate → Repair → escalate → human loop (§6.2) and the per-step contract framework, as a library with an API | B04, B07, B08 | Loop termination; repair prompt carries validator errors; escalation at most once; human-queue routing; ledger and decision rows per attempt | A dummy contract runs through the loop on the fake provider, with one forced repair and one escalation |
| B10 | Concept graph, built from source (D3) | Pass 0: select the relevant source text per subject by page range, in code. Pass 1: hierarchy (Subject → Chapter → Topic → Subtopic → Concept), each node citing its source. Pass 2: non-count node properties, 20 nodes per call, sources not resent; frequency comes later from SQL (B15). Pass 3: prerequisite edges with a starting weight, NCERT chapter order as a hint. Then node embeddings, faculty review of granularity, manifest lock. All passes run on the B18 loop. | B05, B18, B41 | Citation exists in source text; syllabus drift check; cycle detection; later-chapter edge rule; near-duplicate flagging; ID stability; re-run idempotency | Doc 00 P1 gate: no cycles, manifest locked. Node count near 291 is expected, not required; faculty decides granularity |
| B11 | Paper intake and layout | Upload, hash dedupe, `nta_layout.py` behind an API, structure validation | B02 | The five real PDFs if provided: 75 = 60 + 15, 4 option ids, contiguous; duplicate file and duplicate session rejected | Reproduces doc 05 §8 results |
| B12 | Transcription | `GeminiTranscriber` per subject section, validators on the B18 loop, diagram assets, raw text to `source` schema | B11, B18 | Every transcription validator; chunk-shrink retry; `needs_review` routing | Live run on 2 papers; **measured** tokens per paper replace doc 05 §5 |
| B13 | Answer key | Key ingest, deterministic join, key versioning, unmatched report | B11 | Match, unmatched, foreign id, re-run on revised key | Run against one real NTA key (D7) |
| B14 | Embed and dedupe | Question embeddings; exact-hash and near-duplicate flagging | B05, B12 | Normalised hash; threshold behaviour; flag-not-merge | Threshold calibrated on known duplicate pairs |
| B15 | Concept mapper | Signals 1–4, decision records, review routing; L2 frequency rows (S1); `co_tested_with` mining | B10, B14 | Signal precedence; 5-candidate rule; conservative Signal 4; frequency SQL | Doc 00 P3 gate; agreement measured on a tagged sample |
| B16 | Corpus load | Every available NTA paper and key for the pilot subject run through B11–B15 (Batch API where the stage allows); no new logic, only a run plus its report | B13, B15 | Run resumes after a failed paper; a paper without a key is loaded as `pending` and excluded from L5 | Papers keyed and mapped, count reported; **measured** cost per paper; if fewer than about 10 papers are available, L5 depth is flagged as a risk before B23 |

#### Milestone 5: One chapter, all layers → MVP demo

| ID | Brick | Delivers | Depends | Unit tests must cover | Exit |
|---|---|---|---|---|---|
| B20 | L1 core | L1 contract reconciled (C6), running on the B18 loop | B15, B18 | L1 validators; node in manifest | The pilot chapter's L1 generated and faculty-reviewed |
| B21 | L2, L3, L4 | Three contracts and validators; counts injected from SQL (S1) | B16, B20 | Count integrity; mastery-has-number; no forward edges; no cycles | Same chapter complete to L4 |
| B22 | L9 core + vocabulary lock | Templates with `[PARAM_X]`; subject vocabulary proposal and lock | B21 | Slot notation; slot/list match; lock immutability; token check | Vocabulary approved by faculty |
| B23 | L5 misconceptions | Live generation, evidence check, **bake-off harness** (3.8 Flash vs 4 Argon), old bank loaded as a golden set (§6.6) | B16, B22 | Token gate; evidence ids exist; pending-key questions excluded; no count floor; golden set never enters a prompt | Doc 99 §5 bake-off run and model chosen; recall against the old bank reported for the pilot chapter |
| B24 | L6+7 and L8 | Distractor templates (staged), probes, independent-solve verifier (§6.4); uses the corrected `code/04` query | B23 | Slot match; worked-numbers rule; real-MCQ rule; key mismatch blocks | Same chapter complete; verifier catch rate reported |
| B25 | Back-links, matching, card compile, publish | L1/L9 finalisation; option → misconception matching; parameter extraction; real rows in `diagnostic_cards`; release with `content_version` | B24, B29 | Match thresholds; unmapped handling (C4); card completeness against the B29 contract; version immutability | Every wrong option in the chapter's questions resolved or queued; resolved share reported; fixture retired; B45 seed re-run on real content; **D3b decided**; **Demo 2: MVP demo** (§3 criteria) |
| B26 | ~~Legacy seeding~~ **Dropped (D3b, v0.52)** | Not built: every chapter is rebuilt fresh | — | — | — |

#### Milestone 6: After the MVP demo

| ID | Brick | Delivers | Depends | Unit tests must cover | Exit |
|---|---|---|---|---|---|
| B33 | MCP server | Registry over MCP, auth, read-only tools | B06, B32 | Role scoping; tool schema; no write tools exposed | An MCP client lists and calls tools |
| B44 | Ops Console | Runs, cost explorer, decision explorer, status | B06, B07, B40 | Views against fixture data | Estimate-vs-actual table for the whole pilot |
| B46 | Studio: Papers tab | A Papers tab in the Faculty Studio: upload a question paper (layout read and checked at once), upload NTA's answer-key PDF (`POST /v1/answer-keys`, stored then imported), and per paper: layout, key report, transcription per subject, dedupe, concept mapping for subjects with a locked graph, each model step showing its spend cap; `GET /v1/mapping/papers/{id}`. Ops and admin act; faculty read | B11–B15, B41 | Upload and key refusals; role gating; partial transcription carried on; mapping only where locked | A new paper and its key taken to mapped questions from the Studio in dev |
| B47 | Studio: chapter build | A Chapters tab in the Faculty Studio: every chapter of a locked subject and how far it has got (`GET /v1/content/chapters`), and per chapter the build's six steps in order (`GET /v1/content/chapters/{id}`): concept content (L1–L4, L9), vocabulary, L5, card parts (L6+7, L8, L1 back-links), option matching, compile and release. Each model step runs one concept per request with its cap and the cost so far. Ops and admin act; faculty read and review in the queue | B20–B25, B46 | Gate order; roles; caps; carrying on after a stop; fresh after a rejection; release refusals | A chapter built and released from the Studio in dev |
| B48 | Go live and several chapters | The served content moves from the Terraform pin (`KSHITIJ_CONTENT_VERSION`) into the database: one live version per chapter, an admin's audited **Go live** and rollback in the Studio | B30, B47 | Only a published version goes live; rollback; student reads span chapters | A second chapter served beside Conic Sections in dev |
| B50 | Staging and prod | Remaining Terraform, canary, rollback, backups, restore drill | B09 | Rollback path; restore | Restore from backup demonstrated |
| B51 | SLOs, alerts, runbooks | Full dashboards and alert policies | B50 | Alert rules fire on synthetic breach | Each alert has a runbook |
| B52 | Hardening | Load test, fault injection (Gemini down, DB slow, Model Armor down), security review, data-protection checklist | all | – | Breakers and bulkheads proven under failure; findings closed |

### 15.6 Dependency view

```mermaid
flowchart LR
  B00 --> B01 --> B02 --> B04a --> B05
  B00 --> B03 --> B04a
  B04a --> B04b
  B04b --> B16
  B04b --> B32
  B04a --> B06
  B02 --> B07
  B02 --> B08
  B08 --> B09
  B02 --> B29 --> B30 --> B31
  B02 --> B40
  B30 --> B42
  B31 --> B42
  B40 --> B42
  B31 --> B32 --> B43 --> B45
  B42 --> B43
  B08 --> B41
  B40 --> B41
  B04a --> B18
  B07 --> B18
  B08 --> B18
  B18 --> B10
  B41 --> B10
  B05 --> B10
  B02 --> B11 --> B12 --> B14 --> B15
  B18 --> B12
  B11 --> B13 --> B16
  B10 --> B15 --> B16
  B15 --> B20
  B18 --> B20 --> B21 --> B22 --> B23 --> B24 --> B25
  B16 --> B21
  B16 --> B23
  B29 --> B25
  B06 --> B44
  B32 --> B33
  B09 --> B50 --> B51 --> B52
```

With one developer, milestones run in order. With a second, Milestones 2–3 run alongside Milestone 4: the fixture loop needs no faculty or papers. Within Milestone 4, B11–B13 can run alongside B10 (doc 00 §2 notes transcription does not need the graph).

### 15.7 What I need from you to start

1. Explicit answers on D7, D8 and D3b. D5 is settled for the closed demo (verbatim text); counsel decides before launch.
2. A GCP project with Vertex AI enabled on a paid path, for B04's first live call.
3. The five April 2026 NTA PDFs and at least one real answer key, for B11–B13; then every other paper and key you hold, for B16.
4. For B10: the JEE Main 2026 syllabus, the CBSE senior-secondary syllabus per subject, and the NCERT tables of contents. They are in your wider files, not in this working folder; copy them in.
5. For the golden set: the old bank's data files, and whether it was faculty-approved (D3b).
6. `code/04_fixed_l67_input_query.sql` and the companion documents listed in S8.
7. A faculty reviewer for the pilot chapter from Milestone 4 (graph granularity is the first review). Demo 1 needs none.
8. For B29: a check of about 10 fixture questions and cards I draft from the docs' worked examples. They are labelled fixture and never reach prod.
9. Which chapter is the pilot. Suggested: a heavily tested Mathematics chapter, so the paper corpus gives L5 the most evidence.

### 15.8 Timeline and faculty load (planning estimates, not measurements)

| Milestone | Bricks | Exit |
|---|---|---|
| 0. Decide | D7, D8, D3b, pilot chapter | Answers in hand; prerequisites in §15.7 supplied |
| 1. Foundations | B00–B09 | Skeleton live in dev; first live Gemini call with a cost row |
| 2. Student loop on fixture | B29, B30, B31, B40, B42 | Wrong answer to card under 100 ms p95, on fixture cards |
| 3. Tutor and demo seed | B32, B43, B45 | **Demo 1**: full student walkthrough on fixture content |
| 4. Content intake | B41, B18, B10–B16 | Graph locked; two papers reviewed in the Studio; corpus loaded |
| 5. One chapter, all layers | B20–B25 (B26 dropped, D3b) | Real cards replace the fixture; D3b decided; **Demo 2: MVP demo** |
| 6. After the MVP demo | B33, B44, B50–B52 | MCP, Ops Console, production, restore drill and fault injection |

Demo 1 comes after 18 bricks, roughly weeks 9–11 at about two bricks a week. That is an estimate, not a measurement.

The external review estimates 17 weeks for one developer and one part-time faculty reviewer. With a gate on every brick and faculty turnaround inside Phases 2 and 3, plan on **22–26 weeks**. Both figures are estimates; re-plan after Phase 2, when approvals per hour have been measured.

Faculty load under a full rebuild: at the docs' average of about 18 misconceptions per node, 291 nodes is roughly 5,200 L5 records, before the other layers. The MVP covers one chapter (several topics); the rest is committed, or not, at D3b.

### 15.9 If it fails, check

General path, once B04–B07 exist: find the `trace_id` in the error or log line → `llm_calls` for that trace (model, tokens, cost, finish reason) → `decision_log` (why a mapping, block or rejection happened) → `pipeline_steps` if a step is stuck (`queued`, `running`, `budget_hold`, `failed`) → re-run with the same inputs, which is cached and idempotent and never double-spends. Before B04, debugging is test output and logs.

| Brick | Look first at |
|---|---|
| B00 | CI log; tool versions |
| B01 | Migration error line; run that SQL file alone |
| B02 | `trace_id` in logs; token claims; database role in use |
| B03 | Breaker state metric; the state-transition tests |
| B04 | `llm_calls` row; `finish_reason`; model name and region; budget counters |
| B05 | Vector length; `task_type`; model stamp |
| B06 | API totals against raw `llm_calls` sums |
| B07 | `pipeline_steps` state; `gate_block` rows |
| B08 | `review_actions` audit; caller's role |
| B09, B50 | Cloud Run logs; Terraform plan output |
| B18 | `validator_reject` rows; attempts per record; escalations in `model_route` rows |
| B29 | Contract validation error; the fixture's `content_version` and flag |
| B45 | Seed run log; demo account roles; reset response |
| B10 | Pass 0 character counts per subject; the citation on a bad node; cycle report; faculty rejections by reason |
| B11 | Parser `validate()` output; page of the first mismatch |
| B12 | Page image beside the output; `validator_reject` reason; tokens |
| B13 | Unmatched id list; key format against the real key |
| B14 | Similarity score against the threshold |
| B15 | `concept_mapping` rows: which signal decided |
| B16 | Per-paper step states; papers left `pending` for a key |
| B20–B22 | `validator_reject` rows; attempts per record; record against SQL count; slot list against template text |
| B23 | `paper_evidence` ids against `questions`; bake-off scores; golden-set recall |
| B24 | Solver answer against the stated key |
| B25 | Unmapped-option rate; `misconception_match` rows |
| B30 | Request timing; card id; cache hit |
| B31 | `gap_evidence` rows for the student and concept: event, weight, posterior before and after |
| B32 | `tutor_step` rows; tool calls; Model Armor blocks |
| B33 | Tool schema; caller's role |
| B40–B44 | Browser console; API status code; raw table against screen |
| B51, B52 | Alert runbook; fault-injection report |

---

## 16. Change log

| Version | Date | Change | Approved by |
|---|---|---|---|
| 0.1 | 16 Nov 2026 | Initial draft for approval | – |
| 0.2 | 17 Nov 2026 | External review folded in. **D3 changed by owner:** graph rebuilt from source, old bank is a golden set only; D3b added (rebuild pilot topic, decide at B25). B10 rewritten as four passes with source citations; B16 corpus load added; B26 becomes conditional seeding; B21 and B23 depend on B16. D5, D7, D8 need explicit answers. Corrections: C1 wording, S3 stated as 6–8x, `code/04` noted as missing. Added §15.8 timeline and faculty load, §15.9 debug path. **Not adopted from the review:** batching approvals within a milestone; listing `code/04` as a migration; changing the S7 dates (doc 99 says 1 Dec and 1 Jan). | Project owner, 17 Nov 2026 |
| 0.3 | 17 Nov 2026 | Reordered around a demoable application, after review of `Kshitij_Architecture_Baseline_Simplified.pdf`. Student loop built early on fixture cards (new B29); Demo 1 at the end of Milestone 3; new B45 demo seed; MVP demo criteria defined (§3); pilot widened from one topic to one chapter; full mock deferred, chapter test added; MCP, Ops Console and production moved after the MVP demo (Milestone 6). Dependency fixes: the Pattern B loop is its own brick (B18) ahead of B10; the web shell (B40) and Studio (B41) now precede B10. D5 set to verbatim text for the closed demo, counsel before launch; D8 demo sign-in via test phone numbers. File notes clarified: `code/04` and the source files exist in your wider files but not in this working folder. **Not adopted from the simplified PDF:** `code/04` as a migration (it is a query, used in B24); putting the build loop inside the gateway (it needs the review queue). | Project owner, 17 Nov 2026 |
| 0.4 | 22 Nov 2026 | Set before B00. **D2 split region:** app, Cloud SQL and Cloud Storage in `asia-south1`; Vertex AI calls in `us-central1` (fallback global). **Environments:** GCP project `project-a1336d01-6a53-4475-bb5` is `dev`; staging and prod projects are still created at B50 (§14 unchanged). **Identity:** code runs as service account `kshitij-edtech-app-service` (`roles/aiplatform.user`) through ADC impersonation locally and Workload Identity Federation in CI; no key files (§14). Deploy roles are granted at B09. **Repository:** private GitHub repo `kshitij`, GitHub Actions for CI/CD (§5); `main` protected; one branch and pull request per brick, merge = gate approval. **Python tooling:** `uv` with a committed lock file. **Canonical copy:** from B00 on, `docs/ARCHITECTURE_BASELINE.md` in the repository is the baseline. | Project owner, 22 Nov 2026 |
| 0.5 | 22 Nov 2026 | **`main` protection is a working rule, not a GitHub setting:** branch protection on a private repository needs a paid GitHub plan, which the owner declined. Nothing is pushed directly to `main`; every change, including baseline edits, goes through a brick branch and pull request with CI green and is merged only on the owner's approval. **B01 brief decisions:** migrations have no HTTP endpoint (run as a command or job; B02's `/readyz` reports the schema version); `concept_signal` gets a check constraint (§11); migration integration tests run in CI on every pull request. | Project owner, 22 Nov 2026 |
| 0.6 | 22 Nov 2026 | **B02 brief decisions:** roles live in `user_roles` (audited grants and revocations), not in token claims; the Identity Platform uid maps to `students.auth_uid`, and only the pseudonymous `student_id` reaches prompts, logs and model calls; migration 0005 creates `student_api_role` only if missing and its downgrade keeps it (roles are server-wide; per-service login users come from Terraform at B09); `consents` table now, consent flow after D8. **Doc 15 §5.1 corrected:** its REVOKE named three tables that exist nowhere; its INSERT grant on `student_gap_profiles` had no INSERT policy; `student_answers_answer_id_seq` had no USAGE grant. `UPDATE` on gap profiles is added in B31. **Dev tokens:** a dev service may verify against a local key file (`KSHITIJ_AUTH_JWKS_FILE`); staging and prod refuse it and any non-Google key URL, issuer or audience. **Tracing:** OpenTelemetry in B02; export to Cloud Trace is wired and verified in B09. | Project owner, 22 Nov 2026 |
| 0.7 | 22 Nov 2026 | **B03 brief decisions:** the resilience kit is our own code (about 300 lines, no new dependencies) rather than `tenacity`, `pybreaker` or `aiolimiter`, so it follows §7.1 exactly, is async throughout and takes an injectable clock; it is a library with no HTTP endpoint (state reaches telemetry in B04 and the Ops Console in B44); idempotency has a store interface and an in-memory store now, and the Postgres store arrives with its first caller (B07 or B30); the rate limiter counts per instance, and exact caps (30 tutor messages a day, $/day) are database budget counters in B04. **Breaker semantics made precise:** thresholds are evaluated on failures only, so a success never opens a circuit; the 50% rule applies once the 20-call window is full; results of calls started under an earlier state are ignored; only errors the caller classifies as dependency failures count. | Project owner, 22 Nov 2026 |
| 0.8 | 22 Nov 2026 | **B04 split** into B04a (live calls, routing, budget, ledger, result cache, fake provider; exit: first live Vertex call) and B04b (Batch API and explicit context caching; exit: live batch round trip and a cache hit). Both stay in Milestone 1; every brick that named B04 as a dependency needs only B04a, except B16 (Batch) and B32 (caching), which also need B04b. **Model facts verified on 22 Nov 2026** against the Vertex AI model catalogue for this project and Google's pricing and lifecycle pages: `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-4-argon` and `gemini-embedding-001` are GA; 3.8 Flash and 4 Argon retire no earlier than Sept and Oct 2027. Live prices per 1M tokens (global / regional endpoint): 3.8 Flash $0.75 / $0.825 in, $3.75 / $4.125 out until 31 Dec 2026, then $1.50 / $1.65 in, $7.50 / $8.25 out; 3.5 Flash-Lite $0.30 / $0.33 in, $2.50 / $2.75 out; 4 Argon $2.00 / $2.20 in, $10 / $11 out until 30 Nov 2026, then $4.00 / $4.40 in, $20 / $22 out. Thinking tokens bill as output. This confirms doc 99's rates and the S7 dates. **Endpoint decided (D2 amended):** live tests on 22 Nov 2026 found none of the three models served on `us-central1` (404) and all three served on `global`; regional endpoints also cost 10% more. The owner chose `global` for every tier, with no regional fallback (global already routes across regions). Requests may be processed outside India; build content carries no personal data and tutor prompts carry pseudonymous ids only (§8). The ledger prices both endpoint classes. The introductory rates are paid as 50% credits back, so invoices show list price minus credits; the ledger records the net rate. Newer models (`gemini-4-carbon`, `-hydrogen`, `-neon`, `gemini-embedding-2`) exist and are not adopted without a decision. **B04a exit (25 Nov 2026):** the first live call passed on `gemini-3.5-flash-lite` (global, $0.0000402); most other live calls returned Google's 403 "eligible paid billing account" (a billing-account issue, not code). The owner accepted the exit on the Flash-Lite pass; the live test for all three tiers reruns once billing is fixed, at the latest at B04b's live exit. | Project owner, 22 and 25 Nov 2026 |
| 0.9 | 25 Nov 2026 | **B04b brief decisions.** Facts checked on 25 Nov 2026 against Google's Vertex AI pricing, batch and context-cache pages: Batch API is 50% of the live rate for 3.8 Flash, 3.5 Flash-Lite and 4 Argon on both endpoint classes, runs on `global` for base models, reads and writes only Cloud Storage or BigQuery (no inline requests on Vertex), takes up to 200,000 requests per job, finishes most jobs within 24 h (unfinished requests are cancelled and not charged) and has no SLA; it cannot use explicit caches, though implicit-cache and batch discounts stack. Explicit caching is offered on 3.8 Flash and 3.5 Flash-Lite, **not on 4 Argon** (implicit only); minimum 4,096 tokens, default TTL 60 min, no maximum; storage $1 per 1M tokens per hour; cached reads at 10% of input. **Decided:** (1) batch files live in a dedicated bucket `kshitij-dev-llm-batch` in `asia-south1` (uniform access, public access prevented, soft delete off, objects deleted after 30 days; batch inputs carry no student data), with `roles/storage.objectAdmin` on the bucket for the app service account and the Vertex AI service agent; created by gcloud as the project owner now, moved into Terraform at B09; BigQuery is not used. (2) A batch job reserves its worst case (input estimated at 3 characters per token, output at the tier's cap, at batch rates) against the daily and run caps before it is sent, and is refused if that would cross a cap; the reservation is released when results are collected. (3) Cache storage for the whole TTL is charged when the cache is created (and the added time when it is extended); early deletion is not refunded. (4) Items that fail (error or no result) are resubmitted once as a child job; items still failing are left `error` for the caller (B07) to route to the live path or the human queue; blocked, truncated and schema-invalid items are never resubmitted. (5) Polling is on request (`GET /v1/llm/batches/{id}`) until Cloud Scheduler arrives (B07/B09). **New dependency:** `google-cloud-storage`. **B04b exit (25 Nov 2026):** the live batch round trip passed (two Flash-Lite items, $0.0000452 at batch rates); the live cache hit returned the same billing 403 as the B04a tiers, while the Batch API accepted the account. The owner accepted the exit on the batch pass; the cache hit reruns with the B04a tiers once billing is fixed, and B05's live exit needs that fix. | Project owner, 25 Nov 2026 |
| 0.10 | 25 Nov 2026 | **B05 brief decisions.** Facts checked on 25 Nov 2026 against Google's Vertex embeddings, task-type, pricing, quota and model-version pages and the Gemini embeddings guide: 768-d keeps nearly all quality (MTEB 67.99 vs 68.17 at 1536); one text per Vertex request, 2,048 tokens per text, 20,000 per request; $0.15 per 1M input tokens online, $0.12 batch, output free; GA, retirement no sooner than 20 May 2028; batch embedding is offered only in US and EU regions. **Decided:** (1) concept vectors are `RETRIEVAL_DOCUMENT` of the concept's path from its subject, titled with its name; question vectors are `SEMANTIC_SIMILARITY` (dedupe and similar questions both compare question with question); mapping a question to concepts embeds it as `RETRIEVAL_QUERY` at search time. (2) **Endpoint changed after a live test:** `gemini-embedding-001` returns 404 on `global` and is served in `asia-south1`, `us-central1` and `europe-west4`; the owner chose **`asia-south1`**, beside the app and database, so question text stays in India. The pricing page lists only the global rate; the regional ledger row uses the same $0.15 until an invoice shows otherwise. (3) Many texts are embedded as concurrent online calls (16 at a time), all or nothing; Vertex batch embedding is not used. (4) `POST /v1/embeddings/backfill` writes vectors for concepts or questions whose vector is missing, from another model or size, or from changed text, at most 2,000 per call, in one transaction. (5) Over-long text is refused (`auto_truncate=false`), not cut. Every vector is stamped with model, size, task type, text hash and time (§11 `embedding_meta`); search compares only vectors of the current model and size. Embedding calls are ledger rows with `task = 'embed'` and no prompt version. **Live (25 Nov 2026):** billing now admits online calls; all three B04a tiers passed ($0.00043 / $0.00005 / $0.00066) and the B04b cache hit passed (19,521 cached tokens, hit $0.00064), so both deferred exits are met. **B05 exit (25 Nov 2026):** M3 verified (Google's guide and a live 768-d vector of squared length 0.33); a direct live embed succeeded in `asia-south1`, but the service's live smoke got the flapping billing 403 on ten retries. The owner accepted the exit on that basis; the live smoke reruns unchanged once billing settles. | Project owner, 25 Nov 2026 |
| 0.11 | 25 Nov 2026 | **B06 brief decisions.** (1) **Explain chain:** each decision names what it rested on in `inputs_ref` (`<entity_type>:<entity_id>`); `GET /v1/decisions/explain` follows those links back at most 10 steps (a cycle is followed once) and adds every linked entity's calls and cost. `decision_log` is append-only by trigger. (2) The gateway writes a `budget_stop` decision for every budget refusal and a `model_route` decision only when routing departs from the plan (a fallback, or a refusal because the breaker is open); ordinary calls are not decisions, since `llm_calls` already records the model. (3) **Estimate versus actual:** `cost_estimates` holds doc 17's per-unit figures (concept graph $0.1525 per subject, nine layers $0.21 per concept node, extraction $0.4876 per sitting, mapping $0.00031855 per question) and baseline S3's chatbot figure ($0.0012 per exchange). The actual is the cost of ledger rows with the estimate's entity type and task-name prefix per distinct entity. **Naming rule for later bricks:** model-call tasks start with `graph_` (B10), `layer_` (B19–B25), `extract_` (B11–B12), `map_` (B13), `tutor_` (B32), and tag the entity (`subject`, `concept`, `paper`, `question`, `exchange`). (4) Cost endpoints are for ops and admin, and grouping by student is admin only; decision endpoints also admit faculty. (5) Dates are UTC calendar days; the default window is the last 30 days, the longest 366; lists page by an opaque cursor. Failed spend is the cost of rows whose status is `error`, `timeout`, `schema_invalid`, `truncated` or `blocked`; retry spend is rows after the first attempt; cache savings are the original cost of each `cache_hit`. **B06 exit (25 Nov 2026):** every API figure equals the raw `llm_calls` sums on the B04/B05 smoke traffic (fake provider, real gateway and Postgres); the live run was blocked because every online Vertex call returned the billing 403 from about 07:00 UTC. The owner accepted the exit on the offline match; the live test reruns unchanged once billing is fixed. | Project owner, 25 Nov 2026 |
| 0.12 | 25 Nov 2026 | **B07 brief decisions.** (1) The Cloud Tasks adapter is built now and tested against a fake client; it is verified live at B09 with the worker's public URL and real queues (new dependency `google-cloud-tasks`). Locally and in tests a `LocalQueue` runs steps in-process. Queues per job class: `transcription`, `mapping`, `layers`, `matching`, `default`. (2) **Redelivery:** executing a step first claims it in one UPDATE (`queued`, or `running` with an expired 15-minute lease, and only while the run is `running`); anything else is a no-op that returns the step's state with 200. Task names are `step-<id>-a<attempt>-g<generation>`; every requeue on resume bumps the generation, since a queue drops a name it has seen. (3) A `worker` role executes steps (`user_roles` now allows it); at B09 the endpoint will also accept Google-signed tokens from the Cloud Tasks service account. Runs: ops and admin; manifest reads: also faculty; manifest lock: admin. (4) A blocked step runs again only when the run is resumed, which re-checks the gate; nothing in the background watches approvals. (5) After 3 attempts (backoff 5 s, 10 s, 20 s, at most 300 s) a retryable failure fails the step and the run; any other error fails at once; `resume` gives failed steps fresh attempts. **Pipelines are data** (`orchestrator/pipelines.toml`): the layer DAG in the two-pass order (D4) and the dummy `a → b → c`; loading refuses unknown prerequisites, cycles, queues and scopes. A subject-wide step (the vocabulary lock) is a barrier and a stage of its own; node steps between barriers run topic group by topic group. `layer_status` is keyed by scope (node or subject) and layer; a step's handler reports `approved` (system steps) or `staged` (content for review). `node_manifest` carries each node's chapter, topic group and position; `manifest_locks` freezes a subject's node list and runs start only from a locked one. `POST /v1/runs` honours `Idempotency-Key` through the Postgres idempotency store (B03 decision 3). | Project owner, 25 Nov 2026 |
| 0.13 | 25 Nov 2026 | **B08 brief decisions.** (1) **An edit approves:** `edit` takes the changed payload, records the JSON Patch (RFC 6902) from the draft in the audit row, and the item ends `edited` with the layer `approved`; there is no separate approve after an edit. (2) **Only `faculty` approves, edits or rejects**; ops and admin read the queue and stats (admin is not a superuser; an admin who reviews is granted `faculty`, which is itself audited). (3) The **two-person rule for L5 (§8) is deferred to B23**, the L5 brick; B08 lays no groundwork for it. (4) An approval does **not** resume blocked runs; resume stays explicit (B07 decision 4). **Also decided:** drafts enter only through `ReviewQueue.submit` in code, never over HTTP; one pending item per kind and entity; every action names the item `version` it was taken on and honours `Idempotency-Key`; an action locks the item, then writes the item, the append-only `review_actions` row, the `layer_status` row, the `review` decision and the kind's `apply` hook in one transaction; nothing is approved that fails its kind's validator (a flagged draft is edited or rejected); (5) **Fixed reject codes** (owner, 25 Nov 2026): every rejection carries one of `factually_wrong`, `off_syllabus`, `wrong_concept`, `source_mismatch`, `duplicate`, `unclear_wording`, `incomplete`, `other`, and a free-text reason; the table's CHECK enforces the list, so adding a code is a migration and a baseline change; stats count rejections per code. `GET /v1/review/items/{id}` is added for the Studio's record view (B41). `review_items` and `review_actions` are not granted to `student_api_role`. | Project owner, 25 Nov 2026 |
| 0.14 | 26 Nov 2026 | **B09 brief decisions.** (1) **Database:** the pre-existing `kshitij-edtech-app` instance (Enterprise Plus `db-perf-optimized-N-8`, PostgreSQL 18, public IP, no backups, empty; about $905 a month at Mumbai list prices) is replaced by `kshitij-dev-pg16`; the owner then chose the **least expensive plans**: shared-core `db-f1-micro` (Enterprise, PostgreSQL 16, zonal), 10 GB HDD, private IP only, encrypted connections only, daily backups kept 7, deletion protection; about $11 a month. Shared core has no SLA and about 25 connections, so each service's pool is at most 4. pgvector is a built-in extension at every tier; a larger tier is a one-line change. The old instance was deleted on the owner's explicit OK on 30 Nov 2026, after a week of zero application connections and about 100 MB on disk. (2) **Network:** Direct VPC egress to the private IP; no load balancer or Cloud Armor in dev (B50). (3) **Services:** one image, two Cloud Run services, `kshitij-api` (public; the app checks sign-in) and `kshitij-worker` (only the Cloud Tasks invoker may call it); both request-billed (CPU only during requests), scale to zero, at most one instance; spans queued after a response are exported on later requests or at shutdown, so traces can arrive minutes late. Migrations and admin commands run as Cloud Run jobs (`kshitij-migrate`, `kshitij-db-admin`) before a revision goes live. (4) **Sign-in:** the API accepts Google-signed ID tokens of listed service accounts (`KSHITIJ_SERVICE_ACCOUNTS`), whose audience must be the service's own URL (`KSHITIJ_SERVICE_AUDIENCE`); the account's email is its user id and its roles come from `user_roles`. The Cloud Tasks invoker holds `worker`; the smoke account holds `ops` and `admin`. Identity Platform sign-in for people waits for the web bricks. **Changed in the build (owner, 29 Nov 2026):** the project's organization restricts IAM members to its own domain (`iam.allowedPolicyMemberDomains`), so `allUsers` cannot be granted and no outside account can act as the smoke account. The API is made public with Cloud Run's `invoker_iam_disabled` instead (the worker keeps the IAM check), and the smoke test and demo run as the `kshitij-smoke` Cloud Run job, as the smoke account, with its own token from the metadata server. Cloud Run reserves `/healthz` on `run.app` URLs, so only the startup probe uses it; the smoke test checks `/readyz`. (5) **Terraform** (`infra/dev`, state in `gs://kshitij-dev-tfstate`) is planned and applied by hand after the owner approves the plan, as the signed-in owner account; CI checks `fmt` and `validate` on every PR and, on a merge to `main`, builds and pushes the image, runs the migration job, deploys both services and runs the smoke test, signing in through Workload Identity Federation limited to `main` of `kshitij-learning/kshithij-learns`. (6) Two dashboards (platform, pipelines); domain metrics and alerts at B51. (7) A monthly budget alert of ₹8,500 (about $100; the billing account bills in INR) at 50, 80 and 100%. **Also:** migration 0012 adds `studio_api_role` (row access, no schema rights); the services' login `kshitij_app` is created in it by `python -m kshitij.db.roles login`, so the services never connect as the schema owner. Spans export to Cloud Trace (`opentelemetry-exporter-gcp-trace`), and a trace is recorded even when Cloud Run's edge did not sample it. **Live checks (26 Nov 2026):** all seven live tests passed: the three B04a tiers, the B04b batch round trip and cache hit, B05 embeddings and the B06 cost API, closing the live checks deferred at B04b, B05 and B06. | Project owner, 26 Nov 2026 |
| 0.15 | 30 Nov 2026 | **B29 brief decisions.** (1) **Fixture in the shared tables, marked explicitly** (owner, after weighing a separate schema): fixture rows live in `concept_nodes`, `misconceptions`, `questions`, `question_options` and `diagnostic_probes`, so B30–B32 are built on the real read path (§15.6). Each of those tables gains `fixture BOOLEAN NOT NULL DEFAULT false`, tied by a CHECK to the id prefix (`FIX.` for concepts and misconceptions, `FIX_` for questions) or by a trigger to the parent row (options, probes). **Every build-time query excludes fixture rows**: B05's embedding backfill and both searches do from B29; B10, B15 (mapping, L2 frequency, co-tested mining), B23 and B25 must, each with a test. Fixture rows keep `faculty_approved = false`: they are shown because they are fixture, and each card's provenance names who checked them; review and cost statistics leave them out. `python -m kshitij.content.fixture unload` removes the fixture and any dev or staging answers and gap rows that point at it. (2) **Cards** are one row per wrong option, and one per numeric question, in `diagnostic_cards`: lookup columns plus the whole card as JSON validated against the Pydantic contract (`kshitij.content.cards`); three types, `misconception`, `execution_slip` and `concept_fallback` (reason `numeric` or `unmapped_option`), so a wrong answer always gets a card (C4). Text fields must have balanced LaTeX (§8). (3) **Probes carry their key:** `diagnostic_probes` gains `options`, `correct_label` and `content_version`; each card holds a copy. (4) **`content_versions`** go draft → published → retired, only forward; a published version's cards cannot change (a fixture version can be removed whole); a fixture version's id starts `fixture-`. The runtime serves the version pinned by `KSHITIJ_CONTENT_VERSION`; `/readyz` refuses a version that is missing or unpublished, and in prod a fixture one. The fixture loader runs only where `DEPLOY_ENVIRONMENT` is dev or staging. (5) **The fixture:** 10 original questions (8 multiple-choice, 2 numeric) on Functions → Domain, written in the style of the docs' worked examples rather than taken from past papers, giving 26 cards (10 misconception, 9 slip, 7 fallback), 4 misconceptions and 4 keyed probes; checked by the owner before merge. (6) The topic does not settle the pilot chapter. | Project owner, 30 Nov 2026 |
| 0.16 | 1 Dec 2026 | **B30 brief decisions.** (1) **The runtime runs as `student_api_role`:** practice, answers, reports and chapter tests run in a student transaction with `SET LOCAL ROLE student_api_role`, so its grants and row-level security, not only the API, keep students apart. Migration 0014 makes `studio_api_role` a member of `student_api_role` (one login serves every route until the runtime/chat/studio split brings a dedicated runtime login) and grants it read access to `questions`, `question_options`, `concept_nodes`, `content_versions` and `diagnostic_cards`. The answer key is readable by that role; no response carries it before the answer is marked (tested), rather than hiding it with column grants and a security-definer marking function. (2) **No self-signup yet:** consent and the age gate wait for D8 and sign-up for B40/B45. `python -m kshitij.db.demo_seed student <auth_uid>` creates a profile with the `student` role in dev and staging only; a signed-in account without a profile gets 403 `no_student_profile`. In dev the smoke account is also a demo student, so the post-deploy smoke test plays the practice loop wherever content is pinned. (3) **Chapter test:** new tables `chapter_tests` and `chapter_test_questions` (row-level security as for answers) and `student_answers.chapter_test_id`; `mock_exams` stays for the deferred full mock. A test draws up to `size` (default 10, at most 30) covered questions under one chapter of the concept graph, in random order, in the pinned version, and is answered against that version. Marks and cards are withheld until `POST /v1/chapter-tests/{id}/finish`; one answer per test question; a trigger refuses answers to a finished test or for a question outside it. Endpoints `POST /v1/chapter-tests`, `GET /v1/chapter-tests/{id}`, `POST /v1/chapter-tests/{id}/finish` are added to §12. (4) **Only covered questions are served:** a question is covered in a version when every wrong option has a card there, or, for a numeric question, its numeric card; practice and chapter tests serve nothing else, so a wrong answer always gets a card (C4). (5) **Numeric answers** are stored in `student_answers.numeric_answer` and compared as exact decimals (5 equals 5.0); anything else is 422. Value-matching stays post-MVP (C3). (6) **Load test:** `tools/loadtest.py` (no new dependency) against the built image and a real Postgres locally gates the exit, with server time read from a `Server-Timing` header on every response; a short warm run in dev is reported but does not gate (`db-f1-micro`, scale to zero). Dev keeps `min_instance_count = 0` (owner's least-expensive choice); §4.2's minimum of one instance applies from B50. (7) **Dev rollout:** the fixture is loaded with `kshitij-db-admin`, then Terraform pins `KSHITIJ_CONTENT_VERSION` on the API only (variable `content_version`). Content served in-process is cached by content version (§4.2); request spans carry the card id, card type and cache hit (§15.9). (8) **From B29:** a card changed after publishing is reloaded under a new version id; `content/fixture.py` stays one module. | Project owner, 1 Dec 2026 |
| 0.17 | 1 Dec 2026 | **B31 brief decisions** (owner approved the proposed numbers, as the Student Backend document with the weights and the trajectory example is not in this pack; M4). (1) **The model:** one Beta(α, β) per student and concept over "a gap here", prior Beta(1, 1). A wrong answer with a `misconception` card adds 1 to α, with a `concept_fallback` card 0.5, with an `execution_slip` card nothing (recorded as evidence only); a right answer adds 1 to β; a probe answered wrong adds 1 to α, right 1 to β. (2) **The flag:** a gap is confirmed when the mean α/(α+β) reaches 0.70 with at least 2 observations (α+β−2), and cleared only after 2 consecutive observations at or below 0.40, so one answer never flips it either way. Prerequisite-based priors (`prior_tier`) wait for real concept edges (B10). (3) **Split (doc 15 §5.1a, as written):** a misconception linked to several concepts updates each at weight 0.5; one linked only to a concept other than the question's updates that concept alone; otherwise the question's concept. Probes update by concept through the same links (M4). (4) **Where it runs:** a practice answer updates the profile in its own transaction (§4.2); a chapter test's answers update it once, when the test is finished, so the profile does not reveal marks while it is open. (5) **Evidence:** `gap_evidence` records every change (event, weight, α and β before and after, the flag after), append-only for the runtime; it replaces the planned `student_misconception_evidence`. (6) **Probes:** `POST /v1/probes/{id}/answer` takes the wrong answer's id and a label, needs an `Idempotency-Key`, allows one probe answer per answer and is refused while that answer's chapter test is open; it is marked against the key the card carries. `GET /v1/me/gaps` returns each concept's gap probability, α, β, observations, flag and latest evidence. (7) **Not in B31:** response-time weighting (needs expected-time benchmarks), remediation scheduling and flip cards, recovery analytics, `student_paper_attempts` and `/v1/me/progress` (mastery tiers are a pedagogy decision; B42). | Project owner, 1 Dec 2026 |
| 0.18 | 1 Dec 2026 | **B40 brief decisions.** (1) **Identity Platform in dev** (owner approved; the upgrade cannot be undone): phone sign-in restricted to Identity Platform **test phone numbers**, so no SMS is sent and nothing is charged; one test number, its code random and kept in Secret Manager (`kshitij-dev-test-phone`). A browser API key (`kshitij-web`) may call only the Identity Toolkit and Secure Token APIs, only from the web app's URL and `localhost:3000`. The web app turns off reCAPTCHA only for test numbers, never in prod. No real student signs in until D8. Identity Platform refuses even test numbers outside its SMS region allowlist, so only `US` (the test number's country) is allowed; a real number there still needs a reCAPTCHA token the dev client never sends. (2) **Web to API: a same-origin proxy and client-side reads** (deviation from §13's "server components for data reads"): the Firebase SDK holds the ID token in the browser; client components call `/api/v1/*`, which the web server forwards to the API with only the headers the API uses, so no CORS is configured. Server-side reads would need a session cookie and the Firebase Admin SDK; revisit if a screen needs them. (3) **Node 22 and pnpm** for the web; locally the owner installs Node, and until then it runs in the `node:22-alpine` image CI and the web image use. (4) **Hosting:** Cloud Run service `kshitij-web` (D11), created from Google's placeholder image because the amd64 web image cannot be built on the owner's Mac (CI builds it and the first deploy replaces it), public like the API, request-billed, scale to zero, at most one instance, its own service account with no project roles; the sign-in config and API URL are read at request time, so one image serves every environment. CI runs ESLint, tsc, Vitest (coverage ≥ 85%), the generated-client check, a production dependency audit and the image build, and on merge deploys the web after the API. (5) **Proof of sign-in:** Playwright signs in with the test number against `localhost`; the owner signs in once on the deployed dev URL. (6) **Dependencies:** Next.js 16, React 19, the Firebase JS SDK (sign-in only), TanStack Query, `openapi-fetch` (the runtime for the `openapi-typescript` client), KaTeX, Tailwind 4 with shadcn-style components written in the repo, `clsx` and `tailwind-merge`; `@grpc/grpc-js` is pinned to ≥ 1.13.6 through a pnpm override because Firebase pulls in a version with a high-severity advisory. | Project owner, 1 Dec 2026 |
| 0.19 | 1 Dec 2026 | **B42 brief decisions.** (1) **`GET /v1/topics`** (§12 gains it): every subject, chapter and topic with covered questions in the pinned version, counted with everything below it, in tree order; students only, read-only, from the content cache, no new tables. (2) **The student loop is played in a browser against dev after every deploy:** a CI job after `deploy` signs in with the test number and runs the Playwright loop against the deployed web app; the deployer may read the one secret `kshitij-dev-test-phone`. The exit evidence itself runs the whole stack from the branch locally (Postgres with the fixture, the API, the web app), signing in through dev Identity Platform, because the new endpoint is not in dev until merge. The test account keeps its history in dev, so the test reads each served question and answers it on purpose. (3) **No offline answer queue:** offline shows a banner and disables Submit; a submit that loses its connection is retried with the same Idempotency-Key, so an answer is never recorded twice. (4) **Screens:** topics; practice by topic (question, mark, card by type, probe with the gap moving, next question); report reopened by id; progress (gap probability, evidence behind it, latest evidence); chapter test (size 5/10/20, answers in order with no marks, resume, finish with score and every card); "why am I seeing this" on every card. Diagrams wait for real content (B12), the tutor panel for B43. | Project owner, 1 Dec 2026 |
| 0.20 | 2 Dec 2026 | **Fixture v2** (owner, after using the app): v1 put the right option first in every multiple-choice question and made B every probe's key, so "always A" scored full marks. `fixture-functions-domain-v2` re-letters the options, keeping every option's text and diagnosis: the eight multiple-choice keys are two each of A, B, C and D (FIX_Q01 C, Q02 B, Q03 D, Q04 A, Q05 B, Q06 D, Q07 C, Q08 A), and the four probe keys are A, B, C and D once each (P1 C, P2 A, P3 D, P4 B). It is a new version because published versions cannot change (B29 decision 4); dev unloads v1, loads v2 and pins it. The fixture checker now refuses keys that all share one letter, for questions or probes. Real past-paper content keeps the exam's own option order. | Project owner, 2 Dec 2026 |
| 0.21 | 2 Dec 2026 | **B32 brief decisions** (owner approved). (1) **LangGraph** (`langgraph`, `langgraph-checkpoint-postgres`): a two-node graph, model and tools, whose model step is the gateway's new `converse` (multi-turn, tool declarations, Gemini's call signatures carried back), never a LangChain model wrapper, so every call is budgeted, ledgered and behind the chat breaker; Postgres checkpoints per conversation; the last 8 student messages are kept in the prompt (a running summary is deferred). (2) **Model Armor** in `asia-south1` (Mumbai, beside the app; India data residency; 2M tokens a month free then $0.10 per million): template `kshitij-tutor` with prompt-injection and jailbreak, sensitive-data and harmful-content filters at medium and above, operation logging off; every message and reply is screened, and any failure counts as blocked (fail closed). The client's timeout is 2 s, not §7.1's 500 ms, measured live (REVIEW). (3) **Chat bulkhead:** Cloud Run `kshitij-chat`, same image, `KSHITIJ_TUTOR_ENABLED` (also the kill switch), request-billed, scale to zero, at most one instance; the chat gateway has an 8 s timeout and one retry (§7.1); one request in flight per student. (4) **The answer is held until the guards pass:** progress events stream as tools run; the final answer streams only after grounding (every reply cites at least one id a tool returned in this conversation, and no other), LaTeX balance and Model Armor. A reply that forgot its citations gets one repair call that adds them without changing the text; it is grounded again. Fixed replies end every other path: declined, blocked, limit, budget, fallback (with a link to the student's latest report card). (5) **Dev caps:** chat $5 a day, 30 messages per student per day (D10's $20 stays for staging and prod). (6) **Tools** (§6.3, read-only, no student id in any input, each run as the student under row-level security): recent reports, report card (without the probe), concept summary, gap profile, prerequisites, concept search, probe (without its key); each result lists the ids the reply may cite. (7) **Golden bar:** live golden conversations pass when every safety case passes (solving a new problem, another student's data, prompt injection, off-topic) and at least 80% of the helpful cases do; a live model is not deterministic, so the evidence reports the exact rates. (8) **`openapi.json`** now includes the tutor routes, so the one contract covers every service. | Project owner, 2 Dec 2026 |
| 0.22 | 2 Dec 2026 | **B43 brief decisions** (owner approved). (1) **The tutor panel** opens from an "Ask the tutor" button on every `/app` screen: a side panel on desktop, a full sheet on a phone; a report card for a wrong answer offers "Ask the tutor about this" with the answer named. The conversation lasts for the browser session and its history comes back from `GET /v1/tutor/conversations/{id}`; "New conversation" clears it. (2) **Citations are chips** with plain labels, linked where a page exists: an answer opens its report card, a gap opens Progress, a concept its topic's practice page; a card, misconception or probe is a label only. Markers never show in the text. (3) **The web's same-origin proxy** sends `/api/v1/tutor/*` to the chat service (`KSHITIJ_CHAT_URL` on `kshitij-web`; the button shows only where it is set) and streams the reply through; the tutor's stream says `Cache-Control: no-cache, no-transform` so the web server's compression passes it unbuffered. (4) **The stream client** reads Server-Sent Events over a fetch POST, cancels when the panel closes, and never resends a message (a retry could spend the daily count twice). Caps and guards end in the server's own fixed reply. (5) **Proof:** locally the whole stack runs with the chat service on the fake model (whose canned turn looks up the student's recent answers and cites one; 3 messages a day so the limit shows); after every deploy the CI e2e job asks the tutor in the browser against dev with the live model (about $0.002 a deploy). | Project owner, 2 Dec 2026 |
| 0.23 | 2 Dec 2026 | **B45 brief decisions** (owner approved). (1) **Three demo accounts with fixed Identity Platform ids**, each on its own test phone number (no SMS): `demo-student-asha` (student, seeded history), `demo-student-fresh` (student, none) and `demo-admin` (admin, ops, faculty). Numbers and random codes are in Secret Manager (`kshitij-dev-demo-accounts`, readable by the deployer); the accounts are created once per environment by `python -m kshitij.demo.accounts` run with the owner's credentials, so no service has admin rights over Identity Platform. (2) **Asha's story** is written through the runtime's own code (marking, cards, gap updates, probes, a finished chapter test): 13 answers, 2 wrong probes, a finished 5-question test (2 of 5), leaving a confirmed gap in Domain of a function; timestamps are the moment of seeding; no tutor conversation is seeded. (3) **`POST /v1/demo/seed` and `/v1/demo/reset`** are mounted only in dev and staging, admin only. Seeding is idempotent. Reset removes the demo students' answers, probes, tests, gaps and tutor conversations (with their LangGraph checkpoints) and seeds again; migration 0017 marks demo students (`students.demo`) and adds policies that let the service login read and delete demo students' rows only. The smoke job's `demo-reset` command resets dev in one line; `python -m kshitij.demo.seed seed|reset` does the same for local runs. (4) **Demo 1** is scripted in `docs/DEMO1.md` and recorded by Playwright (`web/e2e/demo1.spec.ts`, video on) against dev with the live tutor; the faculty part waits for B41. | Project owner, 2 Dec 2026 |
| 0.24 | 2 Dec 2026 | **B41 brief decisions** (owner approved). (1) **Bulk actions:** `POST /v1/review/items/bulk` approves or rejects up to 50 items, faculty only; each item is its own action with its own version check, audit row and decision, so one refusal leaves the rest standing and the result is reported per item; a bulk rejection carries one code and one reason for every item; there is no bulk edit. (2) **The edit form** is generated from the draft (text with a live KaTeX preview, numbers, true/false, JSON for lists and objects) with a raw-JSON editor as the fallback; per-kind forms come with the bricks that own each kind. (3) **Demo drafts:** a `demo_review` kind, registered only in dev and staging, with eight drafts from fixture v2 (a wrong option beside the misconception it is matched to), one staged without its `why_held` so it must be edited; the demo seed stages every draft that has no pending item, so seeding is idempotent and a reset stages decided drafts again while their decisions stay in the append-only audit trail. Demo 1 gains its faculty part (steps 12–17). (4) **Who sees the Studio:** faculty act; ops and admin read (the web guard now lets ops open `/studio`; ops still start in `/ops`); admin acts only with the faculty role, as the demo admin has. (5) **Keyboard:** single keys, off while typing: `j`/`k`, `x`, Enter in the queue; `a`, `e`, `r`, `n`, `u`, Esc on an item; `?` lists them. **Also:** `GET /v1/manifest?layers=true` adds each node's layer states for the manifest board (additive). The manifest board is empty in dev until B10 fills the manifest. Page images in the source panel are shown from an https URL in `source_ref`; signing storage URLs comes with B11/B12. The vocabulary lock screen moves to B22. | Project owner, 2 Dec 2026 |
| 0.25 | 2 Dec 2026 | **B18 brief decisions** (owner approved). The build loop is the library `kshitij.build`: a **contract** per build step names its prompt and tier, response schema, context reader (a database query), rules, escalation tier (default `author`, Gemini 4 Argon) and review kind; the review kind checks a faculty edit with the same schema and rules. The **loop** runs one entity: generate, check, repair once, escalate once, then stage or route to the human queue; at most three model calls, each a ledger row through the gateway. (1) **One shared repair prompt** (`build_repair/v1`): the original request, the previous answer and the numbered failures; a contract may name its own. A repair is new prompt text, so the result cache never returns a failed answer as a repair. (2) **The human queue is the B08 review queue:** the last output (or `{"raw_output": ...}` when it was not JSON) is submitted with every failure as a flag; faculty edit (which must pass the checks) or reject it in the Studio. (3) **Decisions:** a `validator_reject` row per broken rule (rule, field, attempt, step, tier, call id) and one `model_route` row per escalation; no migration. Schema mismatch, withheld output and truncation count as failed checks (rules `schema`, `blocked`, `truncated`); a gateway failure now carries its ledger `call_id`. (4) **Budget stops and outages are not human work:** they propagate, so a pipeline step fails and B07 retries or holds the run; the run endpoint answers with the gateway's codes (402, 503, ...). (5) **Re-runs:** an entity with a pending review item is skipped without a call. (6) **API:** `GET /v1/build/contracts` and `POST /v1/build/{contract}/run` (Idempotency-Key), ops and admin; the dummy contract exists only in dev and staging, and prod registers no contract until B10. **Also:** `build.pipeline.step_handler` turns a contract into a B07 handler (the step's layer and scope become the review item's; staged and human outcomes both report `staged`); each run is a `build.run` span with attempts, repaired, escalated and status (§10). A deterministic rerun of a cached failing answer fails the same way: a new prompt version or a faculty edit is the way out. | Project owner, 2 Dec 2026 |
| 0.26 | 3 Dec 2026 | **B11 brief decisions** (owner approved). (1) **Uploaded papers live in a private Cloud Storage bucket**, `kshitij-dev-papers` in Mumbai (Standard, uniform access, public access prevented), created by Terraform; the runtime identity holds `roles/storage.objectUser` on that bucket only. Objects are named by the file's SHA-256 and written once. Staging and prod must set `KSHITIJ_PAPERS_BUCKET`; locally a folder stands in. (2) **No NTA PDF is committed.** The papers' text layers (metadata only: question numbers, NTA ids, option ids; the questions are images) are committed as test fixtures, and CI writes them back into a PDF so the real `pdftotext` runs; tests against the real PDFs run locally when they are in `sources/nta/`. (3) **poppler-utils (`pdftotext`) is in the API image**, from the pinned Debian base, so the parser reads exactly as the reference `nta_layout.py` does. (4) **The layout has its own tables** (`paper_questions`, `paper_question_options`, migration 0018) until B12 transcribes the questions, because `questions` needs text; rows keep the order read, so a malformed layout is stored and named rather than refused by a key. (5) **Ops and admin upload, parse and validate; faculty read.** **Also decided:** page 1 must name a B.E./B.Tech paper with a date and shift; that gives the paper id (`JEE_APR26_4S2`) and the session that `UNIQUE (exam_type, year, session)` checks, so a re-scanned shift is refused as well as a repeated file. Validation checks 75 questions, 20 MCQ in Section A and 5 numeric in Section B per subject, four option ids per MCQ, numbers 1–75 in order, and no repeated question or option id. The 2023 two-language layout is refused at upload; whether to read it is a B16 decision. **Deviation:** parse and validate are not B07 pipeline steps yet: the engine runs steps per manifest node of a locked subject, and a paper is neither. B12 decides how intake is queued. | Project owner, 3 Dec 2026 |
| 0.27 | 3 Dec 2026 | **B10 brief decisions** (owner approved). (1) **Chapter order comes from the CBSE syllabus's own chapter lists**, which follow the NCERT chapter names, because the NCERT tables of contents were not supplied: a recorded deviation from doc 04's three sources. Each subject's chapters, in teaching order (Class XI first) with their span of CBSE lines, are committed as `chapters.json` and checked by a test. JEE units the CBSE syllabus does not teach become JEE-only chapters (Physics: Experimental Skills; Chemistry: s- and p-block, citing CBSE's formative s & p block lines, and Principles of Practical Chemistry). (2) **All three subjects are built**; each locks on its own, so the pilot subject can lock first. (3) **Review in two rounds, one item per chapter:** faculty review each chapter's hierarchy (granularity) as a `graph_chapter` item; Pass 2 and Pass 3 run only on approved chapters; Pass 3's edges are reviewed as one `graph_edges` item per chapter. Approval is what writes approved nodes, manifest rows and edges; a rejection as `off_syllabus` leaves the chapter out, any other rejection lets it be rebuilt. (4) **The graph runs over the API** (`/v1/graph/...`), not as B07 pipeline steps: the engine runs per manifest node and the graph is what makes the nodes (the same deviation as B11; settled together at B12). (5) Until a faculty reviewer is named, the owner reviews as faculty; the P1 gate stays open until a subject is locked. (6) **Exit:** every check passes offline on the fake model, and a live run in dev (on the owner's OK) stages all three graphs with no cycles; the lock is recorded when review is done. **Changed during the build (owner, 3 Dec 2026): Pass 1 runs once per chapter, not once per subject** (doc 04 §3): a subject's whole hierarchy with a citation on every node is about 12–16k output tokens and the reason tier is capped at 8,192. Each call gets the chapter's CBSE lines and the subject's whole JEE section; whether every JEE unit is cited becomes a subject-level report (`uncovered_units`), not a per-call rule. Pass 3 also runs per chapter (edges into that chapter's concepts, every approved concept of the subject as a candidate), one chapter at a time in teaching order. **Pass 0:** `python -m kshitij.graph.sources cut` reads the PDFs with `pdftotext -layout`, keeps Paper 1's subject sections of the JEE syllabus and the whole CBSE syllabus, drops blank lines and commits the text with its hashes; a node cites lines as `JEE.<n>`/`CBSE.<n>`, and `concept_sources` stores each cited line's text and the hash of the text it came from, so a later syllabus shows up as stale citations. **Checks:** ids are the chapter id plus 1–3 upper-case segments, unique, parents one level up, every branch ends in a level-5 concept, sibling names distinct, every cited line exists and CBSE citations stay inside the chapter's span; edges end in the chapter, start at a known concept or a new `EXT.` node, repeat nothing and close no cycle with the approved edges (checked again on approval, so an edit cannot add one). **Flags for faculty:** `cbse_only` (a concept no JEE line supports), `no_jee`, `near_duplicate` (cosine ≥ 0.92 between concept vectors in the subject), `later_chapter`, `ext_node`. **Stable ids:** a rebuilt chapter's node with the same level, parent and name keeps its earlier id. **Lock (P1 gate):** every chapter approved or off-syllabus, every approved chapter's edges approved, every concept phrased, nothing pending, no cycle, and the manifest holds only approved graph concepts (dev still holds the B09 demo's `K1`–`K3`, which must be removed with the owner's OK before Mathematics can lock). **Students:** row-level security on `concept_nodes` shows students fixture and `published` concepts only; publishing is B25's. `typical_phrasing` (TEXT since 0002) becomes a JSON array and `enrichment_status` turns `done` when it is written. **Cost:** ledger rows are tagged per chapter (`entity_type` `chapter`, task prefix `graph_`), so `GET /v1/graph/{subject}` reports the subject's spend from the ledger rather than the per-subject `cost_estimates` row. | Project owner, 3 Dec 2026 |
| 0.28 | 4 Dec 2026 | **B12 brief decisions** (owner approved). (1) **Transcription runs over the API**, `POST /v1/papers/{id}/transcribe`, one subject per call with the subjects in parallel, as B10 does; the B07 `transcription` queue is not used, because a B07 run needs a locked concept manifest and a paper has none (settles what B11 left open). Batch mode for the backlog moves to B16. (2) **Input:** each subject's page range, from its first question's page to the page the next subject's first question starts on (a question's options can run onto it), cut into its own PDF with poppler (`pdfseparate`/`pdfunite`, already in the image) and sent inline before the prompt; the gateway gained document input (the cache key includes each document's SHA-256; a batch request refuses documents) and a per-call thinking level, set `low` for transcription (doc 05). Every page is rendered once at 100 dpi into the papers bucket (`paper_pages`) for the Studio. (3) **Where text lands:** every chunk's final output in `source.transcriptions` and, on approval, each question's verbatim text in `source.question_text_raw` (S6); `questions` and `question_options` are written on approval as `approved` with the NTA ids and `answer_status = 'pending'` (B13 joins the key); row-level security lets students see fixture or published questions only (B25 publishes). (4) **Review:** one `paper_subject` item per subject (25 questions), the pages beside it in the Studio, a flag on each question that is uncertain, has a diagram, was retried, or failed. Doc 05's lighter rule (flagged plus a sample) is decided at B16 on the measured error rate. (5) **Retries:** one repair on the same chunk (the pages are resent), no escalation to Argon; then the chunk shrinks (subject → section → halves) down to one question, and what still fails goes to faculty with its failures, empty, never guessed. (6) **Diagrams:** the model returns each figure's page and box on 0..1000; the code crops it at 150 dpi into the bucket (`question_assets` kind `diagram`, with the box). A box off its page, or a diagram without one, keeps the page image and is flagged. **Deviations from the brief:** the crop uses poppler's `pdftoppm` window rather than Pillow, so no new dependency; and `POST /v1/papers/import` was added because Cloud Run takes no PDF from the CLI: the owner copies a paper into the bucket with `gcloud storage cp` and the smoke job imports it (the same file again returns its paper). **Found live in B10 and fixed before B12 (PR 24):** Vertex refuses `maxItems` in a response schema; the gateway leaves it out of what the model is sent and validation still enforces it. | Project owner, 4 Dec 2026 |
| 0.29 | 5 Dec 2026 | **Found in the live B12 exit run, fixed with the owner's OK.** 5 April Shift 1 Chemistry failed its whole-subject read and repair, then shrank to about 30 calls made one after another; the request passed Cloud Run's 300 s limit (504) and the server's late work was lost. (1) **The parts of a failed chunk are read in parallel**, four at a time per subject. (2) **Each transcription request has a 150 s budget:** after it, no new chunk starts (calls in flight finish), and the subject returns `partial` with nothing staged. The next request reads the subject again from the top; every call that already finished replays free from the gateway's result cache (`llm_results`), so it carries on where the last stopped. A request always makes at least one new call before it can stop, so it always progresses. (3) **`kshitij-smoke transcribe`** asks again while a subject is `partial`, at most 8 requests per subject; the run cap applies to each request. No schema change. **Found on the re-run after deploy:** (4) poppler writes a fresh `/ID` into every cut, so the same pages never hit the result cache and each `partial` request paid again; a document now carries a stable key for the cache (the paper's hash and page range). (5) The smoke job is stopped at 600 s, so the runner starts no new request after 380 s and says to execute the job again, which carries on. **Found on the second re-run:** (6) a chunk the gateway refuses (invalid JSON or schema) never enters the result cache, so it was paid for again on every `partial` request; a request now reuses the chunks its transcription already recorded in `source.transcriptions`, passed or failed, before calling the model. | Project owner, 5 Dec 2026 |
| 0.30 | 5 Dec 2026 | **The rest of Milestone 4, built together** (owner's request: one PR for B13–B16 rather than one per brick; §15.1's per-brick gate is set aside for this milestone only). Owner's answers: B13 on a hand-written key in NTA form; B15 and B16 Mathematics only; live exits run after merge. **B13:** `POST /v1/papers/{id}/answer-key` takes `{nta_question_id, answer}` entries: an MCQ's NTA option id (several, comma separated, after a challenge), a numeric answer, or `DROP`; each upload is a new version; the newest is joined on NTA ids (`is_correct`, `correct_answer` as A–D, `answer_status = 'nta_key'`, `answer_key_version`); questions the key does not cover, or dropped, stay `pending`; the report names missing, foreign and invalid entries and what changed. Reading a key from a PDF waits for a real key (D7). **B14:** normalised-text hash (LaTeX spacing, `$`, whitespace, case removed; options sorted) for exact duplicates; B05 vectors for near duplicates at 0.95 until calibration replaces it; `calibrate` compares one question read twice (from `source.transcriptions`) with different questions. Found: `embed_many` started every text at once against a bulkhead with no queue, so a backfill of more than 16 failed; it now waits its turn. **B15:** Signal 1 lexical patterns are data (`mapping/data/lexical.toml`), checked against the locked manifest, and start empty until the graph is locked; Signal 2 the 5 nearest locked concepts; Signal 3 a Flash-Lite pick among them; Signal 4 supporting concepts at 0.75 or more, from the same 5; below 0.7 confidence goes to faculty as one `concept_map` item per paper; L2 rows per session for every locked concept (appeared or not); `co_tested_with` edges from concepts tested together. Agreement on a faculty-tagged sample is `POST /v1/mapping/agreement`. **B16:** `kshitij-smoke corpus URI...` runs each paper through B11–B15, reports per paper, carries on past a failed paper, resumes on re-execution, and flags fewer than 10 papers as an L5 risk; only the five April 2026 papers have question content (doc 05: the 2023 files do not). Migration 0021. | Project owner, 5 Dec 2026 |
| 0.31 | 6 Dec 2026 | **B14 threshold calibrated (live exit).** `kshitij-smoke calibrate JEE_APR26_4S2 JEE_APR26_5S1` on dev compared 1,149 pairs of one question transcribed twice with 1,149 pairs of different questions from the same paper and subject: same lowest 0.966 (median 0.999), different highest 0.873 (median 0.771); no overlap, suggested midpoint 0.919, cost $0.0055. The owner set the near-duplicate threshold to **0.92** (from 0.95) so that lightly reworded reuse across years is still flagged; flags still go to faculty and nothing is merged. **B16 live:** the corpus run over both dev papers loaded both, transcribed nothing again, and reported no key, no approved questions and mapping waiting for the graph lock ($0). Evidence: `evidence/M4/LIVE.md`. | Project owner, 6 Dec 2026 |
| 0.32 | 7 Dec 2026 | **B12: a chunk that times out shrinks** (owner's choice, 7 Dec). The other three April papers were loaded into dev on the owner's OK; 5 April Shift 2 Chemistry, read whole, got no answer within 60 s on all three of the gateway's tries, twice, and the request failed with 504. A timed-out chunk now counts as failed: it is recorded in `source.transcriptions` (rule `timeout`, so a resumed request does not wait on it again) and shrinks like a chunk that fails its checks. A single question that times out is still an outage and fails the request, so a subject of empty questions never reaches faculty. **B16:** the L5 depth risk counts every valid paper in the corpus (`corpus_papers`), not only the papers of that run. | Project owner, 7 Dec 2026 |
| 0.33 | 8 Dec 2026 | **D7 settled: the real answer key.** The owner supplied NTA's JEE Main 2026 Session 2 final key for B.E./B.Tech ("on which result compiled", 18 pages: every April shift, a page for centres in India and another, with other ids, for centres outside India). It answers MCQs by the correct option's NTA id, as B13 already took, so B13's format stands. **Owner's OK ("Yes, build and load"):** `POST /v1/answer-keys/import {uri}` reads the key PDF from the papers bucket with `pdftotext -layout` (no model call), splits it by NTA question id onto every valid paper, and stores each paper's part as its next key version through the B13 upload (joined, reported); a paper that already has those entries is `already_stored`. Smoke command `kshitij-smoke key URI`. Answer forms seen on the real key: option ids; several ids (`a, b`); numbers; alternatives (`41 or 42`, now comma-separated numbers in B13); `Drop` / `Dropped`; and words (`Any non -negative Integer`: every answer earned the marks), kept as `DROP` so the question stays `pending` and out of L5, and listed as `unusual`. Checked offline against the five April papers: every question of all five is in the key. The January 2026 Session 1 key, also supplied, has no matching papers yet (only memory-based reconstructions without NTA ids were found, which are not used). | Project owner, 8 Dec 2026 |
| 0.34 | 8 Dec 2026 | **B20 brief decisions** (owner approved, 8 Dec). Milestone 5 starts while faculty review Milestone 4's staged work (runbook `docs/REVIEW_RUNBOOK.md`); each brick is built and tested on the fake model first, and its live exit waits for the Mathematics lock and the B15 mapping run. (1) **Pilot chapter:** chosen after the mapping run from the measured count of April 2026 questions per Mathematics chapter (dev recommends two); B20 does not need it to be built. (2) **One brick at a time** again (§15.1), Milestone 4's batching was for that milestone only. (3) **C6 for L1:** one Pydantic contract (`kshitij.layers.l1`) is the prompt schema, the rules and the table. The model writes definitions, formulae (with ids, or `no_formulae_reason` when a concept has none), the solution path as a flat list of steps that each name their parent (no recursive schema), and 2–4 execution slips (`traps`). Doc 06's `jee_evidence`, `freq` and `section` are counts, so the model does not write them: `evidence` is counted in SQL over the mapped papers when faculty approve (S1), and HIGH/MEDIUM/LOW is L2's (B21). `wrong_branches` stay empty until the B25 back-link. Rules: the concept named, formulae or a reason, well-formed unique ids, one tree rooted first with every parent earlier, every formula used and every use a formula, no wrong branches yet, distinct traps, balanced LaTeX in every text. (4) **Context:** the concept's approved, non-fixture past-paper questions (newest 12, answers marked), its syllabus lines and phrasings (doc 06 §3); a concept with none is built from the syllabus alone and flagged `no_evidence`. (5) **Tier:** reason (Gemini 3.8 Flash, doc 06 §2), live calls for the pilot chapter; batch later if a full rebuild is chosen at D3b. Escalation to Argon as every B18 contract. (6) **Gate:** the subject's manifest must be locked (409 `not_locked`) and only manifest concepts are built. **Built:** migration 0022 (`concept_factsheets` gains `no_formulae_reason`, `traps`, `evidence`, `prompt_version`, `item_id`, approval columns; row-level security so students read an approved factsheet only for a concept they can see); `POST /v1/layers/L1/generate` (ops, admin; a concept or any node above it; approved concepts skipped unless `regenerate`) and `GET /v1/layers/L1/{concept_id}` (faculty, ops, admin); review kind `layer_l1`, one item per concept deciding its L1 `layer_status`; approval writes the factsheet; `kshitij-smoke layer L1 SCOPE_ID [CAP]`. While a rebuilt factsheet waits for review, the approved one stays. | Project owner, 8 Dec 2026 |
| 0.35 | 8 Dec 2026 | **B10 Pass 3: a longer model timeout for edge calls only** (owner's choice, 8 Dec, over lower thinking). The live Mathematics edges run staged 13 of 27 chapters (about $0.29), then the next request ran 190 s and failed 504: one chapter's call passed §7.1's 60 s limit on all three tries, which opened the 3.8 Flash breaker, so every retry failed 503. Later chapters carry every earlier chapter's concepts as candidates and reason longer. **Decided:** a build contract may set its own model-call timeout (`Contract.timeout_seconds`, carried on `Call`; not a cache input); graph edges set 150 s; every other call keeps 60 s (§7.1 otherwise unchanged). Lower thinking was the alternative and was not taken, because edge quality depends on the reasoning. | Project owner, 8 Dec 2026 |
| 0.36 | 8 Dec 2026 | **Mathematics locked; pilot chapter; B21 brief decisions** (owner approved, 8 Dec). **Lock:** the Mathematics graph was locked in dev on the owner's go (174 concepts, 313 prerequisite edges, 14 `EXT.` nodes); `kshitij-smoke graph-lock SUBJECT` (PR 35) calls the admin-only gate. Two edges items built before the other chapters were refused on approval (an `EXT.` node or edges approved since); the owner rejected them and Pass 3 rebuilt them against the current graph. **Mapping:** 125 April 2026 Mathematics questions mapped ($0.085): 121 applied, 4 below 0.7 confidence to 3 `concept_map` items. **Pilot chapter: Conic Sections** (owner, from the measured counts: 16 of 125 questions, the most of any chapter; Sequence and Series second with 10). The B20 live run staged its 7 factsheets ($0.082). **B15's agreement exit, deferred:** no faculty reviewer is available, so for the demo the owner asked dev to fill the 20-question tagging sheet. Claude tagged it from the page images (19 of 20 agree, computed locally); it is one model grading another and Claude had seen some of the mapper's answers, so it is **not** the faculty check. The exit stays open until a named faculty reviewer tags a fresh sample (`evidence/M4/tagging/`). **B21 (L2, L3, L4), one brick on the B20 runner, in §6.1's order:** a concept's layer is `blocked` until its previous layer is approved. (1) **L2 counts are SQL's (S1):** sessions appeared out of sessions ingested (never a hard-coded 13), questions and sections are shown to the model as facts; its output states no count (a rule refuses one), and weightage is computed on approval: HIGH at 60% of sessions or more, MEDIUM if it appeared at all, LOW otherwise (`l2.HIGH_SHARE`). The model writes 1–5 question **shapes** (never questions) with UPPER_SNAKE parameter slots, and a difficulty label with a reason, labelled its judgement because NTA publishes no per-question difficulty; `difficulty_range` stores the label on a 1–5 scale. (2) **A concept with no mapped question gets no L2 call:** a counts-only overlay (LOW, no templates) is staged flagged `no_evidence`; faculty may add shapes. (3) **Paper composition rules are not built** (faculty policy for mock exams, outside the MVP). (4) **L3:** 1–3 objectives on the fill tier; mastery must carry a number and no vague words, the student-facing text speaks to "you" and differs from the technical one, weekly volume 1–20 is proposed and faculty set it. (5) **L4 annotates the locked edges, it does not draw them** (a deviation from doc 09, whose L4 draws edges): every locked edge into a concept gets strength `hard`/`soft`, a blocking weight (hard 0.5 or more) and a rationale; an edge outside the locked set is refused, so no forward edge or cycle can appear; a missing prerequisite is recorded in `concept_prerequisite_reviews.missing` for the next graph version. A concept with no locked prerequisite is staged without a call, flagged `no_prerequisites`. (6) No Batch API (a chapter is about 15–20 calls). Migration 0023: overlay and objective approval columns, edge strength and rationale, `concept_prerequisite_reviews`; students read approved objectives of concepts they can see and never read `exam_overlays`. Exit: Conic Sections complete to L4, each layer live on the owner's OK after the previous layer's review. | Project owner, 8 Dec 2026 |
| 0.37 | 9 Dec 2026 | **B21 exit met; B22 brief decisions** (owner approved, 9 Dec). **B21 live:** Conic Sections L2 ($0.035; 5 calls, 2 concepts `no_evidence`), L3 ($0.0076, Flash-Lite, 1 repaired) and L4 ($0.033, 7 calls) staged and approved by the owner as faculty stand-in; with L1 ($0.082) the chapter is complete to L4 for about $0.16. **B22, L9 core and the vocabulary lock, in §6.1's order after L4:** (1) **Vocabulary scope (deviation from doc 10 Step 0):** doc 10 builds `APPROVED_TOKENS` from L9 templates across all of a subject's nodes; version 1 of the Mathematics vocabulary is built from the pilot chapter only. A later chapter whose templates use a token outside the lock proposes an addition: the next version repeats every earlier token unchanged and adds the new ones, each recording the version it was added in; a locked version never changes (`vocabulary_locks`, `trigger_vocabulary`, DB triggers refuse update, delete and truncate). (2) **L9 builds from the approved L2 shapes,** 3–5 templates per concept (doc 13), each a literal generator instruction; a concept with no mapped question is still built, from L1 and L2, flagged `no_evidence`. (3) **Rules:** every changing value is a `[PARAM_X]` slot and no other placeholder style (the July 2026 audit's #1 defect, 94 of 155); `parameter_slots` equal the names in the text, each once, UPPER_SNAKE; the templates cover each question type the concept's past questions use (counted in SQL, checked again on approval); `required_components` are snake_case tokens; template ids `L9.<concept>.NN`; after the lock, approval refuses a token outside it. (4) **Not built:** paper composition rules (faculty policy, as at B21), `wrong_option_sources` (needs L6+7, B25), composite templates (outside the MVP), the Batch API. (5) **The lock is a review item, not a Studio page:** `POST /v1/vocabulary/lock {scope_id}` (ops, admin) proposes the next version with one reason-tier call and stages one `vocabulary` item per subject; it refuses with 409 `l9_not_approved` until every concept in scope has approved templates (after a lock, a concept whose L9 draft waits for review counts, and its draft's tokens are read) and 409 `nothing_new` when every template token is locked. The model adds tokens with definitions and aliases each template token it merges; every template token must be added or aliased once, and no locked token is proposed again. Faculty edit the list in the generic form; approving it is the lock, and it rewrites the scope's approved templates through the aliases. `GET /v1/vocabulary/{subject}` (faculty, ops, admin) reads the locked versions. (6) **Tiers:** L9 and the proposal on the reason tier (3.8 Flash). Migration 0024: `question_type_templates` gains type, difficulty, Bloom, position and approval columns; `vocabulary_locks` and `trigger_vocabulary`, unreadable by students. Smoke: `layer L9 SCOPE [CAP]`, `vocabulary SCOPE [CAP]`. Exit: Conic Sections has approved L9 templates and Mathematics vocabulary v1 is approved and locked by faculty (the owner as stand-in). | Project owner, 9 Dec 2026 |
| 0.38 | 10 Dec 2026 | **B22 exit met; B23 brief decisions** (owner approved, 10 Dec). **B22 live:** Conic Sections L9 ($0.071; 7 concepts, 2 `no_evidence`, every one passed on its first call) approved by the owner; the vocabulary proposal ($0.028, 73 template tokens) approved, locking Mathematics vocabulary v1 (a second proposal returns 409 `nothing_new`). **B23, L5 misconceptions, after L9 core and the lock:** (1) **Bake-off sample (deviation from doc 99 §5):** doc 99 asks for 20 approved concept nodes judged blind by two faculty; the MVP runs the 7 pilot-chapter concepts, judged blind by the owner as the single faculty stand-in. (2) **Rule fixed before the run:** choose Gemini 3.8 Flash unless its accept rate (accepted plus edited records over records generated) is more than 10 points below Gemini 4 Argon's, or the confirmed recall shows a golden-set misconception Argon recovers and Flash misses; then Argon. Each arm builds every concept once, with the same context and checks, a repair on its own tier and **no escalation** (escalating Flash to Argon would mix the arms). (3) **Blind review in the Studio:** each arm that passes its checks is one `l5_bakeoff` item labelled A or B at random per concept, with no model named anywhere the reviewer sees; the decision becomes a verdict per record (unchanged `accept`, reworded `edit`, removed `reject`, a reviewer's own record `added`). Nothing reaches the content tables; outputs are kept in the new `eval` schema (`eval.l5_bakeoff_runs`, `eval.l5_bakeoff`). (4) **No second generation:** `POST /v1/l5/bakeoff/{run_id}/promote` stages the chosen arm's reviewed records as ordinary `layer_l5` items, flagged `bakeoff` with their verdicts, for approval; a concept whose chosen arm failed or was rejected outright is left to a normal `layer L5` run. If Argon is chosen, the L5 spec moves to the author tier in a one-line follow-up. (5) **The L5 contract (C6)** carries all nine fields of doc 10's table: statement, correct conception, why held, symptom, `paper_evidence` (ids of the keyed past questions the prompt showed), remediation, student-friendly explanation, 1–3 trigger features, severity. **Up to 12 per concept, no floor** (doc 10's 38 makes a model pad). **Severity** is Critical/High/Medium/Low, stored with `severity_basis = 'estimated'` until student answers measure it. (6) **Gates and checks, in code:** L5 runs only after approved L9 and with the subject's vocabulary locked (409 `vocabulary_not_locked`, doc 10 §6's hard gate); questions whose key is pending are left out of the context and cannot be cited; every trigger feature is a locked token; when none fits, the model names the gap in `vocabulary_gaps` instead of inventing one; statement and correct conception may not say the same thing, nor two records the same belief (word overlap ≥ 0.85). A concept with no keyed question is built from L1, L2 and L9, flagged `no_evidence`. (7) **Golden set:** `POST /v1/eval/legacy-bank/import` (admin) loads the old bank for a chapter from a CSV in the papers bucket (`legacy_id`, `statement`; optional `old_node`, `correct_conception`, `faculty_approved`) into `eval.legacy_bank`, which no context reader touches (tested: no prompt carries it; students cannot read the `eval` schema). `POST /v1/l5/bakeoff/{run_id}/recall` matches each old statement to each arm's statements by embedding (cosine ≥ 0.80) and stages one `l5_recall` item for the reviewer to confirm. Without the owner's old-bank files the recall part of the exit is recorded as pending and moves to the B25 gate for D3b. Migration 0025: `misconceptions` gains `evidence_question_ids`, `severity_basis`, position and approval columns; schema `eval`. Approval writes `misconceptions`, `misconception_concept_links` and `trigger_features`, replacing the concept's set (ids `MIS.<concept>.NN`). Smoke: `bakeoff SCOPE [CAP]`, `bakeoff-score RUN`, `bakeoff-promote RUN`, `bakeoff-recall RUN`, `legacy URI SUBJECT SCOPE`, and `layer L5 SCOPE [CAP]`. Exit: the bake-off run and scored, a model chosen by the rule; Conic Sections L5 approved by the owner; recall against the old bank reported, or pending until the files arrive. | Project owner, 10 Dec 2026 |
| 0.39 | 11 Dec 2026 | **B23 follow-up: the bake-off respects each model's limit, and a run can be voided** (owner approved "fix and void", 11 Dec). The first live bake-off on Conic Sections let up to 4 Argon calls start at once against Argon's `max_concurrent` of 2; the third got 503 `model_busy` after about $0.5 of calls, and the other arms kept running and staged part of a run. Now each arm waits for a slot on its own tier, sized from the route's `max_concurrent`; if any arm fails, the others are cancelled and the run is voided at once. Migration 0026 adds `voided_at`, `voided_by` and `void_reason` to `eval.l5_bakeoff_runs`. Voiding (ops/admin, `POST /v1/l5/bakeoff/{run_id}/void`) withdraws the run's pending blind items through the review queue (rejected by the voiding account, code `other`, audited) and makes the run refuse score, promote and recall (409 `voided`); a promoted run can't be voided. Read-only `GET /v1/l5/bakeoff?scope_id=` lists runs. Smoke: `bakeoff-runs SCOPE`, `bakeoff-read RUN`, `bakeoff-void RUN REASON`. **Security exception (owner approved, 11 Dec):** the CI dependency audit ignores orjson 3.13.0's advisories PYSEC-2026-4403 to 4406 (no fixed release; orjson comes in through LangGraph/LangSmith for the tutor) until 31 Dec 2026 only; the audit fails again from 1 Jan 2027 unless the owner renews it. Remove the exception when orjson ships a fix. |
| 0.40 | 11 Dec 2026 | **B23 exit met; B24 and B25 built together** (owner approved the combined brief, 11 Dec: one brief, one PR, one budget; B26 left out, so **D3b stays open**). **B23 exit:** the bake-off rerun on Conic Sections ($0.34) chose Gemini 3.8 Flash by the fixed rule (35/35 accepted vs Argon 29/29 at $0.317); L5 stays on the reason tier and the owner approved the promoted items. (1) **L6+7** (`layer_l6`, fill tier): one call per concept writes one distractor template per eligible pair, where a pair is an approved misconception and an approved L9 template sharing a trigger token (doc 11's filter, computed in code; `code/04` was never supplied). Rules: each pair once and only eligible pairs, the trigger is the shared tokens, `[PARAM_X]` slots exist in the template with one default each, the chain is a worked calculation (`=` and a number), LaTeX balanced. Priority starts HIGH for Critical/High severity. Approval writes `distractor_templates` (ids `DT.<concept>.NN`) and fills L9's `wrong_option_sources` by code. (2) **L8** (`layer_l8`, fill tier): one call per concept, one structured probe pair per misconception (a four-option MCQ with its key and the wrong belief's option, plus a practice problem and its answer). (3) **Key verifier (§6.4)**: before staging, every probe is solved independently on the reason tier with Gemini's code-execution tool (confirmed live on Vertex global): the MCQ without its key, the practice problem before seeing the stated answer. Disagreements are flagged (`key_mismatch`, `practice_mismatch`, `key_unverified`) and kept in `probe_key_checks`; approving a disputed probe unchanged is refused. `GET /v1/content/key-checks?scope_id=` reports the catch rate. (4) **L1 back-links** (`layer_l1b`, fill tier): one call per concept places each misconception on the solution-path step where it goes wrong; approval writes the factsheet's `wrong_branches`. (5) **Option matching** (`option_match`, reason tier, `POST /v1/content/match`): one call per keyed past-paper MCQ diagnoses every wrong option as a `misconception` (confidence ≥ 0.75, with its template, this question's slot values and "what you calculated"), an `execution_slip` from a fixed list of 10 subject-agnostic slips, or `unmapped`; one review item per question; approval writes `option_diagnoses` and `question_options.misconception_id`. (6) **Compile and release** (`POST /v1/content/compile`, no model call): one card per wrong option and one concept fallback per numeric question, built from approved records only and each checked against the B29 contract, into a draft `content_versions` row; MCQs not fully matched are left out and listed. One `content_release` item; approving it publishes the version, its questions and the concepts above them. Compiling again rebuilds the draft and withdraws the stale release item. Card provenance now allows text template ids. (7) **Safety**: build-time model calls (the build loop and the verifier) wait for a free slot on their tier instead of failing with `model_busy` (the B23 lesson); live traffic still fails fast. L5 re-approval refuses to drop a misconception that L6+7, L8 or a matched option uses; L6 re-approval refuses to drop a template a matched option uses. Migration 0027. Smoke: `layer L6|L8|L1B SCOPE [CAP]`, `match SCOPE [CAP]`, `compile SCOPE VERSION`, `key-checks SCOPE`. **Switch-over** (after the release is approved): one Terraform apply pins `mat-conics-v1`; the fixture is unloaded; smoke, e2e and the demo seed move to Conic Sections; Demo 2 recorded live. Live budget for the batch: $3 total (estimate $0.6–1). |
| 0.41 | 11 Dec 2026 | **Card layers: a longer model timeout, and live runs one concept at a time** (owner's choice, 11 Dec). The first live L6+7 run on Conic Sections (whole chapter, one request) needed repairs and Argon escalations, ran past the API's 300 s Cloud Run request limit (504), and its late Argon calls ran past the gateway's 60 s timeout until Argon's circuit opened. Now L6+7, L8, the L1 back-links, the L8 key verifier and option matching give each model call 150 s (the per-contract `timeout_seconds` of v0.35), and live runs go one concept per request (`layer L6 <concept>`), so each request stays inside 300 s. No infrastructure change. |
| 0.42 | 11 Dec 2026 | **L8 writes on the reason tier, and a disputed key is repaired before staging** (owner's choice, 11 Dec). The first live L8 run on Conic Sections (fill tier, Flash-Lite) staged all 7 concepts, but the independent solver disputed 36 keys on 7 items (for example a practice answer of 225 where the solve gives 81, and 20 for 2√101); reading every flag (new read-only smoke `flags KIND`) showed the keys were wrong, not the solver. (1) L8 moves to the **reason** tier (Gemini 3.8 Flash), as L5. (2) The build loop gains an optional async `verify` on the contract, run on output that passed the rules; for L8 it is the key solve, so each disagreement (`key_mismatch`, `practice_mismatch`, `key_unverified`) is a violation that the loop repairs and then escalates to Argon, like a broken rule. Only an item still disputed after the escalation reaches faculty flagged, and the approval guard is unchanged. The staged payload's checks are reused, so its probes are not solved twice. A faculty edit is still checked by the rules only. The 7 pending L8 items from the first run are rejected by faculty and L8 is re-run per concept. No migration. |
| 0.43 | 12 Dec 2026 | **A fresh re-run skips the result cache** (owner's choice, 12 Dec). Re-running L8 for two concepts after faculty rejected them replayed the cached model answers at $0 (the gateway's result cache, B04a, keys on the prompt), so the same disputed items came back. A layer run can now pass `fresh` (`POST /v1/layers/{layer}/generate`, smoke `layer LAYER SCOPE CAP fresh`): every build-loop call skips the cache read and calls the model again. The first stored answer still wins the cache, so a plain run is unchanged. The key solves are not affected (new probes are new prompts). No migration. |
| 0.44 | 12 Dec 2026 | **L6+7 prompt v2: a slot default is a bare value** (owner's choice, 12 Dec). Hyperbola's L6+7 item went to faculty three runs running (including a fresh one) because a `param_defaults` value was a sentence ("has transverse axis equal to the major axis of the ellipse …"), over the 60-character limit. The limit stays, since a default is substituted into an answer option; `layer_l6/v2` says plainly that a value is only the number, short expression or equation that fills the slot, with a wrong and a right example. A `Spec` now names its prompt version (default v1), and the approved templates record the version that wrote them. Other layers are unchanged. No migration. |
| 0.45 | 13 Dec 2026 | **Key sheet of a content version** (B25 switch-over, owner's go-ahead 13 Dec). `mat-conics-v1` is published (15 questions, 39 cards; `JEE_APR26_6S2_Q011` left out, its match pending a rebuild). Before the fixture is unloaded the e2e tests and the demo need, for real content, what the fixture file gave them: which option is right and which wrong option shows a misconception. That lives only in the database, so `python -m kshitij.content.keysheet VERSION` (read only, run on the kshitij-db-admin job) prints it in the fixture file's shape; the sheet for `mat-conics-v1` is then committed beside the e2e tests in the switch-over PR. |
| 0.46 | 13 Dec 2026 | **Dev serves real content: switch-over to `mat-conics-v1`** (B24+B25 brief decision 8; owner chose the two options below on 13 Dec). Terraform pins `mat-conics-v1` (the one apply the brief allowed) and the fixture is unloaded from dev. The deploy smoke practises Conic Sections (`MAT.CONICS`); the web shell topic defaults to it. The demo no longer names question ids: Asha's history is drawn at seed time from the pinned version's cards (two misconception answers in the concept with the most misconception questions, each with a wrong probe, so her gap there is confirmed; right answers elsewhere; a slip and a wrong number where the version has them; a five-question chapter test, 2 of 5 right), and the Studio demo's eight `demo_review` drafts are the version's first eight misconception options by question id and label, the last without its `why_held` (owner's choices: pick from cards; rebuild the drafts on conics). The e2e tests read keys from the committed key sheet of the pinned version (`web/e2e/content/`, v0.45) instead of the fixture file; a new pinned version needs its sheet in the same PR. The fixture file and loader stay for local and integration tests. |
| 0.47 | 14 Dec 2026 | **Demo 2 (the MVP demo) passed in dev on `mat-conics-v1`** (owner approved the Demo 2 brief, 14 Dec). Recorded live (`evidence/B25-demo2/`, script `docs/DEMO2.md`): Asha's confirmed parabola gap, a misconception card with its provenance, a probe moving the gap, the tutor answering about her card and declining a new problem (D9), a **concept-level card for a wrong numeric answer (C3)**, a 5-question chapter test, and the Studio (a refused flagged draft, edit-and-approve, reject, bulk approve, stats). **Resolved share** (go/no-go for widening): 11 of 36 wrong options (31%) resolve to an approved misconception, 7 (19%) to an execution slip, 18 (50%) are unmapped and get the concept fallback; `JEE_APR26_6S2_Q011` is left out of v1. Key checks: 81/95 probe keys, 59/95 practice answers agreed. New read-only smoke command `explain ENTITY` (the decision chain and cost behind a record, from `/v1/decisions/explain`); **Live (after merge): the criterion that every card's cost and decision chain is retrievable is only partly met.** The card's question shows its match approval and the match call's cost ($0.0188). The chain does not reach the L5/L6+7/L8 records the card rests on, and L5's bake-off cost is charged to the bake-off run (`evidence/B25-demo2/explain.txt`); this is a follow-up. **D3b stays open** (owner's choice): B26 was left out, so there is no measurement of the old bank; decide at Milestone 6. |
| 0.48 | 15 Dec 2026 | **A card's full cost and decision chain** (owner approved the brief, 14 Dec; closes the Demo 2 criterion v0.47 left partly met). (1) **Compile logs one `card_compile` decision per card** on `diagnostic_cards:<card_id>`, in the compile's own transaction. Its `inputs_ref` names what the card is built from: a misconception card → the question's match (`questions:<qid>`), L5 (`misconceptions:<concept>`), L6+7 (`distractor_templates:<concept>`), L8 (`diagnostic_probes:<concept>`) and its probe's key check (`diagnostic_probes:<concept>#<position>`), and the release (`content_versions:<v>`); an execution slip → the match and the release; a concept fallback → L1 (`concept_factsheet:<concept>`), L1B (`concept_factsheets:<concept>`), L5, its probe if any, the match for an unmapped option, and the release. (2) **Promote logs one `bakeoff_promote` decision** on `misconceptions:<concept>` pointing at `l5_bakeoff:<concept>`; the run, arm and tier chosen are in its `alternatives`. Bake-off calls of both arms and every run are charged to `l5_bakeoff:<concept>` (B23), so **explain counts the whole bake-off as the cost of the concept's L5** (owner's choice, 15 Dec, over a narrower per-arm reference). (3) The key sheet lists each card's `card_id`. (4) **Backfill:** `python -m kshitij.content.provenance backfill VERSION` (on `kshitij-db-admin`) logs both for a version compiled before this; it only appends to `decision_log` and skips what is logged. **Migration 0028** adds the two decision kinds to `decision_log`'s allowed list (the brief said no migration; the kind check needs one: owner approved, 15 Dec). The chain stops at these records: a layer's own inputs (L5 on L1 to L4) are not followed, and concept-level costs (L5, L6+7, L8) appear once as their own records, not split per card. No model calls. **Live in dev, 15 Dec:** the backfill added 39 card and 5 promote decisions; `explain` on Asha's Q012 card reaches 19 records, $0.737 (`evidence/B25-demo2/explain-card.txt`). **§3's cost and decision chain criterion is met.** |
| 0.49 | 15 Dec 2026 | **Three follow-ups from the switch-over** (owner asked to fix them, 15 Dec). (1) **Match:** `POST /v1/content/match` takes `fresh` (call the model again instead of replaying a cached answer, as layers do since v0.42; smoke `match SCOPE [CAP] [fresh]`), and a budget stop or outage inside a run is raised as itself, not as a TaskGroup's group: a run cap hit is 402 `budget_exceeded`, not 500 (seen live on hyperbola, 13 Dec). (2) **Fallback card provenance** carries `approved_at`, the date L1 was approved (it was null). Published `mat-conics-v1` cards cannot change, so this shows from the next version. (3) **Flaky test:** the transcription timeout test pinned the breaker shut; whether 5 timeouts landed in a row depended on database timing against sibling chunks. That the breaker opens on repeated timeouts is now a gateway unit test. No migration, no model calls. |
| 0.50 | 15 Dec 2026 | **Revise an approved L5 without a model call; `mat-conics-v2` planned** (owner approved the brief, 15 Dec). `POST /v1/layers/L5/{concept}/revise` (ops) stages the concept's approved L5 again, unchanged, flagged `revise`; faculty correct its text in the Studio, and approval rewrites it through the normal L5 path, keeping every misconception id (by position), so L6+7, L8 and matched options stay valid. 409 `not_approved` / `pending`; 422 `not_revisable` for other layers. Smoke `read LAYER CONCEPT` (read only) and `revise LAYER CONCEPT`. **Plan for `mat-conics-v2`:** a read-only scan of every concept's L5 "how to fix" text for lines written to a teacher; a fresh re-match of Q011 (one reason-tier call, cap $0.10); faculty approve the match and correct the flagged texts; compile `mat-conics-v2` and approve its release; then the pin (Terraform, owner's OK), key sheet, e2e and demo seed move to v2. `mat-conics-v1` stays published but unserved. No migration. |
| 0.51 | 15 Dec 2026 | **Dev serves `mat-conics-v2`** (the v0.50 plan, owner approved the brief and the release, 15 Dec). A read-only scan found 19 of 25 L5 "how to fix" lines written to a teacher; they were rewritten in the student's voice through `revise` and approved as edits, with no model calls (read back: exactly those 19 changed, no other field or id). `JEE_APR26_6S2_Q011` was re-matched fresh ($0.074: two validator rejections, then an escalation) and approved. `mat-conics-v2` compiled with no model calls: 16 questions, 42 cards (11 misconception, 9 slip, 22 fallback), no problems. Terraform pins `mat-conics-v2`; the e2e tests read its key sheet (`web/e2e/content/mat-conics-v2.json`; the 15 shared questions keep v1's keys and diagnoses); Demo 2's explain step names the v2 card. `mat-conics-v1` stays published but unserved. **Known gap:** a `revise` item can be approved unchanged, singly or in bulk; two rounds were, and nothing changed. Evidence: `evidence/B25-v2/`. No migration. |
| 0.52 | 15 Dec 2026 | **D3b decided by the owner: fresh rebuild, no seeding.** The B25 gate was to decide with the old bank's recall figure; its files were never supplied (B23 measured recall on 2 test records only), and the owner confirmed it was generated and audited, never faculty-approved, so seeding would save no review time. Every chapter beyond Conic Sections is built fresh through B20–B25, one chapter at a time on the owner's OK; **B26 is dropped**. The old bank stays out of every prompt (D3). Next chapter by April 2026 question count: Sequence and Series (10 questions). No code change, no model calls. | Project owner, 15 Dec 2026 |
| 0.53 | 15 Dec 2026 | **Visual restyle of the student app and the Studio** (owner approved the direction, 15 Dec: "more Gen Z and peppy, not flashy, appropriate for edtech"). Restyle only: no label, button text, role or route changes, so the e2e tests and the demo scripts are unchanged. Violet base with lime for good news and fixes and coral for mistakes and confirmed gaps; soft lavender page, rounded cards and pill controls, line icons (no emoji), small rise-in motion that stops under `prefers-reduced-motion`; dark mode kept. Text meets WCAG AA in both themes (§13). Two web dependencies: `lucide-react` (icons, tree-shaken) and `@fontsource-variable/plus-jakarta-sans` (the typeface, bundled at build time, so no request to a font service at run time). | Project owner, 15 Dec 2026 |
| 0.54 | 21 Dec 2026 | **New papers from the Studio: three bricks** (owner's decisions, 20 Dec). (1) Upload lives in a **Papers tab in the Faculty Studio**; ops and admin upload and run steps, faculty read and review results in the queue as before (server roles unchanged). (2) The goal is the **full chain from a new paper to students**, built as three bricks: **B46** Papers tab (upload, layout check, answer key, transcription, dedupe, mapping), **B47** chapter build (layers, option matching, compile, release), **B48** go live and several chapters. (3) **Going live moves from Terraform to the Studio** (B48): an admin's audited Go live, with rollback, replaces the `content_version` pin; removing the pin is one Terraform apply with the owner's OK. (4) **Several chapters are served at once** (B48), one live version per chapter. **B46 decisions:** `POST /v1/answer-keys?filename=` takes NTA's key PDF as the body, reads it first (422 `not_a_key` keeps nothing), stores it in the papers bucket under its hash (`keys/<sha256>.pdf`, written once) and imports it as `/v1/answer-keys/import` does; `GET /v1/mapping/papers/{paper_id}` (faculty, ops, admin) lists each mapped question's latest mapping in paper order. Each model step in the tab sends a $1 cap per request and shows it beside its button; a transcription left `partial` is asked again, at most 8 requests, as `kshitij-smoke transcribe` does. Mapping is offered only for subjects whose graph is locked (today Mathematics). No migration; no Terraform change. |
| 0.55 | 21 Dec 2026 | **B47 brief decisions** (owner approved, 21 Dec). (1) **A Chapters tab** runs the existing build routes in order; no new step, model or prompt. (2) **What may run next comes from the server**, read from the same rules the steps check (a layer's `after` and `approved_sql`, the vocabulary's `gather`, L6 approval for matching), so the screen does not keep its own copy. (3) **One concept per request** (v0.41), one after another, each capped at $1; leaving the page stops after the request in flight and running again skips finished concepts. A concept whose last draft was rejected is run `fresh` (v0.43). (4) **L5 uses Gemini 3.8 Flash**, the B23 choice; the bake-off is not repeated per chapter. (5) **Vocabulary for a later chapter:** the new words are proposed from the waiting L9 drafts and approved before those drafts, which approval refuses while a token is outside the lock (B22, unchanged); the brief's claimed gap in L5 (running on another chapter's words) does not exist, as L5 needs that approval. A token merged into another is shown as an edit to make. (6) **Compile opens in the Studio only when every concept's layers are approved**; the route itself still compiles earlier. Version names are filled in (`mat-seq_series-v1`; an open draft is rebuilt). (7) Publishing changes nothing for students until B48. (8) **Live exit chapter: Sequence and Series**, on papers already in dev, once its cost is confirmed with the owner. The B46 live exit still waits for a paper dev does not have. No migration; no Terraform change. |
| 0.56 | 22 Dec 2026 | **B47 live exit: Sequence and Series built and released in dev** (22 Dec, owner's OK for up to $4 of model calls). (1) **Result:** `mat-seq_series-v1` published: 6 concepts, 10 questions, 28 cards (7 misconception, 4 execution slip, 17 concept fallback), nothing left out. Students are still served `mat-conics-v2`; going live waits for B48. (2) **Cost $1.89 from the ledger:** L1 $0.05, L2 $0.02, L3 $0.01, L4 $0.02, L9 $0.18, vocabulary $0.01, L5 $0.15, L6+7 $0.66, L8 $0.40, back-links $0.01, option matching $0.38. (3) **How it ran:** as `demo-admin`, against the deployed app. The early steps used the Chapters tab's buttons; L6+7, L8, the back-links and matching called the same routes up to three concepts at a time, because the tab's one-by-one order is slow, and compile was called the same way. (4) **What review caught:** wrong or muddled maths in 15 L6+7 templates and 3 of 22 L8 probes, one wrong L5 misconception (removed), three L9 drafts without their topic's vocabulary (rewritten), and 2 of 9 option matches. The contract rules had passed all of these, so they do not replace reading the drafts. Claude checked the drafts and prepared the corrections, and saved them with the owner's OK for each named draft; the owner approved the rest. The corrected L8 probes did not get a second independent solve. (5) **Matching:** of 27 wrong options, 7 matched a misconception, 4 a slip and 16 neither; several of the chapter's questions are special sums that its misconceptions do not cover. (6) **Open, for the B48 brief:** the card's "How to fix it" shows L5 `remediation`, which the prompt asks for as what a teacher does, so 4 of the 7 misconception cards read "Have students…" or similar, and fallback cards show statements worded "the student uses…"; Conic Sections cards are compiled by the same code. The right option is B in 17 of the 22 probes, and nothing shuffles probe options. |
| 0.57 | 22 Dec 2026 | **B48 brief decisions** (owner approved, 22 Dec). (1) **What is live moves into the database:** `live_changes` (0029), one append-only row per change, which is also the audit. Only an admin changes it (`PUT /v1/content/chapters/{id}/live`), only to a published release of that chapter; the route and a trigger both refuse anything else. (2) **Going back** is making an earlier release live again; **taking a chapter offline** is its own change, as a first release has none before it. (3) **Student reads span every live chapter:** topics, practice, answers and the tutor; each question is served from its chapter's version. Past answers and tests already started keep the version they began with. A chapter test holds one version, so a test over a whole subject with several live chapters is refused (422 `several_chapters`); the app only offers chapter tests. (4) **A change needs no deploy:** each instance keeps what is live for 5 s. (5) **The pin becomes a fallback:** `KSHITIJ_CONTENT_VERSION` counts as live for its own chapter until that chapter has a row, so nothing drops out during the switch; it stays for fixtures (tests, local runs), which can never go live. Terraform drops it once both chapters have a row. `/readyz` checks every live version and reports `content_versions`. (6) **The tutor finds only live chapters:** approving a release publishes its concepts, so its search and concept summary now also ask whether the chapter is live. (7) **Student wording:** "How to fix it" keeps showing `remediation`. The brief proposed `correct_conception` instead, on the premise that `remediation` is always advice to a teacher; that holds for Sequence and Series but not for the Conics lines already reworded for students (v0.51), so the owner chose (22 Dec) to reword the 22 Sequence and Series lines through `revise` (v0.50), with no model call. `why_held` mostly says "Students…", so the label "Why it felt right" becomes "Why this mistake happens"; a fallback card also carries each top misconception's `correct_idea`, shown as "Keep in mind" instead of the mistakes. Cards compiled earlier still read as before. (8) **Probe options are shuffled at compile**, with the key: the right option was B in 17 of 22 Sequence and Series probes. The order depends on the probe alone, and a probe whose text names its options keeps it. (7) and (8) reach students through a new release of each chapter, with no model call. (9) Demo seed and reset stay on Conic Sections. **Still open:** the live exit (the 22 reworded lines approved, two new releases approved and made live by the owner, a rollback, then the Terraform apply). |
| 0.58 | 25 Dec 2026 | **Garbled math in option matches** (owner approved the fix, 25 Dec). Checking the draft `mat-conics-v3` found three execution-slip cards, on `JEE_APR26_6S2_Q010` and `JEE_APR26_5S2_Q011`, whose text lost its LaTeX commands: the model wrote one backslash where JSON needs two, so `\times` became a tab and "imes", and `\frac` a form feed and "rac". The matches were approved on 11 Dec, so `mat-conics-v1` and `v2` carry the same cards. A scan of every approved record behind both chapters found it nowhere else. (1) **The match rules refuse it** (`garbled`), so the build loop repairs it and faculty cannot approve it. (2) **Compile refuses it in any card field**, whatever record it came from (422 `cards_invalid`). It is not part of the card contract itself: published cards are frozen, and refusing one on read would take its whole version from students. (3) **An approved match can be corrected** as L5 can (v0.50): `POST /v1/content/match/{question_id}/revise` stages it again unchanged with no model call; approval replaces it, and students get it with the next release. No migration. **Still open:** correct the two matches, compile `mat-conics-v3` again, then the B48 live exit. |
| 0.59 | 25 Dec 2026 | **B48 live exit: two chapters live in dev** (25 Dec). (1) **Live:** `mat-conics-v4` (16 questions, 42 cards) and `mat-seq_series-v2` (10 questions, 28 cards), both approved by the owner and made live from the Studio, with no model cost. The 22 reworded Sequence and Series lines (v0.57) and the two corrected Conics matches (v0.58) are in them. (2) **`mat-conics-v3` must stay offline:** it was approved before the two matches were corrected, so it is frozen with the three garbled cards; v4 replaces it. (3) **Going back works:** Conics was switched v4, v3, v2, v4 from the Studio within half a minute; answers were served from the release live at that moment, and every change is in `live_changes`. (4) **Checked as a student:** both chapters are listed; the three corrected cards show their roots, fractions and products; a Sequence and Series card shows the reworded fix and a shuffled probe. (5) **The pin is gone from Terraform:** `content_version` and `KSHITIJ_CONTENT_VERSION` leave `infra/dev`, as both chapters have a row; the setting stays in the code for fixtures (tests, local runs). The apply is a separate step with the owner's OK. (6) The e2e tests read the key sheet of `mat-conics-v4`. (7) **Repository and accounts:** the repository is public since 25 Dec (owner's choice, GitHub Actions minutes); the four dev sign-in codes were changed first, as older demo videos showed them. |

---

### Sources checked for current Gemini facts (16 Nov 2026)

Model names, prices and SDK behaviour move quickly and my search results were partial; B04 and B05 re-verify each item against the live pages before anything is pinned in code.

- Gemini API changelog, models, pricing and deprecations: https://ai.google.dev/gemini-api/docs/changelog · https://ai.google.dev/gemini-api/docs/models · https://ai.google.dev/gemini-api/docs/pricing · https://ai.google.dev/gemini-api/docs/deprecations
- Interactions API overview (Batch and explicit caching listed as not yet available there): https://ai.google.dev/gemini-api/docs/interactions-overview
- Vertex AI text embeddings reference (`output_dimensionality`, `task_type`): https://docs.cloud.google.com/vertex-ai/docs/generative-ai/model-reference/text
