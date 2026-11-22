-- Baseline §11, migration 0004.

-- M1: session is part of the primary key, so Postgres already makes it NOT NULL and an insert
-- that omits it fails. An exam without shifts is stored as '' instead of NULL.
ALTER TABLE exam_overlay_yearly_frequency ALTER COLUMN session SET DEFAULT '';
COMMENT ON COLUMN exam_overlay_yearly_frequency.session IS
  'Shift or session label, for example April Shift 1; empty string if the exam has no shifts';

-- M1: the trend subqueries must stay within the row's exam type, or JEE Main and BITSAT mix.
CREATE OR REPLACE VIEW exam_overlay_current AS
SELECT concept_id, exam_type,
  COUNT(*) FILTER (WHERE appeared) AS sessions_appeared,
  COUNT(*) AS sessions_total,
  MODE() WITHIN GROUP (ORDER BY difficulty_observed) AS typical_difficulty,
  (SELECT AVG(appeared::int) FROM exam_overlay_yearly_frequency e2
    WHERE e2.concept_id = exam_overlay_yearly_frequency.concept_id
      AND e2.exam_type  = exam_overlay_yearly_frequency.exam_type
      AND e2.year >= EXTRACT(YEAR FROM now())-2) AS recent_rate,
  (SELECT AVG(appeared::int) FROM exam_overlay_yearly_frequency e3
    WHERE e3.concept_id = exam_overlay_yearly_frequency.concept_id
      AND e3.exam_type  = exam_overlay_yearly_frequency.exam_type
      AND e3.year <  EXTRACT(YEAR FROM now())-2) AS historical_rate
FROM exam_overlay_yearly_frequency
GROUP BY concept_id, exam_type;

-- Model-neutral concept_signal vocabulary ('haiku' in v5 becomes 'llm'); NULL until mapped.
ALTER TABLE questions ADD CONSTRAINT questions_concept_signal_check
  CHECK (concept_signal IN ('lexical', 'lexical+semantic', 'llm'));
COMMENT ON COLUMN questions.concept_signal IS
  'Which concept-mapper signal decided: lexical | lexical+semantic | llm';
