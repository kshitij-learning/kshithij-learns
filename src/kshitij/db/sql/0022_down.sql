DROP POLICY studio_builds_factsheets ON concept_factsheets;
DROP POLICY students_see_served_factsheets ON concept_factsheets;
ALTER TABLE concept_factsheets DISABLE ROW LEVEL SECURITY;
ALTER TABLE concept_factsheets
  DROP CONSTRAINT concept_factsheets_approval,
  DROP CONSTRAINT concept_factsheets_formulae_array,
  DROP COLUMN updated_at,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by,
  DROP COLUMN item_id,
  DROP COLUMN prompt_version,
  DROP COLUMN evidence,
  DROP COLUMN traps,
  DROP COLUMN no_formulae_reason;
