# Hardening report (B52, 25 Dec 2026)

What was broken on purpose, what was reviewed, what was fixed, and what still blocks real
students. The fault tests are in `tests/faults` and run in CI.

## 1. Fault injection

The real app on a real Postgres, with one dependency replaced by a failing one.

| Fault | What happens | Proven by |
|---|---|---|
| Gemini answers 503 | After 5 failures its breaker opens and calls stop. Practice goes on; the Ops Console shows the breaker open | `test_gemini_failing_opens_the_breaker_and_practice_goes_on` |
| Gemini hangs, 20 calls waiting, 2 database connections | Practice is still served: no call holds a connection while it waits | `test_gemini_hanging_holds_no_database_connection` |
| Database too slow, or no free connection | 503 with `Retry-After` in seconds, health check still up. A failed answer is not half-saved; sending it again saves it once | `test_a_slow_database_sheds_load_and_recovers` |
| Database restarts | One request fails, then all dead connections are replaced | `test_a_database_restart_costs_one_request` |
| Model Armor down | The tutor declines every message and none reaches the model. After 5 failures it declines at once. Practice goes on | `test_model_armor_failing_closes_the_tutor_only` |

## 2. Load test

`tools/loadtest.py`: 20 students for 45 s, one API process and Postgres on a laptop, fixture
content, with every B51 and B52 change in place. 168 requests a second, no errors.

| Request | Count | p50 | p95 | Limit (p95) |
|---|---|---|---|---|
| Next question | 4,068 | 11 ms | 19 ms | 100 ms |
| Answer | 1,987 | 22 ms | 32 ms | 150 ms |
| Report card | 662 | 10 ms | 17 ms | 100 ms |

Server time. Not measured on the cloud: dev's smallest database and single instance would
measure themselves, not production. Repeat it on staging before launch.

## 3. Security review

Reviewed by the builder, not by an independent tester: sign-in and roles, row-level security, the web
proxy, request limits, response headers, secrets, dependencies, infrastructure, and prompt injection.

**Found and fixed**

| # | Finding | Fix |
|---|---|---|
| 1 | A slow or full database gave a student a 500 after up to 30 s, not the quick 503 of §7.1 | 503 with `Retry-After` after at most 2 s of waiting for a connection |
| 2 | The per-user rate limit of §8 existed as code but was never connected | 20 requests a second each, bursts of 60, then 429; our own service accounts are exempt |
| 3 | Request bodies had no limit of ours (Cloud Run allows 32 MB) | 1 MB, counted as it arrives; paper uploads keep their 25 MB |
| 4 | The web app sent no security headers, so another site could frame it | No framing, HTTPS only, no content sniffing, short referrers, no camera, microphone or location |
| 5 | A crafted path could make the web proxy call API addresses outside `/v1` (they still required sign-in) | Such paths get 404 and are not forwarded |
| 6 | Production would have published its API description | Off in production |
| 7 | The sign-in page rendered differently on the server and in the browser | Same on both |

**Checked and sound:** every route except the two health probes refuses a caller without a token
(a test walks them all). Students cannot read each other's rows, enforced by the database. No
service-account keys; CI signs in without secrets. No secret in git history (scanned on every
change). No known vulnerable dependency, other than orjson's four advisories, which have no fix;
that exception ends 31 January 2027. The tutor's tools take no student id, so a message cannot
ask for someone else's data, and MCP tools are read-only.

**Open, accepted for now**

| Finding | Why it can wait | When |
|---|---|---|
| Scripts are not restricted by the content policy | Next.js writes inline scripts, and sign-in loads reCAPTCHA; text from people and models is escaped, and formulas go through KaTeX with `trust` off | Before launch |
| A signed-out or removed user's token works for up to an hour | Roles are read on every request, so removing a role acts at once | Accept |
| Rate limits count per instance | Up to 4 times the limit in production; Cloud Armor also limits each address | Accept |
| The tutor's working memory (LangGraph checkpoints) has no row-level security | Only the chat service reads it, always by a conversation it has already checked | With the separate runtime login |
| No independent penetration test | No real students or data yet | Before launch |

## 4. Data-protection checklist

India's DPDP Act treats everyone under 18 as a child, so most JEE students need a parent's
consent. This list is for the owner and counsel; it is not legal advice.

**What is held**

| Data | Where | Kept |
|---|---|---|
| Phone number | Identity Platform only, never the app's database | Until the account is deleted |
| Name (optional), exam, sign-in id | `students` | No limit set |
| Answers, tests, gaps, probe answers | Postgres, Mumbai, one student per row policy | No limit set |
| Tutor messages and working memory | Postgres, Mumbai | No limit set |
| Message text during a reply | Model Armor (Mumbai), Vertex AI (`global`, so outside India at times) | Not kept in our logs |
| Logs and traces | Google Cloud, ids and numbers only | 30 days |
| Backups | Cloud SQL | 7 days in dev |

**Checklist**

| | Item | State |
|---|---|---|
| ✅ | Model calls carry a pseudonym, never a name, phone or email | Done |
| ✅ | Logs, traces and alert events hold no names or message text | Done |
| ✅ | Student rows separated by the database | Done |
| ✅ | Encrypted in transit and at rest; private database | Done |
| ⚠️ | A student can type personal details into the tutor. Model Armor blocks sensitive data, but not every case | Tell students not to |
| ❌ | **Consent and age check.** A `consents` table exists; nothing asks for or records consent | Blocked: D8, counsel |
| ❌ | **Delete my data.** No way to erase a student's rows, sign-in and tutor memory. §8 promises it | Decide what must be kept, then build |
| ❌ | **Download my data** | Decide with deletion |
| ❌ | **How long data is kept** | Needs a policy |
| ❌ | **Privacy notice, a named contact, breach steps** | Counsel |
| ❌ | **Model calls outside India** (`global` endpoint) | Counsel to confirm |
| ❌ | **Past-paper text shown to the public** | D5, counsel |

**The ❌ rows about student data block the first real student.** Until then only test
numbers can sign in, and production has no sign-in at all (v0.63).
