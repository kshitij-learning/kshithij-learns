DROP POLICY studio_builds_objectives ON learning_objectives;
DROP POLICY students_see_served_objectives ON learning_objectives;
ALTER TABLE learning_objectives DISABLE ROW LEVEL SECURITY;
DROP TABLE concept_prerequisite_reviews;
ALTER TABLE concept_edges
  DROP CONSTRAINT concept_edges_blocking_weight,
  DROP COLUMN rationale,
  DROP COLUMN strength;
DROP INDEX learning_objectives_concept;
ALTER TABLE learning_objectives
  DROP CONSTRAINT learning_objectives_approval,
  DROP CONSTRAINT learning_objectives_mastery_number,
  DROP CONSTRAINT learning_objectives_bloom,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by,
  DROP COLUMN faculty_approved,
  DROP COLUMN item_id,
  DROP COLUMN prompt_version,
  DROP COLUMN position;
ALTER TABLE exam_overlays
  DROP CONSTRAINT exam_overlays_approval,
  DROP CONSTRAINT exam_overlays_templates_array,
  DROP CONSTRAINT exam_overlays_weightage,
  DROP COLUMN updated_at,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by,
  DROP COLUMN faculty_approved,
  DROP COLUMN item_id,
  DROP COLUMN prompt_version,
  DROP COLUMN evidence,
  DROP COLUMN difficulty_reason,
  DROP COLUMN difficulty_label;
