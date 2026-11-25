-- Baseline §6.1, §7.3, §7.4, §11 (B07): the node manifest, per-layer state, pipeline runs and
-- steps, the Postgres idempotency store, and the `worker` role that executes steps.

-- The one node list (doc 00 §3 rule 1). topic_group is the L3 group used for vertical
-- batching; a locked subject's manifest is what layer runs may start from.
CREATE TABLE node_manifest (
  concept_id   TEXT PRIMARY KEY REFERENCES concept_nodes(concept_id),
  subject      TEXT NOT NULL,
  chapter      TEXT NOT NULL,
  topic_group  TEXT NOT NULL,
  position     INT NOT NULL DEFAULT 0,
  added_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_node_manifest_scope ON node_manifest (subject, chapter, topic_group);

CREATE TABLE manifest_locks (
  subject    TEXT PRIMARY KEY,
  locked_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  locked_by  TEXT NOT NULL
);

-- Per node (or per subject, for subject-wide steps such as the vocabulary lock) per layer.
CREATE TABLE layer_status (
  scope_type  TEXT NOT NULL CHECK (scope_type IN ('node', 'subject')),
  scope_id    TEXT NOT NULL,
  layer       TEXT NOT NULL,
  state       TEXT NOT NULL CHECK (state IN ('pending', 'staged', 'approved', 'rejected')),
  run_id      UUID,
  updated_by  TEXT NOT NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (scope_type, scope_id, layer)
);

CREATE TABLE pipeline_runs (
  run_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  pipeline        TEXT NOT NULL,
  subject         TEXT NOT NULL,
  chapter         TEXT,
  state           TEXT NOT NULL CHECK (state IN ('running', 'blocked', 'paused', 'budget_hold',
                    'failed', 'succeeded', 'cancelled')),
  run_cap_usd     NUMERIC(14, 8) CHECK (run_cap_usd > 0),
  started_by      TEXT NOT NULL,
  reason          TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per step per node (or subject). The unique key is §7.4's: a redelivered task can
-- never create a second row or a second spend.
CREATE TABLE pipeline_steps (
  step_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id          UUID NOT NULL REFERENCES pipeline_runs(run_id),
  step            TEXT NOT NULL,
  stage           INT NOT NULL,
  topic_group     TEXT NOT NULL,
  scope_type      TEXT NOT NULL CHECK (scope_type IN ('node', 'subject')),
  entity_id       TEXT NOT NULL,
  prompt_version  TEXT NOT NULL DEFAULT '',
  queue           TEXT NOT NULL,
  state           TEXT NOT NULL CHECK (state IN ('pending', 'queued', 'running', 'succeeded',
                    'blocked', 'budget_hold', 'failed')),
  attempts        INT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  generation      INT NOT NULL DEFAULT 0,
  not_before      TIMESTAMPTZ,
  lease_until     TIMESTAMPTZ,
  output          JSONB,
  last_error      TEXT,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (run_id, step, entity_id, prompt_version)
);
CREATE INDEX idx_pipeline_steps_run_state ON pipeline_steps (run_id, state);

ALTER TABLE layer_status ADD FOREIGN KEY (run_id) REFERENCES pipeline_runs(run_id);

-- The Postgres store behind resilience.Idempotency (B03 decision 3): first write wins.
CREATE TABLE idempotency_keys (
  key          TEXT PRIMARY KEY,
  fingerprint  TEXT NOT NULL,
  value        JSONB,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at   TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_idempotency_keys_expiry ON idempotency_keys (expires_at);

-- The identity that executes pipeline steps (B07 decision 3).
ALTER TABLE user_roles DROP CONSTRAINT user_roles_role_check;
ALTER TABLE user_roles ADD CONSTRAINT user_roles_role_check
  CHECK (role IN ('student', 'faculty', 'ops', 'admin', 'worker'));
