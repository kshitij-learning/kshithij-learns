-- Baseline §3, §12, doc 15 §5.1/§5.1a (B31): the gap profile, probe answers and the evidence
-- behind every change. The runtime writes all three as student_api_role inside a student
-- transaction, so row-level security keeps each student to their own rows.

-- One Beta(alpha, beta) per student and concept over "this student has a gap here"
-- (decision 1). The prior is Beta(1, 1); clear_streak counts consecutive observations at or
-- below the clearing threshold while a gap is confirmed (the 2-consecutive guard).
UPDATE student_gap_profiles SET posterior_alpha = 1 WHERE posterior_alpha IS NULL;
UPDATE student_gap_profiles SET posterior_beta = 1 WHERE posterior_beta IS NULL;
ALTER TABLE student_gap_profiles
  ALTER COLUMN posterior_alpha SET DEFAULT 1, ALTER COLUMN posterior_alpha SET NOT NULL,
  ALTER COLUMN posterior_beta SET DEFAULT 1, ALTER COLUMN posterior_beta SET NOT NULL,
  ADD COLUMN clear_streak INT NOT NULL DEFAULT 0 CHECK (clear_streak >= 0),
  ADD CONSTRAINT student_gap_profiles_positive CHECK (posterior_alpha > 0 AND posterior_beta > 0);

-- A probe answered after a wrong practice answer: one per answer, marked against the key the
-- card carried (B29 decision 3).
CREATE TABLE probe_answers (
  probe_answer_id  BIGSERIAL PRIMARY KEY,
  student_id       UUID NOT NULL REFERENCES students(student_id),
  answer_id        BIGINT NOT NULL UNIQUE REFERENCES student_answers(answer_id),
  probe_id         BIGINT NOT NULL REFERENCES diagnostic_probes(probe_id),
  option_label     TEXT NOT NULL CHECK (option_label ~ '^[A-D]$'),
  is_correct       BOOLEAN NOT NULL,
  answered_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Every change to a gap profile, and every slip that deliberately made none: what happened,
-- with what weight, and the profile before and after. Append-only for the runtime (no
-- UPDATE or DELETE grant); it is what "why am I seeing this" reads.
CREATE TABLE gap_evidence (
  evidence_id      BIGSERIAL PRIMARY KEY,
  student_id       UUID NOT NULL REFERENCES students(student_id),
  concept_id       TEXT NOT NULL REFERENCES concept_nodes(concept_id),
  answer_id        BIGINT NOT NULL REFERENCES student_answers(answer_id),
  probe_answer_id  BIGINT REFERENCES probe_answers(probe_answer_id),
  event            TEXT NOT NULL CHECK (event IN ('misconception', 'concept_fallback',
                     'execution_slip', 'correct', 'probe_wrong', 'probe_right')),
  weight           FLOAT NOT NULL CHECK (weight > 0 AND weight <= 1),
  alpha_before     FLOAT NOT NULL,
  beta_before      FLOAT NOT NULL,
  alpha_after      FLOAT NOT NULL,
  beta_after       FLOAT NOT NULL,
  confirmed_after  BOOLEAN NOT NULL,
  recorded_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((event IN ('probe_wrong', 'probe_right')) = (probe_answer_id IS NOT NULL))
);
CREATE INDEX idx_gap_evidence_student ON gap_evidence (student_id, concept_id, evidence_id);
CREATE INDEX idx_gap_evidence_answer ON gap_evidence (answer_id);

-- Own rows only. UPDATE on gap profiles was promised at v0.6; the identity columns stay fixed.
CREATE POLICY student_updates_own_gap_profile ON student_gap_profiles
  FOR UPDATE USING (student_id = current_setting('app.current_student_id')::uuid)
  WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);
GRANT UPDATE (posterior_alpha, posterior_beta, total_attempts, confirmed_gap, last_updated,
  clear_streak) ON student_gap_profiles TO student_api_role;

ALTER TABLE probe_answers ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_probe_answers ON probe_answers
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_writes_own_probe_answers ON probe_answers
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);

ALTER TABLE gap_evidence ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_gap_evidence ON gap_evidence
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_writes_own_gap_evidence ON gap_evidence
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);

GRANT SELECT, INSERT ON probe_answers, gap_evidence TO student_api_role;
GRANT USAGE ON SEQUENCE probe_answers_probe_answer_id_seq, gap_evidence_evidence_id_seq
  TO student_api_role;
-- The split rules (doc 15 §5.1a) read which concepts a misconception belongs to.
GRANT SELECT ON misconception_concept_links TO student_api_role;
