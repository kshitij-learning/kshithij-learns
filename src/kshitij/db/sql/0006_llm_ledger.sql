-- Baseline §9.1 (B04a): the cost ledger, effective-dated prices, the prompt registry and the
-- result cache. llm_calls supersedes extraction_runs for every model call.

-- valid_to is exclusive; NULL means "until further notice". Prices never change in place:
-- a new rate is a new row, so the cost of every past call stays as it was billed.
CREATE TABLE model_prices (
  price_id         BIGSERIAL PRIMARY KEY,
  model            TEXT NOT NULL,
  mode             TEXT NOT NULL CHECK (mode IN ('live', 'batch')),
  endpoint         TEXT NOT NULL CHECK (endpoint IN ('global', 'regional')),
  input_per_mtok   NUMERIC(12, 6) NOT NULL CHECK (input_per_mtok >= 0),
  output_per_mtok  NUMERIC(12, 6) NOT NULL CHECK (output_per_mtok >= 0),
  cached_per_mtok  NUMERIC(12, 6) NOT NULL CHECK (cached_per_mtok >= 0),
  valid_from       DATE NOT NULL,
  valid_to         DATE CHECK (valid_to IS NULL OR valid_to > valid_from),
  source           TEXT NOT NULL,
  UNIQUE (model, mode, endpoint, valid_from)
);

CREATE TABLE prompt_versions (
  task           TEXT NOT NULL,
  version        TEXT NOT NULL,
  sha256         TEXT NOT NULL CHECK (length(sha256) = 64),
  registered_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (task, version)
);

-- One row per attempt, including attempts that failed, were refused by the budget guard or
-- were answered from the result cache (§9.1, §6.2).
CREATE TABLE llm_calls (
  call_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  trace_id         TEXT,
  service          TEXT NOT NULL,
  task             TEXT NOT NULL,
  prompt_version   TEXT NOT NULL,
  tier             TEXT NOT NULL,
  model            TEXT NOT NULL,
  location         TEXT NOT NULL,
  mode             TEXT NOT NULL CHECK (mode IN ('live', 'batch')),
  entity_type      TEXT,
  entity_id        TEXT,
  run_id           TEXT,
  student_ref      TEXT,
  attempt          INT NOT NULL CHECK (attempt >= 0),
  input_tokens     INT NOT NULL DEFAULT 0,
  cached_tokens    INT NOT NULL DEFAULT 0,
  output_tokens    INT NOT NULL DEFAULT 0,
  thinking_tokens  INT NOT NULL DEFAULT 0,
  latency_ms       INT,
  finish_reason    TEXT,
  status           TEXT NOT NULL CHECK (status IN ('ok', 'schema_invalid', 'blocked', 'truncated',
                     'error', 'timeout', 'circuit_open', 'budget_stop', 'cache_hit')),
  price_id         BIGINT REFERENCES model_prices(price_id),
  cost_usd         NUMERIC(14, 8) NOT NULL DEFAULT 0 CHECK (cost_usd >= 0),
  cache_key        TEXT,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (task, prompt_version) REFERENCES prompt_versions(task, version)
);
CREATE INDEX idx_llm_calls_service_day ON llm_calls (service, created_at);
CREATE INDEX idx_llm_calls_run ON llm_calls (run_id) WHERE run_id IS NOT NULL;
CREATE INDEX idx_llm_calls_trace ON llm_calls (trace_id) WHERE trace_id IS NOT NULL;
CREATE INDEX idx_llm_calls_entity ON llm_calls (entity_type, entity_id) WHERE entity_id IS NOT NULL;

-- A re-run with the same model, prompt version and inputs never pays twice (§6.2).
CREATE TABLE llm_results (
  cache_key   TEXT PRIMARY KEY,
  call_id     UUID NOT NULL REFERENCES llm_calls(call_id),
  text        TEXT NOT NULL,
  data        JSONB,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Live prices read from cloud.google.com/vertex-ai/generative-ai/pricing on 22 Nov 2026.
-- Introductory rates are paid as 50% credits back; these are the net rates.
INSERT INTO model_prices
  (model, mode, endpoint, input_per_mtok, output_per_mtok, cached_per_mtok, valid_from, valid_to, source)
VALUES
  ('gemini-3.8-flash', 'live', 'global',   0.75,  3.75,  0.075,  '2026-11-22', '2027-01-01', 'vertex pricing page, 2026-11-22'),
  ('gemini-3.8-flash', 'live', 'regional', 0.825, 4.125, 0.0825, '2026-11-22', '2027-01-01', 'vertex pricing page, 2026-11-22'),
  ('gemini-3.8-flash', 'live', 'global',   1.50,  7.50,  0.15,   '2027-01-01', NULL,         'vertex pricing page, 2026-11-22'),
  ('gemini-3.8-flash', 'live', 'regional', 1.65,  8.25,  0.165,  '2027-01-01', NULL,         'vertex pricing page, 2026-11-22'),
  ('gemini-3.5-flash-lite', 'live', 'global',   0.30, 2.50, 0.03,  '2026-11-22', NULL, 'vertex pricing page, 2026-11-22'),
  ('gemini-3.5-flash-lite', 'live', 'regional', 0.33, 2.75, 0.033, '2026-11-22', NULL, 'vertex pricing page, 2026-11-22'),
  ('gemini-4-argon', 'live', 'global',   2.00, 10.00, 0.10, '2026-11-22', '2026-12-01', 'vertex pricing page, 2026-11-22'),
  ('gemini-4-argon', 'live', 'regional', 2.20, 11.00, 0.11, '2026-11-22', '2026-12-01', 'vertex pricing page, 2026-11-22'),
  ('gemini-4-argon', 'live', 'global',   4.00, 20.00, 0.20, '2026-12-01', NULL,         'vertex pricing page, 2026-11-22'),
  ('gemini-4-argon', 'live', 'regional', 4.40, 22.00, 0.22, '2026-12-01', NULL,         'vertex pricing page, 2026-11-22');
