-- Reverses 0004, restoring the view and column state exactly as 0002 left them.
ALTER TABLE questions DROP CONSTRAINT questions_concept_signal_check;
COMMENT ON COLUMN questions.concept_signal IS NULL;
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
COMMENT ON COLUMN exam_overlay_yearly_frequency.session IS NULL;
ALTER TABLE exam_overlay_yearly_frequency ALTER COLUMN session DROP DEFAULT;
