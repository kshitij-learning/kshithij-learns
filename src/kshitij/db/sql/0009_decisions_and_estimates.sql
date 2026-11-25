-- Baseline §9.2 (B06): the decision log, and the cost estimates that actuals are measured
-- against (§9.1 "estimate versus actual").

-- One row per automated decision. inputs_ref names what the decision rested on, each as
-- '<entity_type>:<entity_id>', which is how "explain" walks a chain back (B06 decision 1).
-- The model's structured `reason` is stored; raw model reasoning never is.
CREATE TABLE decision_log (
  decision_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  trace_id        TEXT,
  kind            TEXT NOT NULL CHECK (kind IN ('concept_mapping', 'misconception_match',
                    'validator_reject', 'gate_block', 'model_route', 'budget_stop', 'review',
                    'tutor_step', 'gap_update')),
  entity_type     TEXT NOT NULL,
  entity_id       TEXT NOT NULL,
  inputs_ref      TEXT[] NOT NULL DEFAULT '{}' CHECK (cardinality(inputs_ref) <= 50),
  outcome         TEXT NOT NULL,
  confidence      NUMERIC(4, 3) CHECK (confidence BETWEEN 0 AND 1),
  reason          TEXT,
  alternatives    JSONB,
  actor           TEXT NOT NULL CHECK (actor IN ('system', 'model') OR actor LIKE 'user:%'),
  prompt_version  TEXT,
  call_id         UUID REFERENCES llm_calls(call_id),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_decision_log_entity ON decision_log (entity_type, entity_id);
CREATE INDEX idx_decision_log_kind_time ON decision_log (kind, created_at);
CREATE INDEX idx_decision_log_trace ON decision_log (trace_id) WHERE trace_id IS NOT NULL;

-- History is not rewritten: a correction is a new decision, never an edit.
CREATE FUNCTION decision_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'decision_log is append-only: record a new decision instead';
END
$$;
CREATE TRIGGER decision_log_no_update_or_delete BEFORE UPDATE OR DELETE ON decision_log
  FOR EACH ROW EXECUTE FUNCTION decision_log_append_only();
CREATE TRIGGER decision_log_no_truncate BEFORE TRUNCATE ON decision_log
  FOR EACH STATEMENT EXECUTE FUNCTION decision_log_append_only();

-- Per-unit planning figures. The actual is the cost of ledger rows with this entity_type
-- whose task starts with task_prefix, divided by the number of distinct entities: so later
-- bricks must name their tasks with these prefixes (baseline v0.11).
CREATE TABLE cost_estimates (
  estimate_id   TEXT PRIMARY KEY,
  description   TEXT NOT NULL,
  unit          TEXT NOT NULL,
  estimate_usd  NUMERIC(14, 8) NOT NULL CHECK (estimate_usd >= 0),
  entity_type   TEXT NOT NULL,
  task_prefix   TEXT NOT NULL CHECK (task_prefix ~ '^[a-z][a-z0-9]*_$'),
  source        TEXT NOT NULL,
  brick         TEXT NOT NULL
);

-- Doc 17 (Gemini edition) per-unit figures; the chatbot uses baseline S3's correction.
INSERT INTO cost_estimates
  (estimate_id, description, unit, estimate_usd, entity_type, task_prefix, source, brick)
VALUES
  ('concept_graph', 'Concept graph build, passes 1-3', 'subject', 0.1525, 'subject', 'graph_',
   'doc 17 §2: $0.61 for 4 subjects', 'B10'),
  ('layer_metadata', 'Nine-layer metadata for one concept node', 'concept node', 0.21, 'concept',
   'layer_', 'doc 17 §2: $0.21 per node ($96.81 for 461)', 'B19-B25'),
  ('paper_extraction', 'Transcribe and validate one exam sitting', 'paper sitting', 0.4876,
   'paper', 'extract_', 'doc 17 §2: $24.38 for 50 sittings', 'B11-B12'),
  ('concept_mapping', 'Map one question to its concepts', 'question', 0.00031855, 'question',
   'map_', 'doc 17 §2: $2.19 for ~6,875 questions', 'B13'),
  ('tutor_exchange', 'One tutor exchange (two Flash-Lite calls)', 'exchange', 0.0012,
   'exchange', 'tutor_', 'baseline S3 (doc 17 §3.1 gives a stale $0.00015)', 'B32');
