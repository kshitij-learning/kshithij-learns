ALTER TABLE eval.l5_bakeoff_runs
  DROP CONSTRAINT l5_bakeoff_runs_void,
  DROP COLUMN void_reason,
  DROP COLUMN voided_by,
  DROP COLUMN voided_at;
