-- Fixes for objects that the v5 documents' QUERIES use but the Backend Database DDL does not define.
-- A) DEFINED in other documents (Feature_Schema_Pipeline_Reference_v5); missing only from the backend DDL.
CREATE TABLE IF NOT EXISTS exam_overlay_yearly_frequency (
  concept_id  TEXT REFERENCES concept_nodes(concept_id),
  exam_type   TEXT NOT NULL,
  year        INT NOT NULL,
  session     TEXT,                       -- e.g. 'April Shift 1'; NULL if the exam has no shifts
  appeared    BOOLEAN NOT NULL,
  difficulty_observed TEXT,
  PRIMARY KEY (concept_id, exam_type, year, session)
);
CREATE OR REPLACE VIEW exam_overlay_current AS
SELECT concept_id, exam_type,
  COUNT(*) FILTER (WHERE appeared) AS sessions_appeared,
  COUNT(*) AS sessions_total,
  MODE() WITHIN GROUP (ORDER BY difficulty_observed) AS typical_difficulty,
  (SELECT AVG(appeared::int) FROM exam_overlay_yearly_frequency e2
    WHERE e2.concept_id = exam_overlay_yearly_frequency.concept_id AND e2.year >= EXTRACT(YEAR FROM now())-2) AS recent_rate,
  (SELECT AVG(appeared::int) FROM exam_overlay_yearly_frequency e3
    WHERE e3.concept_id = exam_overlay_yearly_frequency.concept_id AND e3.year <  EXTRACT(YEAR FROM now())-2) AS historical_rate
FROM exam_overlay_yearly_frequency
GROUP BY concept_id, exam_type;
-- B) PROPOSED: referenced by queries in Prompt_Detail_v5 but defined in NO document. Confirm the intended types with the doc owner.
ALTER TABLE question_type_templates ADD COLUMN IF NOT EXISTS prompt_stub          TEXT;     -- L9 prompt with [PARAM_X] slots (Question Generator input)
ALTER TABLE question_type_templates ADD COLUMN IF NOT EXISTS required_components  JSONB;    -- used by the L6+7 eligibility join
ALTER TABLE concept_nodes           ADD COLUMN IF NOT EXISTS enrichment_status    TEXT NOT NULL DEFAULT 'pending';  -- Concept Graph Pass 2 batching
ALTER TABLE concept_nodes           ADD COLUMN IF NOT EXISTS typical_phrasing     TEXT;     -- Pass 3 input
ALTER TABLE questions               ADD COLUMN IF NOT EXISTS extracted_at         TIMESTAMPTZ DEFAULT now();
