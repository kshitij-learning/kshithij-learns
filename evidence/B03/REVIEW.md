# B03 review: resilience kit

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.7. Brick definition: §15.5, Milestone 1.
Exit criterion: **a pure library with 100% branch coverage.**

**Result: met.** Every module in `src/kshitij/resilience/` has 100% line and branch coverage: 287 statements, 56 branches, none missed (`coverage.txt`). CI and `make check` now fail if it ever drops below 100%. `demo.txt` is a real run of each tool on the system clock.

## What was built

| Tool | File | Behaviour |
|---|---|---|
| Timeout | `timeout.py` | `with_timeout(dependency, seconds, call)` cancels the call and raises `TimedOut` naming the dependency. A `TimeoutError` raised by the call itself before the deadline passes through unchanged |
| Retry | `retry.py` | `RetryPolicy(attempts=3, base_delay=0.5, max_delay=8.0, deadline=None)` with full-jitter exponential backoff. It retries only what the caller's classifier allows, and never waits past the deadline. The last error is raised unchanged |
| Circuit breaker | `breaker.py` | §7.1 defaults: opens after 5 failures in a row, or ≥50% of a full 20-call window; open 30 s; then exactly one half-open probe; a transition hook for B04's metrics and logs |
| Bulkhead | `bulkhead.py` | Concurrency cap plus a bounded queue; `BulkheadFull` at once when both are full |
| Rate limiter | `ratelimit.py` | Token bucket per key, `RateLimited.retry_after` for a `Retry-After` header, idle keys forgotten when the table is full |
| Idempotency | `idempotency.py` | `Idempotency.run(key, fingerprint, call)`: a replay returns the stored result; the same key with a different request is refused; concurrent duplicates share one run; failures and cancellations store nothing. `MemoryIdempotencyStore` with expiry, and `fingerprint()` over canonical JSON |
| Clock | `clock.py` | `Clock` protocol and `SYSTEM_CLOCK`; tests use a fake clock, so timing rules are exact and instant |

## Tests (48 new, 166 total, all passing)

- **Every breaker transition:**
  - closed → open, both by the consecutive rule and the window rule;
  - open refuses without calling, with the right `retry_after`;
  - open → half-open → closed on a good probe; half-open → open on a bad probe, with the open period restarting;
  - exactly one probe is admitted;
  - a probe that gets an *answer* (even an error like a bad request) closes the circuit;
  - a cancelled probe frees the probe slot;
  - a stale result from a call started earlier can't change the newer state;
  - non-dependency errors never count; the defaults equal §7.1.
- **Retry only on retryable errors:**
  - non-retryable errors fail on the first try with no wait;
  - retryable errors are retried with exactly the seeded jitter;
  - the last error is raised when attempts run out;
  - no wait crosses the deadline;
  - invalid policies are refused.
- **Bulkhead rejection:** refused at once with no queue; the queue fills, then refuses; a failing call frees its slot; a cancelled waiter leaves the queue.
- **Idempotent replay:** a replay doesn't run again; a conflicting request is refused, both after the first run and while it's still in progress; concurrent duplicates run once; failures are shared with waiters and not stored; cancellation cancels waiters; stored results expire.
- **Rate limiter:** burst then refusal with the right wait; refill capped at the burst; independent keys; idle-key forgetting in both cases (not yet refilled, so kept; refilled, so dropped).
- **Timeout:** fast, slow (the call is really cancelled), and the call's own `TimeoutError`.

## Found and fixed while building

1. **A success could open the circuit.** The first version checked the 50% rule after every call, so a success that filled the window to exactly half failures tripped it. Thresholds are now checked on failures only. The window test pins this down, and baseline v0.7 records the rule.
2. **A dependency's own `TimeoutError` was mislabelled as our timeout.** It now passes through unchanged (`scope.expired()` check), and a test covers it.

## What was not built, and why

- No HTTP endpoint (decision 2): this is a library. Breaker and bulkhead state get exposed by B04's telemetry and B44's Ops Console.
- The Postgres idempotency store arrives with its first caller, B07 or B30 (decision 3). The store interface is fixed now, so that's an addition, not a change.
- No mapping of these errors to HTTP status codes yet (`RateLimited` to 429, `BulkheadFull` and `CircuitOpen` to 503 with `Retry-After`). That goes into the error model when the first API route uses them (B04/B30), where it can be tested end to end.

## Deviations from the baseline

None. The breaker rules above make §7.1 precise rather than change it (v0.7).

## Dependencies added

None.

## Open questions

1. The §7.1 values (5 failures, 20-call window, 50%, 30 s; 3 attempts) are the defaults. B04 may tune them per model once real Gemini error rates are measured; any change is recorded in §16 first.
2. The Starlette `httpx2` warning carries over (B02 item 2).

## If it fails, check

The breaker-state hook output, then the state-transition tests (§15.9). For timing surprises, check which `Clock` was passed in: production uses `SYSTEM_CLOCK`, and tests must use the fake clock.

## The decision I need from you

Approve B03 by merging the PR once CI passes. Next is **B04, the LLM gateway**, the first live Vertex AI call. It needs the GCP side ready: `gcloud` installed and you signed in with `gcloud auth login`, plus Vertex AI enabled on the dev project. Its brief comes before any code and will list exactly what you need to run.
