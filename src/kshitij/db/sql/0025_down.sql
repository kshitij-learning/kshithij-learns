DROP SCHEMA eval CASCADE;
ALTER TABLE misconceptions
  DROP CONSTRAINT misconceptions_approval,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by,
  DROP COLUMN item_id,
  DROP COLUMN prompt_version,
  DROP COLUMN position,
  DROP COLUMN severity_basis,
  DROP COLUMN evidence_question_ids;
