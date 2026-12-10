-- B23 (baseline v0.38): L5 misconceptions, the L5 bake-off and the old bank as a golden set.
--
-- A concept's misconceptions are written only when faculty approve its `layer_l5` item,
-- replacing the concept's set: `misconception_concept_links` ties each to its concept and
-- `trigger_features` holds its tokens from the subject's locked vocabulary. `paper_evidence`
-- (0001) keeps a readable note; `evidence_question_ids` holds the keyed past questions it
-- cites, each checked on approval.

ALTER TABLE misconceptions
  ADD COLUMN evidence_question_ids TEXT[] NOT NULL DEFAULT '{}',
  ADD COLUMN severity_basis TEXT CHECK (severity_basis IS NULL OR severity_basis IN
    ('estimated', 'measured')),
  ADD COLUMN position INT NOT NULL DEFAULT 0,
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD CONSTRAINT misconceptions_approval
    CHECK (NOT coalesce(faculty_approved, false)
           OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));

-- The bake-off and the golden set live apart from the content tables: nothing a student
-- reads and no prompt's context reader touches this schema (§6.6).
CREATE SCHEMA eval;
REVOKE ALL ON SCHEMA eval FROM PUBLIC;
GRANT USAGE ON SCHEMA eval TO studio_api_role;

-- One bake-off: both arms on the same concepts, with the decision rule fixed before the run.
CREATE TABLE eval.l5_bakeoff_runs (
  run_id       TEXT PRIMARY KEY,
  subject      TEXT NOT NULL,
  scope_id     TEXT NOT NULL,
  concepts     TEXT[] NOT NULL,
  rule         TEXT NOT NULL,
  started_by   TEXT NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  chosen_tier  TEXT CHECK (chosen_tier IS NULL OR chosen_tier IN ('reason', 'author')),
  scored       JSONB,
  promoted_at  TIMESTAMPTZ
);

-- One arm's output for one concept. The label (A or B) is what the blind reviewer sees; the
-- tier behind it stays here. `verdicts` is filled when the blind item is decided.
CREATE TABLE eval.l5_bakeoff (
  run_id      TEXT NOT NULL REFERENCES eval.l5_bakeoff_runs(run_id),
  concept_id  TEXT NOT NULL,
  label       TEXT NOT NULL CHECK (label IN ('A', 'B')),
  tier        TEXT NOT NULL CHECK (tier IN ('reason', 'author')),
  status      TEXT NOT NULL CHECK (status IN ('staged', 'human')),
  payload     JSONB NOT NULL,
  violations  JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(violations) = 'array'),
  attempts    INT NOT NULL,
  cost_usd    NUMERIC(12, 6) NOT NULL,
  item_id     UUID REFERENCES review_items(item_id),
  verdicts    JSONB CHECK (verdicts IS NULL OR jsonb_typeof(verdicts) = 'array'),
  PRIMARY KEY (run_id, concept_id, label),
  UNIQUE (run_id, concept_id, tier)
);

-- The old Claude-edition bank, loaded as it is and compared within a chapter (D3, §6.6).
CREATE TABLE eval.legacy_bank (
  legacy_id           TEXT PRIMARY KEY,
  subject             TEXT NOT NULL,
  scope_id            TEXT NOT NULL,
  old_node            TEXT,
  statement           TEXT NOT NULL,
  correct_conception  TEXT,
  faculty_approved    BOOLEAN,
  source_file         TEXT NOT NULL,
  loaded_by           TEXT NOT NULL,
  loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX legacy_bank_scope ON eval.legacy_bank (scope_id);

-- Recall against the golden set for one bake-off: the automatic matches by embedding, and
-- the matches the reviewer confirmed.
CREATE TABLE eval.l5_recall (
  run_id       TEXT PRIMARY KEY REFERENCES eval.l5_bakeoff_runs(run_id),
  threshold    NUMERIC(4, 3) NOT NULL,
  measured     JSONB NOT NULL,
  confirmed    JSONB,
  item_id      UUID REFERENCES review_items(item_id),
  approved_by  TEXT,
  approved_at  TIMESTAMPTZ
);

GRANT SELECT, INSERT, UPDATE ON eval.l5_bakeoff_runs, eval.l5_bakeoff, eval.l5_recall
  TO studio_api_role;
GRANT SELECT, INSERT ON eval.legacy_bank TO studio_api_role;
REVOKE ALL ON ALL TABLES IN SCHEMA eval FROM student_api_role;
