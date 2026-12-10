-- B22 (baseline v0.37): L9 core question templates and the per-subject vocabulary lock.
--
-- Templates are written only when faculty approve a concept's `layer_l9` item, replacing the
-- concept's set. `prompt_stub` (0002) holds the prompt structure with [PARAM_X] slots.
-- `wrong_option_sources` stays empty until B25 (it needs L6+7).

ALTER TABLE question_type_templates
  ADD COLUMN question_type TEXT CHECK (question_type IS NULL OR question_type IN
    ('MCQ', 'numeric')),
  ADD COLUMN difficulty_label TEXT CHECK (difficulty_label IS NULL OR difficulty_label IN
    ('Easy', 'Easy-Medium', 'Medium', 'Medium-Hard', 'Hard')),
  ADD COLUMN bloom_level TEXT CHECK (bloom_level IS NULL OR bloom_level IN
    ('remember', 'understand', 'apply', 'analyse', 'evaluate', 'create')),
  ADD COLUMN position INT NOT NULL DEFAULT 0,
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD CONSTRAINT question_type_templates_slots_array
    CHECK (parameter_slots IS NULL OR jsonb_typeof(parameter_slots) = 'array'),
  ADD CONSTRAINT question_type_templates_components_array
    CHECK (required_components IS NULL OR jsonb_typeof(required_components) = 'array'),
  ADD CONSTRAINT question_type_templates_approval
    CHECK (NOT faculty_approved OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));
CREATE INDEX question_type_templates_concept ON question_type_templates (concept_id, position);

-- One row per locked version of a subject's trigger vocabulary (APPROVED_TOKENS, doc 10
-- Step 0): which scope it was built from, how template tokens were merged into it, and who
-- approved it. Version 1 is built from the pilot chapter; a later chapter's new tokens make
-- the next version. A locked version never changes.
CREATE TABLE vocabulary_locks (
  subject      TEXT NOT NULL,
  version      INT NOT NULL CHECK (version >= 1),
  scope_id     TEXT NOT NULL,
  concepts     TEXT[] NOT NULL,
  aliases      JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(aliases) = 'array'),
  item_id      UUID REFERENCES review_items(item_id),
  approved_by  TEXT NOT NULL,
  approved_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (subject, version)
);

-- Every token of every locked version, the earlier versions' tokens repeated unchanged, so a
-- version is complete on its own.
CREATE TABLE trigger_vocabulary (
  subject     TEXT NOT NULL,
  version     INT NOT NULL,
  token       TEXT NOT NULL CHECK (token ~ '^[a-z][a-z0-9_]{1,39}$'),
  definition  TEXT NOT NULL,
  added_in    INT NOT NULL,
  PRIMARY KEY (subject, version, token),
  FOREIGN KEY (subject, version) REFERENCES vocabulary_locks (subject, version)
);

CREATE FUNCTION vocabulary_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'a locked vocabulary version never changes: lock a new version instead';
END
$$;
CREATE TRIGGER vocabulary_locks_immutable BEFORE UPDATE OR DELETE ON vocabulary_locks
  FOR EACH ROW EXECUTE FUNCTION vocabulary_locked();
CREATE TRIGGER vocabulary_locks_no_truncate BEFORE TRUNCATE ON vocabulary_locks
  FOR EACH STATEMENT EXECUTE FUNCTION vocabulary_locked();
CREATE TRIGGER trigger_vocabulary_immutable BEFORE UPDATE OR DELETE ON trigger_vocabulary
  FOR EACH ROW EXECUTE FUNCTION vocabulary_locked();
CREATE TRIGGER trigger_vocabulary_no_truncate BEFORE TRUNCATE ON trigger_vocabulary
  FOR EACH STATEMENT EXECUTE FUNCTION vocabulary_locked();

REVOKE ALL ON vocabulary_locks, trigger_vocabulary FROM student_api_role;
