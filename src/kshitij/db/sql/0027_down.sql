ALTER TABLE content_versions DROP COLUMN item_id, DROP COLUMN summary, DROP COLUMN scope_id;
DROP TABLE option_diagnoses;
DROP TABLE probe_key_checks;
DROP INDEX idx_diagnostic_probes_misconception;
ALTER TABLE diagnostic_probes
  DROP CONSTRAINT diagnostic_probes_approval,
  DROP CONSTRAINT diagnostic_probes_two_labels,
  DROP COLUMN approved_at, DROP COLUMN approved_by, DROP COLUMN item_id,
  DROP COLUMN prompt_version, DROP COLUMN position, DROP COLUMN key_check,
  DROP COLUMN practice_answer, DROP COLUMN misconception_label;
DROP INDEX idx_distractor_templates_misconception;
DROP INDEX idx_distractor_templates_concept;
ALTER TABLE distractor_templates
  DROP CONSTRAINT distractor_templates_approval,
  DROP CONSTRAINT distractor_templates_defaults_object,
  DROP CONSTRAINT distractor_templates_priority,
  DROP COLUMN approved_at, DROP COLUMN approved_by, DROP COLUMN item_id,
  DROP COLUMN prompt_version, DROP COLUMN position, DROP COLUMN fix_cue, DROP COLUMN concept_id;
