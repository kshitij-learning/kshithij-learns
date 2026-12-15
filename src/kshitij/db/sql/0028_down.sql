-- The decision log is append-only, so this refuses (the check fails) once any card_compile or
-- bakeoff_promote decision has been logged: those rows cannot be removed.
ALTER TABLE decision_log DROP CONSTRAINT decision_log_kind_check;
ALTER TABLE decision_log ADD CONSTRAINT decision_log_kind_check CHECK (kind IN (
  'concept_mapping', 'misconception_match', 'validator_reject', 'gate_block', 'model_route',
  'budget_stop', 'review', 'tutor_step', 'gap_update'));
