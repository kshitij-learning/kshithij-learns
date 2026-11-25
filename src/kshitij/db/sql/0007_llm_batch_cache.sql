-- Baseline §7, §9.1 (B04b): Batch API jobs and their items, explicit context caches, batch
-- prices and the cache storage rate, on the B04a ledger.

-- Storage for an explicit context cache, per 1M tokens per hour. NULL means the model offers
-- no explicit caching (4 Argon caches implicitly only), so the gateway refuses to create one.
ALTER TABLE model_prices ADD COLUMN cache_storage_per_mtok_hour NUMERIC(12, 6)
  CHECK (cache_storage_per_mtok_hour IS NULL OR cache_storage_per_mtok_hour >= 0);

-- $0.000001 per token-hour on cloud.google.com/vertex-ai/generative-ai/pricing, 25 Nov 2026;
-- the page gives one storage rate for both endpoint classes.
UPDATE model_prices SET cache_storage_per_mtok_hour = 1.00
WHERE mode = 'live' AND model IN ('gemini-3.8-flash', 'gemini-3.5-flash-lite');

-- Batch prices read from the same page on 25 Nov 2026: half the live rate for every model.
-- Batch requests cannot use explicit caches, so batch rows carry no storage rate.
INSERT INTO model_prices
  (model, mode, endpoint, input_per_mtok, output_per_mtok, cached_per_mtok, valid_from, valid_to, source)
VALUES
  ('gemini-3.8-flash', 'batch', 'global',   0.375,  1.875,  0.0375,  '2026-11-22', '2027-01-01', 'vertex pricing page, 2026-11-25'),
  ('gemini-3.8-flash', 'batch', 'regional', 0.4125, 2.0625, 0.04125, '2026-11-22', '2027-01-01', 'vertex pricing page, 2026-11-25'),
  ('gemini-3.8-flash', 'batch', 'global',   0.75,   3.75,   0.075,   '2027-01-01', NULL,         'vertex pricing page, 2026-11-25'),
  ('gemini-3.8-flash', 'batch', 'regional', 0.825,  4.125,  0.0825,  '2027-01-01', NULL,         'vertex pricing page, 2026-11-25'),
  ('gemini-3.5-flash-lite', 'batch', 'global',   0.15,  1.25,  0.015,  '2026-11-22', NULL, 'vertex pricing page, 2026-11-25'),
  ('gemini-3.5-flash-lite', 'batch', 'regional', 0.165, 1.375, 0.0165, '2026-11-22', NULL, 'vertex pricing page, 2026-11-25'),
  ('gemini-4-argon', 'batch', 'global',   1.00, 5.00,  0.05,  '2026-11-22', '2026-12-01', 'vertex pricing page, 2026-11-25'),
  ('gemini-4-argon', 'batch', 'regional', 1.10, 5.50,  0.055, '2026-11-22', '2026-12-01', 'vertex pricing page, 2026-11-25'),
  ('gemini-4-argon', 'batch', 'global',   2.00, 10.00, 0.10,  '2026-12-01', NULL,         'vertex pricing page, 2026-11-25'),
  ('gemini-4-argon', 'batch', 'regional', 2.20, 11.00, 0.11,  '2026-12-01', NULL,         'vertex pricing page, 2026-11-25');

-- One row per Batch API job. A job whose items were all result-cache hits never reaches the
-- provider (provider_job stays NULL). Failed items are resubmitted once, as a child batch.
-- reserved_usd is the worst-case cost held against the budget until results are collected.
CREATE TABLE llm_batches (
  batch_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  parent_batch_id  UUID REFERENCES llm_batches(batch_id),
  service          TEXT NOT NULL,
  task             TEXT NOT NULL,
  prompt_version   TEXT NOT NULL,
  tier             TEXT NOT NULL,
  model            TEXT NOT NULL,
  location         TEXT NOT NULL,
  run_id           TEXT,
  response_schema  JSONB,
  provider_job     TEXT,
  state            TEXT NOT NULL CHECK (state IN ('pending', 'queued', 'running', 'succeeded',
                     'partially_succeeded', 'failed', 'cancelled', 'expired')),
  error            TEXT,
  reserved_usd     NUMERIC(14, 8) NOT NULL DEFAULT 0 CHECK (reserved_usd >= 0),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  collected_at     TIMESTAMPTZ,
  FOREIGN KEY (task, prompt_version) REFERENCES prompt_versions(task, version)
);
CREATE INDEX idx_llm_batches_open ON llm_batches (service, created_at) WHERE collected_at IS NULL;
CREATE INDEX idx_llm_batches_run ON llm_batches (run_id) WHERE run_id IS NOT NULL;
CREATE UNIQUE INDEX idx_llm_batches_child ON llm_batches (parent_batch_id)
  WHERE parent_batch_id IS NOT NULL;

-- One row per request in a job. `label` travels inside the request (Vertex echoes it back)
-- so results can be matched without trusting their order.
CREATE TABLE llm_batch_items (
  batch_id     UUID NOT NULL REFERENCES llm_batches(batch_id),
  item_key     TEXT NOT NULL,
  label        TEXT NOT NULL CHECK (label ~ '^[a-z0-9_-]{1,63}$'),
  prompt       TEXT NOT NULL,
  cache_key    TEXT NOT NULL,
  entity_type  TEXT,
  entity_id    TEXT,
  status       TEXT NOT NULL CHECK (status IN ('pending', 'ok', 'cache_hit', 'schema_invalid',
                 'blocked', 'truncated', 'error', 'resubmitted')),
  call_id      UUID REFERENCES llm_calls(call_id),
  text         TEXT,
  data         JSONB,
  error        TEXT,
  PRIMARY KEY (batch_id, item_key),
  UNIQUE (batch_id, label)
);

-- Explicit context caches. Their write and storage cost is a ledger row (call_id).
CREATE TABLE llm_context_caches (
  cache_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  provider_name   TEXT NOT NULL UNIQUE,
  service         TEXT NOT NULL,
  task            TEXT NOT NULL,
  prompt_version  TEXT NOT NULL,
  model           TEXT NOT NULL,
  location        TEXT NOT NULL,
  content_sha256  TEXT NOT NULL CHECK (length(content_sha256) = 64),
  tokens          INT NOT NULL CHECK (tokens > 0),
  expires_at      TIMESTAMPTZ NOT NULL,
  call_id         UUID NOT NULL REFERENCES llm_calls(call_id),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted_at      TIMESTAMPTZ,
  FOREIGN KEY (task, prompt_version) REFERENCES prompt_versions(task, version)
);

ALTER TABLE llm_calls ADD COLUMN batch_id UUID REFERENCES llm_batches(batch_id);
CREATE INDEX idx_llm_calls_batch ON llm_calls (batch_id) WHERE batch_id IS NOT NULL;
ALTER TABLE llm_calls DROP CONSTRAINT llm_calls_status_check;
ALTER TABLE llm_calls ADD CONSTRAINT llm_calls_status_check CHECK (status IN ('ok',
  'schema_invalid', 'blocked', 'truncated', 'error', 'timeout', 'circuit_open', 'budget_stop',
  'cache_hit', 'cache_create', 'cache_extend'));
