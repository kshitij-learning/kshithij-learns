-- Reverses 0002.
ALTER TABLE questions               DROP COLUMN extracted_at;
ALTER TABLE concept_nodes           DROP COLUMN typical_phrasing;
ALTER TABLE concept_nodes           DROP COLUMN enrichment_status;
ALTER TABLE question_type_templates DROP COLUMN required_components;
ALTER TABLE question_type_templates DROP COLUMN prompt_stub;
DROP VIEW exam_overlay_current;
DROP TABLE exam_overlay_yearly_frequency;
