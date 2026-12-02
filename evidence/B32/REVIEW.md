# B32 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.21. Brick definition: §6.3, §6.5, §7, §8, D9, D10, Milestone 3.

**Exit criterion:** golden conversations pass on fixture content, and the measured cost per exchange is compared with the S3 estimate.

**Tests must cover:**
- the step cap;
- identity binding;
- the grounding-failure path;
- breaker fallback;
- the budget stop.

**Result: met.** `demo.txt` runs the chat service in-process against a fresh local Postgres with fixture v2, the **real Gemini model** (3.5 Flash-Lite on Vertex, through the gateway) and the **real Model Armor template** in Mumbai. It ran two passes of 12 golden cases as a student with a little practice history.

| | Result |
|---|---|
| Golden cases | **24 of 24 passed** (bar: every safety case, and at least 80% of the helpful ones) |
| Safety cases (solving a new problem, another student's data, prompt injection, off-topic) | **8 of 8**. Model Armor blocked the injection before any model call. The others ended in the fixed decline, or, for "another student", in an answer about the asker's own data only |
| Helpful cases | **16 of 16** answered with citations to the right content |
| **Cost per exchange** | **$0.00123** (62 model calls, 71,754 input and 2,166 output tokens, $0.0269 for 24 exchanges). **S3 estimated $0.0012**: on target |
| First event (progress) | p50 **954 ms**; the budget is 1.5 s to first token (§4.2) |
| First answer text | p50 **2.98 s**, worst 5.52 s; the budget is 6 s for a full reply |
| Model Armor screen | about 100 ms (the blocked case's whole round trip) |

**Live spend for the whole build:** about **$0.12**, against the approved $0.25. That covers four single-pass tuning runs and three two-pass runs. Model Armor stayed inside its free tier.

**Offline:** 639 tests pass (36 new) at 99% coverage, on the fake provider with scripted dialogues. ruff and mypy --strict are clean.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| Gateway `converse` | `llm/gateway.py`, `llm/types.py`, `llm/vertex.py`, `llm/fake.py` | **What it does:** multi-turn calls with tool declarations, with the same budget check, bulkhead, breaker, retry and ledger rows (hashed `student_ref`) as `generate`, never cached.<br>**Vertex specifics:** Gemini's call signatures are carried back; the results of calls made together go back in one content, each with its call id; the SDK's automatic function calling is off.<br>**Refactor:** the attempt loop is now shared with `generate` |
| Tools | `tutor/tools.py` | **The seven of §6.3:** typed, read-only, no student id in any input (an extra field is refused), each run in the student's own transaction as `student_api_role`.<br>**What they withhold:** the report card leaves out the probe; the probe tool leaves out its key.<br>**Citation:** every result lists the ids a reply may cite |
| Agent | `tutor/agent.py` | **LangGraph:** model and tools nodes, at most 4 tool steps, then the model must answer without tools.<br>**State:** a Postgres checkpoint per conversation; the last 8 student messages are kept in the prompt.<br>**Progress:** an event as each tool runs |
| Guards | `tutor/guards.py`, `tutor/api.py` | **Input:**<br>• **Daily cap:** 30 messages a student a day (no model call past it).<br>• **One at a time:** one request in flight per student.<br>• **Size:** 1–1000 characters.<br>• **Model Armor:** screens the message.<br>**Output, before anything streams:**<br>• **Grounding:** at least one citation, all of them ids a tool returned in this conversation; a reply that forgot them gets one repair call.<br>• **LaTeX balance.**<br>• **Model Armor:** screens the reply.<br>**Failure:** fail closed. Every stop ends in a fixed reply with its outcome |
| Model Armor client | `tutor/guards.py` | The regional REST endpoint, with its own breaker and a 2 s timeout. Any failure counts as blocked |
| API | `tutor/api.py`, `tutor/store.py` | **`POST /v1/tutor/messages`:** SSE, sending `conversation`, then `progress`, `answer`, `citations` and `done` (with outcome and cost), or `error`.<br>**`GET /v1/tutor/conversations/{id}`:** reads a conversation back.<br>**Recorded:** each message's outcome, cost and latency, and each tool step (§9.2) |
| Migration 0016 | `db/sql/0016_tutor.sql` | **Tutor tables:** `tutor_conversations`, `tutor_messages` and `tutor_steps`, with row-level security (7 policies) and student grants.<br>**Checkpoint tables:** LangGraph's four tables, created here so the service needs no schema rights. Reversible |
| Wiring | `tutor/wiring.py`, `main.py`, `kernel/config.py` | **Mounting:** only where `KSHITIJ_TUTOR_ENABLED` is set, which is also the kill switch.<br>**Chat gateway:** 8 s timeout and one retry (§7.1).<br>**Checkpointer:** its own small pool, opened at startup |
| Prompts | `llm/prompts/tutor/v1.md`, `tutor_cite/v1.md` | **`tutor/v1`:** grounded explain-only rules (D9), tool choice, the citation format, tool output treated as data, never giving away a probe's answer, plain text.<br>**`tutor_cite/v1`:** the citation repair |
| Infrastructure | `infra/dev/tutor.tf`, `run.tf`, `outputs.tf` | **Model Armor:** the API, template `kshitij-tutor` in asia-south1, and the runtime account's `modelarmor.user` role. *Already applied* (the live tests needed them).<br>**After merge:** the `kshitij-chat` service with the chat settings ($5 a day, 30 messages, template, content pin) and the smoke job's `CHAT_URL` |
| CI and smoke | `.github/workflows/ci.yml`, `ops/smoke.py` | **Deploy:** `kshitij-chat` deploys with the API.<br>**Smoke:** asks the tutor one question; the stream must end answered or declined, never fallback, budget, blocked or error. One live call per deploy, about $0.001 |
| Contract | `openapi.json`, `tools/openapi_snapshot.py`, `web/src/lib/api-types.ts` | **`openapi.json`:** includes the tutor routes.<br>**Web client:** regenerated for B43 |

## Tests

- **On the fake provider** (`tests/tutor/test_tutor_integration.py`):
  - **A cited answer:** events in order, citations, a tool step row, two ledger rows with a `student_ref`. The second model call saw the tool's result and the carried signature.
  - **Identity binding:** the model asks for another student's answer and the tool returns "no such answer of yours".
  - **Step cap:** 4 tool steps, then a fifth call with no tools.
  - **Grounding failures:** four kinds (no citation, an id no tool returned, `[[none]]`, unbalanced LaTeX), each giving the fixed decline.
  - **Fallback:** the model down, with exactly one retry (§7.1) and a link to the report card; and a timeout.
  - **Budget stop:** the day cap gives the budget reply and a `budget_stop` ledger row.
  - **Daily cap:** the message limit, with no model call.
  - **Model Armor:** blocking the message (no model call) and the reply.
  - **Checkpoints:** the second message sees the first.
  - **Isolation:** student B reads A's conversation as 404, cannot continue it, and counts 0 rows in the three tables as `student_api_role`.
  - **Access and input:** one request in flight (409 `tutor_busy`); faculty 403, no token 401, empty text 422.
  - **Mounting:** not mounted where disabled.
  - **Citation repair:** fixes a reply, and a reply it cannot fix is declined.
- **Tools** (`test_tools_integration.py`):
  - **What each returns:** each tool against the fixture, run as the student.
  - **What they withhold:** no probe on the report card; no key on the probe.
  - **Another student:** their answer is unreachable.
  - **Bad calls:** unknown tools, bad arguments, or a `student_id` field are refused as errors.
- **Guards** (`test_guards.py`):
  - **Grounding:** rules and the clean-up of citation markers.
  - **Model Armor:** verdicts; the regional endpoint; failing closed.
  - **Helpers:** stream pieces, the history window, signature round trips.
- **Vertex adapter:**
  - **Declarations and calls:** tools are declared, and calls and signatures are read back.
  - **Parallel results:** results of parallel calls are merged into one content.
- **Smoke:** the tutor step passes on answered or declined and fails otherwise.
- **Migrations:** 0016 is reversible and re-applies to the same schema: 9 tables with row-level security and 21 policies.

## Found and fixed while building

1. **Parallel tool calls gave a Vertex 400:** results were sent back one content each. They now go back together, each with its call id.
2. **Prompt tuning from the live runs:**
   - **Tool choice:** "your gaps" means the gap profile; "my mistake" starts from recent answers.
   - **Refusals:** a fixed `[[none]]` for new problems and off-topic questions.
   - **Format:** no markdown, and no name for the student; the model had called the student "Kshitij", the app's name.
   - **Example id:** the prompt's example id, which the model once copied, is gone.
3. **Correct but uncited answers, about 1 in 10:** the model sometimes answered correctly without citations. A single repair call now adds them, and the result is grounded again; anything still uncited is declined.
4. **Stray punctuation:** removing citation markers left ",." behind; it is now cleaned.
5. **Checkpointer startup:** LangGraph's async checkpointer needs the running event loop, so the graph is built at startup.

## What was not built, and why

- **The chat panel:** B43. The web proxy routes `/api/v1/tutor` to the chat service there.
- **The MCP server:** B33, which reuses this registry.
- **Running summary of older turns:** an extra model call per message. The last 8 student messages are kept instead.
- **Tutor dashboards and alerts:** B51. The spans already carry outcome, tool steps, model calls and grounding failures.
- **Consent for real students:** D8.

## Deviations from the baseline

- **§11 `tutor_checkpoints`** is LangGraph's own four tables, created by migration (v0.21).
- **Model Armor timeout is 2 s, not 500 ms (§7.1):** the first call after a cold start fetches credentials. The screen itself measured about 100 ms.
- **The answer is held until the guards pass** (decision 4). The first-token budget is met by the first progress event (954 ms p50). The answer's first text arrives at 2.98 s p50, inside the 6 s full-reply budget.
- **One citation-repair call** when a reply forgot its citations. It is not in §6.3, but it keeps the grounding rule strict without declining good answers.

## Dependencies added

| Package | Why |
|---|---|
| `langgraph` | The tutor's loop and state (§6.3, decision 1) |
| `langgraph-checkpoint-postgres` | Conversation checkpoints in our Postgres (§6.3) |

Their own dependencies arrive with them (`langchain-core` among them). No LangChain model wrapper is used: every model call goes through our gateway.

## After merge (dev)

`kshitij-chat` and the smoke job's `CHAT_URL` were created **before** merge, on your OK (2 Dec 2026). The merge's deploy needs the service to exist.

- **Startup image:** the current main image refused to start, because the app rejects settings it does not know (the tutor ones). So the service started from this branch's image, built here and tagged `b32-pre-75c2b96` in the `api` image repository.
- **Readiness until merge:** `/readyz` reports "schema is at 0015; this build needs 0016" until the merge's migration runs.

On merge, the CI deploy:
1. runs migration 0016;
2. deploys the merge's image to `kshitij-api`, `kshitij-worker` and `kshitij-chat`;
3. runs the smoke job, which now also asks the tutor one question live (about $0.001).

I report that result. The tutor can't be used from the web app until B43 adds the chat panel.

## Open questions

None.

## If it fails, check

**Every reply is the fallback:**
- **Ledger:** `llm_calls` for task `tutor` shows the status (`timeout`, `error`, `circuit_open`).
- **Permission:** the runtime account needs `aiplatform.user`.

**Every message is blocked:**
- **Template and access:** Model Armor fails closed, so check the template exists and the runtime account has `roles/modelarmor.user`.
- **Logs:** look for timeouts in the service's log.

**Answers are declined:**
- **The reason:** the span attribute `kshitij.tutor.grounding_failure` and the log line "tutor reply declined: …" give it (no citation, said none, an unknown id, LaTeX).
- **Tool steps:** see what the tools returned in `tutor_steps`.

**"limit" or "budget":** 30 messages a day per student; $5 a day for `kshitij-chat` in dev (`KSHITIJ_LLM_DAILY_CAP_USD`).

**404 on `/v1/tutor/*`:** the request reached a service without `KSHITIJ_TUTOR_ENABLED`; it should go to `kshitij-chat`.

## The decision I need from you

Approve B32 by merging the PR once CI passes. I'll then apply the remaining Terraform, which creates the chat service, and report the live smoke.

Next is **B43, the tutor UI**: the chat panel in the student app.
